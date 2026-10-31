"""The job queue: claimed once, recovered after a crash, cancellable, traced as the request."""

import json
import shutil
import threading
import time
from pathlib import Path

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.capabilities.spec import CapabilitySpec, SpecError
from vesper.cli.main import main
from vesper.core import orchestrator
from vesper.core.executor import Executor
from vesper.core.orchestrator import run_job, run_request
from vesper.jobs import queue as jobs_queue
from vesper.jobs.queue import JobStore, State, queueable, runs_as_job
from vesper.jobs.workers import Finished, WorkerPool, read_progress
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate

FIXTURES = Path(__file__).parent / "fixtures"


class Clock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


def record(trace_id="t" * 32):
    return {"id": trace_id, "entry_point": "cli", "raw_text": "long work"}


def submit(store, **extra):
    return store.submit(
        capability=extra.pop("capability", "pdf.extract_text"), version="1.0.0",
        params={"source_path": "C:/x.pdf"}, record=extra.pop("record", record()), **extra,
    )  # fmt: skip


# ------------------------------------------------------------------ the store
def test_a_job_is_claimed_once_and_finished(tmp_path):
    store = JobStore(tmp_path)
    job = submit(store)
    assert job.state is State.PENDING and job.trace_id == "t" * 32
    claimed = store.claim()
    assert claimed.id == job.id and claimed.state is State.RUNNING and claimed.attempts == 1
    assert store.claim() is None  # nothing else to take: never the same job twice
    store.finish(job.id, State.DONE, result={"ok": True})
    done = store.get(job.id)
    assert done.state is State.DONE and done.progress_pct == 100 and done.result == {"ok": True}


def test_two_threads_never_claim_the_same_job(tmp_path):
    store = JobStore(tmp_path)
    for _ in range(20):
        submit(store)
    claimed: list[str] = []
    lock = threading.Lock()

    def take():
        while (job := JobStore(tmp_path).claim()) is not None:
            with lock:
                claimed.append(job.id)

    threads = [threading.Thread(target=take) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(claimed) == 20 and len(set(claimed)) == 20


def test_a_one_shot_claims_only_its_own_job(tmp_path):
    store = JobStore(tmp_path)
    first, second = submit(store), submit(store)
    assert store.claim(job_id=second.id).id == second.id
    assert store.get(first.id).state is State.PENDING


def test_cancel_ends_a_waiting_job_and_asks_a_running_one(tmp_path):
    store = JobStore(tmp_path)
    waiting, running = submit(store), submit(store)
    store.claim(job_id=running.id)
    assert store.cancel(waiting.id) is State.CANCELLED
    assert store.cancel(running.id) is State.RUNNING
    assert store.heartbeat(running.id) is True  # the worker hears it at its next beat
    assert store.claim() is None  # a cancelled job is never started


def test_restart_recovery(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_queue, "_owner_alive", lambda owner: False)
    clock = Clock()
    store = JobStore(tmp_path, clock=clock)
    job = submit(store)
    store.claim()
    clock.now += jobs_queue.STALE_S - 1
    assert store.recover() == []  # still beating recently
    clock.now += 5
    assert store.recover() == [job.id]
    assert store.get(job.id).state is State.PENDING
    for _ in range(jobs_queue.MAX_ATTEMPTS - 1):  # interrupted again and again
        store.claim()
        clock.now += jobs_queue.STALE_S + 1
        store.recover()
    failed = store.get(job.id)
    assert failed.state is State.FAILED and "interrupted" in failed.error


def test_a_cancelled_job_whose_worker_died_ends_cancelled(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_queue, "_owner_alive", lambda owner: False)
    clock = Clock()
    store = JobStore(tmp_path, clock=clock)
    job = submit(store)
    store.claim()
    store.cancel(job.id)
    clock.now += jobs_queue.STALE_S + 1
    store.recover()
    assert store.get(job.id).state is State.CANCELLED


def test_sleep_wake_never_reclaims_a_stale_job_from_a_live_worker(tmp_path):
    clock = Clock()
    store = JobStore(tmp_path, clock=clock)
    job = submit(store)
    store.claim()
    clock.now += jobs_queue.STALE_S + 3600

    assert store.recover() == []
    assert store.get(job.id).state is State.RUNNING
    assert store.claim() is None
    store.heartbeat(job.id)  # the original worker resumes and can finish its one attempt
    store.finish(job.id, State.DONE)
    assert store.get(job.id).attempts == 1


def test_prune_keeps_what_is_active(tmp_path):
    clock = Clock()
    store = JobStore(tmp_path, clock=clock)
    old, active = submit(store), submit(store)
    store.claim(job_id=old.id)
    store.finish(old.id, State.DONE)
    clock.now += (jobs_queue.KEEP_DAYS + 1) * 86400
    assert store.prune() == 1
    assert store.get(old.id) is None and store.get(active.id) is not None


def test_forgetting_a_request_removes_its_queued_copy(tmp_path):
    store = JobStore(tmp_path)
    removed = submit(store, record=record("a" * 32))
    kept = submit(store, record=record("b" * 32))

    assert store.remove_traces([removed.trace_id]) == 1
    assert store.get(removed.id) is None and store.get(kept.id) is not None


# ------------------------------------------------------------------ what queues
class Spec:
    def __init__(self, p95, threshold=None, klass="TOOL"):
        self.cost_model = type("CM", (), {"latency_ms_p95": p95})()
        self.async_threshold_ms = threshold
        self.capability_class = klass


def test_what_runs_as_a_job():
    assert not runs_as_job(Spec(16_700))  # every capability today stays in the foreground
    assert runs_as_job(Spec(120_000))
    assert runs_as_job(Spec(500, threshold=100))
    assert queueable(Spec(1), "NORMAL") is None
    assert "plaintext" in queueable(Spec(1), "HIGH")
    assert "ACTION" in queueable(Spec(1, klass="ACTION"), "NORMAL")


def minimal_spec(**extra):
    """A real spec file (text.diff_and_merge) with one field changed."""
    import yaml

    from vesper.capabilities.loader import default_specs_root

    path = default_specs_root() / "tools" / "text_diff_and_merge.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8")) | extra


