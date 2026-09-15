"""Test doubles shared across test modules."""

import hashlib
import math

from vesper.memory.schema import EMBEDDING_DIM


class FakeEmbedder:
    """Deterministic stand-in for bge-small: identical texts get identical vectors."""

    model_name = "fake-embedder-v1"
    dim = EMBEDDING_DIM

    def __init__(self) -> None:
        self.calls = 0

    def embed(self, texts):
        self.calls += 1
        vectors = []
        for text in texts:
            seed = hashlib.sha256(text.encode("utf-8")).digest()
            raw = [seed[i % len(seed)] - 127.5 + i * 0.01 for i in range(self.dim)]
            norm = math.sqrt(sum(value * value for value in raw))
            vectors.append([value / norm for value in raw])
        return vectors


class BrokenEmbedder(FakeEmbedder):
    def embed(self, texts):
        raise RuntimeError("model crashed")
