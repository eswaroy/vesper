"""`vesper eval --memory`: when does an earlier conversation's exchange come back with a new
question? (golden/memory.yaml, 2026-10-16; memory/conversation_memory.RELATED)."""

from pathlib import Path
from typing import Any

import yaml

SLICE = Path(__file__).parent / "golden" / "memory.yaml"
FRESH = Path(__file__).parent / "golden" / "memory_v2.yaml"
THRESHOLDS = (0.70, 0.75, 0.78, 0.80, 0.82, 0.85, 0.88)


def similarities(embedder: Any, path: Path = SLICE) -> list[tuple[str, float]]:
    """(kind, cosine of the later question to the earlier one) for every pair of the slice."""
    import numpy as np

    pairs = yaml.safe_load(path.read_text(encoding="utf-8"))["pairs"]
    earlier = np.asarray(embedder.embed([p["earlier"] for p in pairs]), dtype=np.float32)
    later = np.asarray(embedder.embed([p["later"] for p in pairs]), dtype=np.float32)
    earlier /= np.clip(np.linalg.norm(earlier, axis=1, keepdims=True), 1e-12, None)
    later /= np.clip(np.linalg.norm(later, axis=1, keepdims=True), 1e-12, None)
    scores = (earlier * later).sum(axis=1)
    return [(p["kind"], float(s)) for p, s in zip(pairs, scores, strict=True)]


def score(embedder: Any, threshold: float, path: Path = SLICE) -> dict[str, int]:
    """Related pairs brought back, and near or unrelated ones brought back, at ``threshold``."""
    found = similarities(embedder, path)
    related = [s for kind, s in found if kind == "related"]
    other = [s for kind, s in found if kind != "related"]
    return {
        "related": sum(1 for s in related if s >= threshold),
        "related_asked": len(related),
        "misleading": sum(1 for s in other if s >= threshold),
        "misleading_asked": len(other),
    }
