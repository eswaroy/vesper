"""Standing orders, kept (2026-11-22; core/orderwords.py, core/orders.py).

One row per order in ``data/orders/orders.sqlite``, encrypted with the trace store's key whenever
the trace store is: the request as the owner said it, its schedule, and its state:

- ``pending``: said, not yet approved; nothing runs (``vesper orders approve N``, typed);
- ``active``: approved for one capability (``capability``), run at ``next_due`` by vesper core;
- ``paused``: stopped by vesper (it reached another capability, or would have asked), said why;
- ``stopped``: stopped by the owner ("stop standing order 2", ``vesper orders stop N``).

The request that said it is the row's ``trace_id``, so ``vesper forget`` of that request removes
the order. Each run is an ordinary request in the trace store (entry point ``schedule``).
"""

import json
import time
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from vesper.memory import sqlite as db

STATES = ("pending", "active", "paused", "stopped")
MAX_ORDERS = 50
MAX_CHECKS = 20  # D5 (master plan B5): orders that tell only when what they found changed
FAILURES_TO_PAUSE = 10  # an order failing this many times in a row is paused and said
CATCH_UP_S = 2 * 3600  # a run missed while vesper core was off is made up once, within this


def default_path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "orders" / "orders.sqlite"


def store_key() -> Any:
    from vesper.memory import reminders

    return reminders.store_key()


@dataclass(frozen=True, slots=True)
class Order:
    id: int
    request: str
    schedule: dict[str, Any]
    state: str
    capability: str
    created: float
    next_due: float
    last_run: float
    last_outcome: str
    why: str
    trace_id: str

    @property
    def said(self) -> str:
        return str(self.schedule.get("said") or "")

    def as_item(self) -> dict[str, Any]:
        return {"id": self.id, "request": self.request, "when": self.said, "state": self.state,
                "capability": self.capability, "next_due": self.next_due,
                "last_run": self.last_run, "last_outcome": self.last_outcome,
                "why": self.why}  # fmt: skip


def next_due(schedule: dict[str, Any], after: float) -> float:
    """The first time strictly after ``after`` the schedule falls on (local time)."""
    moment = datetime.fromtimestamp(after)
    if schedule.get("kind") == "minutes":
        every = int(schedule.get("every") or 15)
        start = moment.replace(minute=0, second=0, microsecond=0)
        nxt = start + timedelta(minutes=every)
        while nxt.timestamp() <= after:
            nxt += timedelta(minutes=every)
        return nxt.timestamp()
    if schedule.get("kind") == "hours":
        every = int(schedule.get("every") or 1)
        start = moment.replace(minute=0, second=0, microsecond=0)
        nxt = start + timedelta(hours=every)
        while nxt.timestamp() <= after:
            nxt += timedelta(hours=every)
        return nxt.timestamp()
    hour, minute = (int(x) for x in str(schedule.get("at") or "08:00").split(":"))
    days = set(schedule.get("days") or range(7))
    candidate = moment.replace(hour=hour, minute=minute, second=0, microsecond=0)
    for _ in range(8):
        if candidate.timestamp() > after and candidate.weekday() in days:
            return candidate.timestamp()
        candidate += timedelta(days=1)
    raise ValueError("the schedule names no day")


