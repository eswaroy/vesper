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


class InMemoryBackend:
    """Stands in for Windows Credential Manager. Never touches the real store."""

    def __init__(self) -> None:
        self.entries: dict[tuple[str, str], str] = {}

    def get_password(self, service, username):
        return self.entries.get((service, username))

    def set_password(self, service, username, password):
        self.entries[(service, username)] = password

    def delete_password(self, service, username):
        del self.entries[(service, username)]


class FailingBackend(InMemoryBackend):
    """A credential store that rejects writes, echoing the value in its own error."""

    def set_password(self, service, username, password):
        raise OSError(f"access denied while writing {password}")
