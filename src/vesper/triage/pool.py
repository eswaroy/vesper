"""The labelling pool: which imported questions may be labelled, split before anything is read.

Rules this module enforces (owner's decisions, 2026-09-19 and 2026-09-26; Phase 2 handover,
section 12):

- **Only questions the sensitivity gate rates NORMAL** are ever in the pool; HIGH and CRITICAL
  are excluded from labelling entirely.
- **The split is fixed by the text hash before any text is read**, with a frozen salt, so exact
  repeats can never straddle it (CLAUDE.md: "a sample split must key on the text hash") and no
  later session can reshuffle it. Train 60%, dev 15%, calibration 15%, held-out 10%. The
  held-out slice is **never labelled for training decisions**: it is scored once, at the end.
- **Batches of 200** in a fixed order inside each split, so labelling can stop the moment the
  dev learning curve flattens: "label no more than the heads need".
- **The manifest holds ids, hashes, splits and batch numbers, never text.** Labels live only
  under ``data/triage/`` (gitignored). What is printed is totals.

Building the pool reads the imported questions' text **locally** (the gate classifies it); it
prints and writes no text. Labelling itself reads text, and is the owner's session.
"""

import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SPLIT_SALT = "vesper-triage-split-1"  # frozen: changing it reshuffles every split
SPLITS: tuple[tuple[str, int], ...] = (
    ("train", 60),
    ("dev", 15),
    ("calibration", 15),
    ("heldout", 10),
)
BATCH_SIZE = 200


def split_of(text_hash: str) -> str:
    """The split a question belongs to, from its text hash alone."""
    bucket = int(hashlib.sha256(f"{SPLIT_SALT}:{text_hash}".encode()).hexdigest()[:8], 16) % 100
    edge = 0
    for name, share in SPLITS:
        edge += share
        if bucket < edge:
            return name
    raise AssertionError("the split shares must add up to 100")


def _order_key(text_hash: str) -> str:
    return hashlib.sha256(f"{SPLIT_SALT}:order:{text_hash}".encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class PoolItem:
    trace_id: str
    text_hash: str
    split: str
    batch: int  # 1-based, within its split


@dataclass(slots=True)
class Pool:
    items: list[PoolItem] = field(default_factory=list)
    seen: int = 0  # imported questions read
    not_normal: int = 0  # excluded: the gate rated them HIGH or CRITICAL
    repeats: int = 0  # excluded: the same words as an earlier question

    def totals(self) -> dict[str, Any]:
        """Content-free: counts only."""
        by_split = Counter(item.split for item in self.items)
        return {
            "questions_read": self.seen,
            "excluded_not_normal": self.not_normal,
            "excluded_repeats": self.repeats,
            "in_pool": len(self.items),
            "by_split": {name: by_split.get(name, 0) for name, _ in SPLITS},
            "train_batches": max((i.batch for i in self.items if i.split == "train"), default=0),
            "batch_size": BATCH_SIZE,
            "salt": SPLIT_SALT,
        }

    def write(self, path: Path) -> None:
        """The manifest: ids, hashes, splits, batches. No text, ever."""
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "salt": SPLIT_SALT,
            "totals": self.totals(),
            "items": [
                {"trace_id": i.trace_id, "text_hash": i.text_hash, "split": i.split,
                 "batch": i.batch}
                for i in self.items
            ],
        }  # fmt: skip
        path.write_text(json.dumps(data, indent=1), encoding="utf-8")


def build_pool(rows: Iterable[Mapping[str, Any]], gate: Any) -> Pool:
    """``rows`` are imported questions: ``id``, ``text_hash``, ``raw_text``."""
    pool = Pool()
    seen_hashes: set[str] = set()
    kept: list[tuple[str, str]] = []
    for row in rows:
        pool.seen += 1
        text_hash = row["text_hash"]
        if text_hash in seen_hashes:
            pool.repeats += 1
            continue
        seen_hashes.add(text_hash)
        if gate.classify(row["raw_text"] or "").level.value != "NORMAL":
            pool.not_normal += 1
            continue
        kept.append((row["id"], text_hash))
    by_split: dict[str, list[tuple[str, str]]] = {name: [] for name, _ in SPLITS}
    for trace_id, text_hash in kept:
        by_split[split_of(text_hash)].append((trace_id, text_hash))
    for name, members in by_split.items():
        for position, (trace_id, text_hash) in enumerate(
            sorted(members, key=lambda m: _order_key(m[1]))
        ):
            pool.items.append(PoolItem(trace_id, text_hash, name, position // BATCH_SIZE + 1))
    return pool


def imported_questions(store: Any) -> list[dict[str, Any]]:
    """Imported questions with words, oldest first (the store's thread only)."""
    rows = store._conn().execute(  # noqa: SLF001 - a read of the store's own rows
        "SELECT id, text_hash, raw_text FROM traces WHERE is_bootstrap = 1 "
        "AND parent_id IS NULL AND raw_text IS NOT NULL AND raw_text != '' ORDER BY ts"
    )
    return [dict(row) for row in rows]
