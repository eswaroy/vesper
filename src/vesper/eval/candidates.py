"""Candidate local models, for measurement only (Phase 5, deliverables 3 and 5).

**Nothing here is used by vesper to answer anything.** These wrappers let the corpus slice
(``eval/corpus.py``) compare the models the owner downloaded (``models/``, local only, never in
git; ``documents/local-models-analysis.md``) against what vesper uses, before any of them is
proposed to the owner for admission (plan section 28: the gate recommends, the owner decides).

- ``GemmaEmbedder``: EmbeddingGemma-300M. Mean pooling, its two dense layers (768 -> 3072 ->
  768, no bias), L2 normalisation; optional Matryoshka truncation (256) then normalised again.
  Its own prompts: ``task: search result | query: `` for a query, ``title: none | text: `` for
  a document (``config_sentence_transformers.json``).
- ``QwenEmbedder``: Qwen3-Embedding-0.6B. Last-token pooling with left padding, L2
  normalisation; its query instruction, documents bare.
- ``QwenReranker``: Qwen3-Reranker-0.6B. The model's own prompt (``chat_template.jinja``); the
  score is P("yes") from the last position's "yes"/"no" logits (``1_LogitScore``: 9693, 2152).

Every main weight file is checked against its SHA-256 (computed 2026-10-02, recorded in
``documents/local-models-analysis.md``) before it is loaded; a mismatch is refused. Only
safetensors are loaded; no code bundled with a model folder is ever imported or run.

``torch`` and ``transformers`` are in ``.venv`` from the 2026-10-03 measurement and are **not**
vesper dependencies: this module imports them lazily and says so if they are missing.
"""

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from vesper.core import paths

PINS = {
    "gemma-embed-local/model.safetensors":
        "cbf5a78393b6a033e0b8a63a57549964f7ed5c6fbeb4ba0694214f36123f2fd2",
    "qwen3-embed-local/model.safetensors":
        "0437e45c94563b09e13cb7a64478fc406947a93cb34a7e05870fc8dcd48e23fd",
    "qwen3-reranker-local/model.safetensors":
        "27cd75a405b9c1b46b59abfd88aaa209e6fed2a1972cde9b70e7659537c5e65b",
}  # fmt: skip
MAX_TOKENS = 512  # chunks are at most 1,500 characters; a longer input is truncated, as bge's is
GEMMA_QUERY = "task: search result | query: "
GEMMA_DOCUMENT = "title: none | text: "
QWEN_QUERY = (
    "Instruct: Given a web search query, retrieve relevant passages that answer the query"
    + chr(10)
    + "Query:"
)
RERANK_INSTRUCTION = "Given a web search query, retrieve relevant passages that answer the query"


class CandidateError(RuntimeError):
    """A candidate cannot be measured here (missing, changed, or no torch)."""


def models_dir() -> Path:
    return paths.home() / "models"


def verify(relative: str) -> Path:
    path = models_dir() / relative
    if not path.is_file():
        raise CandidateError(f"{relative} is not in models/")
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 22), b""):
            digest.update(block)
    if digest.hexdigest() != PINS[relative]:
        raise CandidateError(f"{relative} does not match its recorded SHA-256: not loaded")
    return path


def _torch() -> tuple[Any, Any]:
    try:
        import torch
        import transformers
    except ImportError as error:
        raise CandidateError(
            "measuring a candidate needs torch and transformers (not vesper dependencies)"
        ) from error
    torch.set_num_threads(4)  # the same share of the CPU bge-small's ONNX session takes
    return torch, transformers


