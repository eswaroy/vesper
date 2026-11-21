"""Pages the owner asked vesper to watch (2026-11-21; documents/browser-extension.md).

"Watch https://... for changes", "tell me when the price on https://... drops below 500": one row
each in ``data/browser/watch.sqlite`` (encrypted with the trace store's key whenever the trace
store is). The page is read with ``web.get`` (public addresses only, the egress gate first), never
through the browser, and only while the attention source ``attention.pagewatch`` is switched on
(``vesper triggers enable attention.pagewatch``). Kept: the address, the kind of watch, the
baseline (a hash of the page's lines and, for a price, the amount it follows), when it was last
read and last said. The request that made a watch is its ``trace_id``: forget reaches it.
"""

import json
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.memory import sqlite as db

KINDS = ("change", "below")
MAX_WATCHES = 50
CHECK_EVERY_S = 30 * 60


def default_path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "browser" / "watch.sqlite"


def store_key() -> Any:
    from vesper.memory import reminders

    return reminders.store_key()


@dataclass(frozen=True, slots=True)
class Watch:
    id: int
    url: str
    kind: str  # change | below
    threshold: float | None
    currency: str
    lines: tuple[str, ...]  # hashes of the page's lines at the baseline
    price: float | None  # the amount followed (below)
    created: float
    checked: float
    said: float  # when a notice was last given for it (0: never)
    state: str  # watching | stopped
    trace_id: str

    def describe(self) -> str:
        if self.kind == "below" and self.threshold is not None:
            amount = f"{self.currency}{self.threshold:g}"
            return f"tell when the price on {self.url} drops below {amount}"
        return f"tell when {self.url} changes"

    def as_item(self) -> dict[str, Any]:
        return {"id": self.id, "url": self.url, "kind": self.kind, "threshold": self.threshold,
                "currency": self.currency, "price": self.price, "checked": self.checked,
                "said": self.said, "state": self.state, "said_as": self.describe()}  # fmt: skip


class WatchStore:
    def __init__(self, path: Path | str | None = None, *, key: Any = None) -> None:
        self.path = Path(path) if path is not None else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = db.connect(self.path, key)
        with db.transaction(self.conn):
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS watches (id INTEGER PRIMARY KEY, url TEXT NOT NULL,"
                " kind TEXT NOT NULL, threshold REAL, currency TEXT NOT NULL DEFAULT '',"
                " lines TEXT NOT NULL, price REAL, created REAL NOT NULL, checked REAL NOT NULL,"
                " said REAL NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT 'watching',"
                " trace_id TEXT NOT NULL DEFAULT '')"
            )

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "WatchStore":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def _row(self, row: Any) -> Watch:
        return Watch(int(row[0]), row[1], row[2], row[3], row[4] or "",
                     tuple(json.loads(row[5] or "[]")), row[6], float(row[7]), float(row[8]),
                     float(row[9]), row[10], row[11] or "")  # fmt: skip

    _COLUMNS = ("id, url, kind, threshold, currency, lines, price, created, checked, said, state,"
                " trace_id")  # fmt: skip

    def add(self, url: str, kind: str, *, lines: Iterable[str], price: float | None,
            threshold: float | None = None, currency: str = "", trace_id: str = "",
            now: float | None = None) -> Watch:  # fmt: skip
        if kind not in KINDS:
            raise ValueError(kind)
        moment = time.time() if now is None else now
        with db.transaction(self.conn):
            count = self.conn.execute(
                "SELECT count(*) FROM watches WHERE state = 'watching'"
            ).fetchone()[0]
            if count >= MAX_WATCHES:
                raise ValueError(f"vesper watches at most {MAX_WATCHES} pages: stop one first")
            same = self.conn.execute(
                "SELECT id FROM watches WHERE url = ? AND kind = ? AND state = 'watching'",
                (url, kind),
            ).fetchone()
            if same is not None:
                self.conn.execute("UPDATE watches SET state = 'stopped' WHERE id = ?", (same[0],))
            cursor = self.conn.execute(
                "INSERT INTO watches (url, kind, threshold, currency, lines, price, created,"
                " checked, trace_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (url, kind, threshold, currency, json.dumps(list(lines)), price, moment, moment,
                 trace_id),
            )  # fmt: skip
        found = self.get(int(cursor.lastrowid))
        if found is None:  # written just above
            raise RuntimeError("the watch was not kept")
        return found

    def get(self, watch_id: int) -> Watch | None:
        row = self.conn.execute(
            f"SELECT {self._COLUMNS} FROM watches WHERE id = ?",  # noqa: S608 - fixed names
            (watch_id,),
        ).fetchone()
        return self._row(row) if row else None

    def watching(self) -> list[Watch]:
        rows = self.conn.execute(
            f"SELECT {self._COLUMNS} FROM watches"  # noqa: S608 - fixed names
            " WHERE state = 'watching' ORDER BY id"
        ).fetchall()
        return [self._row(r) for r in rows]

    def due(self, now: float | None = None, every_s: float = CHECK_EVERY_S) -> list[Watch]:
        moment = time.time() if now is None else now
        return [w for w in self.watching() if moment - w.checked >= every_s]

    def checked(self, watch_id: int, *, now: float | None = None, said: bool = False,
                lines: Iterable[str] | None = None,
                price: float | None = None) -> None:  # fmt: skip
        """Read again: when, whether a notice was given, and, after a notice, the new baseline
        (a change is said once; the next change is measured from what was said)."""
        moment = time.time() if now is None else now
        with db.transaction(self.conn):
            self.conn.execute("UPDATE watches SET checked = ? WHERE id = ?", (moment, watch_id))
            if said:
                self.conn.execute("UPDATE watches SET said = ? WHERE id = ?", (moment, watch_id))
            if lines is not None:
                self.conn.execute("UPDATE watches SET lines = ? WHERE id = ?",
                                  (json.dumps(list(lines)), watch_id))  # fmt: skip
            if price is not None:
                self.conn.execute("UPDATE watches SET price = ? WHERE id = ?", (price, watch_id))

    def stop(self, watch_id: int) -> Watch | None:
        found = self.get(watch_id)
        if found is None or found.state != "watching":
            return None
        with db.transaction(self.conn):
            self.conn.execute("UPDATE watches SET state = 'stopped' WHERE id = ?", (watch_id,))
        return self.get(watch_id)

    def resume(self, watch_id: int) -> Watch | None:
        found = self.get(watch_id)
        if found is None or found.state != "stopped":
            return None
        with db.transaction(self.conn):
            self.conn.execute("UPDATE watches SET state = 'watching' WHERE id = ?", (watch_id,))
        return self.get(watch_id)

    def forget_ids(self, ids: Iterable[int]) -> int:
        found = [int(i) for i in ids]
        if not found:
            return 0
        marks = ",".join("?" for _ in found)
        query = f"DELETE FROM watches WHERE id IN ({marks})"  # noqa: S608 - placeholders only
        with db.transaction(self.conn):
            cursor = self.conn.execute(query, found)
        return cursor.rowcount

    def forget_traces(self, trace_ids: Iterable[str]) -> int:
        ids = list(trace_ids)
        if not ids:
            return 0
        marks = ",".join("?" for _ in ids)
        query = f"DELETE FROM watches WHERE trace_id IN ({marks})"  # noqa: S608 - placeholders only
        with db.transaction(self.conn):
            cursor = self.conn.execute(query, ids)
        return cursor.rowcount


def open_if_any(*, key: Any = None) -> WatchStore | None:
    return WatchStore(key=key) if default_path().is_file() else None
