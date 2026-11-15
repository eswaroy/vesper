"""Profile candidates (P7): what might be true of the owner, until they say so.

**Never given to a model.** A candidate waits here until `vesper memory review`; an accepted line
becomes an ordinary fact, with its origin kept, so scope, expiry, correction and forget all apply. A
rejected line is tombstoned by its hash and never proposed again. Encrypted with the trace store's
key whenever the trace store is, and reached by forget and purge through the request it came from.
"""

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.memory import sqlite as db

BATCH = 20
_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS candidates(
        id INTEGER PRIMARY KEY, statement TEXT NOT NULL, category TEXT NOT NULL,
        evidence TEXT NOT NULL, fact_key TEXT NOT NULL DEFAULT '',
        local_only INTEGER NOT NULL DEFAULT 0,
        trace_id TEXT NOT NULL DEFAULT '', hash TEXT NOT NULL, status TEXT NOT NULL,
        fact_id INTEGER, added_at REAL NOT NULL)""",
    "CREATE TABLE IF NOT EXISTS tombstones(hash TEXT PRIMARY KEY, reason TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)",
)


def default_path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "memory" / "profile.sqlite"


def statement_hash(text: str) -> str:
    return hashlib.sha256(" ".join(text.lower().split()).encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class Waiting:
    id: int
    statement: str
    category: str
    evidence: str
    key: str
    local_only: bool
    trace_id: str


def _of(row: Any) -> Waiting:
    return Waiting(row["id"], row["statement"], row["category"], row["evidence"], row["fact_key"],
                   bool(row["local_only"]), row["trace_id"])  # fmt: skip


class ProfileStore:
    def __init__(self, path: Path | str | None = None, *, key: Any = None) -> None:
        self.path = Path(path) if path is not None else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = db.connect(self.path, key=key)
        with db.transaction(self.conn):
            for statement in _SCHEMA:
                self.conn.execute(statement)

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "ProfileStore":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def propose(self, candidate: Any, trace_id: str = "") -> int | None:
        """Kept for review, unless already decided or waiting; the newest value of a key wins."""
        digest = statement_hash(candidate.statement)
        with db.transaction(self.conn):
            seen = self.conn.execute(
                "SELECT 1 FROM tombstones WHERE hash = ? UNION "
                "SELECT 1 FROM candidates WHERE hash = ? AND status = 'waiting'",
                (digest, digest),
            ).fetchone()
            if seen is not None:
                return None
            if candidate.key:
                self.conn.execute(
                    "UPDATE candidates SET status = 'superseded' "
                    "WHERE fact_key = ? AND status = 'waiting'",
                    (candidate.key,),
                )
            cursor = self.conn.execute(
                "INSERT INTO candidates(statement, category, evidence, fact_key, local_only, "
                "trace_id, hash, status, added_at) VALUES (?,?,?,?,?,?,?, 'waiting', ?)",
                (candidate.statement, candidate.category, candidate.evidence, candidate.key,
                 int(candidate.local_only), trace_id, digest, time.time()),
            )  # fmt: skip
        return int(cursor.lastrowid)

    def pending(self, limit: int = BATCH) -> list[Waiting]:
        rows = self.conn.execute(
            "SELECT * FROM candidates WHERE status = 'waiting' ORDER BY id LIMIT ?", (limit,)
        ).fetchall()
        return [_of(row) for row in rows]

    def waiting_count(self) -> int:
        return int(self.conn.execute(
            "SELECT count(*) FROM candidates WHERE status = 'waiting'"
        ).fetchone()[0])  # fmt: skip

    def get(self, number: int) -> Waiting | None:
        row = self.conn.execute("SELECT * FROM candidates WHERE id = ?", (number,)).fetchone()
        return _of(row) if row is not None else None

    def _decide(self, number: int, status: str, fact_id: int | None) -> None:
        row = self.conn.execute("SELECT hash FROM candidates WHERE id = ?", (number,)).fetchone()
        if row is None:
            return
        with db.transaction(self.conn):
            self.conn.execute("UPDATE candidates SET status = ?, fact_id = ? WHERE id = ?",
                              (status, fact_id, number))  # fmt: skip
            self.conn.execute("INSERT OR REPLACE INTO tombstones(hash, reason) VALUES (?, ?)",
                              (row["hash"], status))  # fmt: skip

    def reject(self, number: int) -> None:
        self._decide(number, "rejected", None)

    def accepted(self, number: int, fact_id: int) -> None:
        self._decide(number, "accepted", fact_id)

    def decided(self, status: str, limit: int = BATCH) -> list[tuple[Waiting, int | None, float]]:
        """Lines already decided (``accepted`` or ``rejected``), newest first: each with the fact
        it became, if any, and when it was proposed. For the page's Memory tabs (2026-11-15)."""
        rows = self.conn.execute(
            "SELECT * FROM candidates WHERE status = ? ORDER BY id DESC LIMIT ?", (status, limit)
        ).fetchall()
        return [(_of(row), row["fact_id"], float(row["added_at"])) for row in rows]

    def decided_count(self, status: str) -> int:
        return int(self.conn.execute(
            "SELECT count(*) FROM candidates WHERE status = ?", (status,)
        ).fetchone()[0])  # fmt: skip

    def added_at(self, number: int) -> float | None:
        row = self.conn.execute(
            "SELECT added_at FROM candidates WHERE id = ?", (number,)
        ).fetchone()
        return float(row["added_at"]) if row is not None else None

    def reopen(self, number: int) -> bool:
        """A rejected line taken back: waiting again, and its tombstone lifted so it is not
        refused as decided. Only a rejection is taken back here; an accepted line is a fact, and
        a fact is forgotten by `vesper memory forget N` (it cannot be undone)."""
        row = self.conn.execute(
            "SELECT hash, status FROM candidates WHERE id = ?", (number,)
        ).fetchone()
        if row is None or row["status"] != "rejected":
            return False
        with db.transaction(self.conn):
            self.conn.execute(
                "UPDATE candidates SET status = 'waiting', fact_id = NULL WHERE id = ?", (number,)
            )
            self.conn.execute("DELETE FROM tombstones WHERE hash = ?", (row["hash"],))
        return True

    def remove_traces(self, trace_ids: Any) -> int:
        ids = list(trace_ids)
        if not ids:
            return 0
        marks = ",".join("?" * len(ids))
        with db.transaction(self.conn):
            cursor = self.conn.execute(
                f"DELETE FROM candidates WHERE trace_id IN ({marks})",  # noqa: S608 - marks only
                ids,
            )
        return int(cursor.rowcount)

    def scanned_through(self) -> float:
        row = self.conn.execute("SELECT value FROM meta WHERE key = 'scanned'").fetchone()
        return float(json.loads(row["value"])) if row is not None else 0.0

    def mark_scanned(self, ts: float) -> None:
        with db.transaction(self.conn):
            self.conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('scanned', ?)",
                              (json.dumps(ts),))  # fmt: skip


