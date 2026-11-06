"""The coding work vesper handed to a coding agent (2026-10-16, feature 3 of the engineer
features).

One row per hand-over (``code.delegate``): which repository, the commit the agent's copy was made
from, the task in the person's words, where the copy is, the agent's own summary when it ends,
the files it changed with their lines added and removed, what it cost, and whether its changes
were applied to the owner's repository (``code.apply_agent_changes``).

Where things are: this registry and each hand-over's patch in ``data/agents/`` (the patch at
``data/agents/<trace id>/changes.patch``); the copy the agent works in, and its git folder
beside it, in ``work_root()/<trace id>/`` (``repo`` and ``git``), **outside vesper's own folder**,
so Claude Code can be denied vesper's whole folder (its stores, the imported history) while it
works. The copy is vesper's: the owner's repository is never touched by the agent. Encrypted with
the trace store's key whenever the trace store is, like the reminders; ``vesper forget`` of the
request that handed the work over removes its row and sends its copy and patch to the Recycle Bin
(``agent_run_id`` in the result); ``vesper purge`` prunes copies after 90 days, as run folders.
"""

import json
import os
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vesper.memory import sqlite as db

FILENAME = "agents.sqlite"
STATES = ("working", "done", "failed", "stopped", "applied")


def default_dir() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "agents"


def default_path() -> Path:
    return default_dir() / FILENAME


def work_root() -> Path:
    """Where the agents' copies are made: this machine's local application data (never a synced
    folder), outside vesper's own folder."""
    local = os.environ.get("LOCALAPPDATA")
    return (Path(local) if local else Path.home() / "AppData" / "Local") / "vesper" / "agents"


def patch_path(trace_id: str) -> Path:
    """The patch a hand-over's work was kept as."""
    return default_dir() / trace_id / "changes.patch"


@dataclass(frozen=True, slots=True)
class AgentRun:
    id: int
    repo: str  # the owner's repository (its top folder)
    base: str  # the commit the agent's copy was made from
    task: str
    copy: str  # vesper's copy the agent worked in
    state: str
    summary: str  # the agent's own last message
    files: list[dict[str, Any]]  # [{path, added, removed, status}]
    cost_usd: float | None
    started_at: float
    ended_at: float | None
    trace_id: str
    acceptance: dict[str, Any] = field(default_factory=dict)
    validation: dict[str, Any] = field(default_factory=dict)

    def as_item(self) -> dict[str, Any]:
        return {"id": self.id, "repo": self.repo, "task": self.task, "state": self.state,
                "files": len(self.files), "added": sum(f.get("added", 0) for f in self.files),
                "removed": sum(f.get("removed", 0) for f in self.files)}  # fmt: skip


