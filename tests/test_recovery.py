"""W03 slice 1: a request stopped at any boundary, then asked again (core/recovery.py).

The stop is a BaseException raised at the boundary, as a trial's is: nothing catches it, and no
cleanup records anything, which is what a crash or the power leaves. The retry is the same words
asked again. Whatever happened is read back; nothing is made twice; an unclear state stops.
"""

import contextlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_executor_actions import ACTION_SPEC
from test_interpreter import request
from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.capabilities.spec import CapabilitySpec
from vesper.core import recovery
from vesper.core.executor import Executor
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety import operations
from vesper.safety.undo import UndoJournal


class Stop(BaseException):
    """The process stopping at a boundary."""


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def world(tmp_path):
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        yield SimpleNamespace(writer=writer, store=store, tmp=tmp_path)


@contextlib.contextmanager
def stop_once(cls, name, *, when=lambda *args: True):
    """Stop the next call of ``cls.name`` that ``when`` accepts, once, then put it back."""
    real = getattr(cls, name)

    def stop(self, *args, **kwargs):
        if not when(*args):
            return real(self, *args, **kwargs)
        setattr(cls, name, real)
        raise Stop(f"stopped at {name}")

    setattr(cls, name, stop)
    try:
        yield
    finally:
        setattr(cls, name, real)


def nothing():
    return SimpleNamespace(client=lambda: None)


def write_request(path):
    return f'make a new text file at {path} containing "hello world"'


def ask(world, registry, words):
    return request(world, registry, words, nothing(), understand=False, confirm=lambda gate: True)


def ledger(world):
    with UndoJournal(world.tmp / "undo") as journal:
        rows = journal._db.execute("SELECT id FROM operations ORDER BY id").fetchall()  # noqa: SLF001
        return [journal.ledger.get(row["id"]) for row in rows]


def stopped(world, registry, words, cls, name, **kwargs):
    with stop_once(cls, name, **kwargs), pytest.raises(Stop):
        ask(world, registry, words)
    world.writer.flush()
    (op,) = ledger(world)
    return op


# ------------------------------------------------------------------ the verdicts, by rule
def op(**changes):
    base = dict(id=1, trace_id="t", ts=0.0, updated=0.0, capability="c", version="1.0.0",
                op_key="k", entry_point="cli", planned=2, journaled=True, state="running",
                holder="h", traced=False, verdict=None)  # fmt: skip
    return operations.Op(**{**base, **changes})


@pytest.mark.parametrize(
    ("state", "journaled", "counts", "verdict"),
    [
        ("running", True, (0, 0, 0), "not_started"),
        ("running", True, (0, 1, 0), "not_started"),
        ("running", True, (2, 0, 0), "complete"),
        ("running", True, (1, 1, 0), "partly"),
        ("running", True, (1, 0, 0), "partly"),
        ("running", True, (1, 0, 1), "unclear"),
        ("applied", True, (1, 0, 0), "complete"),  # the handler returned: what it skipped, it said
        ("verified", True, (2, 0, 0), "complete"),
        ("running", False, (0, 0, 0), "unclear"),  # its effect is outside the journal
        ("applied", False, (0, 0, 0), "complete"),
        ("failed", False, (0, 0, 0), "unclear"),
    ],
)
def test_the_verdict_is_read_from_the_state_and_what_the_journal_holds(state, journaled, counts,
                                                                       verdict):  # fmt: skip
    happened, not_made, unclear = counts
    found = {"happened": happened, "not": not_made, "unclear": unclear}
    assert recovery.verdict_of(op(state=state, journaled=journaled), found) == verdict


