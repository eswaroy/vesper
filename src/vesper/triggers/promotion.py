"""When a trigger has earned one step up the autonomy ladder (trigger-authoring section 6).

One rule, read by ``vesper triggers promote`` and by the ``triggers.promote`` capability alike
(2026-10-10), so a request in words never promotes on easier terms than the terminal command:
at the current level, at least ``MIN_FIRINGS`` firings in the last ``WINDOW_DAYS`` days, none of
them failed, declined at the gate or undone. Whether the capability a trigger fires may run
unattended at all (never IRREVERSIBLE or ALWAYS_CONFIRM in AUTO) is ``spec.check_against``'s,
checked again by the bus at every firing; this module only reads the record.
"""

import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

MIN_FIRINGS = 10
WINDOW_DAYS = 30
# What counts as a firing at a level: the trigger did something, or tried to, or asked.
FIRED = ("notified", "proposed", "ran", "failed", "approved", "declined")
BAD = ("failed", "declined")


@dataclass(frozen=True, slots=True)
class Record:
    """A trigger's record at one autonomy level, over the window."""

    level: str
    firings: int
    bad: int
    undone: int

    @property
    def more_needed(self) -> int:
        return max(0, MIN_FIRINGS - self.firings)

    def refusal(self) -> str | None:
        """Why this record does not yet justify a promotion; None when it does."""
        if self.firings < MIN_FIRINGS:
            return (f"{self.firings} firing(s) at {self.level} in {WINDOW_DAYS} days; "
                    f"{MIN_FIRINGS} are needed to judge it ({self.more_needed} more)")  # fmt: skip
        if self.bad:
            return f"{self.bad} of its firings failed or were declined"
        if self.undone:
            return f"{self.undone} of its runs were undone"
        return None


def record(
    trigger_id: str, store: Any, level: Any, *,
    undone: Callable[[Iterable[str]], int] | None = None, now: float | None = None,
) -> Record:  # fmt: skip
    """The record of ``trigger_id`` at ``level`` (an ``Autonomy``) from the trigger store, with
    the undone runs counted in the trace store (``undone_in_traces`` by default)."""
    since = (now if now is not None else time.time()) - WINDOW_DAYS * 86_400
    runs = [r for r in store.runs(trigger_id, since=since, limit=10_000)
            if r["autonomy"] == str(level)]  # fmt: skip
    fired = [r for r in runs if r["outcome"] in FIRED]
    bad = sum(1 for r in fired if r["outcome"] in BAD)
    count = undone or undone_in_traces
    return Record(str(level), len(fired), bad, count(r["trace_id"] for r in fired if r["trace_id"]))


def undone_in_traces(trace_ids: Iterable[str]) -> int:
    """How many of these requests were undone: the trace store, opened read-only (with its key
    when it is encrypted). No store yet: none."""
    from vesper.memory import sqlite as db
    from vesper.memory.traces import default_db_path

    ids = list(trace_ids)
    path = default_db_path()
    if not ids or not path.is_file():
        return 0
    conn = db.connect(path, db.stored_key() if db.is_encrypted(path) else None, read_only=True)
    try:
        marks = ", ".join("?" for _ in ids)
        return int(conn.execute(
            f"SELECT count(*) FROM traces WHERE undone = 1 AND id IN ({marks})",  # noqa: S608 - placeholders only
            ids,
        ).fetchone()[0])  # fmt: skip
    finally:
        conn.close()
