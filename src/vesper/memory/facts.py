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

import hashlib
import json
import math
import re
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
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
ORIGINS = ("owner_explicit", "owner_reviewed")  # said to keep it, or accepted it in review (P7)
MAX_SURFACED = 3
UNCHANGED = object()
_KEY = re.compile(r"[a-z][a-z0-9_.-]{0,63}")
_CURRENT = """
 SELECT f.* FROM facts f WHERE
 (f.project_id IS NULL OR f.project_id = ?)
 AND (f.expires_at IS NULL OR f.expires_at > ?)
 AND NOT EXISTS (SELECT 1 FROM facts n WHERE n.replaces = f.id)
 AND NOT (f.project_id IS NULL AND f.fact_key != '' AND EXISTS (
   SELECT 1 FROM facts p WHERE p.project_id = ? AND p.fact_key = f.fact_key
   AND (p.expires_at IS NULL OR p.expires_at > ?)
   AND NOT EXISTS (SELECT 1 FROM facts n WHERE n.replaces = p.id))) ORDER BY f.id
"""


class FactError(ValueError):
    """An explicit memory operation needs a corrected value, scope or version ID."""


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
    text: str = field(repr=False)
    created_at: float
    sensitivity: str
    model: str
    vector: tuple[float, ...] = field(repr=False)
    source_trace_id: str | None = None
    project_id: int | None = None
    fact_key: str = ""
    expires_at: float | None = None
    local_only: bool = False
    replaces: int | None = None
    root_id: int = 0
    origin: str = "owner_explicit"
    superseded_by: int | None = None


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
            # Additive migration: preserve the old timestamp/vector and explicitly unknown source.
            columns = {r["name"] for r in self.conn.execute("PRAGMA table_info(facts)")}
            additions = {
                "source_trace_id": "TEXT",
                "project_id": "INTEGER",
                "fact_key": "TEXT NOT NULL DEFAULT ''",
                "expires_at": "REAL",
                "local_only": "INTEGER NOT NULL DEFAULT 0",
                "replaces": "INTEGER REFERENCES facts(id)",
                "root_id": "INTEGER NOT NULL DEFAULT 0",
                "origin": "TEXT NOT NULL DEFAULT 'legacy_explicit'",
            }
            for name, declaration in additions.items():
                if name not in columns:
                    self.conn.execute(f"ALTER TABLE facts ADD COLUMN {name} {declaration}")  # noqa: S608 - fixed migration declarations
            self.conn.execute("UPDATE facts SET root_id = id WHERE root_id = 0")
            self.conn.execute("CREATE INDEX IF NOT EXISTS facts_replaces ON facts(replaces)")
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS facts_scope ON facts(project_id, fact_key)"
            )
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS facts_state("
                "key TEXT PRIMARY KEY, value INTEGER NOT NULL)"
            )
            self.conn.execute("INSERT OR IGNORE INTO facts_state VALUES ('last_id', 0)")
            self.conn.execute(
                "UPDATE facts_state SET value = max(value, "
                "(SELECT coalesce(max(id), 0) FROM facts)) WHERE key = 'last_id'"
            )
        self.conn.execute("PRAGMA secure_delete = ON")

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "FactStore":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def add(
        self,
        text: str,
        *,
        sensitivity: str,
        model: str,
        vector: Sequence[float],
        source_trace_id: str | None = None,
        project_id: int | None = None,
        fact_key: str = "",
        expires_at: float | None = None,
        local_only: bool = False,
        explicit: bool = True,
        now: float | None = None,
        origin: str = "owner_explicit",
    ) -> int:
        if explicit is not True:
            raise FactError("only an explicit owner statement can be kept")
        with db.transaction(self.conn):
            return self._insert(
                text,
                sensitivity=sensitivity,
                model=model,
                vector=vector,
                source_trace_id=source_trace_id,
                project_id=project_id,
                fact_key=fact_key,
                expires_at=expires_at,
                local_only=local_only,
                now=time.time() if now is None else now,
                origin=origin,
            )

    def correct(
        self,
        number: int,
        text: str,
        *,
        sensitivity: str,
        model: str,
        vector: Sequence[float],
        source_trace_id: str | None = None,
        expires_at: Any = UNCHANGED,
        local_only: bool = False,
        fact_key: str | None = None,
        now: float | None = None,
        origin: str = "owner_explicit",
    ) -> int:
        if sensitivity not in ("NORMAL", "HIGH"):
            raise FactError("CRITICAL or unknown sensitivity cannot be kept")
        with db.transaction(self.conn):
            old = self.get(number)
            if old is None:
                raise FactError(f"there is no fact {number}")
            if old.superseded_by is not None:
                raise FactError(
                    f"fact {number} is superseded by {old.superseded_by}; inspect it first"
                )
            level = "HIGH" if "HIGH" in (old.sensitivity, sensitivity) else sensitivity
            return self._insert(
                text,
                sensitivity=level,
                model=model,
                vector=vector,
                source_trace_id=source_trace_id,
                project_id=old.project_id,
                fact_key=old.fact_key if fact_key is None else fact_key,
                expires_at=old.expires_at if expires_at is UNCHANGED else expires_at,
                local_only=old.local_only or local_only,
                replaces=old.id,
                root_id=old.root_id,
                now=time.time() if now is None else now,
                origin=origin,
            )

    def _insert(
        self,
        text: str,
        *,
        sensitivity: str,
        model: str,
        vector: Sequence[float],
        source_trace_id: str | None,
        project_id: int | None,
        fact_key: str,
        expires_at: float | None,
        local_only: bool,
        now: float,
        replaces: int | None = None,
        root_id: int | None = None,
        origin: str = "owner_explicit",
    ) -> int:
        from sqlite_vec import serialize_float32

        if origin not in ORIGINS:
            raise FactError(f"unknown origin {origin!r}")

        text = " ".join(text.split())
        fact_key = fact_key.strip().casefold()
        if not text or len(text) > MAX_CHARS:
            raise FactError(f"an explicit statement must contain 1 to {MAX_CHARS} characters")
        if sensitivity not in ("NORMAL", "HIGH"):
            raise FactError("CRITICAL or unknown sensitivity cannot be kept")
        if type(local_only) is not bool or (
            project_id is not None and (type(project_id) is not int or project_id < 1)
        ):
            raise FactError("a project ID must be positive and local_only must be a boolean")
        if fact_key and not _KEY.fullmatch(fact_key):
            raise FactError(
                "a fact key uses lowercase letters, digits, dots, underscores or hyphens"
            )
        if not model or not vector or not all(math.isfinite(float(v)) for v in vector):
            raise FactError("a statement needs a model and finite embedding")
        if not math.isfinite(now) or (
            expires_at is not None
            and (
                isinstance(expires_at, bool)
                or not isinstance(expires_at, int | float)
                or not math.isfinite(expires_at)
                or expires_at <= now
            )
        ):
            raise FactError(
                "expiry must be a finite future timestamp; "
                "choose a new expiry or clear it explicitly"
            )
        if self.count() >= MAX_FACTS:
            raise FactError(f"{MAX_FACTS} statements/versions are kept already; forget some first")
        if fact_key:
            conflict = self.conn.execute(
                "SELECT f.id FROM facts f WHERE f.project_id IS ? AND f.fact_key = ? "
                "AND (f.expires_at IS NULL OR f.expires_at > ?) AND f.id != ? "
                "AND NOT EXISTS (SELECT 1 FROM facts n WHERE n.replaces = f.id)",
                (project_id, fact_key, now, replaces or -1),
            ).fetchone()
            if conflict:
                raise FactError(f"conflict with fact {conflict[0]}; correct that ID explicitly")
        number = (
            int(
                self.conn.execute("SELECT value FROM facts_state WHERE key = 'last_id'").fetchone()[
                    0
                ]
            )
            + 1
        )
        self.conn.execute("UPDATE facts_state SET value = ? WHERE key = 'last_id'", (number,))
        self.conn.execute(
            "INSERT INTO facts(id, text, created_at, sensitivity, model, vector, source_trace_id, "
            "project_id, fact_key, expires_at, local_only, replaces, root_id, origin) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                number,
                text,
                now,
                sensitivity,
                model,
                serialize_float32(list(vector)),
                source_trace_id,
                project_id,
                fact_key,
                expires_at,
                int(local_only),
                replaces,
                root_id or number,
                origin,
            ),
        )
        return number

    def all(self, *, history: bool = False, now: float | None = None) -> list[Fact]:
        rows = self.conn.execute(
            "SELECT f.*, (SELECT n.id FROM facts n WHERE n.replaces = f.id) AS superseded_by "
            "FROM facts f ORDER BY f.id"
        ).fetchall()
        now = time.time() if now is None else now
        return [
            _of(r)
            for r in rows
            if history
            or (r["superseded_by"] is None and (r["expires_at"] is None or r["expires_at"] > now))
        ]

    def get(self, number: int) -> Fact | None:
        row = self.conn.execute(
            "SELECT f.*, (SELECT n.id FROM facts n WHERE n.replaces = f.id) AS superseded_by "
            "FROM facts f WHERE f.id = ?",
            (number,),
        ).fetchone()
        return _of(row) if row else None

    def history(self, number: int) -> list[Fact]:
        found = self.get(number)
        return [f for f in self.all(history=True) if f.root_id == found.root_id] if found else []

    def _current_rows(self, project_id: int | None, now: float | None) -> list[Any]:
        now = time.time() if now is None else now
        return self.conn.execute(
            _CURRENT,
            (project_id, now, project_id, now),
        ).fetchall()

    def current(self, *, project_id: int | None = None, now: float | None = None) -> list[Fact]:
        return [_of(r) for r in self._current_rows(project_id, now)]

    def current_ids(
        self, *, project_id: int | None = None, now: float | None = None
    ) -> frozenset[int]:
        return frozenset(r["id"] for r in self._current_rows(project_id, now))

    def context_identity(self, *, project_id: int | None = None, now: float | None = None) -> str:
        ids = [r["id"] for r in self._current_rows(project_id, now)]
        return (
            hashlib.sha256(json.dumps([project_id, ids]).encode()).hexdigest()
            if ids or project_id
            else ""
        )

    def count(self) -> int:
        return int(self.conn.execute("SELECT count(*) FROM facts").fetchone()[0])

    def find(self, text: str, *, project_id: int | None = None, fact_key: str = "") -> Fact | None:
        return next(
            (
                f
                for f in self.current(project_id=project_id)
                if f.project_id == project_id
                and f.fact_key == fact_key
                and f.text.casefold() == text.casefold()
            ),
            None,
        )

    def remove(self, ids: Iterable[int]) -> int:
        removed = 0
        with db.transaction(self.conn):
            for fact_id in ids:
                found = self.get(fact_id)
                if found:
                    removed += self.conn.execute(
                        "DELETE FROM facts WHERE root_id = ?", (found.root_id,)
                    ).rowcount
        self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return removed

    def origins(self) -> list[dict[str, Any]]:
        """Only lineage metadata: no statement or vector needs to be read for erasure."""
        return [
            dict(r)
            for r in self.conn.execute(
                "SELECT id, root_id, project_id, source_trace_id FROM facts ORDER BY id"
            )
        ]

    def remove_traces(self, ids: Iterable[str]) -> int:
        ids = set(ids)
        return self.remove(r["id"] for r in self.origins() if r["source_trace_id"] in ids)

    def remove_projects(self, ids: Iterable[int]) -> int:
        ids = set(ids)
        return self.remove(r["id"] for r in self.origins() if r["project_id"] in ids)

    def relevant(
        self,
        vector: Sequence[float],
        model: str,
        *,
        threshold: float | None = None,
        project_id: int | None = None,
        now: float | None = None,
    ) -> list[tuple[Fact, float]]:
        """Facts near the request (same embedder only), closest first, at most MAX_SURFACED.

        One matrix product over the stored vectors (Phase 5 review: a Python loop over every
        fact cost 21 ms p50 / 31 ms p95 at the 500-fact cap on every model answer)."""
        import numpy as np

        threshold = RELEVANT if threshold is None else threshold  # read now, not at import
        query = np.asarray(vector, dtype=np.float32)
        rows = [
            row
            for row in self._current_rows(project_id, now)
            if row["model"] == model and len(row["vector"]) == query.size * 4
        ]
        if not rows:
            return []
        matrix = np.frombuffer(b"".join(row["vector"] for row in rows), dtype=np.float32)
        scores = matrix.reshape(len(rows), query.size) @ query
        order = [i for i in np.argsort(-scores, kind="stable") if scores[i] >= threshold]
        return [
            (_of(rows[i]), float(scores[i]))
            for i in order[:MAX_SURFACED]
        ]  # fmt: skip


def _of(row: Any) -> Fact:
    import numpy as np

    return Fact(
        row["id"],
        row["text"],
        row["created_at"],
        row["sensitivity"],
        row["model"],
        tuple(np.frombuffer(row["vector"], np.float32).tolist()),
        row["source_trace_id"],
        row["project_id"],
        row["fact_key"],
        row["expires_at"],
        bool(row["local_only"]),
        row["replaces"],
        row["root_id"],
        row["origin"],
        dict(row).get("superseded_by"),
    )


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