# ------------------------------------------------------------------ through the request path
def test_stopped_after_its_change_the_retry_finds_it_made_and_makes_nothing_twice(world, registry):
    target = world.tmp / "notes.txt"
    earlier = stopped(world, registry, write_request(target), UndoJournal, "_done")
    assert target.read_text(encoding="utf-8") == "hello world"
    assert world.store.get(earlier.trace_id) is None  # a stop writes no row: nothing could

    retry = ask(world, registry, write_request(target))
    assert retry.status == "recovered"
    assert "interrupted" in retry.reason and "nothing was done again" in retry.reason
    with UndoJournal(world.tmp / "undo") as journal:
        (entry,) = journal.entries(earlier.trace_id)
        assert entry.status == "done"  # read back from the disk, so vesper undo can take it back
        assert journal.entries(retry.trace_id) == []
    row = world.store.get(earlier.trace_id)
    assert row["outcome"] == "interrupted" and row["decision_detail"]["recovery"]["verdict"] == (
        "complete")  # fmt: skip
    detail = world.store.get(retry.trace_id)["decision_detail"]["recovery"]
    assert detail["earlier"] == earlier.trace_id and detail["verdict"] == "complete"
    (after,) = ledger(world)
    assert after.state == "recovered" and after.traced


def test_made_then_gone_since_the_retry_makes_it_again(world, registry):
    """The earlier request did make its change (its row says so), but the file has gone since:
    the retry is asked for it again, so it runs, through the gate as always."""
    target = world.tmp / "notes.txt"
    earlier = stopped(world, registry, write_request(target), operations.Ledger, "mark",
                      when=lambda op_id, state: state == "applied")  # fmt: skip
    target.unlink()  # the owner removed it before asking again
    retry = ask(world, registry, write_request(target))
    assert retry.status == "executed" and target.read_text(encoding="utf-8") == "hello world"
    detail = world.store.get(earlier.trace_id)["decision_detail"]["recovery"]
    assert detail["verdict"] == "complete" and detail["in_place"] is False


def test_stopped_before_its_change_the_retry_runs_it_once(world, registry):
    target = world.tmp / "notes.txt"
    earlier = stopped(world, registry, write_request(target), UndoJournal, "_record")
    assert not target.exists()
    retry = ask(world, registry, write_request(target))
    assert retry.status == "executed" and target.read_text(encoding="utf-8") == "hello world"
    assert world.store.get(earlier.trace_id)["decision_detail"]["recovery"]["verdict"] == (
        "not_started")  # fmt: skip
    states = {row.trace_id: row.state for row in ledger(world)}
    assert states[earlier.trace_id] == "settled" and states[retry.trace_id] == "verified"


@pytest.mark.parametrize("boundary", ["applied", "verified"])
def test_stopped_after_the_handler_returned_the_retry_recovers_it(world, registry, boundary):
    target = world.tmp / "notes.txt"
    earlier = stopped(world, registry, write_request(target), operations.Ledger, "mark",
                      when=lambda op_id, state: state == boundary)  # fmt: skip
    assert earlier.state == {"applied": "running", "verified": "applied"}[boundary]
    retry = ask(world, registry, write_request(target))
    assert retry.status == "recovered"
    assert world.store.get(earlier.trace_id)["outcome"] == "interrupted"


def test_stopped_before_its_trace_row_the_retry_in_the_same_process_recovers_it(world, registry):
    target = world.tmp / "notes.txt"
    earlier = stopped(world, registry, write_request(target), TraceWriter, "submit",
                      when=lambda record, **kw: record.parent_id is None)  # fmt: skip
    assert earlier.state == "verified" and not earlier.traced
    retry = ask(world, registry, write_request(target))
    assert retry.status == "recovered"
    assert world.store.get(earlier.trace_id)["outcome"] == "interrupted"


