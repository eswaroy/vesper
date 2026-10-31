"""The job queue (plan section 24): long work that must not block the person.

A request whose capability runs longer than its ``async_threshold_ms`` (a download, a clone,
indexing) is decided, confirmed and then **queued** instead of run in the foreground. The
queue is SQLite, in ``data/jobs/jobs.sqlite``: its own store, like the undo journal, so a
worker thread and the prompt never share a connection.

States: ``PENDING`` -> ``RUNNING`` -> ``DONE`` | ``FAILED`` | ``CANCELLED``. A worker claims
the next job atomically (one ``UPDATE ... WHERE state = 'PENDING'``), so two processes (the
prompt and ``vesper jobs work``) never run the same job. While a job runs its worker writes a
heartbeat; on start, a RUNNING job whose heartbeat is older than ``STALE_S`` and whose owning
process has died goes back to PENDING (**restart recovery**), at most ``MAX_ATTEMPTS``
times. Cancelling a PENDING job ends it at once; a RUNNING one is asked to stop, and its
sandboxed process tree is killed at the next check.

**Tracing is the request's own**: the job holds the request's trace record as it stood when
the person confirmed it (``record_json``), and the worker completes it (execution, outcome,
latency including ``13_queue_wait``) and writes it through the same trace writer. Until the job
ends there is no trace row; ``vesper jobs`` shows the trace id it will have.

What the job row holds, in plaintext: the capability, its parameters and the record (the
request's words among them). So **only NORMAL requests are queued** (``queueable``); anything
more sensitive runs in the foreground, where nothing is written outside the encrypted trace
store. Finished jobs are pruned after ``KEEP_DAYS``.
"""

import json
import os
import sqlite3
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from vesper.core.paths import data_dir

STALE_S = 30.0  # look for a dead worker after this silence; a live process is never reclaimed
MAX_ATTEMPTS = 3  # a job interrupted this often fails instead of starting again
KEEP_DAYS = 30
DEFAULT_ASYNC_THRESHOLD_MS = 30_000  # above every capability measured so far (max p95 16.7 s)

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS jobs ("
    " id TEXT PRIMARY KEY,"
    " trace_id TEXT NOT NULL,"
    " created_at REAL NOT NULL,"
    " started_at REAL,"
    " finished_at REAL,"
    " heartbeat_at REAL,"
    " state TEXT NOT NULL CHECK (state IN"
    "   ('PENDING', 'RUNNING', 'DONE', 'FAILED', 'CANCELLED')),"
    " capability TEXT NOT NULL,"
    " version TEXT NOT NULL,"
    " params_json TEXT NOT NULL,"
    " plan_json TEXT,"  # what else the run needs: where to copy the result
    " record_json TEXT NOT NULL,"  # the request's trace record at confirmation
    " progress_pct REAL,"
    " progress_msg TEXT,"
    " result_json TEXT,"
    " error TEXT,"
    " priority INTEGER NOT NULL DEFAULT 5,"
    " attempts INTEGER NOT NULL DEFAULT 0,"
    " cancel_requested INTEGER NOT NULL DEFAULT 0,"
    " owner TEXT)",  # PID:creation-time of the worker; legacy rows have pid@host
    "CREATE INDEX IF NOT EXISTS idx_jobs_state ON jobs(state, priority, created_at)",
)


