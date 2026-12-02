"""The second retrieval stage: a cross-encoder reranks the first stage's top 20 (top-tier B2).

The pins are exactly the owner's approved list (documents/b2-download-batch.md, 2026-12-02); the
models are never loaded in a test (a fake session stands in), and a file that does not match its
pin is never loaded.
"""

import numpy as np
import pytest

from vesper.memory.corpus import rerank

APPROVED = {
    "minilm": ("cross-encoder/ms-marco-MiniLM-L12-v2", "7b0235231ca2674cb8ca8f022859a6eba2b1c968",
               "onnx/model_qint8_avx512_vnni.onnx", 34_311_898,
               "148a402605f68037609b081d3f4e85154f49cd89f9e93990cfbe8120ae34410c"),
    "mxbai": ("mixedbread-ai/mxbai-rerank-base-v1", "800f24c113213a187e65bde9db00c15a2bb12738",
              "onnx/model_quantized.onnx", 244_290_378,
              "4c2b8acf7c8053c4a1cc0f5625c45939affbd912eedf19998ff8e5c56770858e"),
    "bge": ("BAAI/bge-reranker-base", "2cfc18c9415c912f9d8155881c133215df768a70",
            "onnx/model.onnx", 1_112_459_588,
            "15b9a8c3da82eddf263df571281166e00e9308fe19d077084b642ebfcaf06d2b"),
}  # fmt: skip


def test_the_pins_are_exactly_the_approved_list():
    assert set(rerank.MODELS) == set(APPROVED)
    for name, (repo, commit, onnx, size, digest) in APPROVED.items():
        model = rerank.MODELS[name]
        assert (model.repo, model.commit) == (repo, commit)
        files = {pin.relative.rsplit("/", 1)[-1]: pin for pin in model.pins}
        assert set(files) == {onnx.rsplit("/", 1)[-1], "tokenizer.json", "config.json"}
        weights = files[onnx.rsplit("/", 1)[-1]]
        assert (weights.size, weights.digest, weights.git_blob) == (size, digest, False)
        for pin in model.pins:
            assert pin.url.startswith(f"https://huggingface.co/{repo}/resolve/{commit}/")
            assert commit in pin.relative and pin.relative.startswith("rerank/")
            assert not pin.relative.endswith((".bin", ".pt", ".pth", ".ckpt", ".pkl", ".py"))
    total = sum(pin.size for model in rerank.MODELS.values() for pin in model.pins)
    assert total < 1_450_000_000  # the list's three models and nothing else


def test_only_bge_is_quantized_here_and_into_its_own_folder():
    assert [n for n, m in rerank.MODELS.items() if m.quantize] == ["bge"]
    bge = rerank.MODELS["bge"]
    assert bge.served().name == "model.int8.onnx"
    assert bge.served().parent == bge.path("onnx/model.onnx").parent
    assert rerank.MODELS["minilm"].served() == rerank.MODELS["minilm"].path(
        "onnx/model_qint8_avx512_vnni.onnx")  # fmt: skip


class FakeEncoding:
    def __init__(self, n):
        self.ids = list(range(1, n + 1))
        self.attention_mask = [1] * n
        self.type_ids = [0] * n


class FakeTokenizer:
    def __init__(self):
        self.pairs = []

    def encode_batch(self, pairs):
        self.pairs.extend(pairs)
        return [FakeEncoding(len(q.split()) + len(p.split())) for q, p in pairs]


class FakeSession:
    """Scores a pair by how many tokens it has: a longer passage ranks higher."""

    def __init__(self, inputs=("input_ids", "attention_mask")):
        self._inputs = inputs

    def get_inputs(self):
        return [type("I", (), {"name": n})() for n in self._inputs]

    def run(self, _outputs, feed):
        lengths = feed["attention_mask"].sum(axis=1)
        return [np.asarray(lengths, dtype=np.float32).reshape(-1, 1)]


def test_scores_are_one_logit_per_pair_in_order():
    tokenizer = FakeTokenizer()
    ranker = rerank.Reranker(FakeSession(), tokenizer, name="minilm")
    assert ranker.score("a b", ["one", "one two three", "one two"]) == [3.0, 5.0, 4.0]
    assert tokenizer.pairs[0] == ("a b", "one")
    assert ranker.model_name.startswith("cross-encoder/ms-marco-MiniLM-L12-v2@7b0235231ca2")


def test_it_is_the_retrievers_reranker():
    from vesper.memory.corpus.retrieve import Reranker as Protocol

    ranker = rerank.Reranker(FakeSession(), FakeTokenizer(), name="mxbai")
    assert isinstance(ranker.model_name, str) and callable(ranker.score)
    assert set(Protocol.__annotations__) <= {"model_name"}


def test_a_model_whose_files_do_not_match_is_never_loaded(monkeypatch):
    monkeypatch.setattr(rerank, "problems", lambda name, **_: ["config.json: not the pinned file"])
    with pytest.raises(rerank.RerankError, match="not the pinned file"):
        rerank.load("minilm")


def test_a_missing_file_names_the_rerank_command_not_the_voices(monkeypatch, tmp_path):
    from vesper.core import speech

    monkeypatch.setattr(speech, "models_dir", lambda: tmp_path)
    found = rerank.problems("minilm")
    assert found and all("vesper rerank setup minilm" in line for line in found)


def test_without_onnx_installed_quantizing_is_refused_in_words(monkeypatch):
    import builtins

    real = builtins.__import__

    def no_onnx(name, *args, **kwargs):
        if name.startswith("onnxruntime.quantization"):
            raise ModuleNotFoundError("No module named 'onnx'")
        return real(name, *args, **kwargs)

    monkeypatch.setattr(rerank.speech, "verify_models", lambda **kwargs: [])
    monkeypatch.setattr(builtins, "__import__", no_onnx)
    with pytest.raises(rerank.RerankError, match="onnx"):
        rerank.quantize("bge")


def test_the_fp32_graph_may_be_measured_without_quantizing():
    bge = rerank.MODELS["bge"]
    assert bge.served(quantized=False) == bge.path("onnx/model.onnx")
    assert bge.served() == bge.path("onnx/model.onnx").with_name("model.int8.onnx")