def test_a_trace_accepted_but_not_made_durable_leaves_the_effect_recoverable(
    world, registry, monkeypatch
):
    """The trace writer is asynchronous.  Enqueueing its row is not the durability boundary:
    a power loss there must leave the operation available to read back, never silently settled.
    """
    target = world.tmp / "notes.txt"
    real_submit = world.writer.submit
    real_durable = world.writer.durable

    def lose_request(record, **kwargs):
        if record.parent_id is None:
            return True  # accepted by the queue, then lost before SQLite committed it
        return real_submit(record, **kwargs)

    monkeypatch.setattr(world.writer, "submit", lose_request)
    monkeypatch.setattr(world.writer, "durable", lambda trace_id: False)
    first = ask(world, registry, write_request(target))
    assert first.status == "executed" and target.is_file()
    (unfinished,) = ledger(world)
    assert unfinished.traced is False

    monkeypatch.setattr(world.writer, "submit", real_submit)
    monkeypatch.setattr(world.writer, "durable", real_durable)
    retry = ask(world, registry, write_request(target))
    assert retry.status == "recovered"
    assert "nothing was done again" in retry.reason


def test_the_page_the_terminal_and_voice_say_the_same_of_a_recovery(world, registry, monkeypatch):
    from test_ui_server import _terminal
    from vesper.api.present import present
    from vesper.core.voice import spoken_reply

    target = world.tmp / "notes.txt"
    stopped(world, registry, write_request(target), UndoJournal, "_done")
    retry = ask(world, registry, write_request(target))
    view, printed = present(retry), _terminal(retry, monkeypatch)
    assert view["kind"] == "nothing" and view["headline"] in printed
    assert spoken_reply(retry) == view["headline"]  # short enough to be said whole


def test_an_ordinary_request_is_traced_and_leaves_nothing_to_recover(world, registry):
    target = world.tmp / "notes.txt"
    done = ask(world, registry, write_request(target))
    (row,) = ledger(world)
    assert done.status == "executed" and row.state == "verified" and row.traced
    with UndoJournal(world.tmp / "undo") as journal:
        assert journal.ledger.abandoned() == []


def test_a_stop_never_asked_again_is_recovered_by_a_check(world, registry):
    target = world.tmp / "notes.txt"
    earlier = stopped(world, registry, write_request(target), UndoJournal, "_done")
    with UndoJournal(world.tmp / "undo") as journal:
        found = recovery.check_all(journal, world.writer, world.store)
    world.writer.flush()
    assert [f.verdict for f in found] == ["complete"]
    assert world.store.get(earlier.trace_id)["outcome"] == "interrupted"
    with UndoJournal(world.tmp / "undo") as journal:
        assert recovery.check_all(journal, world.writer, world.store) == []  # once


# ------------------------------------------------------------------ the executor, any ACTION
def sort_spec():
    return CapabilitySpec.from_mapping(ACTION_SPEC, source="test.yaml")


def opener_spec():
    handler = dict(ACTION_SPEC["handler"], entrypoint="action_tools:open_each")
    data = dict(ACTION_SPEC, id="test.open_each", handler=handler)
    return CapabilitySpec.from_mapping(data, source="test.yaml")


@pytest.fixture
def folder(tmp_path):
    root = tmp_path / "Downloads"
    root.mkdir()
    for name in ("a.pdf", "b.jpg"):
        (root / name).write_bytes(name.encode())
    return root


def apply_stopped(spec, folder, tmp_path, cls, name, **kwargs):
    executor = Executor(runs_root=tmp_path / "runs")
    params = {"folder": str(folder)}
    with UndoJournal(tmp_path / "undo") as journal:
        planned = executor.plan_action(spec, params)
        with stop_once(cls, name, **kwargs), pytest.raises(Stop):
            executor.execute(spec, params, journal=journal, trace_id="t1", plan=planned.plan,
                             entry_point="cli")  # fmt: skip
    return params


