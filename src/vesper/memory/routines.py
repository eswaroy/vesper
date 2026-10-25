"""Routines: a task done once, kept to do again without a model (2026-10-24, stage 4 of the task
runner; documents/task-runner.md).

A routine is a name, the words that started it (when it came from a task), and its steps as
they can be replayed: each element by its role and name, the words typed, the result's place,
the address opened. It comes from a finished ``browser.task`` (kept **pending**, said in the
result) or from "watch me" (``vesper routines record NAME``, the extension noting the owner's own
clicks and typing, never a secret field). **Only the owner approves one, typed**
(``vesper routines approve N``); a pending routine never runs. ``routine.run`` replays it.

``data/routines/routines.sqlite``, encrypted with the trace store's key when that store is;
``vesper forget`` and ``purge`` of the request that made a routine remove it (``routine_id`` in
the result, through ``safety/derived.py``).
"""

import json
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vesper.memory import sqlite as db

FILENAME = "routines.sqlite"
MAX_ROUTINES = 100
MAX_STEPS = 30
STEP_KINDS = ("click", "type", "select", "check", "submit", "result", "open", "scroll", "back")


def default_dir() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "routines"


def default_path() -> Path:
    return default_dir() / FILENAME


@dataclass(frozen=True, slots=True)
class Routine:
    id: int
    name: str
    phrase: str  # the task's own words ("" for one watched)
    steps: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    source: str = "task"  # task | watched
    approved: bool = False
    runs: int = 0
    trace_id: str = ""

    def said(self) -> str:
        state = "approved" if self.approved else "waiting for your approval"
        return f"{self.id}. {self.name} ({len(self.steps)} steps, {state})"


def normal(name: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(name).lower()).split())


def clean_steps(steps: Iterable[Any]) -> list[dict[str, Any]]:
    """Only replayable steps, only their own fields: nothing from a page beyond the role and
    name of what was pressed, the words typed and the address opened."""
    kept = []
    for step in steps:
        if not isinstance(step, dict) or step.get("kind") not in STEP_KINDS:
            continue
        kept.append({key: step[key] for key in ("kind", "role", "name", "text", "submit",
                                                "option", "on", "n", "address", "direction")
                     if key in step and step[key] not in (None, "")})  # fmt: skip
    return kept[:MAX_STEPS]


def from_watching(watched: Iterable[Any]) -> list[dict[str, Any]]:
    """What the extension noted while the owner did it ("watch me": clicks, typing, choices, a
    form sent), as steps to replay. A form sent with Enter is the typing's own submit."""
    steps: list[dict[str, Any]] = []
    for step in watched:
        if not isinstance(step, dict):
            continue
        kind = step.get("kind")
        if kind == "submit":
            if steps and steps[-1]["kind"] == "type":
                steps[-1]["submit"] = True
            continue
        if kind not in ("click", "type", "select", "check"):
            continue
        kept: dict[str, Any] = {"kind": kind, "role": step.get("role"), "name": step.get("name")}
        if kind == "type":
            kept["text"] = step.get("text", "")
        elif kind == "select":
            kept["option"] = step.get("option", "")
        elif kind == "check":
            kept["on"] = bool(step.get("on"))
        steps.append(kept)
    return clean_steps(steps)


