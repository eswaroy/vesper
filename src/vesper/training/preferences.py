"""The owner's preferences between answers, as pairs, and a reward head (top-tier C5,
2026-12-09; documents/preference-tuning.md).

The original plan's reward model learns what the owner prefers. Its data is pairs: one answer
chosen over another to the same question. Three places already hold them, each a decision the
owner made, never a model's:

- **compare**: a judged ``vesper compare`` (the blind pick; a tie gives no pair);
- **quality**: the answer-quality set's **open** part (A3; a or b, never "about the same" or "both
  bad"; **the sealed part is a gate and never training data**; a skipped question gives none);
- **ratings**: a good and a bad rating on two model answers to the same question (by text hash).
  Ratings alone are counted, not paired.

Only NORMAL rows, only the owner's own (no shadow, no imported history). The same pair from two
places counts once.

**Training is refused until there are ``ENOUGH`` pairs** (the plan's "a few hundred"). Then a
Bradley-Terry head on frozen bge-small vectors (the skill's default: an embedding, a linear head,
seconds on the CPU, nothing leaves the laptop): the vector of "question, answer" for the chosen
answer minus the rejected one's, a logistic regression with no intercept, both orders shown. The
split is by the question's text hash with a frozen salt, so a question is never on both sides.
The dev accuracy is reported beside a trivial rule it must beat (the longer answer wins). Kept as
JSON (``data/training/preferences/reward.json``: weights, counts, the answers' trace ids so a
forget can be noticed; never a pickle, never words). **Nothing reads it: measured, not admitted.**
"""

from __future__ import annotations

import hashlib
import json
import time
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

ENOUGH = 300  # pairs before a head is trained (the plan: "a few hundred")
SALT = "vesper preferences 2026-12-09"  # frozen: changing it moves questions between sides
DEV_EVERY = 5  # one question in five is dev
SOURCES = ("compare", "quality", "ratings")


class PreferenceError(RuntimeError):
    """Not enough pairs, or a pair whose words are gone: the words say which."""


@dataclass(frozen=True, slots=True)
class Pair:
    source: str
    question: str  # the question's text hash (the split's key)
    chosen: str  # trace ids of the two answers
    rejected: str


def default_dir() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "training" / "preferences"


# ------------------------------------------------------------------ where pairs come from
def from_compare(conn: Any) -> list[Pair]:
    rows = conn.execute(
        "SELECT id, text_hash, sensitivity, "
        "json_extract(implicit_signals, '$.compare.id') AS cid, "
        "json_extract(implicit_signals, '$.compare.result') AS result "
        "FROM traces_live WHERE parent_id IS NULL AND result IS NOT NULL ORDER BY ts, id"
    ).fetchall()
    groups: dict[str, list[Any]] = defaultdict(list)
    for row in rows:
        groups[str(row["cid"])].append(row)
    pairs = []
    for group in groups.values():
        if any(r["sensitivity"] != "NORMAL" for r in group):
            continue
        won = [r for r in group if r["result"] == "win"]
        lost = [r for r in group if r["result"] == "loss"]
        for w in won:
            for loss in lost:
                pairs.append(Pair("compare", str(w["text_hash"]), str(w["id"]), str(loss["id"])))
    return pairs


def _open_picks(data: Mapping[str, Any] | None):
    for entry in (data or {}).get("entries", ()):
        if not isinstance(entry, dict) or entry.get("part") != "open" or entry.get("skip"):
            continue
        for pair in entry.get("pairs", ()):
            yield entry, pair


def _owners(pair: Mapping[str, Any]) -> bool:
    # The quality set's own default (eval/quality.py): a pick with no mark is the owner's.
    return pair.get("labelled_by", "owner") == "owner"


def judged_by_others(data: Mapping[str, Any] | None) -> int:
    """Open picks someone else made for the owner (the A3 judging was delegated to Claude)."""
    return sum(1 for _, pair in _open_picks(data) if pair.get("pick") and not _owners(pair))


