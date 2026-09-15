"""Local text embeddings: bge-small-en-v1.5 on the CPU with ONNX Runtime (plan section 18).

Text never leaves this machine. The model is pinned to an exact Hugging Face revision,
verified by hash when downloaded and again by size when loaded, and stored under
``tools/models/`` (project-local, gitignored).

Known limit: the model is English-only. Telugu, Hindi and other scripts embed poorly,
so similarity and clustering on such text are unreliable until a multilingual model
is measured against it.
"""

import hashlib
import json
import logging
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.core import paths

logger = logging.getLogger(__name__)

REPO = "BAAI/bge-small-en-v1.5"
REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"  # 2024-02-22, MIT licence
MODEL_NAME = f"bge-small-en-v1.5@{REVISION[:12]}"  # written to trace_embeddings.model
DIM = 384
MAX_TOKENS = 512
_VERIFIED_MARKER = ".verified.json"


@dataclass(frozen=True, slots=True)
class ModelFile:
    path: str
    size: int
    sha256: str | None = None  # LFS files publish a SHA-256
    git_blob_sha1: str | None = None  # regular git files publish a blob hash instead

    def verify(self, data_path: Path) -> None:
        if data_path.stat().st_size != self.size:
            raise ModelIntegrityError(
                f"{self.path}: size {data_path.stat().st_size} != {self.size}"
            )
        if self.sha256 is not None:
            digest = hashlib.sha256()
            with data_path.open("rb") as handle:
                for chunk in iter(lambda: handle.read(1 << 20), b""):
                    digest.update(chunk)
            if digest.hexdigest() != self.sha256:
                raise ModelIntegrityError(f"{self.path}: SHA-256 mismatch")
        if self.git_blob_sha1 is not None:
            blob = hashlib.sha1(f"blob {self.size}\0".encode(), usedforsecurity=False)
            blob.update(data_path.read_bytes())
            if blob.hexdigest() != self.git_blob_sha1:
                raise ModelIntegrityError(f"{self.path}: git blob hash mismatch")


FILES: tuple[ModelFile, ...] = (
    ModelFile(
        "onnx/model.onnx",
        133_093_490,
        sha256="828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35",
    ),
    ModelFile("tokenizer.json", 711_396, git_blob_sha1="688882a79f44442ddc1f60d70334a7ff5df0fb47"),
)


class ModelIntegrityError(RuntimeError):
    """A model file is missing, truncated or does not match its published hash."""


class ModelNotInstalledError(RuntimeError):
    pass


def model_dir() -> Path:
    return paths.tools_dir() / "models" / "bge-small-en-v1.5" / REVISION


def is_installed(directory: Path | None = None) -> bool:
    directory = directory or model_dir()
    marker = directory / _VERIFIED_MARKER
    if not marker.is_file():
        return False
    return all(
        (directory / f.path).is_file() and (directory / f.path).stat().st_size == f.size
        for f in FILES
    )


ProgressCallback = Callable[[str, int, int], None]  # (file, bytes done, bytes total)


def download(
    *,
    directory: Path | None = None,
    client: Any = None,
    on_progress: ProgressCallback | None = None,
) -> Path:
    """Fetch and verify the pinned model files. A no-op if already installed."""
    directory = directory or model_dir()
    if is_installed(directory):
        return directory
    import httpx

    owns_client = client is None
    client = client or httpx.Client(follow_redirects=True, timeout=httpx.Timeout(30, read=120))
    try:
        for model_file in FILES:
            target = directory / model_file.path
            target.parent.mkdir(parents=True, exist_ok=True)
            partial = target.with_name(target.name + ".part")
            url = f"https://huggingface.co/{REPO}/resolve/{REVISION}/{model_file.path}"
            with client.stream("GET", url) as response:
                response.raise_for_status()
                done = 0
                with partial.open("wb") as handle:
                    for chunk in response.iter_bytes(1 << 20):
                        handle.write(chunk)
                        done += len(chunk)
                        if on_progress:
                            on_progress(model_file.path, done, model_file.size)
            try:
                model_file.verify(partial)
            except ModelIntegrityError:
                partial.unlink()  # noqa: TID251 - a corrupt download, not user data
                raise
            partial.replace(target)
        marker = {"repo": REPO, "revision": REVISION, "files": [f.path for f in FILES]}
        (directory / _VERIFIED_MARKER).write_text(json.dumps(marker, indent=2), encoding="utf-8")
    finally:
        if owns_client:
            client.close()
    return directory


class BgeSmallEmbedder:
    """Implements the trace store's Embedder protocol.

    CLS pooling followed by L2 normalisation, as the model's authors specify, so
    cosine similarity equals the dot product. Texts are batched in length order to
    minimise padding, then returned in the caller's order.
    """

    model_name = MODEL_NAME
    dim = DIM

    def __init__(
        self, directory: Path | None = None, *, batch_size: int = 32, threads: int | None = None
    ) -> None:
        directory = directory or model_dir()
        if not is_installed(directory):
            raise ModelNotInstalledError(
                f"embedding model not installed at {directory}; run: vesper import claude "
                "(it downloads the model on first use)"
            )
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self._np = np
        self._batch_size = batch_size
        self._tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        self._tokenizer.enable_truncation(max_length=MAX_TOKENS)
        self._tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")  # noqa: S106 - a token name

        options = ort.SessionOptions()
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        # Leave headroom for the rest of the machine (plan section 24).
        options.intra_op_num_threads = threads or max(1, min(4, (os.cpu_count() or 2) - 2))
        self._session = ort.InferenceSession(
            str(directory / "onnx" / "model.onnx"),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        self._input_names = {item.name for item in self._session.get_inputs()}

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        order = sorted(range(len(texts)), key=lambda index: len(texts[index]))
        vectors: list[list[float] | None] = [None] * len(texts)
        for start in range(0, len(order), self._batch_size):
            batch = order[start : start + self._batch_size]
            for index, vector in zip(
                batch, self._embed_batch([texts[i] for i in batch]), strict=True
            ):
                vectors[index] = vector
        return [vector for vector in vectors if vector is not None]

    def _embed_batch(self, texts: list[str]) -> list[list[float]]:
        np = self._np
        encodings = self._tokenizer.encode_batch(texts)
        feeds = {
            "input_ids": np.array([e.ids for e in encodings], dtype=np.int64),
            "attention_mask": np.array([e.attention_mask for e in encodings], dtype=np.int64),
            "token_type_ids": np.array([e.type_ids for e in encodings], dtype=np.int64),
        }
        feeds = {name: value for name, value in feeds.items() if name in self._input_names}
        hidden = self._session.run(None, feeds)[0]  # (batch, tokens, 384)
        cls = hidden[:, 0, :]
        norms = np.linalg.norm(cls, axis=1, keepdims=True)
        return (cls / np.clip(norms, 1e-12, None)).astype(np.float32).tolist()