class AgentStore:
    def __init__(self, path: Path | str | None = None, *, key: Any = None) -> None:
        self.path = Path(path) if path is not None else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = db.connect(self.path, key)
        with db.transaction(self.conn):
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS agent_runs ("
                " id INTEGER PRIMARY KEY, repo TEXT NOT NULL, base TEXT NOT NULL,"
                " task TEXT NOT NULL, copy TEXT NOT NULL, state TEXT NOT NULL,"
                " summary TEXT NOT NULL DEFAULT '', files TEXT NOT NULL DEFAULT '[]',"
                " cost_usd REAL, started_at REAL NOT NULL, ended_at REAL,"
                " trace_id TEXT NOT NULL DEFAULT '')"
            )
            columns = {r["name"] for r in self.conn.execute("PRAGMA table_info(agent_runs)")}
            for name in ("acceptance", "validation"):
                if name not in columns:
                    self.conn.execute(
                        f"ALTER TABLE agent_runs ADD COLUMN {name} TEXT NOT NULL DEFAULT '{{}}'"
                    )

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "AgentStore":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def add(self, *, repo: str, base: str, task: str, copy: str, trace_id: str = "") -> int:
        with db.transaction(self.conn):
            cursor = self.conn.execute(
                "INSERT INTO agent_runs(repo, base, task, copy, state, started_at, trace_id)"
                " VALUES (?, ?, ?, ?, 'working', ?, ?)",
                (repo, base, task, copy, time.time(), trace_id),
            )
        return int(cursor.lastrowid)

    def finish(self, run_id: int, *, state: str, summary: str = "",
               files: list[dict[str, Any]] | None = None,
               cost_usd: float | None = None) -> None:  # fmt: skip
        if state not in STATES:
            raise ValueError(f"{state!r} is not an agent run's state")
        with db.transaction(self.conn):
            self.conn.execute(
                "UPDATE agent_runs SET state = ?, summary = ?, files = ?, cost_usd = ?,"
                " ended_at = ? WHERE id = ?",
                (state, summary[:20_000], json.dumps(files or []), cost_usd, time.time(), run_id),
            )

    def mark_applied(self, run_id: int) -> None:
        with db.transaction(self.conn):
            self.conn.execute("UPDATE agent_runs SET state = 'applied' WHERE id = ?", (run_id,))

    def set_acceptance(self, run_id: int, value: dict[str, Any]) -> None:
        with db.transaction(self.conn):
            self.conn.execute(
                "UPDATE agent_runs SET acceptance = ?, validation = '{}' WHERE id = ?",
                (json.dumps(value, allow_nan=False), run_id),
            )

    def set_validation(self, run_id: int, value: dict[str, Any]) -> None:
        with db.transaction(self.conn):
            self.conn.execute(
                "UPDATE agent_runs SET validation = ? WHERE id = ?",
                (json.dumps(value, allow_nan=False), run_id),
            )

    def get(self, run_id: int) -> AgentRun | None:
        row = self.conn.execute("SELECT * FROM agent_runs WHERE id = ?", (run_id,)).fetchone()
        return _run(row) if row is not None else None

    def latest(self, *, states: Iterable[str] | None = None) -> AgentRun | None:
        for run in reversed(self.all()):
            if states is None or run.state in set(states):
                return run
        return None

    def all(self) -> list[AgentRun]:
        rows = self.conn.execute("SELECT * FROM agent_runs ORDER BY id").fetchall()
        return [_run(r) for r in rows]

    def for_trace(self, trace_id: str) -> list[AgentRun]:
        """The hand-overs one request made (a job tried again keeps its trace id)."""
        rows = self.conn.execute(
            "SELECT * FROM agent_runs WHERE trace_id = ? ORDER BY id", (trace_id,)
        ).fetchall()
        return [_run(r) for r in rows]

    def folders(self, ids: Iterable[int]) -> list[Path]:
        """The folders of these hand-overs that exist: each copy's work folder (its copy and git
        folder) and its record (the patch). Only folders inside vesper's own agent folders are
        named, whatever a row says."""
        found: list[Path] = []
        roots = [work_root().resolve(), default_dir().resolve()]
        for run_id in ids:
            run = self.get(run_id)
            if run is None:
                continue
            places = [Path(run.copy).parent]
            if run.trace_id:
                places.append(default_dir() / run.trace_id)
            for place in places:
                resolved = place.resolve()
                inside = any(resolved.parent == root for root in roots)
                if inside and resolved.is_dir() and resolved not in found:
                    found.append(resolved)
        return found

    def remove(self, ids: Iterable[int]) -> int:
        removed = 0
        with db.transaction(self.conn):
            for run_id in ids:
                removed += self.conn.execute(
                    "DELETE FROM agent_runs WHERE id = ?", (run_id,)
                ).rowcount
        return removed


def _run(row: Any) -> AgentRun:
    try:
        files = json.loads(row["files"] or "[]")
    except ValueError:
        files = []
    return AgentRun(row["id"], row["repo"], row["base"], row["task"], row["copy"], row["state"],
                    row["summary"], files if isinstance(files, list) else [], row["cost_usd"],
                    row["started_at"], row["ended_at"], row["trace_id"],
                    json.loads(row["acceptance"]), json.loads(row["validation"]))  # fmt: skip


def store_key() -> Any:
    from vesper.memory import reminders

    return reminders.store_key()


def open_if_any(*, key: Any = None) -> AgentStore | None:
    path = default_path()
    if not path.is_file():
        return None
    return AgentStore(path, key=key)


def run_ids_in(outputs: Iterable[str | None]) -> list[int]:
    """The ``agent_run_id`` values results hold: forget and purge reach the rows."""
    found = []
    for output in outputs:
        if not output:
            continue
        try:
            answer = json.loads(output)
        except ValueError:
            continue
        value = answer.get("agent_run_id") if isinstance(answer, dict) else None
        if isinstance(value, int):
            found.append(value)
    return found