def test_the_spec_field_is_validated():
    assert CapabilitySpec.from_mapping(minimal_spec(async_threshold_ms=0)).async_threshold_ms == 0
    with pytest.raises(SpecError, match="async_threshold_ms"):
        CapabilitySpec.from_mapping(minimal_spec(async_threshold_ms=-5))
    with pytest.raises(SpecError, match="async_threshold_ms"):
        CapabilitySpec.from_mapping(minimal_spec(async_threshold_ms="soon"))


# ------------------------------------------------------------------ the pool
def test_the_pool_runs_announces_and_survives_a_raising_job(tmp_path):
    store = JobStore(tmp_path)
    good, bad = submit(store, capability="good"), submit(store, capability="bad")
    told, finished = [], []

    def run(job, should_stop):
        if job.capability == "bad":
            raise RuntimeError("broken handler")
        return Finished(State.DONE, {"n": 1})

    pool = WorkerPool(
        store,
        run,
        notify=lambda title, message: told.append(title),
        on_finish=lambda job, done: finished.append(job.id),
        idle_poll_s=0.05,
    )
    pool.start()
    try:
        pool.drain(timeout=10)
    finally:
        pool.stop()
    assert store.get(good.id).state is State.DONE
    broken = store.get(bad.id)
    assert broken.state is State.FAILED and "broken handler" in broken.error
    assert sorted(finished) == sorted([good.id, bad.id]) and len(told) == 2


def test_cancelling_a_running_job_reaches_its_should_stop(tmp_path):
    store = JobStore(tmp_path)
    job = submit(store)
    started = threading.Event()

    def run(job, should_stop):
        started.set()
        deadline = time.monotonic() + 10
        while not should_stop() and time.monotonic() < deadline:
            time.sleep(0.02)
        return Finished(State.CANCELLED if should_stop() else State.DONE)

    pool = WorkerPool(store, run, heartbeat_s=0.05, idle_poll_s=0.05).start()
    try:
        assert started.wait(5)
        store.cancel(job.id)
        assert pool.wait_for(job.id, timeout=10).state is State.CANCELLED
    finally:
        pool.stop()


def test_a_running_job_keeps_its_heartbeat_after_the_pool_stops(tmp_path):
    """Found in the 2026-10-03 review: stop() ended the heartbeats, so a long job still running
    looked dead after STALE_S and another process could recover it and run it twice."""
    store = JobStore(tmp_path)
    job = submit(store)
    started, release = threading.Event(), threading.Event()

    def run(job, should_stop):
        started.set()
        release.wait(5)
        return Finished(State.DONE)

    pool = WorkerPool(store, run, heartbeat_s=0.05, idle_poll_s=0.05).start()
    assert started.wait(5)
    pool.stop(timeout=0.1)  # stop taking jobs; this one is still running
    first = store.get(job.id).heartbeat_at
    time.sleep(0.3)
    assert store.get(job.id).heartbeat_at > first  # still beating: never recoverable as dead
    release.set()
    assert pool.wait_for(job.id, timeout=5).state is State.DONE


