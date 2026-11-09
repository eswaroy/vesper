"""The owner's own questions of the library, labelled by the owner, held out (P12).

The same rule as the golden held-out slice: drawn by seed from real use, labelled at the owner's
terminal, kept as trace ids and passage numbers with no words, and scored in aggregate only. **No
session reads this file, labels it, or changes code because of a number from it.** The words are
read from the encrypted store when it is scored; a forgotten question is counted as gone.
"""

import json
import random
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

FILENAME = "real-questions.json"
SEED = 20261109
SIZE = 60
K = 5


def default_path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "eval" / "real-questions" / FILENAME


def draw(rows: Sequence[Mapping[str, Any]], *, size: int = SIZE, seed: int = SEED) -> list[str]:
    """Trace ids, one per distinct question, the same draw for the same history."""
    seen: dict[str, str] = {}
    for row in sorted(rows, key=lambda r: r["id"]):
        seen.setdefault(row["text_hash"], row["id"])
    ids = sorted(seen.values())
    random.Random(seed).shuffle(ids)  # noqa: S311 - a sample, not a secret
    return ids[:size]


def candidates(connection: Any) -> list[Any]:
    """Live, NORMAL requests that asked the library. Ids and hashes only: the words stay put."""
    return connection.execute(
        "SELECT id, text_hash FROM traces WHERE parent_id IS NULL AND is_bootstrap = 0 "
        "AND sensitivity = 'NORMAL' AND raw_text IS NOT NULL AND is_shadow = 0 "
        "AND (executed LIKE 'knowledge@%' "
        "OR executed IN ('knowledge.passages', 'knowledge.search'))"
    ).fetchall()


def load(path: Path | None = None) -> dict[str, Any]:
    path = path or default_path()
    if not path.is_file():
        return {"drawn": [], "labels": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def save(data: Mapping[str, Any], path: Path | None = None) -> None:
    path = path or default_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def status(data: Mapping[str, Any]) -> dict[str, int]:
    labels = data.get("labels", {})
    return {
        "drawn": len(data.get("drawn", [])),
        "labelled": len(labels),
        "answerable": sum(1 for row in labels.values() if row.get("chunks")),
        "unanswerable": sum(1 for row in labels.values() if not row.get("chunks")),
    }


def score(data: Mapping[str, Any], text_of: Callable[[str], str | None],
          find: Callable[[str], Sequence[int]]) -> dict[str, Any]:  # fmt: skip
    """In aggregate only. ``find`` is today's retrieval: the passage numbers, best first."""
    hits = answerable = none_right = unanswerable = gone = 0
    for trace_id, row in data.get("labels", {}).items():
        text = text_of(trace_id)
        if text is None:
            gone += 1
            continue
        top = list(find(text))[:K]
        wanted = set(row.get("chunks") or ())
        if wanted:
            answerable += 1
            hits += bool(wanted & set(top))
        else:
            unanswerable += 1
            none_right += not top
    return {
        "answerable": answerable,
        "recall_at_5": round(hits / answerable, 3) if answerable else None,
        "unanswerable": unanswerable,
        "unanswerable_found_nothing": round(none_right / unanswerable, 3) if unanswerable else None,
        "forgotten": gone,
    }
