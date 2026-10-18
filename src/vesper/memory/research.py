"""What the owner follows on the research radar, and what it has shown them (2026-10-17, feature
2 of the engineer features; documents/engineer-features.md section 2).

``data/research/research.sqlite``, encrypted with the trace store's key whenever the trace store
is (like the reminders):

- **follows**: the topics the owner follows (phrases: "speculative decoding") and the GitHub
  repositories whose releases they watch (owner/name), each written only when they ask ("follow
  papers on ...", "watch releases of ..."), with the request that asked (``vesper forget`` of
  that request removes it: ``follow_id`` in its result);
- **seen**: the papers and releases a digest has shown (their arXiv id or ``owner/name@tag``),
  so the next digest shows only what is new;
- **state**: when the last digest was given, and the last listing fetched (public papers and
  releases only), so asking twice, or the morning briefing and then a question, fetch once.

Nothing here leaves the machine except the topics, to arXiv as a search, and the repositories'
names, to GitHub, each through the egress gate at NORMAL (``capabilities/tools/research.py``).
"""

import json
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.memory import sqlite as db

FILENAME = "research.sqlite"
KINDS = ("topic", "repo")
MAX_FOLLOWS = 40  # topics and repositories together: one arXiv search, one GitHub call each


def default_dir() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "research"


def default_path() -> Path:
    return default_dir() / FILENAME


@dataclass(frozen=True, slots=True)
class Follow:
    id: int
    kind: str  # "topic" or "repo"
    value: str  # the phrase, or owner/name
    added_at: float

    def said(self) -> str:
        return f"releases of {self.value}" if self.kind == "repo" else f'papers on "{self.value}"'


def normal(value: str) -> str:
    """How two follows are compared: case and spacing set aside."""
    return " ".join(value.split()).casefold()


class ResearchStore:
    def __init__(self, path: Path | str | None = None, *, key: Any = None) -> None:
        self.path = Path(path) if path is not None else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = db.connect(self.path, key)
        with db.transaction(self.conn):
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS follows ("
                " id INTEGER PRIMARY KEY, kind TEXT NOT NULL, value TEXT NOT NULL,"
                " normal TEXT NOT NULL, added_at REAL NOT NULL,"
                " trace_id TEXT NOT NULL DEFAULT '', UNIQUE(kind, normal))"
            )
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS seen (item TEXT PRIMARY KEY, shown_at REAL NOT NULL)"
            )
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "ResearchStore":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # ------------------------------------------------------------ follows
    def follow(self, kind: str, value: str, *, trace_id: str = "") -> tuple[Follow, bool]:
        """(the follow, True when it was new). A follow kept already is returned as it is."""
        if kind not in KINDS:
            raise ValueError(f"{kind!r} is not something the radar follows")
        found = self.find(kind, value)
        if found is not None:
            return found, False
        with db.transaction(self.conn):
            cursor = self.conn.execute(
                "INSERT INTO follows(kind, value, normal, added_at, trace_id)"
                " VALUES (?, ?, ?, ?, ?)",
                (kind, value, normal(value), time.time(), trace_id),
            )
        return self.get(int(cursor.lastrowid)), True  # type: ignore[return-value]

    def get(self, follow_id: int) -> Follow | None:
        row = self.conn.execute("SELECT * FROM follows WHERE id = ?", (follow_id,)).fetchone()
        return _follow(row) if row is not None else None

    def find(self, kind: str, value: str) -> Follow | None:
        row = self.conn.execute(
            "SELECT * FROM follows WHERE kind = ? AND normal = ?", (kind, normal(value))
        ).fetchone()
        return _follow(row) if row is not None else None

    def follows(self, kind: str | None = None) -> list[Follow]:
        rows = self.conn.execute("SELECT * FROM follows ORDER BY id").fetchall()
        found = [_follow(r) for r in rows]
        return [f for f in found if kind is None or f.kind == kind]

    def unfollow(self, follow_id: int) -> int:
        with db.transaction(self.conn):
            return self.conn.execute("DELETE FROM follows WHERE id = ?", (follow_id,)).rowcount

    def remove(self, ids: Iterable[int]) -> int:
        """``vesper forget``: the follows these requests made."""
        removed = 0
        with db.transaction(self.conn):
            for follow_id in ids:
                removed += self.conn.execute(
                    "DELETE FROM follows WHERE id = ?", (follow_id,)
                ).rowcount
        return removed

    # ------------------------------------------------------------ seen
    def unseen(self, items: Iterable[str]) -> set[str]:
        wanted = list(dict.fromkeys(items))
        seen: set[str] = set()
        for start in range(0, len(wanted), 500):
            chunk = wanted[start : start + 500]
            rows = self.conn.execute(
                f"SELECT item FROM seen WHERE item IN ({', '.join('?' for _ in chunk)})",  # noqa: S608
                chunk,
            ).fetchall()
            seen.update(r["item"] for r in rows)
        return {item for item in wanted if item not in seen}

    def mark_seen(self, items: Iterable[str], *, at: float | None = None) -> None:
        when = time.time() if at is None else at
        with db.transaction(self.conn):
            self.conn.executemany(
                "INSERT OR IGNORE INTO seen(item, shown_at) VALUES (?, ?)",
                [(item, when) for item in items],
            )

    # ------------------------------------------------------------ state
    def state(self, key: str) -> Any:
        row = self.conn.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
        if row is None:
            return None
        try:
            return json.loads(row["value"])
        except ValueError:
            return None

    def set_state(self, key: str, value: Any) -> None:
        with db.transaction(self.conn):
            self.conn.execute(
                "INSERT INTO state(key, value) VALUES (?, ?)"
                " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(value)),
            )


def _follow(row: Any) -> Follow:
    return Follow(row["id"], row["kind"], row["value"], row["added_at"])


def store_key() -> Any:
    from vesper.memory import reminders

    return reminders.store_key()


def open_if_any(*, key: Any = None) -> ResearchStore | None:
    path = default_path()
    if not path.is_file():
        return None
    return ResearchStore(path, key=key)


def follow_ids_in(outputs: Iterable[str | None]) -> list[int]:
    """The ``follow_id`` values results hold: forget and purge reach the follows."""
    found = []
    for output in outputs:
        if not output:
            continue
        try:
            answer = json.loads(output)
        except ValueError:
            continue
        value = answer.get("follow_id") if isinstance(answer, dict) else None
        if isinstance(value, int):
            found.append(value)
    return found
