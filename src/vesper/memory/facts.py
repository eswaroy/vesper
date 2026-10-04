"""A small facts-and-preferences memory (Phase 5, Revision 5): only what the owner said to keep.

**Written only on an explicit "remember that ..."** (``memory.remember``, the words after it,
read by a rule: ``core/parameters.fact_in_request``). Never inferred from a request, never
written by a model on its own judgement, never a summary of a conversation: this is **not** the
owner's separate, deferred request for full conversation recall (Phase 4 handover 4.17).

**Surfaced the way the session surfaces "that file"**: when a question a model answers is near a
remembered fact (cosine on the request's own bge-small vector, ``RELEVANT``), the fact is added to
the model's context, labelled as what the owner asked vesper to remember (additive: the question
is never rewritten). A fact the egress gate rates above NORMAL is never put in a hosted model's
prompt. "What do you remember" lists them all, by a rule, no model.

**Removed like everything else**: ``vesper memory forget N``; and the trace row of the request
that wrote a fact holds the fact's id (its result), so ``vesper forget`` of that request and
``vesper purge`` of it (``safety/retention.py``) remove the fact too.

Its own small store, ``data/memory/facts.sqlite``, encrypted with the trace store's key whenever
the trace store is, like the corpus.
"""

import re
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.core import paths
from vesper.memory import sqlite as db

FACTS_FILENAME = "facts.sqlite"
MAX_FACTS = 500  # a small memory: past this, "remember" asks the owner to forget some first
MAX_CHARS = 500  # one fact, not a document
# Cosine to the request (bge-small), measured on the facts slice (eval/golden/facts.yaml, Phase 5
# handover 4.12): at 0.65, 6 of 10 questions get their own fact, no other fact and no unrelated
# question gets one; 0.60 surfaced 6 wrong pairings, 0.80 surfaced nothing. Fitted on that
# synthetic slice, with no held-out set: re-measure on live rows (decision_detail.facts).
RELEVANT = 0.65
MAX_SURFACED = 3

# "what do you remember", "what have you remembered about me": the list, by a rule.
RECALL = re.compile(
    r"^\s*(?:please\s+)?(?:what|which)\s+(?:things\s+|facts\s+)?(?:do|did|have)\s+you\s+"
    r"(?:remember(?:ed)?|know|kept)(?:\s+about\s+me)?\s*\??\s*$",
    re.IGNORECASE,
)


def default_path() -> Path:
    return paths.data_dir() / "memory" / FACTS_FILENAME


@dataclass(frozen=True, slots=True)
class Fact:
    id: int
    text: str
    created_at: float
    sensitivity: str
    model: str
    vector: tuple[float, ...]


class FactStore:
    def __init__(self, path: Path | str | None = None, *, key: Any = None) -> None:
        self.path = Path(path) if path is not None else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = db.connect(self.path, key)
        with db.transaction(self.conn):
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS facts ("
                " id INTEGER PRIMARY KEY, text TEXT NOT NULL, created_at REAL NOT NULL,"
                " sensitivity TEXT NOT NULL, model TEXT NOT NULL, vector BLOB NOT NULL)"
            )

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "FactStore":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def add(self, text: str, *, sensitivity: str, model: str, vector: Sequence[float]) -> int:
        from sqlite_vec import serialize_float32

        with db.transaction(self.conn):
            cursor = self.conn.execute(
                "INSERT INTO facts(text, created_at, sensitivity, model, vector) "
                "VALUES (?, ?, ?, ?, ?)",
                (text, time.time(), sensitivity, model, serialize_float32(list(vector))),
            )
        return int(cursor.lastrowid)

    def all(self) -> list[Fact]:
        import numpy as np

        rows = self.conn.execute("SELECT * FROM facts ORDER BY id").fetchall()
        return [
            Fact(row["id"], row["text"], row["created_at"], row["sensitivity"], row["model"],
                 tuple(np.frombuffer(row["vector"], dtype=np.float32).tolist()))
            for row in rows
        ]  # fmt: skip

    def count(self) -> int:
        return int(self.conn.execute("SELECT count(*) FROM facts").fetchone()[0])

    def find(self, text: str) -> Fact | None:
        return next((f for f in self.all() if f.text.casefold() == text.casefold()), None)

    def remove(self, ids: Iterable[int]) -> int:
        removed = 0
        with db.transaction(self.conn):
            for fact_id in ids:
                removed += self.conn.execute("DELETE FROM facts WHERE id = ?", (fact_id,)).rowcount
        return removed

    def relevant(
        self, vector: Sequence[float], model: str, *, threshold: float | None = None
    ) -> list[tuple[Fact, float]]:
        """Facts near the request (same embedder only), closest first, at most MAX_SURFACED.

        One matrix product over the stored vectors (Phase 5 review: a Python loop over every
        fact cost 21 ms p50 / 31 ms p95 at the 500-fact cap on every model answer)."""
        import numpy as np

        threshold = RELEVANT if threshold is None else threshold  # read now, not at import
        query = np.asarray(vector, dtype=np.float32)
        rows = [
            row
            for row in self.conn.execute(
                "SELECT * FROM facts WHERE model = ? ORDER BY id", (model,)
            ).fetchall()
            if len(row["vector"]) == query.size * 4  # float32: the same embedder's size
        ]
        if not rows:
            return []
        matrix = np.frombuffer(b"".join(row["vector"] for row in rows), dtype=np.float32)
        scores = matrix.reshape(len(rows), query.size) @ query
        order = [i for i in np.argsort(-scores, kind="stable") if scores[i] >= threshold]
        return [
            (Fact(rows[i]["id"], rows[i]["text"], rows[i]["created_at"], rows[i]["sensitivity"],
                  rows[i]["model"], tuple(np.frombuffer(rows[i]["vector"], np.float32).tolist())),
             float(scores[i]))
            for i in order[:MAX_SURFACED]
        ]  # fmt: skip


def store_key() -> Any:
    from vesper.memory.traces import default_db_path

    return db.stored_key() if db.is_encrypted(default_db_path()) else None


def open_if_any(*, key: Any = None) -> FactStore | None:
    """The fact store when one exists (something was remembered), else None."""
    path = default_path()
    if not path.is_file():
        return None
    return FactStore(path, key=key)


def fact_ids_in(outputs: Iterable[str | None]) -> list[int]:
    """The fact ids trace results hold (``memory.remember``'s ``fact_id``): forget and purge."""
    import json

    found: list[int] = []
    for output in outputs:
        if not output or '"fact_id"' not in output:
            continue
        try:
            value = json.loads(output).get("fact_id")
        except (ValueError, AttributeError):
            continue
        if isinstance(value, int):
            found.append(value)
    return found
