"""The flight recorder of the build loop (P9): every build and every iteration, durably.

Each agent run is written here **before** it starts, because it spends money; after a crash the
kernel reads this back instead of assuming anything, so nothing is paid for twice. Encrypted with
the trace store's key whenever the trace store is.

One row per build; each work unit (P10) is a row of its own under it, so one kernel runs each.
``vesper forget`` of the request that started a build removes it and sends its workspace to the
Recycle Bin; ``vesper purge`` prunes workspaces after 90 days, as run folders.
"""

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.memory import sqlite as db

FILENAME = "builds.sqlite"
_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS builds(
        id INTEGER PRIMARY KEY, title TEXT NOT NULL, state TEXT NOT NULL,
        stop TEXT NOT NULL DEFAULT '',
        locks TEXT NOT NULL DEFAULT '{}', budget TEXT NOT NULL DEFAULT '{}',
        spent_usd REAL NOT NULL DEFAULT 0, best TEXT NOT NULL DEFAULT '[]',
        good_snapshot INTEGER NOT NULL DEFAULT 0, level INTEGER NOT NULL DEFAULT 0,
        started_at REAL NOT NULL, ended_at REAL)""",
    """CREATE TABLE IF NOT EXISTS iterations(
        build_id INTEGER NOT NULL, number INTEGER NOT NULL, stage TEXT NOT NULL,
        strategy TEXT NOT NULL,
        cost_usd REAL NOT NULL DEFAULT 0, charged INTEGER NOT NULL DEFAULT 0,
        tree TEXT NOT NULL DEFAULT '', signature TEXT NOT NULL DEFAULT '',
        sensors TEXT NOT NULL DEFAULT '{}', verdict TEXT NOT NULL DEFAULT '',
        summary TEXT NOT NULL DEFAULT '', started_at REAL NOT NULL,
        PRIMARY KEY(build_id, number))""",
    """CREATE TABLE IF NOT EXISTS proposals(
        id INTEGER PRIMARY KEY, goal TEXT NOT NULL, source TEXT NOT NULL DEFAULT '',
        trace_id TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS decisions(
        id INTEGER PRIMARY KEY, build_id INTEGER NOT NULL, iteration INTEGER NOT NULL,
        question TEXT NOT NULL, answer TEXT NOT NULL, reviewed INTEGER NOT NULL DEFAULT 0)""",
)


# P10: added to a store P9 made, one ALTER each, read back through PRAGMA.
_ADDED = (
    ("parent_id", "INTEGER NOT NULL DEFAULT 0"),
    ("goal", "TEXT NOT NULL DEFAULT ''"),
    ("stage", "TEXT NOT NULL DEFAULT ''"),
    ("workspace", "TEXT NOT NULL DEFAULT ''"),
    ("plan", "TEXT NOT NULL DEFAULT '{}'"),
    ("design", "TEXT NOT NULL DEFAULT '{}'"),
    ("tests", "TEXT NOT NULL DEFAULT '{}'"),
    ("approvals", "TEXT NOT NULL DEFAULT '{}'"),
    ("maker", "TEXT NOT NULL DEFAULT ''"),
    ("trace_id", "TEXT NOT NULL DEFAULT ''"),
    ("round", "INTEGER NOT NULL DEFAULT 0"),
    ("stop_asked", "INTEGER NOT NULL DEFAULT 0"),
    ("lockfile", "TEXT NOT NULL DEFAULT ''"),
    ("image", "TEXT NOT NULL DEFAULT ''"),
    ("validation", "TEXT NOT NULL DEFAULT '{}'"),
    ("note", "TEXT NOT NULL DEFAULT ''"),
)


def default_path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "builds" / FILENAME


@dataclass(frozen=True, slots=True)
class Iteration:
    number: int
    stage: str  # started | ran | sensed | decided
    strategy: str
    cost_usd: float
    charged: bool
    tree: str
    signature: str
    sensors: dict[str, Any]
    verdict: str
    summary: str


def _iteration(row: Any) -> Iteration:
    return Iteration(row["number"], row["stage"], row["strategy"], float(row["cost_usd"]),
                     bool(row["charged"]), row["tree"], row["signature"],
                     json.loads(row["sensors"]), row["verdict"], row["summary"])  # fmt: skip


class BuildStore:
    MAX_PROPOSALS = 50  # an inbox, not a backlog

    def __init__(self, path: Path | str | None = None, *, key: Any = None) -> None:
        self.path = Path(path) if path is not None else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = db.connect(self.path, key=key)
        with db.transaction(self.conn):
            for statement in _SCHEMA:
                self.conn.execute(statement)
            have = {row[1] for row in self.conn.execute("PRAGMA table_info(builds)")}
            for name, declared in _ADDED:
                if name not in have:
                    self.conn.execute(f"ALTER TABLE builds ADD COLUMN {name} {declared}")

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "BuildStore":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def add(self, title: str, *, locks: dict[str, str], budget: dict[str, float],
            parent_id: int = 0, goal: str = "") -> int:  # fmt: skip
        with db.transaction(self.conn):
            cursor = self.conn.execute(
                "INSERT INTO builds(title, state, locks, budget, started_at, parent_id, goal) "
                "VALUES (?,?,?,?,?,?,?)",
                (title, "DEVELOP", json.dumps(locks), json.dumps(budget), time.time(), parent_id,
                 goal),
            )  # fmt: skip
        return int(cursor.lastrowid)

    def build(self, build_id: int) -> Any:
        return self.conn.execute("SELECT * FROM builds WHERE id = ?", (build_id,)).fetchone()

    def builds(self, limit: int = 50) -> list[Any]:
        return self.conn.execute(
            "SELECT * FROM builds WHERE parent_id = 0 ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()

    def propose(self, goal: str, *, source: str = "", trace_id: str = "") -> int:
        """A proposed build waiting in the inbox. Nothing starts from one: the owner asks."""
        with db.transaction(self.conn):
            cursor = self.conn.execute(
                "INSERT INTO proposals(goal, source, trace_id, created_at) VALUES (?,?,?,?)",
                (goal, source, trace_id, time.time()),
            )
            self.conn.execute(
                "DELETE FROM proposals WHERE id NOT IN "
                "(SELECT id FROM proposals ORDER BY id DESC LIMIT ?)",
                (self.MAX_PROPOSALS,),
            )
        return int(cursor.lastrowid)

    def proposals(self) -> list[Any]:
        return self.conn.execute("SELECT * FROM proposals ORDER BY id DESC").fetchall()

    def children(self, build_id: int) -> list[Any]:
        return self.conn.execute(
            "SELECT * FROM builds WHERE parent_id = ? ORDER BY id", (build_id,)
        ).fetchall()

    def remove(self, build_id: int) -> None:
        """A build, its units, their iterations and decisions, in one transaction."""
        ids = [build_id, *(row["id"] for row in self.children(build_id))]
        marks = ",".join("?" * len(ids))
        with db.transaction(self.conn):
            for table, column in (("iterations", "build_id"), ("decisions", "build_id"),
                                  ("builds", "id")):  # fmt: skip
                self.conn.execute(
                    f"DELETE FROM {table} WHERE {column} IN ({marks})",  # noqa: S608 - our own names
                    ids,
                )

    def set_build(self, build_id: int, **fields: Any) -> None:
        names = ", ".join(f"{name} = ?" for name in fields)
        with db.transaction(self.conn):
            self.conn.execute(
                f"UPDATE builds SET {names} WHERE id = ?",  # noqa: S608 - our own field names
                (*fields.values(), build_id),
            )

    def begin(self, build_id: int, number: int, strategy: str) -> None:
        """Written before the agent is started: a crash after this may have spent money."""
        with db.transaction(self.conn):
            self.conn.execute(
                "INSERT INTO iterations(build_id, number, stage, strategy, started_at) "
                "VALUES (?,?, 'started', ?, ?)",
                (build_id, number, strategy, time.time()),
            )

    def advance(self, build_id: int, number: int, stage: str, **fields: Any) -> None:
        names = ", ".join(f"{name} = ?" for name in ("stage", *fields))
        with db.transaction(self.conn):
            self.conn.execute(
                f"UPDATE iterations SET {names} WHERE build_id = ? AND number = ?",  # noqa: S608 - our own field names
                (stage, *fields.values(), build_id, number),
            )

    def decide_iteration(self, build_id: int, number: int, *, verdict: str, best: list[str],
                         good_snapshot: int, level: int) -> None:  # fmt: skip
        """The verdict and what it changes, in one transaction: a kill leaves all or none."""
        with db.transaction(self.conn):
            self.conn.execute(
                "UPDATE builds SET best = ?, good_snapshot = ?, level = ? WHERE id = ?",
                (json.dumps(best), good_snapshot, level, build_id),
            )
            self.conn.execute(
                "UPDATE iterations SET stage = 'decided', verdict = ? "
                "WHERE build_id = ? AND number = ?",
                (verdict, build_id, number),
            )

    def iterations(self, build_id: int) -> list[Iteration]:
        rows = self.conn.execute(
            "SELECT * FROM iterations WHERE build_id = ? ORDER BY number", (build_id,)
        ).fetchall()
        return [_iteration(row) for row in rows]

    def decide(self, build_id: int, iteration: int, question: str, answer: str) -> None:
        with db.transaction(self.conn):
            self.conn.execute(
                "INSERT INTO decisions(build_id, iteration, question, answer) VALUES (?,?,?,?)",
                (build_id, iteration, question, answer),
            )

    def answer(self, decision_id: int, text: str) -> None:
        with db.transaction(self.conn):
            self.conn.execute("UPDATE decisions SET answer = ? WHERE id = ?", (text, decision_id))

    def by_trace(self, trace_ids: list[str]) -> list[Any]:
        marks = ",".join("?" * len(trace_ids))
        return self.conn.execute(
            f"SELECT * FROM builds WHERE trace_id IN ({marks})",  # noqa: S608 - marks only
            trace_ids,
        ).fetchall()

    def decisions(self, build_id: int) -> list[Any]:
        return self.conn.execute(
            "SELECT * FROM decisions WHERE build_id = ? ORDER BY id", (build_id,)
        ).fetchall()