def test_a_store_that_cannot_record_the_end_does_not_kill_the_worker(tmp_path, monkeypatch):
    store = JobStore(tmp_path)
    first, second = submit(store, capability="first"), submit(store, capability="second")
    real_finish = store.finish
    calls = []

    def flaky(job_id, state, **kwargs):
        calls.append(job_id)
        if len(calls) == 1:
            raise RuntimeError("database is locked")
        return real_finish(job_id, state, **kwargs)

    monkeypatch.setattr(store, "finish", flaky)
    pool = WorkerPool(store, lambda job, stop: Finished(State.DONE), workers=1,
                      idle_poll_s=0.05).start()  # fmt: skip
    try:
        deadline = time.monotonic() + 5
        while len(calls) < 2 and time.monotonic() < deadline:
            time.sleep(0.02)
    finally:
        pool.stop()
    assert len(calls) == 2  # the one worker lived on and finished the second job
    assert {store.get(first.id).state, store.get(second.id).state} >= {State.DONE}


def test_progress_is_read_from_the_handlers_own_file(tmp_path):
    attempt = tmp_path / "job-1" / "attempt-1"
    attempt.mkdir(parents=True)
    assert read_progress(tmp_path, "job-1") == (None, None)
    (attempt / "progress.json").write_text(json.dumps({"pct": 42, "message": "half"}))
    assert read_progress(tmp_path, "job-1") == (42.0, "half")
    (attempt / "progress.json").write_text("{not json")
    assert read_progress(tmp_path, "job-1") == (None, None)  # never raises


# ------------------------------------------------------------------ the request path
@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def traces(tmp_path):
    with (
        TraceWriter(tmp_path / "traces.sqlite", redactor=Redactor()) as writer,
        TraceStore(writer.db_path) as store,
    ):
        yield writer, store


def queued_request(registry, traces, tmp_path, jobs, text="extract the text from report.pdf"):
    shutil.copy(FIXTURES / "three_page.pdf", tmp_path / "report.pdf")
    writer, store = traces
    return run_request(
        text, registry=registry, embedder=RealisticEmbedder(),
        executor=Executor(runs_root=tmp_path / "runs"), writer=writer, store=store,
        gate=EgressGate(Redactor()), cwd=tmp_path, jobs=jobs,
    )  # fmt: skip


def test_long_work_is_queued_and_traced_as_the_request(registry, traces, tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrator, "runs_as_job", lambda spec: spec.id == "pdf.extract_text")
    jobs = JobStore(tmp_path / "jobs")
    outcome = queued_request(registry, traces, tmp_path, jobs)
    assert outcome.status == "queued" and outcome.execution is None
    writer, store = traces
    writer.flush()
    assert store.get(outcome.trace_id) is None  # the row waits for the job to end
    job = jobs.claim()
    assert job.trace_id == outcome.trace_id
    done = run_job(job, registry=registry, executor=Executor(runs_root=tmp_path / "runs"),
                   writer=writer)  # fmt: skip
    assert done.status == "executed", done.reason
    writer.flush()
    row = store.get(outcome.trace_id)
    assert row["outcome"] == "executed" and row["executed"].startswith("pdf.extract_text@")
    assert row["raw_text"] == "extract the text from report.pdf"
    assert row["decision_detail"]["verdict"] == "dispatch"
    assert row["plan_json"]["job"]["id"] == job.id
    assert "13_queue_wait" in row["latency_by_stage"]
    assert row["side_effect_detail"]["gate"]["answer"] == "not_asked"
    assert len(store.children(outcome.trace_id)) == 1  # the attempt, as in the foreground
    assert (tmp_path / "runs" / f"{job.id}-1").is_dir()  # the job's own run folder


def test_a_cancelled_job_is_a_designed_outcome(registry, traces, tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrator, "runs_as_job", lambda spec: spec.id == "pdf.extract_text")
    jobs = JobStore(tmp_path / "jobs")
    outcome = queued_request(registry, traces, tmp_path, jobs)
    writer, store = traces
    done = run_job(jobs.claim(), registry=registry, executor=Executor(runs_root=tmp_path / "r"),
                   writer=writer, should_stop=lambda: True)  # fmt: skip
    writer.flush()
    row = store.get(outcome.trace_id)
    assert done.status == "cancelled" and row["outcome"] == "cancelled" and row["error"] is None


