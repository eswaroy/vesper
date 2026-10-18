"""The CI runs the owner asked to be told about (2026-10-17, feature 4 of the engineer features).

``data/github/watches.sqlite``, encrypted with the trace store's key whenever the trace store is:
one row per watched run (the repository's owner/name, the run's id, its workflow and branch, its
page), written only when the owner asks ("tell me when CI finishes on owner/name"), and its end:
claimed once by one conditional UPDATE (``claim_ended``), so two front doors never both say it.
A watch that is still going after ``MAX_HOURS`` stops by itself. ``vesper forget`` of the request
that asked removes its row (``watch_id`` in the result).
"""

import json
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.memory import sqlite as db

FILENAME = "watches.sqlite"
MAX_HOURS = 6


def default_dir() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "github"


def default_path() -> Path:
    return default_dir() / FILENAME


@dataclass(frozen=True, slots=True)
class Watch:
    id: int
    repo: str
    run_id: int
    workflow: str
    branch: str
    url: str
    started_at: float
    ended_at: float | None
    conclusion: str

    @property
    def active(self) -> bool:
        return self.ended_at is None

    def said(self) -> str:
        on = f" on {self.branch}" if self.branch else ""
        return f"{self.workflow} on {self.repo}{on}"


class WatchStore:
    def __init__(self, path: Path | str | None = None, *, key: Any = None) -> None:
        self.path = Path(path) if path is not None else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = db.connect(self.path, key)
        with db.transaction(self.conn):
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS watches ("
                " id INTEGER PRIMARY KEY, repo TEXT NOT NULL, run_id INTEGER NOT NULL,"
                " workflow TEXT NOT NULL, branch TEXT NOT NULL DEFAULT '',"
                " url TEXT NOT NULL DEFAULT '', started_at REAL NOT NULL, ended_at REAL,"
                " conclusion TEXT NOT NULL DEFAULT '', UNIQUE(repo, run_id))"
            )

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "WatchStore":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def watch(self, *, repo: str, run_id: int, workflow: str, branch: str = "",
              url: str = "") -> tuple[Watch, bool]:  # fmt: skip
        """(the watch, True when new). A run watched already is returned as it is."""
        row = self.conn.execute(
            "SELECT * FROM watches WHERE repo = ? AND run_id = ?", (repo, run_id)
        ).fetchone()
        if row is not None:
            return _watch(row), False
        with db.transaction(self.conn):
            cursor = self.conn.execute(
                "INSERT INTO watches(repo, run_id, workflow, branch, url, started_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (repo, run_id, workflow, branch, url, time.time()),
            )
        return self.get(int(cursor.lastrowid)), True  # type: ignore[return-value]

    def get(self, watch_id: int) -> Watch | None:
        row = self.conn.execute("SELECT * FROM watches WHERE id = ?", (watch_id,)).fetchone()
        return _watch(row) if row is not None else None

    def active(self) -> list[Watch]:
        rows = self.conn.execute(
            "SELECT * FROM watches WHERE ended_at IS NULL ORDER BY id"
        ).fetchall()
        return [_watch(r) for r in rows]

    def all(self) -> list[Watch]:
        rows = self.conn.execute("SELECT * FROM watches ORDER BY id").fetchall()
        return [_watch(r) for r in rows]

    def claim_ended(self, watch_id: int, conclusion: str, *, now: float | None = None) -> bool:
        """True for exactly one caller: the one that records the end (and then says it)."""
        with db.transaction(self.conn):
            cursor = self.conn.execute(
                "UPDATE watches SET ended_at = ?, conclusion = ? WHERE id = ? AND ended_at IS NULL",
                (time.time() if now is None else now, conclusion, watch_id),
            )
        return cursor.rowcount == 1

    def remove(self, ids: Iterable[int]) -> int:
        removed = 0
        with db.transaction(self.conn):
            for watch_id in ids:
                removed += self.conn.execute(
                    "DELETE FROM watches WHERE id = ?", (watch_id,)
                ).rowcount
        return removed


def _watch(row: Any) -> Watch:
    return Watch(row["id"], row["repo"], row["run_id"], row["workflow"], row["branch"],
                 row["url"], row["started_at"], row["ended_at"], row["conclusion"])  # fmt: skip


def store_key() -> Any:
    from vesper.memory import reminders

    return reminders.store_key()


def open_if_any(*, key: Any = None) -> WatchStore | None:
    path = default_path()
    if not path.is_file():
        return None
    return WatchStore(path, key=key)


def watch_ids_in(outputs: Iterable[str | None]) -> list[int]:
    """The ``watch_id`` values results hold: forget and purge reach the watches."""
    found = []
    for output in outputs:
        if not output:
            continue
        try:
            answer = json.loads(output)
        except ValueError:
            continue
        value = answer.get("watch_id") if isinstance(answer, dict) else None
        if isinstance(value, int):
            found.append(value)
    return found