class OrderStore:
    def __init__(self, path: Path | str | None = None, *, key: Any = None) -> None:
        self.path = Path(path) if path is not None else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = db.connect(self.path, key)
        with db.transaction(self.conn):
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS orders (id INTEGER PRIMARY KEY, request TEXT NOT NULL,"
                " schedule TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending',"
                " capability TEXT NOT NULL DEFAULT '', created REAL NOT NULL,"
                " next_due REAL NOT NULL DEFAULT 0, last_run REAL NOT NULL DEFAULT 0,"
                " last_outcome TEXT NOT NULL DEFAULT '', why TEXT NOT NULL DEFAULT '',"
                " trace_id TEXT NOT NULL DEFAULT '')"
            )
            # D5: per order, a hash of what it last said (never the words) and its failures in
            # a row; removed with its order (forget_ids, forget_traces).
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS order_watch (order_id INTEGER PRIMARY KEY,"
                " digest TEXT NOT NULL DEFAULT '', failures INTEGER NOT NULL DEFAULT 0)"
            )

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "OrderStore":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    _COLUMNS = ("id, request, schedule, state, capability, created, next_due, last_run,"
                " last_outcome, why, trace_id")  # fmt: skip

    def _row(self, row: Any) -> Order:
        return Order(int(row[0]), row[1], json.loads(row[2]), row[3], row[4], float(row[5]),
                     float(row[6]), float(row[7]), row[8], row[9], row[10])  # fmt: skip

    def add(self, request: str, schedule: dict[str, Any], *, trace_id: str = "",
            now: float | None = None) -> Order:  # fmt: skip
        moment = time.time() if now is None else now
        with db.transaction(self.conn):
            live = self.conn.execute(
                "SELECT count(*) FROM orders WHERE state IN ('pending', 'active', 'paused')"
            ).fetchone()[0]
            if live >= MAX_ORDERS:
                raise ValueError(f"at most {MAX_ORDERS} standing orders are kept: stop one first")
            if schedule.get("tell") == "changes":
                checks = sum(
                    1
                    for (kept,) in self.conn.execute(
                        "SELECT schedule FROM orders WHERE state IN ('pending', 'active', 'paused')"
                    )
                    if json.loads(kept).get("tell") == "changes"
                )
                if checks >= MAX_CHECKS:
                    raise ValueError(
                        f"at most {MAX_CHECKS} standing checks are kept: stop one first"
                    )
            cursor = self.conn.execute(
                "INSERT INTO orders (request, schedule, created, trace_id) VALUES (?, ?, ?, ?)",
                (request, json.dumps(schedule), moment, trace_id),
            )
        found = self.get(int(cursor.lastrowid))
        if found is None:
            raise RuntimeError("the order was not kept")
        return found

    def get(self, order_id: int) -> Order | None:
        row = self.conn.execute(
            f"SELECT {self._COLUMNS} FROM orders WHERE id = ?",  # noqa: S608 - fixed names
            (order_id,),
        ).fetchone()
        return self._row(row) if row else None

    def listed(self, *, every: bool = False) -> list[Order]:
        where = "" if every else " WHERE state != 'stopped'"
        rows = self.conn.execute(
            f"SELECT {self._COLUMNS} FROM orders{where} ORDER BY id"  # noqa: S608 - fixed
        ).fetchall()
        return [self._row(r) for r in rows]

    def approve(self, order_id: int, capability: str, *, now: float | None = None) -> Order:
        moment = time.time() if now is None else now
        order = self.get(order_id)
        if order is None:
            raise ValueError(f"there is no standing order {order_id}")
        due = next_due(order.schedule, moment)
        with db.transaction(self.conn):
            self.conn.execute(
                "UPDATE orders SET state = 'active', capability = ?, next_due = ?, why = ''"
                " WHERE id = ?",
                (capability, due, order_id),
            )
        return self.get(order_id)  # type: ignore[return-value]

    def set_state(self, order_id: int, state: str, why: str = "") -> Order | None:
        if state not in STATES:
            raise ValueError(state)
        with db.transaction(self.conn):
            self.conn.execute("UPDATE orders SET state = ?, why = ? WHERE id = ?",
                              (state, why, order_id))  # fmt: skip
        return self.get(order_id)

    def due(self, now: float | None = None) -> list[Order]:
        moment = time.time() if now is None else now
        rows = self.conn.execute(
            f"SELECT {self._COLUMNS} FROM orders WHERE state = 'active' AND next_due <= ?"  # noqa: S608
            " ORDER BY next_due",
            (moment,),
        ).fetchall()
        return [self._row(r) for r in rows]

    def claim(self, order: Order, *, now: float | None = None) -> bool:
        """Move a due order to its next time, once: two runners never both run it. False when
        another took it, or when it was missed by more than ``CATCH_UP_S`` (then only moved)."""
        moment = time.time() if now is None else now
        nxt = next_due(order.schedule, moment)
        with db.transaction(self.conn):
            cursor = self.conn.execute(
                "UPDATE orders SET next_due = ? WHERE id = ? AND next_due = ? AND state = 'active'",
                (nxt, order.id, order.next_due),
            )
        return cursor.rowcount == 1 and moment - order.next_due <= CATCH_UP_S

    def ran(self, order_id: int, outcome: str, *, now: float | None = None) -> None:
        moment = time.time() if now is None else now
        with db.transaction(self.conn):
            self.conn.execute("UPDATE orders SET last_run = ?, last_outcome = ? WHERE id = ?",
                              (moment, outcome[:40], order_id))  # fmt: skip

    def seen(self, order_id: int) -> str:
        """The hash of what the order last said, "" when it has said nothing yet."""
        row = self.conn.execute(
            "SELECT digest FROM order_watch WHERE order_id = ?", (order_id,)
        ).fetchone()
        return str(row[0]) if row else ""

    def see(self, order_id: int, digest: str) -> None:
        with db.transaction(self.conn):
            self.conn.execute(
                "INSERT INTO order_watch (order_id, digest) VALUES (?, ?)"
                " ON CONFLICT(order_id) DO UPDATE SET digest = excluded.digest",
                (order_id, digest),
            )

    def failed(self, order_id: int) -> int:
        """One more failure in a row; how many there are now."""
        with db.transaction(self.conn):
            self.conn.execute(
                "INSERT INTO order_watch (order_id, failures) VALUES (?, 1)"
                " ON CONFLICT(order_id) DO UPDATE SET failures = failures + 1",
                (order_id,),
            )
        row = self.conn.execute(
            "SELECT failures FROM order_watch WHERE order_id = ?", (order_id,)
        ).fetchone()
        return int(row[0])

    def succeeded(self, order_id: int) -> None:
        with db.transaction(self.conn):
            self.conn.execute("UPDATE order_watch SET failures = 0 WHERE order_id = ?", (order_id,))

    def _forget_watch(self) -> None:
        self.conn.execute("DELETE FROM order_watch WHERE order_id NOT IN (SELECT id FROM orders)")

    def forget_ids(self, ids: Iterable[int]) -> int:
        found = [int(i) for i in ids]
        if not found:
            return 0
        marks = ",".join("?" for _ in found)
        with db.transaction(self.conn):
            cursor = self.conn.execute(
                f"DELETE FROM orders WHERE id IN ({marks})",  # noqa: S608 - placeholders only
                found,
            )
            self._forget_watch()
        return cursor.rowcount

    def forget_traces(self, trace_ids: Iterable[str]) -> int:
        ids = list(trace_ids)
        if not ids:
            return 0
        marks = ",".join("?" for _ in ids)
        with db.transaction(self.conn):
            cursor = self.conn.execute(
                f"DELETE FROM orders WHERE trace_id IN ({marks})",  # noqa: S608 - placeholders
                ids,
            )
            self._forget_watch()
        return cursor.rowcount


def open_if_any(*, key: Any = None) -> OrderStore | None:
    return OrderStore(key=key) if default_path().is_file() else None