class RoutineStore:
    def __init__(self, path: Path | str | None = None, *, key: Any = None) -> None:
        self.path = Path(path) if path is not None else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = db.connect(self.path, key)
        with db.transaction(self.conn):
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS routines ("
                " id INTEGER PRIMARY KEY, name TEXT NOT NULL, normal TEXT NOT NULL UNIQUE,"
                " phrase TEXT NOT NULL DEFAULT '', steps TEXT NOT NULL, source TEXT NOT NULL,"
                " approved_at REAL, runs INTEGER NOT NULL DEFAULT 0, added_at REAL NOT NULL,"
                " trace_id TEXT NOT NULL DEFAULT '')"
            )

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "RoutineStore":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def add(self, name: str, steps: Iterable[Any], *, phrase: str = "", source: str = "task",
            trace_id: str = "") -> Routine:  # fmt: skip
        """A new pending routine; a name already used gets " (2)", never replaced."""
        kept = clean_steps(steps)
        if not kept:
            raise ValueError("a routine needs at least one step that can be replayed")
        count = self.conn.execute("SELECT COUNT(*) FROM routines").fetchone()[0]
        if count >= MAX_ROUTINES:
            raise ValueError(f"vesper keeps at most {MAX_ROUTINES} routines: remove one first")
        base, label, n = normal(name) or "routine", " ".join(str(name).split()) or "routine", 1
        while self.conn.execute("SELECT 1 FROM routines WHERE normal = ?",
                                (base if n == 1 else f"{base} {n}",)).fetchone():  # fmt: skip
            n += 1
        if n > 1:
            base, label = f"{base} {n}", f"{label} ({n})"
        with db.transaction(self.conn):
            cursor = self.conn.execute(
                "INSERT INTO routines (name, normal, phrase, steps, source, added_at, trace_id)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (label, base, phrase, json.dumps(kept), source, time.time(), trace_id),
            )
        return self.get(int(cursor.lastrowid))  # type: ignore[return-value]

    def get(self, routine_id: int) -> Routine | None:
        row = self.conn.execute("SELECT * FROM routines WHERE id = ?", (routine_id,)).fetchone()
        return _routine(row) if row else None

    def named(self, name: str) -> list[Routine]:
        """Routines whose name holds these words (whole words), approved or not."""
        want = normal(name)
        found = [_routine(row) for row in self.conn.execute("SELECT * FROM routines ORDER BY id")]
        exact = [r for r in found if normal(r.name) == want]
        return exact or [r for r in found if want and re.search(
            rf"(?:^| ){re.escape(want)}(?: |$)", normal(r.name))]  # fmt: skip

    def all(self) -> list[Routine]:
        return [_routine(row) for row in self.conn.execute("SELECT * FROM routines ORDER BY id")]

    def approve(self, routine_id: int) -> Routine | None:
        with db.transaction(self.conn):
            self.conn.execute("UPDATE routines SET approved_at = ? WHERE id = ?",
                              (time.time(), routine_id))  # fmt: skip
        return self.get(routine_id)

    def ran(self, routine_id: int) -> None:
        with db.transaction(self.conn):
            self.conn.execute("UPDATE routines SET runs = runs + 1 WHERE id = ?", (routine_id,))

    def remove(self, ids: Iterable[int]) -> int:
        ids = [int(i) for i in ids]
        if not ids:
            return 0
        marks = ", ".join("?" for _ in ids)
        sql = f"DELETE FROM routines WHERE id IN ({marks})"  # noqa: S608  marks are only '?'
        with db.transaction(self.conn):
            cursor = self.conn.execute(sql, ids)
        return cursor.rowcount


def _routine(row: Any) -> Routine:
    return Routine(row["id"], row["name"], row["phrase"], tuple(json.loads(row["steps"])),
                   row["source"], row["approved_at"] is not None, row["runs"],
                   row["trace_id"])  # fmt: skip


def store_key() -> Any:
    from vesper.memory import reminders

    return reminders.store_key()


def routine_ids_in(outputs: Iterable[str | None]) -> list[int]:
    """The ``routine_id`` values results hold: forget and purge reach the routines."""
    found = []
    for output in outputs:
        if not output:
            continue
        try:
            answer = json.loads(output)
        except ValueError:
            continue
        value = answer.get("routine_id") if isinstance(answer, dict) else None
        if isinstance(value, int) and not isinstance(value, bool):
            found.append(value)
    return found


__all__ = ["Routine", "RoutineStore", "clean_steps", "default_dir", "default_path", "normal",
           "routine_ids_in", "store_key"]  # fmt: skip
