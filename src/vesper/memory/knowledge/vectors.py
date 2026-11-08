"""The library's meaning search: a matrix held in RAM, the encrypted store the source of truth.

Measured on this laptop (documents/knowledge-spikes.md, S7): 150,000 x 1,024 vectors loaded in
3.8 s; a search on the matrix takes 13 ms, against 3.6-9.3 s for encrypted sqlite-vec. Vectors are
unencrypted only here, in RAM. Loaded on the first use, dropped when idle, as the local model is.

A removal bumps ``KnowledgeStore.generation``; every search compares it first, so a deleted source
cannot be found. ``load`` refuses to leave less than ``MIN_FREE_GB`` free: the caller then uses
word search alone, and says so.
"""

import ctypes
import threading
import time
from dataclasses import dataclass
from typing import Any

import numpy as np

IDLE_S = 600
MIN_FREE_GB = 1.5


class _Memory(ctypes.Structure):
    _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                ("available", ctypes.c_ulonglong), ("page_total", ctypes.c_ulonglong),
                ("page_free", ctypes.c_ulonglong), ("virt_total", ctypes.c_ulonglong),
                ("virt_free", ctypes.c_ulonglong), ("ext", ctypes.c_ulonglong)]  # fmt: skip


def free_gb() -> float:
    status = _Memory()
    status.length = ctypes.sizeof(_Memory)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    return status.available / 2**30


@dataclass(slots=True)
class _Held:
    generation: int
    model: str
    ids: Any
    matrix: Any
    used_at: float


class Matrix:
    """One process's copy of the vectors; safe to share between threads."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._held: _Held | None = None

    def search(
        self, store: Any, vector: Any, model: str, k: int = 60
    ) -> list[tuple[int, float]] | None:
        """``(chunk_no, cosine)`` best first, or None when the matrix cannot be held in RAM now."""
        held = self._current(store, model)
        if held is None:
            return None
        if len(held.ids) == 0:  # an empty library: nothing to compare
            return []
        query = np.asarray(vector, dtype=np.float32)
        query = query / (np.linalg.norm(query) or 1.0)
        scores = held.matrix @ query
        k = min(k, len(scores))
        if k == 0:
            return []
        top = np.argpartition(-scores, k - 1)[:k]
        top = top[np.argsort(-scores[top])]
        held.used_at = time.monotonic()
        return [(int(held.ids[i]), float(scores[i])) for i in top]

    def _current(self, store: Any, model: str) -> _Held | None:
        generation = store.generation()
        with self._lock:
            held = self._held
            if held is not None and (held.generation != generation or held.model != model):
                self._held = held = None
            if held is None:
                self._held = held = self._load(store, model, generation)
            return held

    def _load(self, store: Any, model: str, generation: int) -> _Held | None:
        rows = store.all_vectors(model)
        if not rows:
            return _Held(
                generation, model, np.zeros(0, dtype=np.int64), np.zeros((0, 1)), time.monotonic()
            )
        dim = rows[0]["dim"]
        need_gb = len(rows) * dim * 4 / 2**30
        if free_gb() - need_gb < MIN_FREE_GB:
            return None
        ids = np.fromiter((row["chunk_no"] for row in rows), dtype=np.int64, count=len(rows))
        matrix = np.frombuffer(b"".join(row["vector"] for row in rows), dtype=np.float32).reshape(
            len(rows), dim
        )
        return _Held(generation, model, ids, matrix, time.monotonic())

    def drop_if_idle(self, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        with self._lock:
            if self._held is not None and now - self._held.used_at >= IDLE_S:
                self._held = None
                return True
        return False


SHARED = Matrix()
