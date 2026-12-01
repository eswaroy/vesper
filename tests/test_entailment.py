"""The entailment checker for cited answers (verify/entailment.py, top-tier B1).

The pins are exactly the owner's approved list (documents/b1-download-batch.md); the models are
never loaded in a test (a fake session stands in), and a file that does not match its pin is never
loaded.
"""

import json

import numpy as np
import pytest

from vesper.verify import entailment

APPROVED = {
    "base": ("cross-encoder/nli-deberta-v3-base", "6c749ce3425cd33b46d187e45b92bbf96ee12ec7",
             "onnx/model_qint8_avx512_vnni.onnx", 244_422_413,
             "cc4ef779fe3cb1906559e3dbf389469cd5f914c6497484dccf954a82e94b8a56"),
    "large": ("MoritzLaurer/DeBERTa-v3-large-mnli-fever-anli-ling-wanli",
              "b3546ea6b0346eb6f8d5d68b13c7dc6d0376b3d7", "onnx/model_quantized.onnx",
              642_587_601, "2eb57451c9d94a868c3468182177ce75f20ca80cfa41f851af1d7e7e4dc57228"),
}  # fmt: skip


def test_the_pins_are_exactly_the_approved_list():
    assert set(entailment.MODELS) == set(APPROVED)
    for name, (repo, commit, onnx, size, digest) in APPROVED.items():
        model = entailment.MODELS[name]
        assert (model.repo, model.commit) == (repo, commit)
        files = {pin.relative.rsplit("/", 1)[-1]: pin for pin in model.pins}
        assert set(files) == {onnx.rsplit("/", 1)[-1], "tokenizer.json", "config.json"}
        weights = files[onnx.rsplit("/", 1)[-1]]
        assert (weights.size, weights.digest, weights.git_blob) == (size, digest, False)
        for pin in model.pins:
            assert pin.url.startswith(f"https://huggingface.co/{repo}/resolve/{commit}/")
            assert commit in pin.relative and pin.relative.startswith("nli/")
            assert not pin.relative.endswith((".bin", ".pt", ".pth", ".ckpt", ".pkl", ".py"))
    total = sum(pin.size for model in entailment.MODELS.values() for pin in model.pins)
    assert total < 1_000_000_000  # under the list's 909.4 MB plus nothing else


@pytest.mark.parametrize(
    "id2label,index",
    [({"0": "contradiction", "1": "entailment", "2": "neutral"}, 1),
     ({"0": "entailment", "1": "neutral", "2": "contradiction"}, 0)],
)  # fmt: skip
def test_the_entailment_label_is_read_from_each_models_own_config(tmp_path, id2label, index):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"id2label": id2label}), encoding="utf-8")
    assert entailment.entailment_index(path) == index


def test_a_config_without_an_entailment_label_is_refused(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"id2label": {"0": "yes", "1": "no"}}), encoding="utf-8")
    with pytest.raises(entailment.EntailmentError):
        entailment.entailment_index(path)


def test_a_passage_is_checked_in_windows_of_its_own_sentences():
    passage = "One. Two is here. Three follows two. Four ends it."
    windows = entailment.windows(passage, size=2)
    assert windows == ["One. Two is here.", "Two is here. Three follows two.",
                       "Three follows two. Four ends it."]  # fmt: skip
    assert entailment.windows("Just one sentence", size=2) == ["Just one sentence"]
    assert entailment.windows("", size=2) == []


class FakeEncoding:
    def __init__(self, n):
        self.ids = list(range(n))
        self.attention_mask = [1] * n
        self.type_ids = [0] * n


class FakeTokenizer:
    def __init__(self):
        self.pairs = []

    def encode_batch(self, pairs):
        self.pairs.extend(pairs)
        return [FakeEncoding(len(a.split()) + len(b.split()) + 3) for a, b in pairs]


class FakeInput:
    def __init__(self, name):
        self.name = name


class FakeSession:
    """Logits that favour entailment exactly when the premise holds the hypothesis's words."""

    def __init__(self, tokenizer, entail_at):
        self.tokenizer, self.entail_at, self.feeds = tokenizer, entail_at, []

    def get_inputs(self):
        return [FakeInput("input_ids"), FakeInput("attention_mask")]

    def run(self, _outputs, feed):
        self.feeds.append(feed)
        pairs = self.tokenizer.pairs[-len(feed["input_ids"]) :]
        logits = []
        for premise, hypothesis in pairs:
            row = [0.0, 0.0, 0.0]
            row[self.entail_at] = 4.0 if hypothesis.lower().rstrip(".") in premise.lower() else -4.0
            logits.append(row)
        return [np.array(logits, dtype=np.float32)]


def _checker(entail_at=1):
    tokenizer = FakeTokenizer()
    return entailment.Checker(FakeSession(tokenizer, entail_at), tokenizer, entail_at, name="fake")


def test_a_sentence_is_scored_by_the_best_window_of_its_passage():
    checker = _checker()
    passage = "Cats sleep a lot. Dogs bark at night. Birds sing in the morning."
    assert checker.score(passage, "Dogs bark at night.") > 0.9
    assert checker.score(passage, "Fish fly over the moon.") < 0.1


def test_the_entailment_column_is_the_models_own(tmp_path):
    assert _checker(entail_at=0).score("A b c d.", "A b c d.") > 0.9


def test_feeds_carry_only_the_inputs_the_model_declares():
    checker = _checker()
    checker.score("One two three. Four five six.", "One two three.")
    (feed,) = checker.session.feeds
    assert set(feed) == {"input_ids", "attention_mask"}
    assert feed["input_ids"].dtype == np.int64 and feed["input_ids"].shape[0] == 1


def test_an_empty_passage_supports_nothing():
    assert _checker().score("", "anything at all") == 0.0


def test_nothing_is_loaded_from_files_that_do_not_match_their_pins(tmp_path, monkeypatch):
    from vesper.core import speech

    monkeypatch.setattr(speech, "models_dir", lambda: tmp_path)
    with pytest.raises(entailment.EntailmentError) as raised:
        entailment.load("base")
    assert "missing" in str(raised.value)
    model = entailment.MODELS["base"]
    for pin in model.pins:
        path = tmp_path / pin.relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"not the pinned file")
    with pytest.raises(entailment.EntailmentError) as raised:
        entailment.load("base")
    assert "not the pinned file" in str(raised.value)


def test_the_command_says_what_is_missing_and_sets_up_only_an_approved_model(
    tmp_path, monkeypatch, capsys
):
    from types import SimpleNamespace

    from vesper.cli import entailment as entailment_cli
    from vesper.core import speech

    monkeypatch.setattr(speech, "models_dir", lambda: tmp_path)
    assert entailment_cli._run(SimpleNamespace(entailment_command=None, model="all")) == 0
    out = capsys.readouterr().out
    assert "base: not set up" in out and "large: not set up" in out
    fetched = []
    monkeypatch.setattr(entailment, "setup", lambda name: fetched.append(name) or ["x"])
    assert entailment_cli._run(SimpleNamespace(entailment_command="setup", model="large")) == 0
    assert fetched == ["large"]