class GemmaEmbedder:
    dim = 768

    def __init__(self, dim: int = 768) -> None:
        torch, transformers = _torch()
        verify("gemma-embed-local/model.safetensors")
        folder = models_dir() / "gemma-embed-local"
        from safetensors.torch import load_file

        self._torch = torch
        self.tokenizer = transformers.AutoTokenizer.from_pretrained(folder)
        self.model = transformers.AutoModel.from_pretrained(folder, torch_dtype=torch.float32)
        self.model.eval()
        self.dense = [
            next(iter(load_file(str(folder / name / "model.safetensors")).values()))
            for name in ("2_Dense", "3_Dense")
        ]
        self.dim = dim
        self.model_name = (
            f"embeddinggemma-300m@{PINS['gemma-embed-local/model.safetensors'][:12]}-d{dim}"
        )
        self.query_prefix = GEMMA_QUERY

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        torch = self._torch
        prepared = [t if t.startswith(GEMMA_QUERY) else GEMMA_DOCUMENT + t for t in texts]
        out: list[list[float]] = []
        for start in range(0, len(prepared), 16):
            batch = self.tokenizer(
                prepared[start : start + 16], padding=True, truncation=True,
                max_length=MAX_TOKENS, return_tensors="pt",
            )  # fmt: skip
            with torch.inference_mode():
                hidden = self.model(**batch).last_hidden_state
                mask = batch["attention_mask"].unsqueeze(-1).to(hidden.dtype)
                pooled = (hidden * mask).sum(1) / mask.sum(1).clamp(min=1)
                for weight in self.dense:
                    pooled = pooled @ weight.T
                pooled = pooled[:, : self.dim]
                pooled = torch.nn.functional.normalize(pooled, dim=-1)
            out.extend(pooled.tolist())
        return out


class QwenEmbedder:
    dim = 1024

    def __init__(self) -> None:
        torch, transformers = _torch()
        verify("qwen3-embed-local/model.safetensors")
        folder = models_dir() / "qwen3-embed-local"
        self._torch = torch
        self.tokenizer = transformers.AutoTokenizer.from_pretrained(folder, padding_side="left")
        self.model = transformers.AutoModel.from_pretrained(folder, torch_dtype=torch.float32)
        self.model.eval()
        self.model_name = f"qwen3-embedding-0.6b@{PINS['qwen3-embed-local/model.safetensors'][:12]}"
        self.query_prefix = QWEN_QUERY

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        torch = self._torch
        out: list[list[float]] = []
        for start in range(0, len(texts), 8):
            batch = self.tokenizer(
                list(texts[start : start + 8]), padding=True, truncation=True,
                max_length=MAX_TOKENS, return_tensors="pt",
            )  # fmt: skip
            with torch.inference_mode():
                hidden = self.model(**batch).last_hidden_state
                pooled = torch.nn.functional.normalize(hidden[:, -1], dim=-1)  # left padded
            out.extend(pooled.tolist())
        return out


class QwenReranker:
    def __init__(self) -> None:
        torch, transformers = _torch()
        verify("qwen3-reranker-local/model.safetensors")
        folder = models_dir() / "qwen3-reranker-local"
        ids = json.loads((folder / "1_LogitScore" / "config.json").read_text(encoding="utf-8"))
        self._torch = torch
        self.yes, self.no = ids["true_token_id"], ids["false_token_id"]
        self.tokenizer = transformers.AutoTokenizer.from_pretrained(folder, padding_side="left")
        self.model = transformers.AutoModelForCausalLM.from_pretrained(
            folder, torch_dtype=torch.float32
        )
        self.model.eval()
        self.model_name = (
            f"qwen3-reranker-0.6b@{PINS['qwen3-reranker-local/model.safetensors'][:12]}"
        )

    def _prompt(self, query: str, document: str) -> str:
        newline = chr(10)
        return (
            "<|im_start|>system" + newline + "Judge whether the Document meets the requirements "
            'based on the Query and the Instruct provided. Note that the answer can only be "yes" '
            'or "no".<|im_end|>' + newline + "<|im_start|>user" + newline
            + f"<Instruct>: {RERANK_INSTRUCTION}" + newline + f"<Query>: {query}" + newline
            + f"<Document>: {document}<|im_end|>" + newline + "<|im_start|>assistant" + newline
            + "<think>" + newline + newline + "</think>" + newline + newline
        )  # fmt: skip

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        torch = self._torch
        scores: list[float] = []
        for start in range(0, len(passages), 4):
            prompts = [self._prompt(query, p) for p in passages[start : start + 4]]
            batch = self.tokenizer(
                prompts, padding=True, truncation=True, max_length=MAX_TOKENS + 128,
                return_tensors="pt",
            )  # fmt: skip
            with torch.inference_mode():
                logits = self.model(**batch).logits[:, -1, :]
                pair = torch.stack([logits[:, self.no], logits[:, self.yes]], dim=-1)
                scores.extend(torch.softmax(pair, dim=-1)[:, 1].tolist())
        return scores