def from_quality(data: Mapping[str, Any] | None) -> list[Pair]:
    """The owner's own decisive picks in the open part. The sealed part is a gate: never read
    here; a pick made for the owner by someone else is not their preference."""
    pairs = []
    for entry, pair in _open_picks(data):
        models, answers = pair.get("models") or (), pair.get("answers") or {}
        pick = pair.get("pick")
        if not _owners(pair) or len(models) != 2 or pick not in models:
            continue
        if not all(m in answers for m in models):
            continue
        other = models[1] if pick == models[0] else models[0]
        pairs.append(Pair("quality", str(entry.get("text_hash") or entry.get("trace")),
                          str(answers[pick]), str(answers[other])))  # fmt: skip
    return pairs


def from_ratings(conn: Any) -> tuple[list[Pair], dict[str, int]]:
    """Pairs of a good and a bad model answer to the same question; and every rating counted."""
    rows = conn.execute(
        "SELECT id, text_hash, explicit_feedback FROM traces_live WHERE parent_id IS NULL "
        "AND route = 'model' AND explicit_feedback IN (1, -1) AND sensitivity = 'NORMAL' "
        "ORDER BY ts, id"
    ).fetchall()
    by_question: dict[str, dict[int, list[str]]] = defaultdict(lambda: {1: [], -1: []})
    for row in rows:
        by_question[str(row["text_hash"])][int(row["explicit_feedback"])].append(str(row["id"]))
    pairs = [Pair("ratings", question, good, bad)
             for question, rated in by_question.items()
             for good in rated[1] for bad in rated[-1]]  # fmt: skip
    counts = {"good": sum(len(r[1]) for r in by_question.values()),
              "bad": sum(len(r[-1]) for r in by_question.values())}  # fmt: skip
    return pairs, counts


def gather(conn: Any, quality_data: Mapping[str, Any] | None) -> list[Pair]:
    seen: set[tuple[str, str]] = set()
    out = []
    for pair in (*from_compare(conn), *from_quality(quality_data), *from_ratings(conn)[0]):
        key = (pair.chosen, pair.rejected)
        if key not in seen and pair.chosen != pair.rejected:
            seen.add(key)
            out.append(pair)
    return out


def status(conn: Any, quality_data: Mapping[str, Any] | None) -> dict[str, Any]:
    """Counts only: pairs by source, ratings, how far from enough."""
    pairs = gather(conn, quality_data)
    by_source = {s: sum(1 for p in pairs if p.source == s) for s in SOURCES}
    return {"pairs": by_source, "total": len(pairs), "enough": ENOUGH,
            "ready": len(pairs) >= ENOUGH, "ratings": from_ratings(conn)[1],
            "not_the_owners": judged_by_others(quality_data)}  # fmt: skip


def side(pair: Pair) -> str:
    digest = hashlib.sha256((SALT + pair.question).encode("utf-8")).hexdigest()
    return "dev" if int(digest, 16) % DEV_EVERY == 0 else "train"


# ------------------------------------------------------------------ the reward head
def _texts(conn: Any, trace_id: str) -> tuple[str, str] | None:
    row = conn.execute("SELECT raw_text, output_text FROM traces WHERE id = ?",
                       (trace_id,)).fetchone()  # fmt: skip
    if row is None or not row["raw_text"] or not row["output_text"]:
        return None
    return str(row["raw_text"]), str(row["output_text"])


def _fit(differences: np.ndarray) -> np.ndarray:
    from sklearn.linear_model import LogisticRegression

    x = np.vstack([differences, -differences])
    y = np.array([1] * len(differences) + [0] * len(differences))
    model = LogisticRegression(fit_intercept=False, C=1.0, max_iter=2000)
    model.fit(x, y)
    return model.coef_[0].astype(np.float64)


