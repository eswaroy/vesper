"""`vesper eval --knowledge`: does retrieval find the passage, and know when none fits? (P4.)

Asked of the pinned mini-library (``knowledge_library.yaml``), a scratch store built with the real
pipeline. An answerable question scores when a passage holds every one of its phrases (header and
text together, case folded); an entry with no answer is scored by the gate, later. **Dev may be used
to choose; fresh is the measure and nothing is tuned against it.** Each way of finding is switched
off in turn: a part that does not help on dev is removed.
"""

import statistics
import time
from pathlib import Path
from typing import Any

import yaml

DEV = Path(__file__).parent / "golden" / "knowledge_dev.yaml"
FRESH = Path(__file__).parent / "golden" / "knowledge_fresh.yaml"
KS = (1, 5, 8)


def load(path: Path) -> list[dict[str, Any]]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))["entries"]


def holds(entry: dict[str, Any], passage: Any) -> bool:
    text = " ".join(f"{passage.header} {passage.text}".lower().split())
    return all(phrase.lower() in text for phrase in entry["contains"])


def rank_of(entry: dict[str, Any], passages: list[Any]) -> int | None:
    for position, passage in enumerate(passages, 1):
        if holds(entry, passage):
            return position
    return None


def gate(retriever: Any, path: Path) -> dict[str, int]:
    """The answerability rule: answerable questions kept, unanswerable ones let through."""
    kept = {"answerable": 0, "answerable_kept": 0, "none": 0, "none_passed": 0}
    for entry in load(path):
        name = "none" if entry["type"] == "none" else "answerable"
        kept[name] += 1
        said = retriever.search(entry["q"], k=8, rerank=False).answerable
        kept["none_passed" if name == "none" else "answerable_kept"] += bool(said)
    return kept


def score(retriever: Any, path: Path, *, ways: tuple[str, ...], boost_types: bool = False,
          rerank: bool = True, k: int = 8) -> dict[str, Any]:  # fmt: skip
    entries = [e for e in load(path) if e["type"] != "none"]
    ranks, times = [], []
    per_type: dict[str, list[int | None]] = {}
    for entry in entries:
        started = time.perf_counter()
        found = retriever.search(entry["q"], k=k, ways=ways, boost_types=boost_types, rerank=rerank)
        times.append((time.perf_counter() - started) * 1000)
        rank = rank_of(entry, found.passages)
        ranks.append(rank)
        per_type.setdefault(entry["type"], []).append(rank)
    times.sort()
    return {
        "n": len(entries),
        **{f"recall@{n}": round(sum(r is not None and r <= n for r in ranks) / len(ranks), 3)
           for n in KS},
        "p50_ms": round(statistics.median(times), 1),
        "p95_ms": round(times[int(0.95 * len(times))], 1),
        "per_type": {t: round(sum(r is not None and r <= 5 for r in v) / len(v), 2)
                     for t, v in per_type.items()},
    }  # fmt: skip
