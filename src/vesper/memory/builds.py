"""The flight recorder of the build loop (P9): every build and every iteration, durably.

Each agent run is written here **before** it starts, because it spends money; after a crash the
kernel reads this back instead of assuming anything, so nothing is paid for twice. Encrypted with
the trace store's key whenever the trace store is.

P9 has no front door that starts a real build: only the bench writes here, and always to a scratch
store. P10 adds the owner's builds, and registers this store with forget and purge at that point.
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
    """CREATE TABLE IF NOT EXISTS decisions(
        id INTEGER PRIMARY KEY, build_id INTEGER NOT NULL, iteration INTEGER NOT NULL,
        question TEXT NOT NULL, answer TEXT NOT NULL, reviewed INTEGER NOT NULL DEFAULT 0)""",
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
    def __init__(self, path: Path | str | None = None, *, key: Any = None) -> None:
        self.path = Path(path) if path is not None else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = db.connect(self.path, key=key)
        with db.transaction(self.conn):
            for statement in _SCHEMA:
                self.conn.execute(statement)

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "BuildStore":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def add(self, title: str, *, locks: dict[str, str], budget: dict[str, float]) -> int:
        with db.transaction(self.conn):
            cursor = self.conn.execute(
                "INSERT INTO builds(title, state, locks, budget, started_at) VALUES (?,?,?,?,?)",
                (title, "DEVELOP", json.dumps(locks), json.dumps(budget), time.time()),
            )
        return int(cursor.lastrowid)

    def build(self, build_id: int) -> Any:
        return self.conn.execute("SELECT * FROM builds WHERE id = ?", (build_id,)).fetchone()

    def builds(self, limit: int = 50) -> list[Any]:
        return self.conn.execute(
            "SELECT * FROM builds ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()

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

    def decisions(self, build_id: int) -> list[Any]:
        return self.conn.execute(
            "SELECT * FROM decisions WHERE build_id = ? ORDER BY id", (build_id,)
        ).fetchall()