def train(conn: Any, quality_data: Mapping[str, Any] | None, *, embedder: Any,
          out: Path | None = None, commit: str = "") -> dict[str, Any]:  # fmt: skip
    """Train and keep the head; refused under ``ENOUGH`` pairs. Returns the report (numbers)."""
    pairs = gather(conn, quality_data)
    if len(pairs) < ENOUGH:
        raise PreferenceError(f"{len(pairs)} of {ENOUGH} pairs: judge more comparisons "
                              "(vesper compare) or answers (vesper quality label)")  # fmt: skip
    usable: list[tuple[Pair, tuple[str, str], tuple[str, str]]] = []
    for pair in pairs:
        chosen, rejected = _texts(conn, pair.chosen), _texts(conn, pair.rejected)
        if chosen is not None and rejected is not None:
            usable.append((pair, chosen, rejected))
    if len(usable) < ENOUGH:
        raise PreferenceError(f"{len(usable)} of {ENOUGH} pairs still have both answers' words")
    texts = [f"{q}\n\n{a}" for _, chosen, rejected in usable for q, a in (chosen, rejected)]
    vectors = np.asarray(embedder.embed(texts), dtype=np.float64)
    differences = vectors[0::2] - vectors[1::2]
    sides = np.array([side(p) for p, _, _ in usable])
    train_rows, dev_rows = differences[sides == "train"], differences[sides == "dev"]
    if len(dev_rows) == 0 or len(train_rows) == 0:
        raise PreferenceError("every pair fell on one side of the split; judge more questions")
    weights = _fit(train_rows)
    dev_pairs = [u for u, s in zip(usable, sides, strict=True) if s == "dev"]
    accuracy = float(np.mean(dev_rows @ weights > 0))
    longer = float(np.mean([len(c[1]) > len(r[1]) for _, c, r in dev_pairs]))
    report = {
        "pairs": {s: sum(1 for p, _, _ in usable if p.source == s) for s in SOURCES},
        "train": {"pairs": int(len(train_rows)),
                  "accuracy": round(float(np.mean(train_rows @ weights > 0)), 4)},
        "dev": {"pairs": int(len(dev_rows)), "accuracy": round(accuracy, 4),
                "longer_wins": round(longer, 4)},
    }  # fmt: skip
    folder = out or default_dir()
    folder.mkdir(parents=True, exist_ok=True)
    kept = {
        "kind": "vesper reward head", "format": 1, "admitted": False,
        "embedder": getattr(embedder, "model_name", type(embedder).__name__),
        "weights": [round(float(w), 8) for w in weights], "salt": SALT, "commit": commit,
        "trained_at": time.time(), "report": report,
        "answers": sorted({i for p, _, _ in usable for i in (p.chosen, p.rejected)}),
    }  # fmt: skip
    temporary = folder / "reward.json.tmp"
    temporary.write_text(json.dumps(kept, indent=1) + "\n", encoding="utf-8", newline="\n")
    temporary.replace(folder / "reward.json")
    return report


def trained(conn: Any, *, out: Path | None = None) -> dict[str, Any] | None:
    """The kept head's report, and how many answers it learnt from are gone since (a forget):
    then it is stale and should be trained again."""
    path = (out or default_dir()) / "reward.json"
    try:
        kept = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    answers = list(kept.get("answers") or ())
    present = 0
    for start in range(0, len(answers), 500):
        chunk = answers[start : start + 500]
        marks = ",".join("?" * len(chunk))
        present += conn.execute(f"SELECT count(*) FROM traces WHERE id IN ({marks})",  # noqa: S608 - placeholders only
                                chunk).fetchone()[0]  # fmt: skip
    forgotten = len(answers) - present
    return {"report": kept.get("report"), "trained_at": kept.get("trained_at"),
            "admitted": bool(kept.get("admitted")), "forgotten": forgotten,
            "stale": forgotten > 0}  # fmt: skip
