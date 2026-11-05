"""What the triggers did, their per-machine state, and the global kill switch.

``data/triggers/triggers.sqlite`` (plain SQLite, one connection per call, like the job store):

- ``trigger_runs``: one row per event that reached the bus, whatever became of it (fired,
  filtered, rate-limited, a self-write, paused...). ``depth`` is the loop guard's counter and
  ``trace_id`` links a firing to its request row, so ``vesper trace`` explains ambient and typed
  requests the same way (trigger-authoring section 9). Trigger precision is read from here.
- ``trigger_state``: what this machine decided about each trigger, apart from the spec in git:
  enabled or not, the autonomy it was promoted or demoted to, the folder the owner named, and
  when a schedule last fired (for catch-up).

**The kill switch is a file**, ``data/triggers/PAUSED``: ``vesper triggers pause`` creates it
from any process, and the bus checks it before every event, so it works even when the bus is
wedged (safety property 3). Removing it (``resume``) is the only way back.
"""

import json
import sqlite3
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.core.paths import data_dir

# Outcomes that count against the rate limit: the trigger did something (or tried to).
FIRED = ("notified", "proposed", "ran", "failed", "observed")

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS trigger_runs ("
    " id TEXT PRIMARY KEY, trigger_id TEXT NOT NULL, ts REAL NOT NULL, event_json TEXT,"
    " trace_id TEXT, outcome TEXT NOT NULL, depth INTEGER NOT NULL DEFAULT 0,"
    " autonomy TEXT, detail TEXT)",
    "CREATE INDEX IF NOT EXISTS idx_trigger_runs ON trigger_runs(trigger_id, ts)",
    "CREATE INDEX IF NOT EXISTS idx_trigger_runs_trace ON trigger_runs(trace_id)",
    "CREATE TABLE IF NOT EXISTS trigger_state ("
    " trigger_id TEXT PRIMARY KEY, enabled INTEGER, autonomy TEXT, path TEXT,"
    " last_fired REAL, updated REAL)",
)


@dataclass(frozen=True, slots=True)
class TriggerState:
    trigger_id: str
    enabled: bool | None  # None: the spec's own setting
    autonomy: str | None  # None: the spec's own level
    path: str | None  # the folder the owner named, for a spec whose path is 'ask'
    last_fired: float | None


def default_triggers_dir() -> Path:
    return data_dir() / "triggers"


class TriggerStore:
    def __init__(
        self, directory: Path | str | None = None, *, clock: Callable[[], float] = time.time
    ) -> None:
        self.directory = Path(directory) if directory is not None else default_triggers_dir()
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / "triggers.sqlite"
        self.pause_flag = self.directory / "PAUSED"
        self._clock = clock
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            for statement in _SCHEMA:
                conn.execute(statement)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    # ------------------------------------------------------------ the kill switch
    def paused(self) -> bool:
        return self.pause_flag.exists()

    def pause(self, reason: str = "vesper triggers pause") -> None:
        self.pause_flag.write_text(f"{self._clock():.0f} {reason}\n", encoding="utf-8")

    def resume(self) -> bool:
        if not self.pause_flag.exists():
            return False
        self.pause_flag.unlink()  # vesper's own flag file, never a person's file
        return True

    # ------------------------------------------------------------ runs
    def record(
        self,
        trigger_id: str,
        outcome: str,
        *,
        event: dict[str, Any] | None = None,
        trace_id: str | None = None,
        depth: int = 0,
        autonomy: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> str:
        run_id = uuid.uuid4().hex
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO trigger_runs (id, trigger_id, ts, event_json, trace_id, outcome, "
                "depth, autonomy, detail) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    run_id, trigger_id, self._clock(), json.dumps(event or {}, default=str),
                    trace_id, outcome, depth, autonomy, json.dumps(detail or {}, default=str),
                ),
            )  # fmt: skip
        return run_id

    def fired_since(self, trigger_id: str, since: float) -> int:
        marks = ", ".join("?" for _ in FIRED)
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT count(*) FROM trigger_runs WHERE trigger_id = ? AND ts >= ? "  # noqa: S608 - constant placeholders
                f"AND outcome IN ({marks})",
                (trigger_id, since, *FIRED),
            ).fetchone()
        return int(row[0])

    def outcome_since(self, trigger_id: str, outcome: str, since: float) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT count(*) FROM trigger_runs WHERE trigger_id = ? AND outcome = ? "
                "AND ts >= ?",
                (trigger_id, outcome, since),
            ).fetchone()
        return int(row[0])

    def depth_of(self, trace_id: str) -> int | None:
        """The loop-guard depth of the firing that made ``trace_id``; None if no trigger did."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT depth FROM trigger_runs WHERE trace_id = ? ORDER BY ts DESC LIMIT 1",
                (trace_id,),
            ).fetchone()
        return int(row["depth"]) if row else None

    def runs(
        self, trigger_id: str | None = None, *, since: float = 0.0, limit: int = 50
    ) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM trigger_runs WHERE (? IS NULL OR trigger_id = ?) AND ts >= ? "
                "ORDER BY ts DESC LIMIT ?",
                (trigger_id, trigger_id, since, limit),
            ).fetchall()
        return [
            dict(row) | {
                "event": json.loads(row["event_json"] or "{}"),
                "detail": json.loads(row["detail"] or "{}"),
            }
            for row in rows
        ]  # fmt: skip

    def run(self, prefix: str) -> dict | None:
        found = [r for r in self.runs(limit=10_000) if r["id"].startswith(prefix.lower())]
        if len(found) > 1:
            raise ValueError(f"more than one trigger run starts with {prefix}")
        return found[0] if found else None

    def mark(self, run_id: str, outcome: str, trace_id: str | None = None) -> None:
        """A proposal's fate (approved, declined): the one change a run row allows."""
        with self._connect() as conn:
            conn.execute(
                "UPDATE trigger_runs SET outcome = ?, trace_id = coalesce(?, trace_id) "
                "WHERE id = ?",
                (outcome, trace_id, run_id),
            )

    # ------------------------------------------------------------ state
    def state(self, trigger_id: str) -> TriggerState:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM trigger_state WHERE trigger_id = ?", (trigger_id,)
            ).fetchone()
        if row is None:
            return TriggerState(trigger_id, None, None, None, None)
        return TriggerState(
            trigger_id,
            None if row["enabled"] is None else bool(row["enabled"]),
            row["autonomy"],
            row["path"],
            row["last_fired"],
        )

    def set_state(self, trigger_id: str, **changes: Any) -> None:
        allowed = {"enabled", "autonomy", "path", "last_fired"}
        if set(changes) - allowed:
            raise ValueError(f"unknown state field(s): {sorted(set(changes) - allowed)}")
        current = self.state(trigger_id)
        values = {
            "enabled": current.enabled, "autonomy": current.autonomy, "path": current.path,
            "last_fired": current.last_fired,
        } | changes  # fmt: skip
        if values["enabled"] is not None:
            values["enabled"] = int(bool(values["enabled"]))
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO trigger_state (trigger_id, enabled, autonomy, path, last_fired, "
                "updated) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(trigger_id) DO UPDATE SET "
                "enabled = excluded.enabled, autonomy = excluded.autonomy, path = excluded.path, "
                "last_fired = excluded.last_fired, updated = excluded.updated",
                (
                    trigger_id, values["enabled"], values["autonomy"], values["path"],
                    values["last_fired"], self._clock(),
                ),
            )  # fmt: skip