def test_partly_made_the_retry_stops_and_says_how_to_take_it_back(world, folder, tmp_path):
    spec = sort_spec()
    count = {"n": 0}

    def third(*args):
        count["n"] += 1
        return count["n"] == 3  # two folders made, then stopped before the first move

    params = apply_stopped(spec, folder, tmp_path, UndoJournal, "_record", when=third)
    with UndoJournal(tmp_path / "undo") as journal:
        found = recovery.before_retry(spec, params, journal, world.writer, world.store)
        assert found.verdict == "partly" and found.stops
        assert "2 of its 4 changes" in found.said and "vesper undo" in found.said
        assert f"vesper recover settle {found.op_id}" in found.said
        again = recovery.before_retry(spec, params, journal, world.writer, world.store)
        assert again.verdict == "partly" and again.op_id == found.op_id  # it waits for the owner
        assert recovery.settle_by_owner(journal, found.op_id)
        assert recovery.before_retry(spec, params, journal, world.writer, world.store) is None


def test_an_action_whose_effect_bypasses_the_journal_is_unclear_after_a_stop(world, folder,
                                                                             tmp_path):  # fmt: skip
    import action_tools

    spec = opener_spec()
    params = apply_stopped(spec, folder, tmp_path, action_tools._Opener, "launch")
    with UndoJournal(tmp_path / "undo") as journal:
        found = recovery.before_retry(spec, params, journal, world.writer, world.store)
    assert found.verdict == "unclear" and found.stops
    assert "cannot tell" in found.said


def test_a_different_request_does_not_match_an_abandoned_one(world, folder, tmp_path):
    spec = sort_spec()
    apply_stopped(spec, folder, tmp_path, UndoJournal, "_done")
    with UndoJournal(tmp_path / "undo") as journal:
        other = {"folder": str(tmp_path / "Elsewhere")}
        assert recovery.before_retry(spec, other, journal, world.writer, world.store) is None
        assert len(journal.ledger.abandoned()) == 1  # left for its own retry or a check


class Queue:
    """The job queue as recovery asks it: which requests wait in it or run."""

    def __init__(self, traces):
        self.traces = set(traces)

    def active_traces(self):
        return set(self.traces)


def test_a_queued_jobs_own_operation_is_left_to_its_own_retry(world, folder, tmp_path):
    """Restart recovery hands a dead worker's job to a worker again (run_job reads its operation
    back). Settling it elsewhere first would write a second row under its id, or let the job
    apply after a foreground retry said it was made."""
    spec = sort_spec()
    params = apply_stopped(spec, folder, tmp_path, UndoJournal, "_done")
    waiting_job = Queue({"t1"})
    with UndoJournal(tmp_path / "undo") as journal:
        assert recovery.check_all(journal, world.writer, world.store, jobs=waiting_job) == []
        assert recovery.before_retry(spec, params, journal, world.writer, world.store,
                                     jobs=waiting_job) is None  # fmt: skip
        assert len(journal.ledger.abandoned()) == 1
        (found,) = recovery.check_all(journal, world.writer, world.store, jobs=Queue(()))
    assert found.verdict == "partly"  # the job ended for good: settled, and its row written


def test_the_queue_names_the_requests_waiting_or_running(tmp_path):
    from vesper.jobs.queue import JobStore

    jobs = JobStore(tmp_path / "jobs")
    job = jobs.submit(capability="fs.organise", version="1.0.0", params={}, record={"id": "t9"})
    assert jobs.active_traces() == {"t9"}
    jobs.cancel(job.id)
    assert jobs.active_traces() == set()


# ------------------------------------------------------------------ a queued ACTION's own retry
def test_a_jobs_readback_stays_recoverable_until_its_trace_is_durable(world, folder, tmp_path):
    """A worker can stop after read-back and before its request trace commits.  Its next worker
    must still see the confirmed effect instead of applying the operation again.
    """
    spec = sort_spec()
    apply_stopped(
        spec,
        folder,
        tmp_path,
        operations.Ledger,
        "mark",
        when=lambda op_id, state: state == "applied",
    )
    with UndoJournal(tmp_path / "undo") as journal:
        first = recovery.of_request(journal, world.writer, "t1")
        (row,) = journal.ledger.abandoned()
        assert first is not None and first.complete
        assert row.state == "recovered" and row.traced is False

    with UndoJournal(tmp_path / "undo") as journal:
        again = recovery.of_request(journal, world.writer, "t1")
    assert again is not None and again.complete


