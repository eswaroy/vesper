"""The entailment checker for cited answers (top-tier B1). Row: discriminative.

A sentence the local model writes from the owner's library is shown only when the passage it cites
supports it. Until now that was one rule, ``core/evidence.supports`` (most content words found),
which cannot see a swapped term or an invented reason: precision stopped at 83-90% by reading.
This module adds an off-the-shelf natural-language-inference model as a second check: the passage
(premise) must **entail** the sentence (hypothesis).

- **Only the owner's approved files** (2026-11-29, ``documents/b1-download-batch.md``): two
  DeBERTa-v3 NLI models as int8 ONNX, each pinned by commit, size and SHA-256 (git blob id for
  the small text files), fetched by ``vesper entailment setup`` through ``web.download`` (the
  egress gate on every hop) into ``tools/models/nli/``. Weights as ONNX graphs, never pickle;
  no code is downloaded. A file that does not match its pin is never loaded.
- **Each model's own labels.** The two models order their classes differently, so the entailment
  column is read from each model's own (hash-checked) ``config.json``, never assumed.
- **Sentence by sentence.** Spike S5 found an NLI model scores a near-verbatim sentence 0.05
  against a whole passage: a long premise fails. A passage is split into windows of
  ``WINDOW`` sentences and the best window's probability is the score.
- **On the CPU, off the always-run path:** onnxruntime's CPU provider, used only when the library
  answers with an explanation.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from vesper.core import speech
from vesper.core.speech import Pinned

WINDOW = 2  # sentences per premise window (S5: whole passages fail)
MAX_TOKENS = 384  # premise and hypothesis together; DeBERTa-v3 takes 512
BATCH = 16


class EntailmentError(RuntimeError):
    """The checker's files are missing, not the pinned ones, or not a model this code reads."""


@dataclass(frozen=True, slots=True)
class Model:
    name: str
    repo: str
    commit: str
    weights: str  # the ONNX file's path inside the repository
    pins: tuple[Pinned, ...]

    @property
    def folder(self) -> str:
        return f"nli/{self.repo.split('/')[-1]}/{self.commit}"

    def path(self, file: str) -> Path:
        return speech.models_dir() / self.folder / file.rsplit("/", 1)[-1]


def _model(name: str, repo: str, commit: str, weights: tuple[str, int, str],
           tokenizer: tuple[int, str], config: tuple[int, str]) -> Model:  # fmt: skip
    hub = f"https://huggingface.co/{repo}/resolve/{commit}"
    folder = f"nli/{repo.split('/')[-1]}/{commit}"
    file, size, digest = weights
    pins = (
        Pinned(f"{folder}/{file.rsplit('/', 1)[-1]}", size, digest, f"{hub}/{file}"),
        Pinned(f"{folder}/tokenizer.json", tokenizer[0], tokenizer[1], f"{hub}/tokenizer.json",
               git_blob=True),
        Pinned(f"{folder}/config.json", config[0], config[1], f"{hub}/config.json",
               git_blob=True),
    )  # fmt: skip
    return Model(name, repo, commit, file, pins)


# The owner's approved list (2026-11-29). Sizes and hashes from Hugging Face's API at each commit.
MODELS: dict[str, Model] = {
    "base": _model(
        "base", "cross-encoder/nli-deberta-v3-base", "6c749ce3425cd33b46d187e45b92bbf96ee12ec7",
        ("onnx/model_qint8_avx512_vnni.onnx", 244_422_413,
         "cc4ef779fe3cb1906559e3dbf389469cd5f914c6497484dccf954a82e94b8a56"),
        (8_656_624, "12cc2e86bad0e731393847b017b32a7405ebd4f8"),
        (1_052, "f421929530a688a116ac1f95911e6aa06bd4820d"),
    ),
    "large": _model(
        "large", "MoritzLaurer/DeBERTa-v3-large-mnli-fever-anli-ling-wanli",
        "b3546ea6b0346eb6f8d5d68b13c7dc6d0376b3d7",
        ("onnx/model_quantized.onnx", 642_587_601,
         "2eb57451c9d94a868c3468182177ce75f20ca80cfa41f851af1d7e7e4dc57228"),
        (8_648_889, "08e1fd9af8a65c4ab19cb0b3f6e1a83ee911f8fb"),
        (1_056, "4132f0331b3d94b85de11ade18e48e0dae07d2d2"),
    ),
}  # fmt: skip


