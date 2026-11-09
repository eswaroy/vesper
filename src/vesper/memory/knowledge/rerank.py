"""Ordering the top passages with a small cross-encoder on the CPU (P4, spike S2).

Off-the-shelf models only, chosen by measurement; ONNX Runtime and a hash-pinned file, never a
pickle and never a model's own code. The candidates live in ``models/kb-candidates/`` and are
registered here with the hash they were fetched at; a file that differs is not loaded.

**Measured and not adopted** (S2, dev slice, documents/knowledge-spikes.md): neither model raised
recall@1 over the hybrid search; a measurement tool until a larger library shows a gain.
"""

import hashlib
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np

MAX_LENGTH = 256
THREADS = 3
BATCH = 8


@dataclass(frozen=True, slots=True)
class Pinned:
    name: str
    folder: str
    model: str
    sha256: str


MS_MARCO = Pinned("ms-marco-MiniLM-L6-v2", "ms-marco", "model_qint8_avx512_vnni.onnx",
                  "3573b6b9593cb2f75987a31815d409ca3dd8808629118fd20451bb1a5d90cec7")  # fmt: skip
BGE_BASE = Pinned("bge-reranker-base", "bge-reranker-base", "model_int8.onnx",
                  "2059d8ef0b6e935b4845e11b38c9af9e9e2e7b91f69fc99efe03254e0a7da8d3")  # fmt: skip


class RerankerUnavailable(RuntimeError):
    """The pinned file is missing or differs."""


def _models_dir() -> Path:
    from vesper.core.paths import home

    return home() / "models" / "kb-candidates"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


class CrossEncoder:
    """``rerank(query, passages)`` puts the passages in the model's order, scores kept."""

    def __init__(self, pinned: Pinned, *, folder: Path | None = None) -> None:
        import onnxruntime
        from tokenizers import Tokenizer

        root = (folder or _models_dir()) / pinned.folder
        model = root / pinned.model
        if not model.is_file() or _sha256(model) != pinned.sha256:
            raise RerankerUnavailable(f"{pinned.name}: the pinned file is missing or differs")
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = THREADS
        self.session = onnxruntime.InferenceSession(
            str(model), options, providers=["CPUExecutionProvider"]
        )
        self.tokenizer = Tokenizer.from_file(str(root / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=MAX_LENGTH)
        self.tokenizer.enable_padding()
        self.inputs = {item.name for item in self.session.get_inputs()}
        self.name = pinned.name

    def score(self, query: str, texts: list[str]) -> list[float]:
        scores: list[float] = []
        for start in range(0, len(texts), BATCH):
            encoded = self.tokenizer.encode_batch(
                [(query, t) for t in texts[start : start + BATCH]]
            )
            feed = {
                "input_ids": np.array([e.ids for e in encoded], dtype=np.int64),
                "attention_mask": np.array([e.attention_mask for e in encoded], dtype=np.int64),
                "token_type_ids": np.array([e.type_ids for e in encoded], dtype=np.int64),
            }
            logits = self.session.run(None, {k: v for k, v in feed.items() if k in self.inputs})[0]
            scores.extend(float(v) for v in np.asarray(logits).reshape(len(encoded), -1)[:, 0])
        return scores

    def rerank(self, query: str, passages: list[Any]) -> list[Any]:
        if not passages:
            return []
        texts = [f"{p.header}\n{p.text}" for p in passages]
        scored = sorted(zip(self.score(query, texts), passages, strict=True),
                        key=lambda pair: pair[0], reverse=True)  # fmt: skip
        return [replace(passage, score=value) for value, passage in scored]