class State(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    DONE = "DONE"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


FINISHED = frozenset({State.DONE, State.FAILED, State.CANCELLED})


@dataclass(frozen=True, slots=True)
class Job:
    id: str
    trace_id: str
    created_at: float
    state: State
    capability: str
    version: str
    params: dict[str, Any]
    plan: dict[str, Any]
    record: dict[str, Any]
    started_at: float | None = None
    finished_at: float | None = None
    heartbeat_at: float | None = None
    progress_pct: float | None = None
    progress_msg: str | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    priority: int = 5
    attempts: int = 0
    cancel_requested: bool = False

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "Job":
        return cls(
            id=row["id"],
            trace_id=row["trace_id"],
            created_at=row["created_at"],
            state=State(row["state"]),
            capability=row["capability"],
            version=row["version"],
            params=json.loads(row["params_json"]),
            plan=json.loads(row["plan_json"] or "{}"),
            record=json.loads(row["record_json"]),
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            heartbeat_at=row["heartbeat_at"],
            progress_pct=row["progress_pct"],
            progress_msg=row["progress_msg"],
            result=json.loads(row["result_json"]) if row["result_json"] else None,
            error=row["error"],
            priority=row["priority"],
            attempts=row["attempts"],
            cancel_requested=bool(row["cancel_requested"]),
        )


def default_jobs_dir() -> Path:
    return data_dir() / "jobs"


def async_threshold_ms(spec: Any) -> int:
    declared = getattr(spec, "async_threshold_ms", None)
    return int(declared) if declared is not None else DEFAULT_ASYNC_THRESHOLD_MS


def runs_as_job(spec: Any) -> bool:
    """Queue it when its measured p95 is above its threshold (plan section 24)."""
    p95 = getattr(getattr(spec, "cost_model", None), "latency_ms_p95", None)
    return p95 is not None and p95 > async_threshold_ms(spec)


def queueable(spec: Any, sensitivity: str, action_plan: Any = None) -> str | None:
    """None when the request may wait in the queue; otherwise why it runs in the foreground.

    An ACTION may be queued only when its confirmed plan can be written to the job row and
    rebuilt exactly (``plan.as_job()`` and the handler's ``from_job``): the worker must apply the
    plan the person saw, through its own undo journal, never a plan made later (``gh.clone``).
    """
    if str(sensitivity) != "NORMAL":
        return "a job's row is plaintext, so only NORMAL requests are queued"
    writable = callable(getattr(action_plan, "as_job", None))
    if str(spec.capability_class) == "ACTION" and not writable:
        return "this ACTION's plan cannot be written to a job, so it runs at once"
    return None


class JobStore:
    """The queue. Every call opens its own connection: safe from any thread or process."""

    def __init__(
        self, directory: Path | str | None = None, *, clock: Callable[[], float] = time.time
    ) -> None:
        self.directory = Path(directory) if directory is not None else default_jobs_dir()
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / "jobs.sqlite"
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

    # ------------------------------------------------------------ submitting
    def submit(
        self,
        *,
        capability: str,
        version: str,
        params: dict[str, Any],
        record: dict[str, Any],
        plan: dict[str, Any] | None = None,
        priority: int = 5,
    ) -> Job:
        job_id = uuid.uuid4().hex
        now = self._clock()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO jobs (id, trace_id, created_at, state, capability, version, "
                "params_json, plan_json, record_json, priority) VALUES (?, ?, ?, 'PENDING', "
                "?, ?, ?, ?, ?, ?)",
                (
                    job_id, record["id"], now, capability, version,
                    json.dumps(params, default=str), json.dumps(plan or {}, default=str),
                    json.dumps(record, default=str), priority,
                ),
            )  # fmt: skip
        return self.get(job_id)  # type: ignore[return-value]

    # ------------------------------------------------------------ reading
    def get(self, job_id: str) -> Job | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return Job.from_row(row) if row else None

    def find(self, prefix: str) -> Job | None:
        """A job by the first characters of its id (or of its trace id)."""
        prefix = prefix.strip().lower()
        if len(prefix) < 4:
            raise ValueError("a job id is at least 4 characters")
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs WHERE id LIKE ? OR trace_id LIKE ? LIMIT 2",
                (prefix + "%", prefix + "%"),
            ).fetchall()
        if len(rows) > 1:
            raise ValueError(f"more than one job starts with {prefix}; use more characters")
        return Job.from_row(rows[0]) if rows else None

    def active_traces(self) -> set[str]:
        """The trace ids of requests waiting in the queue or running: W03 leaves a stopped
        attempt of theirs to their own retry (``run_job`` reads it back first)."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT trace_id FROM jobs WHERE state IN ('PENDING', 'RUNNING')"
            ).fetchall()
        return {row["trace_id"] for row in rows}

    def recent(self, *, limit: int = 20, active_only: bool = False) -> list[Job]:
        where = "WHERE state IN ('PENDING', 'RUNNING') " if active_only else ""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM jobs {where}ORDER BY created_at DESC LIMIT ?",  # noqa: S608 - fixed fragment
                (limit,),
            ).fetchall()
        return [Job.from_row(row) for row in rows]

    # ------------------------------------------------------------ the worker's side
    def claim(self, owner: str | None = None, *, job_id: str | None = None) -> Job | None:
        """The next PENDING job (or ``job_id``, if still PENDING), now RUNNING and owned by the
        caller; None when there is nothing to take."""
        owner = owner or _owner()
        now = self._clock()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT id FROM jobs WHERE state = 'PENDING' AND cancel_requested = 0 "
                "AND (? IS NULL OR id = ?) ORDER BY priority, created_at LIMIT 1",
                (job_id, job_id),
            ).fetchone()
            if row is None:
                conn.execute("COMMIT")
                return None
            conn.execute(
                "UPDATE jobs SET state = 'RUNNING', started_at = ?, heartbeat_at = ?, "
                "attempts = attempts + 1, owner = ? WHERE id = ? AND state = 'PENDING'",
                (now, now, owner, row["id"]),
            )
            conn.execute("COMMIT")
        return self.get(row["id"])

    def heartbeat(self, job_id: str, *, pct: float | None = None, msg: str | None = None) -> bool:
        """Still alive, with progress when known. Returns True when cancelling was asked."""
        with self._connect() as conn:
            conn.execute(
                "UPDATE jobs SET heartbeat_at = ?, progress_pct = coalesce(?, progress_pct), "
                "progress_msg = coalesce(?, progress_msg) WHERE id = ? AND state = 'RUNNING'",
                (self._clock(), pct, msg, job_id),
            )
            row = conn.execute(
                "SELECT cancel_requested FROM jobs WHERE id = ?", (job_id,)
            ).fetchone()
        return bool(row and row["cancel_requested"])

    def finish(
        self,
        job_id: str,
        state: State,
        *,
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> None:
        if state not in FINISHED:
            raise ValueError(f"{state} is not a finished state")
        with self._connect() as conn:
            conn.execute(
                "UPDATE jobs SET state = ?, finished_at = ?, result_json = ?, error = ?, "
                "progress_pct = CASE WHEN ? = 'DONE' THEN 100 ELSE progress_pct END "
                "WHERE id = ? AND state IN ('PENDING', 'RUNNING')",
                (
                    str(state), self._clock(), json.dumps(result, default=str) if result else None,
                    error, str(state), job_id,
                ),
            )  # fmt: skip

    def cancel(self, job_id: str) -> State | None:
        """Cancel: a PENDING job ends now; a RUNNING one is asked to stop. The state after."""
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT state FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if row is None:
                conn.execute("COMMIT")
                return None
            state = State(row["state"])
            if state is State.PENDING:
                conn.execute(
                    "UPDATE jobs SET state = 'CANCELLED', cancel_requested = 1, finished_at = ? "
                    "WHERE id = ?",
                    (self._clock(), job_id),
                )
                state = State.CANCELLED
            elif state is State.RUNNING:
                conn.execute("UPDATE jobs SET cancel_requested = 1 WHERE id = ?", (job_id,))
            conn.execute("COMMIT")
        return state

    def recover(self) -> list[str]:
        """RUNNING jobs whose worker died go back to PENDING (or fail after MAX_ATTEMPTS)."""
        stale = self._clock() - STALE_S
        recovered: list[str] = []
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute(
                "SELECT id, attempts, cancel_requested, owner FROM jobs WHERE state = 'RUNNING' "
                "AND coalesce(heartbeat_at, started_at, 0) < ?",
                (stale,),
            ).fetchall()
            for row in rows:
                if _owner_alive(row["owner"]):
                    continue  # sleep/wake or a stalled heartbeat is not proof of worker death
                if row["cancel_requested"]:
                    conn.execute(
                        "UPDATE jobs SET state = 'CANCELLED', finished_at = ? WHERE id = ?",
                        (self._clock(), row["id"]),
                    )
                elif row["attempts"] >= MAX_ATTEMPTS:
                    conn.execute(
                        "UPDATE jobs SET state = 'FAILED', finished_at = ?, error = ? WHERE id = ?",
                        (self._clock(), f"interrupted {row['attempts']} times", row["id"]),
                    )
                else:
                    conn.execute(
                        "UPDATE jobs SET state = 'PENDING', owner = NULL WHERE id = ?",
                        (row["id"],),
                    )
                recovered.append(row["id"])
            conn.execute("COMMIT")
        return recovered

    def prune(self, days: int = KEEP_DAYS) -> int:
        cutoff = self._clock() - days * 86400
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM jobs WHERE state IN ('DONE', 'FAILED', 'CANCELLED') "
                "AND finished_at < ?",
                (cutoff,),
            )
        return cursor.rowcount

    def remove_traces(self, trace_ids: list[str]) -> int:
        """Transitive forget: remove every queued/finished copy of these requests."""
        if not trace_ids:
            return 0
        marks = ", ".join("?" for _ in trace_ids)
        with self._connect() as conn:
            cursor = conn.execute(
                f"DELETE FROM jobs WHERE trace_id IN ({marks})",  # noqa: S608 - placeholders
                tuple(trace_ids),
            )
        return cursor.rowcount


def _owner() -> str:
    from vesper.safety.operations import HOLDER

    return HOLDER  # PID plus creation time: PID reuse cannot revive a dead worker


def _owner_alive(owner: str | None) -> bool:
    from vesper.safety import operations

    if not owner:
        return False
    if ":" in owner:
        return operations.running(owner)
    # Legacy queues used pid@host, without a process creation time. Be conservative if that
    # PID is still live; future claims automatically use the stronger identity above.
    pid, _, host = owner.partition("@")
    if not pid.isdecimal() or not host:
        return False
    if host != os.environ.get("COMPUTERNAME", "local"):
        return True  # ownership elsewhere is not disproved by this machine
    return operations._started_at(int(pid)) is not None  # noqa: SLF001 - legacy identity migration