def problems(name: str) -> list[str]:
    """What is wrong with a model's files (empty: every file is there and is the pinned one)."""
    return speech.verify_models(pins=MODELS[name].pins, setup=f"vesper entailment setup {name}")


def setup(name: str, client: Any = None, resolve: Any = None) -> list[str]:
    """Fetch a model's missing pinned files and check them all; returns what was fetched."""
    try:
        return speech.setup_models(client, resolve, pins=MODELS[name].pins)
    except speech.SpeechModelError as error:
        raise EntailmentError(str(error)) from None


def entailment_index(config: Path) -> int:
    """The output column that means "entailment", from the model's own config."""
    labels = json.loads(Path(config).read_text(encoding="utf-8")).get("id2label") or {}
    found = [int(i) for i, label in labels.items() if str(label).lower() == "entailment"]
    if len(found) != 1:
        raise EntailmentError(f"{config} names no single entailment label")
    return found[0]


_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def windows(passage: str, size: int = WINDOW) -> list[str]:
    """The passage as overlapping windows of ``size`` sentences (one window when shorter)."""
    sentences = [s.strip() for s in _SENTENCE.split(" ".join(passage.split())) if s.strip()]
    if len(sentences) <= size:
        return [" ".join(sentences)] if sentences else []
    return [" ".join(sentences[i : i + size]) for i in range(len(sentences) - size + 1)]


def _softmax(logits: np.ndarray) -> np.ndarray:
    shifted = logits - logits.max(axis=1, keepdims=True)
    exp = np.exp(shifted)
    return exp / exp.sum(axis=1, keepdims=True)


class Checker:
    """P(entailment) of a sentence given a passage: the best of the passage's windows."""

    def __init__(self, session: Any, tokenizer: Any, entail_at: int, *, name: str) -> None:
        self.session, self.tokenizer, self.entail_at, self.name = (
            session, tokenizer, entail_at, name)  # fmt: skip
        self.inputs = [i.name for i in session.get_inputs()]

    def probabilities(self, pairs: list[tuple[str, str]]) -> list[float]:
        out: list[float] = []
        for start in range(0, len(pairs), BATCH):
            chunk = pairs[start : start + BATCH]
            encodings = self.tokenizer.encode_batch(chunk)
            width = max(len(e.ids) for e in encodings)

            def padded(field: str, encodings: Any = encodings, width: int = width) -> np.ndarray:
                rows = [list(getattr(e, field)) + [0] * (width - len(e.ids)) for e in encodings]
                return np.array(rows, dtype=np.int64)

            fields = {"input_ids": "ids", "attention_mask": "attention_mask",
                      "token_type_ids": "type_ids"}  # fmt: skip
            feed = {name: padded(fields[name]) for name in self.inputs if name in fields}
            logits = np.asarray(self.session.run(None, feed)[0], dtype=np.float64)
            out.extend(float(p) for p in _softmax(logits)[:, self.entail_at])
        return out

    def score(self, passage: str, sentence: str) -> float:
        parts = windows(passage)
        if not parts or not sentence.strip():
            return 0.0
        return max(self.probabilities([(part, sentence) for part in parts]))


def load(name: str, *, threads: int = 3) -> Checker:
    """The checker for an approved model, only from files that match their pins."""
    found = problems(name)
    if found:
        raise EntailmentError("; ".join(found))
    import onnxruntime as ort
    from tokenizers import Tokenizer

    model = MODELS[name]
    tokenizer = Tokenizer.from_file(str(model.path("tokenizer.json")))
    tokenizer.enable_truncation(max_length=MAX_TOKENS)
    tokenizer.no_padding()
    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    try:
        session = ort.InferenceSession(
            str(model.path(model.weights)), options, providers=["CPUExecutionProvider"]
        )
    except Exception as error:  # noqa: BLE001 - a graph onnxruntime cannot load is refused
        raise EntailmentError(
            f"{name}: onnxruntime refused the graph ({type(error).__name__})"
        ) from None
    return Checker(session, tokenizer, entailment_index(model.path("config.json")), name=name)
