"""``vesper jobs`` — long work in the background (plan section 24).

    vesper jobs                 recent jobs: state, progress, capability, trace id
    vesper jobs --watch         the same, refreshed until nothing is running
    vesper jobs cancel 3f2a     stop a job (a waiting one at once, a running one at its next check)
    vesper jobs work            run what is queued (and what a dead process left), then stop

A request whose capability runs longer than its ``async_threshold_ms`` is queued once it is
confirmed. At the prompt it runs in the background and says when it is done; a one-shot command
waits for it in the foreground, showing progress (Ctrl+C stops it). Every job's trace row is
the request's own, written when the job ends (``vesper trace <trace id>``).
"""

import argparse
import sys
import threading
import time
from pathlib import Path
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_FAILED = 1


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "jobs",
        help="long work in the background: list, watch, cancel, or run what is queued",
        description="The job queue: requests that run longer than their capability's "
        "async threshold, with progress, cancelling and recovery after a restart.",
    )
    parser.add_argument("action", nargs="?", choices=("cancel", "work"), help="cancel or work")
    parser.add_argument("job_id", nargs="?", help="a job id (or trace id) or its first characters")
    parser.add_argument("--watch", action="store_true", help="refresh until nothing is running")
    parser.add_argument("--all", action="store_true", help="show more than the last 20")
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.jobs.queue import JobStore

    store = JobStore()
    if args.action == "cancel":
        return _cancel(store, args.job_id)
    if args.action == "work":
        return _work()
    if args.watch:
        try:
            while True:
                _print_jobs(store, limit=200 if args.all else 20)
                if not store.recent(limit=1, active_only=True):
                    return 0
                time.sleep(2.0)
                print()
        except KeyboardInterrupt:
            return 0
    _print_jobs(store, limit=200 if args.all else 20)
    return 0


def _print_jobs(store: Any, *, limit: int) -> None:
    jobs = store.recent(limit=limit)
    if not jobs:
        print("No jobs yet: long work (downloads, clones, indexing) is queued here.")
        return
    print(f"{'job':8}  {'state':9} {'progress':>8}  {'capability':26} {'age':>7}  trace     note")
    now = time.time()
    for job in jobs:
        progress = f"{job.progress_pct:.0f}%" if job.progress_pct is not None else "-"
        note = job.error or job.progress_msg or ""
        print(
            f"{job.id[:8]}  {job.state:9} {progress:>8}  {job.capability:26} "
            f"{_age(now - job.created_at):>7}  {job.trace_id[:8]}  {note[:60]}"
        )


def _cancel(store: Any, prefix: str | None) -> int:
    from vesper.jobs.queue import State

    if not prefix:
        print("Usage: vesper jobs cancel <job id>")
        return 2
    try:
        job = store.find(prefix)
    except ValueError as error:
        print(error)
        return 2
    if job is None:
        print(f"No job starts with {prefix}.")
        return 1
    state = store.cancel(job.id)
    if state is State.CANCELLED:
        print(f"Cancelled {job.id[:8]} ({job.capability}): it had not started.")
    elif state is State.RUNNING:
        print(f"Asked {job.id[:8]} ({job.capability}) to stop; it stops at its next check.")
    else:
        print(f"{job.id[:8]} had already ended ({state}).")
    return 0


def _work() -> int:
    """Run what is queued, including what a process that died left RUNNING, then stop."""
    from vesper.cli.session import SessionError, open_session

    try:
        with open_session("cli") as session:
            pool = start_pool(session, announce=True)
            try:
                if pool.recovered:
                    print(f"Recovered {len(pool.recovered)} job(s) a stopped process left.")
                pool.drain()
            except KeyboardInterrupt:
                print("\nStopped taking jobs; what was running is picked up next time.")
            finally:
                pool.stop()
    except SessionError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    return 0


# ------------------------------------------------------------------ running a job
def make_runner(session: Any) -> Any:
    """What a worker thread calls for a job: ``run_job`` with that thread's own trace-store
    connection, undo journal and HTTP client (none of them may cross threads safely)."""
    from vesper.jobs.queue import State
    from vesper.jobs.workers import Finished

    def run(job: Any, should_stop: Any) -> Any:
        from vesper.core.orchestrator import run_job
        from vesper.safety.undo import UndoJournal

        store = session.store.another()
        journal = UndoJournal(session.journal.directory)
        client = None
        try:
            models, client = _models(session, store)
            outcome = run_job(
                job, registry=session.registry, executor=session.executor,
                writer=session.writer, models=models, journal=journal, should_stop=should_stop,
            )  # fmt: skip
        finally:
            if client is not None:
                client.close()
            journal.close()
            store.close()
        state = {"executed": State.DONE, "recovered": State.DONE, "cancelled": State.CANCELLED}.get(
            outcome.status, State.FAILED
        )
        execution = outcome.execution
        result = {
            "trace_id": outcome.trace_id,
            "status": outcome.status,
            "result": dict(execution.result or {}) if execution is not None else None,
        }
        return Finished(state, result, None if state is State.DONE else outcome.reason)

    return run