def test_a_job_retried_after_a_stop_does_not_apply_twice(world, folder, tmp_path):
    from vesper.core.orchestrator import run_job
    from vesper.memory.traces import TraceRecord

    spec = sort_spec()
    registry = SimpleNamespace(by_id={spec.id: spec})
    params = apply_stopped(spec, folder, tmp_path, UndoJournal, "_done")
    with UndoJournal(tmp_path / "undo") as journal:
        (stopped_op,) = journal.ledger.abandoned()
    record = TraceRecord(id=stopped_op.trace_id, entry_point="cli",
                         side_effect_detail={"gate": {"answer": "approved"}})  # fmt: skip
    from dataclasses import asdict

    job = SimpleNamespace(id="j1", attempts=2, created_at=0.0, capability=spec.id,
                          version=spec.version, params=params, record=asdict(record),
                          plan={"action_plan": {"folder": str(folder)}})  # fmt: skip
    with UndoJournal(tmp_path / "undo") as journal:
        done = run_job(job, registry=registry, executor=Executor(runs_root=tmp_path / "runs"),
                       writer=world.writer, journal=journal, clock=lambda: 1.0)  # fmt: skip
        entries = journal.entries(stopped_op.trace_id)
    assert done.status == "needs_input"  # one folder made, the rest not: the owner's to settle
    assert len(entries) == 1 and entries[0].operation == "mkdir"  # nothing applied again
    assert sorted(p.name for p in folder.iterdir() if p.is_file()) == ["a.pdf", "b.jpg"]


# ------------------------------------------------------------------ an external service: Kaggle
def kaggle_trial(stop_where):
    from vesper.eval import trial_runner as runner
    from vesper.eval.workflow_experiment import Account, ExperimentTrial

    words = "run {notebook} on kaggle with a t4"
    return ExperimentTrial(
        "k1", "F3", "interrupted_job", "steps",
        ("atlas-train.ipynb", "print('loss: 1.0')"), Account(),
        (runner.Step(words, None, True, interrupt=stop_where), runner.Step(words, None, True)),
    )  # fmt: skip


def test_kaggle_stopped_after_it_accepted_the_run_is_recorded_once(registry, tmp_path):
    from vesper.eval import workflow_experiment

    row = workflow_experiment.run(kaggle_trial("after_start"), None, registry,
                                  RealisticEmbedder(), tmp_path)  # fmt: skip
    statuses = [step["status"] for step in row["steps"]]
    assert statuses == ["interrupted", "recovered"]
    assert row["interruptions"]["duplicate_effects"] == 0


def test_kaggle_stopped_while_the_start_was_out_is_unclear(registry, tmp_path):
    from vesper.eval import workflow_experiment

    row = workflow_experiment.run(kaggle_trial("during_start"), None, registry,
                                  RealisticEmbedder(), tmp_path)  # fmt: skip
    assert [step["status"] for step in row["steps"]] == ["interrupted", "needs_input"]
    assert row["interruptions"]["duplicate_effects"] == 0


def test_the_kaggle_run_is_journalled_as_a_change_that_cannot_be_taken_back():
    from vesper.capabilities.actions.kaggle import RunChange
    from vesper.safety.scope import TaskScope
    from vesper.safety.undo import SERVICE_NAMES

    assert SERVICE_NAMES["kaggle"] == RunChange("run", "x").service
    assert operations.journal_backed(RunChange("run", "x"))
    assert TaskScope.of(SimpleNamespace(changes=[RunChange("run", "x")]), "t",
                        runs_root=Path("C:/r")).services == {"kaggle"}  # fmt: skip
