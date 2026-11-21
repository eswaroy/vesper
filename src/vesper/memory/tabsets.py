"""Sets of tabs the owner saved by name (2026-11-21; documents/browser-extension.md).

"save my tabs as atlas research" keeps the open tabs' addresses and titles (web pages only; never
vesper's own page, a browser page or a private window's) under that name in
``data/browser/tabsets.sqlite``, encrypted with the trace store's key whenever the trace store is.
"open my atlas research tabs" opens them again (browser.tabs_open, asked first, undoable). The
request that saved a set is its ``trace_id``: forget reaches it.
"""

import json
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.memory import sqlite as db

MAX_TABS = 60
MAX_SETS = 100


def default_path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "browser" / "tabsets.sqlite"


def store_key() -> Any:
    from vesper.memory import reminders

    return reminders.store_key()


def normal(name: str) -> str:
    return " ".join(name.lower().split())


@dataclass(frozen=True, slots=True)
class TabSet:
    id: int
    name: str
    tabs: tuple[dict[str, str], ...]
    saved: float
    trace_id: str


class TabSetStore:
    def __init__(self, path: Path | str | None = None, *, key: Any = None) -> None:
        self.path = Path(path) if path is not None else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = db.connect(self.path, key)
        with db.transaction(self.conn):
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS tabsets (id INTEGER PRIMARY KEY, name TEXT NOT NULL,"
                " normal TEXT NOT NULL UNIQUE, tabs TEXT NOT NULL, saved REAL NOT NULL,"
                " trace_id TEXT NOT NULL DEFAULT '')"
            )

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "TabSetStore":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def save(self, name: str, tabs: Iterable[dict[str, str]], *, trace_id: str = "",
             now: float | None = None) -> tuple[TabSet, bool]:  # fmt: skip
        """(the set, whether it replaced one of the same name: the newest is kept)."""
        kept = [{"url": str(t["url"]), "title": str(t.get("title") or "")[:200]} for t in tabs][
            :MAX_TABS
        ]
        if not kept:
            raise ValueError("there are no web pages open to save")
        moment = time.time() if now is None else now
        with db.transaction(self.conn):
            before = self.conn.execute(
                "SELECT id FROM tabsets WHERE normal = ?", (normal(name),)
            ).fetchone()
            if before is None:
                count = self.conn.execute("SELECT count(*) FROM tabsets").fetchone()[0]
                if count >= MAX_SETS:
                    raise ValueError(f"at most {MAX_SETS} sets of tabs are kept")
            self.conn.execute(
                "INSERT INTO tabsets (name, normal, tabs, saved, trace_id) VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT(normal) DO UPDATE SET name=excluded.name, tabs=excluded.tabs,"
                " saved=excluded.saved, trace_id=excluded.trace_id",
                (name.strip(), normal(name), json.dumps(kept), moment, trace_id),
            )
        found = self.get(name)
        if found is None:  # written just above
            raise RuntimeError("the set was not kept")
        return found, before is not None

    def get(self, name: str) -> TabSet | None:
        row = self.conn.execute(
            "SELECT id, name, tabs, saved, trace_id FROM tabsets WHERE normal = ?", (normal(name),)
        ).fetchone()
        if row is None:
            return None
        return TabSet(int(row[0]), row[1], tuple(json.loads(row[2])), float(row[3]), row[4] or "")

    def names(self) -> list[str]:
        return [r[0] for r in self.conn.execute("SELECT name FROM tabsets ORDER BY saved DESC")]

    def forget_ids(self, ids: Iterable[int]) -> int:
        found = [int(i) for i in ids]
        if not found:
            return 0
        marks = ",".join("?" for _ in found)
        query = f"DELETE FROM tabsets WHERE id IN ({marks})"  # noqa: S608 - placeholders only
        with db.transaction(self.conn):
            cursor = self.conn.execute(query, found)
        return cursor.rowcount

    def forget_traces(self, trace_ids: Iterable[str]) -> int:
        ids = list(trace_ids)
        if not ids:
            return 0
        marks = ",".join("?" for _ in ids)
        query = f"DELETE FROM tabsets WHERE trace_id IN ({marks})"  # noqa: S608 - placeholders only
        with db.transaction(self.conn):
            cursor = self.conn.execute(query, ids)
        return cursor.rowcount


def open_if_any(*, key: Any = None) -> TabSetStore | None:
    return TabSetStore(key=key) if default_path().is_file() else None