def _models(session: Any, store: Any) -> tuple[Any, Any]:
    """A model runtime for MODEL steps, on this thread's store; (None, None) without keys."""
    if session.vault is None:
        return None, None
    from vesper.cli import ask as ask_cli
    from vesper.core.cascade import TraceBreaker
    from vesper.core.governor import Governor
    from vesper.core.model_registry import ladder
    from vesper.core.model_runtime import ModelRuntime

    client = ask_cli.http_client_factory()
    runtime = ModelRuntime(
        ladder=ladder(), vault=session.vault, gate=session.gate, client=client,
        governor=Governor(store.spend_since), breaker=TraceBreaker(store.recent_provider_attempts),
    )  # fmt: skip
    return runtime, client


def _progress(session: Any) -> Any:
    from vesper.core.paths import data_dir
    from vesper.jobs.workers import read_progress

    root = Path(session.executor.runs_root or data_dir() / "runs")
    return lambda job: read_progress(root, f"{job.id}-{job.attempts}")


def start_pool(session: Any, *, announce: bool = False, notify: Any = None) -> Any:
    """Background workers for a long-lived session (the prompt, ``vesper jobs work``)."""
    from vesper.core.notify import toast
    from vesper.jobs.workers import WorkerPool

    def on_finish(job: Any, finished: Any) -> None:
        if announce:
            trace = (finished.result or {}).get("trace_id", job.trace_id)
            print(
                f"\n[job {job.id[:8]} {job.capability}: {finished.state.lower()}"
                + (f" - {finished.error}" if finished.error else "")
                + f"; vesper trace {trace[:8]}]",
                flush=True,
            )

    return WorkerPool(
        session.jobs, make_runner(session), notify=notify or toast,
        progress=_progress(session), on_finish=on_finish,
    ).start()  # fmt: skip


def run_in_foreground(session: Any, job: Any) -> Any:
    """A one-shot command waits for its own job, printing progress; Ctrl+C stops it.

    Only this job is claimed (never another queued one). Returns the finished job.
    """
    from vesper.jobs.queue import State

    store = session.jobs
    claimed = store.claim(job_id=job.id)
    if claimed is None:  # someone else took it (the prompt's workers): just wait
        return _wait(store, job.id)
    cancel = threading.Event()
    box: dict[str, Any] = {}
    run = make_runner(session)

    def work() -> None:
        try:
            box["finished"] = run(claimed, cancel.is_set)
        except Exception as error:  # the command must report, not crash
            from vesper.jobs.workers import Finished

            box["finished"] = Finished(State.FAILED, error=f"{type(error).__name__}: {error}")

    thread = threading.Thread(target=work, name="vesper-foreground-job", daemon=True)
    thread.start()
    progress = _progress(session)
    shown = ""
    try:
        while thread.is_alive():
            thread.join(1.0)
            pct, message = progress(claimed)
            if store.heartbeat(claimed.id, pct=pct, msg=message):
                cancel.set()
            line = (f"{pct:.0f}% " if pct is not None else "") + (message or "working...")
            if line != shown:
                print(f"  {line}", file=sys.stderr, flush=True)
                shown = line
    except KeyboardInterrupt:
        print("  stopping...", file=sys.stderr, flush=True)
        cancel.set()
        thread.join()
    finished = box["finished"]
    store.finish(claimed.id, finished.state, result=finished.result, error=finished.error)
    return store.get(claimed.id)


def _wait(store: Any, job_id: str) -> Any:
    from vesper.jobs.queue import FINISHED

    while True:
        job = store.get(job_id)
        if job is None or job.state in FINISHED:
            return job
        time.sleep(0.5)


def _age(seconds: float) -> str:
    if seconds < 90:
        return f"{seconds:.0f}s"
    if seconds < 5400:
        return f"{seconds / 60:.0f}m"
    if seconds < 172800:
        return f"{seconds / 3600:.0f}h"
    return f"{seconds / 86400:.0f}d"
