"""Worker threads for the job queue (plan section 24): two by default, plus one monitor.

The CPU has 8 logical cores; two workers leave headroom for the prompt and the listener. Each
worker claims a job (``JobStore.claim``), runs it through ``run`` (the front door's function:
``run_job`` with that thread's own trace-store connection and journal), and marks it finished.
The monitor thread writes each running job's heartbeat every few seconds with its progress
(read from ``progress.json`` in the job's run folder, when the handler writes one) and turns a
cancel request into the ``should_stop`` answer the sandbox polls.

A worker never touches another thread's connection: the job store opens one per call, and
``run`` opens its own trace store (the Phase 3 shadow-runner lesson).
"""

import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.jobs.queue import Job, JobStore, State

logger = logging.getLogger(__name__)

WORKERS = 2
HEARTBEAT_S = 5.0
IDLE_POLL_S = 1.0


@dataclass(frozen=True, slots=True)
class Finished:
    """What ``run`` returns: the job's end state, its result and why."""

    state: State
    result: dict[str, Any] | None = None
    error: str | None = None


Runner = Callable[[Job, Callable[[], bool]], Finished]


def read_progress(runs_root: Path, run_id: str) -> tuple[float | None, str | None]:
    """A handler's own progress, if it writes ``progress.json`` ({"pct": .., "message": ..})
    into its working folder; the newest attempt wins. Never raises."""
    folder = runs_root / run_id
    try:
        files = sorted(folder.glob("attempt-*/progress.json"), key=lambda p: p.stat().st_mtime)
    except OSError:
        return None, None
    if not files:
        return None, None
    try:
        data = json.loads(files[-1].read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, None
    pct = data.get("pct")
    message = data.get("message")
    return (
        float(pct) if isinstance(pct, int | float) else None,
        str(message)[:200] if message else None,
    )


class WorkerPool:
    """Runs queued jobs in the background of a long-lived process (the prompt, the daemon,
    ``vesper jobs work``)."""

    def __init__(
        self,
        store: JobStore,
        run: Runner,
        *,
        workers: int = WORKERS,
        notify: Callable[[str, str], Any] | None = None,
        progress: Callable[[Job], tuple[float | None, str | None]] | None = None,
        heartbeat_s: float = HEARTBEAT_S,
        idle_poll_s: float = IDLE_POLL_S,
        on_finish: Callable[[Job, Finished], Any] | None = None,
    ) -> None:
        self.store = store
        self._run = run
        self._workers = workers
        self._notify = notify
        self._progress = progress
        self._heartbeat_s = heartbeat_s
        self._idle_poll_s = idle_poll_s
        self._on_finish = on_finish
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._running: dict[str, tuple[Job, threading.Event]] = {}
        self._lock = threading.Lock()
        self.recovered: list[str] = []

    # ------------------------------------------------------------ life
    def start(self) -> "WorkerPool":
        """Recover jobs a dead process left RUNNING, then start the workers and the monitor."""
        self.recovered = self.store.recover()
        for number in range(self._workers):
            thread = threading.Thread(
                target=self._work, name=f"vesper-job-worker-{number + 1}", daemon=True
            )
            thread.start()
            self._threads.append(thread)
        monitor = threading.Thread(target=self._monitor, name="vesper-job-monitor", daemon=True)
        monitor.start()
        self._threads.append(monitor)
        return self

    def stop(self, timeout: float = 5.0) -> None:
        """Stop taking jobs. A job already running keeps its heartbeat until it ends or the
        process exits; a process that exits mid-job leaves it for recovery."""
        self._stop.set()
        for thread in self._threads:
            thread.join(timeout)

    def busy(self) -> bool:
        with self._lock:
            return bool(self._running)

    def wait_for(self, job_id: str, timeout: float | None = None, poll_s: float = 0.2) -> Job:
        """Block until ``job_id`` finishes (the one-shot command waiting on its own job)."""
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            job = self.store.get(job_id)
            if job is None or job.state in {State.DONE, State.FAILED, State.CANCELLED}:
                return job  # type: ignore[return-value]
            if deadline is not None and time.monotonic() > deadline:
                return job
            time.sleep(poll_s)

    def drain(self, timeout: float | None = None) -> None:
        """Block until nothing is pending or running (``vesper jobs work``)."""
        deadline = None if timeout is None else time.monotonic() + timeout
        while self.store.recent(limit=1, active_only=True) or self.busy():
            if deadline is not None and time.monotonic() > deadline:
                return
            time.sleep(0.2)

    # ------------------------------------------------------------ threads
    def _work(self) -> None:
        while not self._stop.is_set():
            try:
                job = self.store.claim()
            except Exception:
                logger.exception("could not claim a job")
                job = None
            if job is None:
                self._stop.wait(self._idle_poll_s)
                continue
            cancel = threading.Event()
            with self._lock:
                self._running[job.id] = (job, cancel)
            try:
                finished = self._run(job, cancel.is_set)
            except Exception as error:  # the worker must survive any job
                logger.exception("job %s raised", job.id)
                finished = Finished(State.FAILED, error=f"{type(error).__name__}: {error}")
            finally:
                with self._lock:
                    self._running.pop(job.id, None)
            try:
                self.store.finish(
                    job.id, finished.state, result=finished.result, error=finished.error
                )
            except Exception:  # a busy store must not end the worker: recovery settles the row
                logger.exception("could not record the end of job %s", job.id)
            self._announce(job, finished)

    def _monitor(self) -> None:
        """Heartbeats every few seconds, and **after ``stop()`` too while a job still runs**: a
        job that stopped beating would look dead after ``STALE_S`` and another process could
        recover and run it a second time (found in the 2026-10-03 review)."""
        while True:
            stopped = self._stop.wait(self._heartbeat_s)
            if stopped and not self.busy():
                return
            self.beat()

    def beat(self) -> None:
        """One heartbeat for every running job, with progress; a cancel request is passed on."""
        with self._lock:
            running = list(self._running.values())
        for job, cancel in running:
            pct, message = self._progress(job) if self._progress else (None, None)
            try:
                if self.store.heartbeat(job.id, pct=pct, msg=message):
                    cancel.set()
            except Exception:
                logger.exception("heartbeat for job %s failed", job.id)

    def _announce(self, job: Job, finished: Finished) -> None:
        if self._on_finish is not None:
            try:
                self._on_finish(job, finished)
            except Exception:
                logger.exception("on_finish for job %s failed", job.id)
        if self._notify is None:
            return
        words = {
            State.DONE: "done",
            State.FAILED: "failed",
            State.CANCELLED: "cancelled",
        }.get(finished.state, str(finished.state))
        try:
            self._notify(
                f"vesper: {job.capability} {words}",
                (finished.error or "open the prompt or run vesper jobs for the result")[:200],
            )
        except Exception:
            logger.exception("notification for job %s failed", job.id)