def test_a_job_whose_trace_committed_before_worker_death_never_runs_twice(
    registry, traces, tmp_path, monkeypatch
):
    monkeypatch.setattr(orchestrator, "runs_as_job", lambda spec: spec.id == "pdf.extract_text")
    jobs = JobStore(tmp_path / "jobs")
    queued_request(registry, traces, tmp_path, jobs)
    job = jobs.claim()
    writer, store = traces
    first = run_job(
        job, registry=registry, executor=Executor(runs_root=tmp_path / "runs"), writer=writer
    )
    assert first.status == "executed"
    assert writer.durable(job.trace_id)

    def never(*args, **kwargs):
        raise AssertionError("a committed job must not execute again")

    monkeypatch.setattr(Executor, "execute", never)
    repeated = run_job(job, registry=registry, executor=Executor(), writer=writer)
    assert repeated.status == "executed"
    assert len(store.children(job.trace_id)) == 1


def test_the_worker_reports_a_recovered_job_as_done(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from vesper.cli.jobs import make_runner
    from vesper.core.orchestrator import JobRun

    monkeypatch.setattr(
        orchestrator, "run_job", lambda *a, **kw: JobRun("recovered", "t1", None, None)
    )
    session = SimpleNamespace(
        store=SimpleNamespace(another=lambda: SimpleNamespace(close=lambda: None)),
        journal=SimpleNamespace(directory=tmp_path / "undo"),
        vault=None,
        registry=None,
        executor=None,
        writer=None,
    )
    done = make_runner(session)(SimpleNamespace(), lambda: False)
    assert done.state is State.DONE
    assert done.result["status"] == "recovered"


def test_a_capability_that_changed_since_queued_is_not_run(registry, traces, tmp_path):
    jobs = JobStore(tmp_path / "jobs")
    job = submit(jobs, record=record("a" * 32))
    jobs.claim()
    writer, store = traces
    stale = jobs.get(job.id)
    object.__setattr__(stale, "version", "0.0.1")
    done = run_job(stale, registry=registry, executor=Executor(runs_root=tmp_path / "r"),
                   writer=writer)  # fmt: skip
    writer.flush()
    assert done.status == "failed" and "changed" in store.get("a" * 32)["error"]


def test_without_a_queue_nothing_changes(registry, traces, tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrator, "runs_as_job", lambda spec: True)
    outcome = queued_request(registry, traces, tmp_path, jobs=None)
    assert outcome.status == "executed"


# ------------------------------------------------------------------ the command
def test_vesper_jobs_lists_and_cancels(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    store = JobStore()
    job = submit(store)
    assert main(["jobs"]) == 0
    assert job.id[:8] in capsys.readouterr().out
    assert main(["jobs", "cancel", job.id[:8]]) == 0
    assert "had not started" in capsys.readouterr().out
    assert store.get(job.id).state is State.CANCELLED


def test_a_one_shot_waits_for_its_own_job_in_the_foreground(registry, tmp_path, monkeypatch):
    from vesper.cli import jobs as jobs_cli
    from vesper.cli.session import Session
    from vesper.safety.undo import UndoJournal

    monkeypatch.setattr(orchestrator, "runs_as_job", lambda spec: spec.id == "pdf.extract_text")
    with (
        TraceWriter(tmp_path / "traces.sqlite", redactor=Redactor()) as writer,
        TraceStore(writer.db_path) as store,
        UndoJournal(tmp_path / "undo") as journal,
    ):
        session = Session(
            registry, RealisticEmbedder(), Executor(runs_root=tmp_path / "runs"), writer, store,
            EgressGate(Redactor()), journal, None, "cli",
        )  # fmt: skip
        session.jobs = JobStore(tmp_path / "jobs")
        other = submit(session.jobs)  # someone else's queued job: never taken by this command
        outcome = queued_request(registry, (writer, store), tmp_path, session.jobs)
        finished = jobs_cli.run_in_foreground(session, outcome.job)
        assert finished.state is State.DONE, finished.error
        assert finished.result["trace_id"] == outcome.trace_id
        assert session.jobs.get(other.id).state is State.PENDING
        writer.flush()
        assert store.get(outcome.trace_id)["outcome"] == "executed"
