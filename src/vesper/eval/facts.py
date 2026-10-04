"""`vesper eval --facts`: when is a remembered fact surfaced? (golden/facts.yaml, Phase 5)."""

from pathlib import Path
from typing import Any

import yaml

SLICE = Path(__file__).parent / "golden" / "facts.yaml"


def score(embedder: Any, threshold: float, path: Path = SLICE) -> dict[str, int]:
    """Own facts surfaced, wrong (fact, question) pairs surfaced, unrelated questions given any."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    keys = list(data["facts"])
    vectors = dict(zip(keys, embedder.embed([data["facts"][k] for k in keys]), strict=True))
    questions = data["questions"]
    own = wrong = unrelated = 0
    for item, vector in zip(questions, embedder.embed([q["q"] for q in questions]), strict=True):
        near = {
            k
            for k in keys
            if sum(a * b for a, b in zip(vector, vectors[k], strict=True)) >= threshold
        }
        own += item["fact"] in near
        wrong += len(near - {item["fact"]})
        unrelated += item["fact"] == "none" and bool(near)
    asked = sum(1 for q in questions if q["fact"] != "none")
    return {"own": own, "asked": asked, "wrong_pairs": wrong, "unrelated": unrelated,
            "unrelated_asked": len(questions) - asked}  # fmt: skip
