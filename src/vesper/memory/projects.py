"""The owner's projects, the one they work on now, and the decisions they logged (2026-10-17,
feature 7 of the engineer features; documents/engineer-features.md section 7).

``data/projects/projects.sqlite``, encrypted with the trace store's key whenever the trace store is:

- **projects**: a name and the folder it lives in, made only when the owner names both ("start a
  project called atlas in D:\\code\\atlas");
- **active**: the project the owner said they work on ("switch to the atlas project"), which
  supplies a default only where a capability reads it (``capabilities/tools/github.repo_of``,
  ``repo.secrets_scan``), never for an ACTION;
- **decisions**: what the owner asked to log ("log a decision: ..."), with when and how sensitive
  the egress gate rated it. Never inferred from anything else.

``vesper forget`` of the request that made a project or logged a decision removes it
(``project_id``, ``decision_id`` in the result); a project's decisions go with it.
"""

import json
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.memory import sqlite as db

FILENAME = "projects.sqlite"
MAX_PROJECTS = 50
MAX_DECISION_CHARS = 600


def default_dir() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "projects"


def default_path() -> Path:
    return default_dir() / FILENAME


@dataclass(frozen=True, slots=True)
class Project:
    id: int
    name: str
    root: str
    created_at: float


@dataclass(frozen=True, slots=True)
class Decision:
    id: int
    project_id: int
    text: str
    sensitivity: str
    decided_at: float


def normal(name: str) -> str:
    return " ".join(name.split()).casefold()


class ProjectStore:
    def __init__(self, path: Path | str | None = None, *, key: Any = None) -> None:
        self.path = Path(path) if path is not None else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = db.connect(self.path, key)
        self._key = key
        with db.transaction(self.conn):
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS projects (id INTEGER PRIMARY KEY, name TEXT NOT NULL,"
                " normal TEXT NOT NULL UNIQUE, root TEXT NOT NULL, created_at REAL NOT NULL)"
            )
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS decisions (id INTEGER PRIMARY KEY,"
                " project_id INTEGER NOT NULL, text TEXT NOT NULL, sensitivity TEXT NOT NULL,"
                " decided_at REAL NOT NULL)"
            )
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )
            self.conn.execute("INSERT OR IGNORE INTO state VALUES ('last_project_id', '0')")
            self.conn.execute(
                "UPDATE state SET value = CAST(max(CAST(value AS INTEGER), "
                "(SELECT coalesce(max(id), 0) FROM projects)) AS TEXT) "
                "WHERE key = 'last_project_id'"
            )

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "ProjectStore":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # ------------------------------------------------------------ projects
    def create(self, name: str, root: str) -> Project:
        with db.transaction(self.conn):
            before = self.conn.execute(
                "SELECT value FROM state WHERE key = 'last_project_id'"
            ).fetchone()
            highest = self.conn.execute("SELECT coalesce(max(id), 0) FROM projects").fetchone()[0]
            number = max(int(before[0]) if before else 0, highest) + 1
            cursor = self.conn.execute(
                "INSERT INTO projects(id, name, normal, root, created_at) VALUES (?, ?, ?, ?, ?)",
                (number, " ".join(name.split()), normal(name), root, time.time()),
            )
            self.conn.execute(
                "INSERT INTO state VALUES ('last_project_id', ?) ON CONFLICT(key) "
                "DO UPDATE SET value = excluded.value",
                (str(number),),
            )
        return self.get(int(cursor.lastrowid))  # type: ignore[return-value]

    def get(self, project_id: int) -> Project | None:
        row = self.conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        return _project(row) if row is not None else None

    def find(self, name: str) -> Project | None:
        row = self.conn.execute(
            "SELECT * FROM projects WHERE normal = ?", (normal(name),)
        ).fetchone()
        return _project(row) if row is not None else None

    def all(self) -> list[Project]:
        return [_project(r) for r in self.conn.execute("SELECT * FROM projects ORDER BY id")]

    def set_active(self, project_id: int | None) -> None:
        with db.transaction(self.conn):
            if project_id is None:
                self.conn.execute("DELETE FROM state WHERE key = 'active'")
            else:
                self.conn.execute(
                    "INSERT INTO state(key, value) VALUES ('active', ?)"
                    " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (str(project_id),),
                )

    def active(self) -> Project | None:
        row = self.conn.execute("SELECT value FROM state WHERE key = 'active'").fetchone()
        if row is None:
            return None
        try:
            return self.get(int(row["value"]))
        except ValueError:
            return None

    # ------------------------------------------------------------ decisions
    def log(self, project_id: int, text: str, sensitivity: str) -> Decision:
        with db.transaction(self.conn):
            cursor = self.conn.execute(
                "INSERT INTO decisions(project_id, text, sensitivity, decided_at)"
                " VALUES (?, ?, ?, ?)",
                (project_id, text, sensitivity, time.time()),
            )
        row = self.conn.execute(
            "SELECT * FROM decisions WHERE id = ?", (int(cursor.lastrowid),)
        ).fetchone()
        return _decision(row)

    def decisions(self, project_id: int, *, since: float | None = None) -> list[Decision]:
        rows = self.conn.execute(
            "SELECT * FROM decisions WHERE project_id = ? AND decided_at >= ?"
            " ORDER BY decided_at DESC, id DESC",
            (project_id, since or 0.0),
        ).fetchall()
        return [_decision(r) for r in rows]

    # ------------------------------------------------------------ forget
    def remove(self, *, projects: Iterable[int] = (), decisions: Iterable[int] = ()) -> int:
        projects = list(projects)
        removed = 0
        with db.transaction(self.conn):
            for decision_id in decisions:
                removed += self.conn.execute(
                    "DELETE FROM decisions WHERE id = ?", (decision_id,)
                ).rowcount
            for project_id in projects:
                removed += self.conn.execute(
                    "DELETE FROM decisions WHERE project_id = ?", (project_id,)
                ).rowcount
                removed += self.conn.execute(
                    "DELETE FROM projects WHERE id = ?", (project_id,)
                ).rowcount
                self.conn.execute(
                    "DELETE FROM state WHERE key = 'active' AND value = ?", (str(project_id),)
                )
        if projects:
            from vesper.memory.facts import open_if_any

            facts = open_if_any(key=self._key)
            if facts is not None:
                with facts:
                    facts.remove_projects(projects)
        return removed


def _project(row: Any) -> Project:
    return Project(row["id"], row["name"], row["root"], row["created_at"])


def _decision(row: Any) -> Decision:
    return Decision(row["id"], row["project_id"], row["text"], row["sensitivity"],
                    row["decided_at"])  # fmt: skip


def store_key() -> Any:
    from vesper.memory import reminders

    return reminders.store_key()


def open_if_any(*, key: Any = None) -> ProjectStore | None:
    path = default_path()
    if not path.is_file():
        return None
    return ProjectStore(path, key=key)


def active_root() -> str | None:
    """The active project's folder, or None (no store, no project set, or it cannot be read)."""
    try:
        store = open_if_any(key=store_key())
        if store is None:
            return None
        with store:
            project = store.active()
        return project.root if project is not None else None
    except Exception:  # noqa: BLE001 - no default is better than a wrong one
        return None


def ids_in(outputs: Iterable[str | None], key: str) -> list[int]:
    """The ``project_id`` or ``decision_id`` values results hold (forget and purge)."""
    found = []
    for output in outputs:
        if not output:
            continue
        try:
            answer = json.loads(output)
        except ValueError:
            continue
        value = answer.get(key) if isinstance(answer, dict) else None
        if isinstance(value, int):
            found.append(value)
    return found
