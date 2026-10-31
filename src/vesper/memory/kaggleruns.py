"""The Kaggle runs vesper started (2026-10-16, feature 1 of the engineer features).

One row per run ``kaggle.run`` started: which notebook (its Kaggle owner and slug, its version),
where it runs (CPU, a GPU, a T4, a P100), its page, when it started, and the last status read.
``core/alarms.KaggleRunAlarm`` reads the runs still going and says when each one ends, once:
``claim_ended`` is one conditional UPDATE, so two open front doors never say the same end twice.

Nothing of the notebook is kept here: its code stays on the owner's disk and on Kaggle. The title
is the notebook's own name. Encrypted with the trace store's key whenever the trace store is,
like the reminders (``memory/reminders.py``); ``vesper forget`` of the request that started a
run removes its row (``run_id`` in that request's result).
"""

import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.memory import sqlite as db

FILENAME = "runs.sqlite"
# Kaggle's own words for a run's state (KernelWorkerStatus), lower-cased.
ACTIVE = ("queued", "running", "new_script", "")
ENDED = ("complete", "error", "cancel_acknowledged", "cancel_requested")


def default_path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "kaggle" / FILENAME


@dataclass(frozen=True, slots=True)
class Run:
    id: int
    owner: str
    slug: str
    version: int | None
    title: str
    source: str  # the file on the owner's disk it was pushed from (its name only)
    accelerator: str  # cpu | gpu | t4 | p100
    url: str
    started_at: float
    status: str  # "" until first read
    status_at: float | None
    ended_at: float | None
    told: str  # the ended status that was said ("" until then)
    nan_told: bool
    failure: str  # Kaggle's failure message, first line only
    trace_id: str

    @property
    def ref(self) -> str:
        return f"{self.owner}/{self.slug}"

    @property
    def active(self) -> bool:
        return self.status in ACTIVE

    def elapsed(self, now: float | None = None) -> float:
        end = self.ended_at if self.ended_at is not None else (now or time.time())
        return max(0.0, end - self.started_at)

    def as_item(self, now: float | None = None) -> dict[str, Any]:
        return {"id": self.id, "run": self.title, "ref": self.ref,
                "status": self.status or "started", "accelerator": self.accelerator,
                "url": self.url, "hours": round(self.elapsed(now) / 3600, 2)}  # fmt: skip


class RunStore:
    def __init__(self, path: Path | str | None = None, *, key: Any = None) -> None:
        self.path = Path(path) if path is not None else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = db.connect(self.path, key)
        with db.transaction(self.conn):
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS runs ("
                " id INTEGER PRIMARY KEY, owner TEXT NOT NULL, slug TEXT NOT NULL,"
                " version INTEGER, title TEXT NOT NULL, source TEXT NOT NULL,"
                " accelerator TEXT NOT NULL, url TEXT NOT NULL, started_at REAL NOT NULL,"
                " status TEXT NOT NULL DEFAULT '', status_at REAL, ended_at REAL,"
                " told TEXT NOT NULL DEFAULT '', nan_told INTEGER NOT NULL DEFAULT 0,"
                " failure TEXT NOT NULL DEFAULT '', trace_id TEXT NOT NULL DEFAULT '')"
            )

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "RunStore":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def add(self, *, owner: str, slug: str, version: int | None, title: str, source: str,
            accelerator: str, url: str, trace_id: str = "") -> int:  # fmt: skip
        with db.transaction(self.conn):
            cursor = self.conn.execute(
                "INSERT INTO runs(owner, slug, version, title, source, accelerator, url,"
                " started_at, trace_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (owner, slug, version, title, source, accelerator, url, time.time(), trace_id),
            )
        return int(cursor.lastrowid)

    def get(self, run_id: int) -> Run | None:
        row = self.conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        return _run(row) if row is not None else None

    def by_trace(self, trace_id: str) -> Run | None:
        """The run a request started (W03: recovery records it once), or None."""
        if not trace_id:
            return None
        row = self.conn.execute(
            "SELECT * FROM runs WHERE trace_id = ? ORDER BY id LIMIT 1", (trace_id,)
        ).fetchone()
        return _run(row) if row is not None else None

    def all(self) -> list[Run]:
        return [_run(r) for r in self.conn.execute("SELECT * FROM runs ORDER BY id").fetchall()]

    def active(self) -> list[Run]:
        rows = self.conn.execute(
            "SELECT * FROM runs WHERE status IN (?, ?, ?, ?) ORDER BY id", ACTIVE
        ).fetchall()
        return [_run(r) for r in rows]

    def latest(self) -> Run | None:
        row = self.conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        return _run(row) if row is not None else None

    def find(self, words: str) -> list[Run]:
        """Runs whose title or slug holds every word of ``words`` (newest first)."""
        wanted = [w for w in words.lower().replace("-", " ").split() if w]
        found = []
        for run in reversed(self.all()):
            haystack = f"{run.title} {run.slug} {run.source}".lower().replace("-", " ")
            if wanted and all(w in haystack for w in wanted):
                found.append(run)
        return found

    def record_status(self, run_id: int, status: str, *, failure: str = "",
                      now: float | None = None) -> None:  # fmt: skip
        now = now or time.time()
        ended = now if status in ENDED else None
        with db.transaction(self.conn):
            self.conn.execute(
                "UPDATE runs SET status = ?, status_at = ?, failure = ?,"
                " ended_at = COALESCE(ended_at, ?) WHERE id = ?",
                (status, now, failure.splitlines()[0][:300] if failure else "", ended, run_id),
            )

    def claim_ended(self, run_id: int, status: str) -> bool:
        """True for the one caller that may say this run ended with ``status``."""
        with db.transaction(self.conn):
            taken = self.conn.execute(
                "UPDATE runs SET told = ? WHERE id = ? AND told != ?", (status, run_id, status)
            ).rowcount
        return taken == 1

    def claim_nan(self, run_id: int) -> bool:
        with db.transaction(self.conn):
            taken = self.conn.execute(
                "UPDATE runs SET nan_told = 1 WHERE id = ? AND nan_told = 0", (run_id,)
            ).rowcount
        return taken == 1

    def remove(self, ids: Iterable[int]) -> int:
        removed = 0
        with db.transaction(self.conn):
            for run_id in ids:
                removed += self.conn.execute("DELETE FROM runs WHERE id = ?", (run_id,)).rowcount
        return removed


def _run(row: Any) -> Run:
    return Run(row["id"], row["owner"], row["slug"], row["version"], row["title"], row["source"],
               row["accelerator"], row["url"], row["started_at"], row["status"], row["status_at"],
               row["ended_at"], row["told"], bool(row["nan_told"]), row["failure"],
               row["trace_id"])  # fmt: skip


def store_key() -> Any:
    from vesper.memory import reminders

    return reminders.store_key()


def open_if_any(*, key: Any = None) -> RunStore | None:
    """The run store when one exists (vesper started a run), else None."""
    path = default_path()
    if not path.is_file():
        return None
    return RunStore(path, key=key)


def run_ids_in(outputs: Iterable[str | None]) -> list[int]:
    """The ``run_id`` values ``kaggle.run`` results hold: forget and purge reach the rows."""
    import json

    found = []
    for output in outputs:
        if not output:
            continue
        try:
            answer = json.loads(output)
        except ValueError:
            continue
        for started in answer.get("started", []) if isinstance(answer, dict) else []:
            if isinstance(started, dict) and isinstance(started.get("run_id"), int):
                found.append(started["run_id"])
    return found