def accept(store: ProfileStore, number: int, *, text: str | None = None, write: Any = None) -> int:
    """An accepted line becomes a fact, with its origin kept; a key's old value is corrected."""
    from vesper.core.profilewords import blocked
    from vesper.memory import facts as kept
    from vesper.memory import maintenance

    waiting = store.get(number)
    if waiting is None:
        raise kept.FactError(f"there is no line {number}")
    words = (text or waiting.statement).strip()
    if blocked(words):
        raise kept.FactError("that wording cannot be kept: it reads as an instruction")
    existing = None
    if waiting.key and kept.default_path().is_file():
        with kept.FactStore(key=kept.store_key()) as facts:
            existing = next((f for f in facts.current() if f.fact_key == waiting.key), None)
    result = (write or maintenance.write)(
        words, number=existing.id if existing is not None else None,
        fact_key=waiting.key or None, local_only=waiting.local_only, origin="owner_reviewed",
    )  # fmt: skip
    fact_id = int(result.get("fact_id") or result["already"])
    store.accepted(number, fact_id)
    return fact_id


def scan(conn: Any, store: ProfileStore, gate: Any, *, propose: bool = True) -> dict[str, Any]:
    """The owner's own words since the last scan, rules only. ``propose=False`` is the preview."""
    from vesper.core import profilewords

    rows = conn.execute(
        "SELECT id, ts, entry_point, raw_text FROM traces WHERE parent_id IS NULL "
        "AND is_shadow = 0 AND raw_text IS NOT NULL AND ts > ? ORDER BY ts",
        (store.scanned_through(),),
    ).fetchall()
    read = found = 0
    by_category: dict[str, int] = {}
    newest = 0.0
    for row in rows:
        if not profilewords.owners(row["entry_point"]):
            continue
        read += 1
        newest = max(newest, float(row["ts"]))
        for candidate in profilewords.candidates(row["raw_text"], row["entry_point"], gate):
            found += 1
            by_category[candidate.category] = by_category.get(candidate.category, 0) + 1
            if propose:
                store.propose(candidate, row["id"])
    if propose and newest:
        store.mark_scanned(newest)
    return {"turns_read": read, "candidates": found, "by_category": by_category}
