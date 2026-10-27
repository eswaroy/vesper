"""W02: a task touches only what its confirmed plan names (safety/scope.py).

The undo journal is the one way a change reaches the owner's files or another service, so the
limit is put there: every ACTION applies its plan through a journal held to the scope that plan
names, and anything else is refused before a row is written or a byte changes.
"""

from pathlib import Path

import pytest

from test_executor_actions import ACTION_SPEC
from vesper.capabilities.actions.filesystem import FilePlan
from vesper.capabilities.spec import CapabilitySpec
from vesper.core.executor import ExecutionStatus, Executor
from vesper.safety.scope import OutOfScope, ScopedJournal, TaskScope
from vesper.safety.undo import UndoJournal


@pytest.fixture
def journal(tmp_path):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    with UndoJournal(tmp_path / "undo", trash=lambda p: p.rename(bin_ / p.name)) as opened:
        yield opened


@pytest.fixture
def home(tmp_path):
    folder = tmp_path / "Documents"
    folder.mkdir()
    (folder / "old.txt").write_text("kept", encoding="utf-8")
    return folder


def write(data: bytes):
    return lambda handle: handle.write(data)


def scoped(journal, plan, tmp_path, trace_id="t1"):
    return ScopedJournal(journal, TaskScope.of(plan, trace_id, runs_root=tmp_path / "runs"))


# ------------------------------------------------------------------ the journal, held to a scope
def test_a_change_the_plan_named_goes_through(journal, home, tmp_path):
    plan = FilePlan()
    plan.create_file(home / "new.txt", b"hello")
    scoped(journal, plan, tmp_path).create_file("t1", home / "new.txt", write(b"hello"))
    assert (home / "new.txt").read_bytes() == b"hello"
    assert [entry.target_path for entry in journal.entries("t1")] == [home / "new.txt"]


def test_a_file_the_plan_did_not_name_is_refused_before_anything_is_written(journal, home,
                                                                           tmp_path):  # fmt: skip
    plan = FilePlan()
    plan.create_file(home / "new.txt", b"hello")
    with pytest.raises(OutOfScope, match="other.txt"):
        scoped(journal, plan, tmp_path).create_file("t1", home / "other.txt", write(b"x"))
    assert not (home / "other.txt").exists()
    assert journal.entries("t1") == []


@pytest.mark.parametrize("operation", ["trash", "overwrite", "make_dir"])
def test_every_primitive_is_held_to_the_scope(journal, home, tmp_path, operation):
    plan = FilePlan()
    plan.create_file(home / "new.txt", b"hello")
    guarded = scoped(journal, plan, tmp_path)
    calls = {
        "trash": lambda: guarded.trash("t1", home / "old.txt"),
        "overwrite": lambda: guarded.overwrite("t1", home / "old.txt", write(b"gone")),
        "make_dir": lambda: guarded.make_dir("t1", home / "folder"),
    }
    with pytest.raises(OutOfScope):
        calls[operation]()
    assert (home / "old.txt").read_text(encoding="utf-8") == "kept"
    assert not (home / "folder").exists() and journal.entries("t1") == []


def test_a_move_needs_both_ends_named(journal, home, tmp_path):
    plan = FilePlan()
    plan.move(home / "old.txt", home / "renamed.txt")
    guarded = scoped(journal, plan, tmp_path)
    (home / "other.txt").write_text("theirs", encoding="utf-8")
    with pytest.raises(OutOfScope):
        guarded.move("t1", home / "other.txt", home / "renamed.txt")  # the source was not named
    with pytest.raises(OutOfScope):
        guarded.move("t1", home / "old.txt", home / "elsewhere.txt")  # nor was this destination
    guarded.move("t1", home / "old.txt", home / "renamed.txt")
    assert (home / "renamed.txt").exists() and (home / "other.txt").exists()


def test_a_move_out_of_the_requests_own_run_folder_is_in_scope(journal, home, tmp_path):
    """gh.clone: the clone is made in vesper's run folder for this request, then moved once."""

    class Clone:
        changes = [type("CloneChange", (), {"target": home / "repo", "operation": "clone"})()]

    staging = tmp_path / "runs" / "t1" / "repo"
    staging.mkdir(parents=True)
    scoped(journal, Clone(), tmp_path).move("t1", staging, home / "repo")
    assert (home / "repo").is_dir()
    other = tmp_path / "runs" / "t2" / "repo2"
    other.mkdir(parents=True)
    with pytest.raises(OutOfScope):  # another request's run folder is not this task's
        scoped(journal, Clone(), tmp_path).move("t1", other, home / "repo")


def test_a_change_under_another_requests_id_is_refused(journal, home, tmp_path):
    plan = FilePlan()
    plan.create_file(home / "new.txt", b"hello")
    with pytest.raises(OutOfScope, match="t2"):
        scoped(journal, plan, tmp_path).create_file("t2", home / "new.txt", write(b"hello"))
    assert not (home / "new.txt").exists()


def test_another_service_is_out_of_scope(journal, tmp_path):
    class EventPlan:
        changes = [type("EventChange", (), {"service": "gcal", "target": Path("gcal")})()]

    guarded = scoped(journal, EventPlan(), tmp_path)

    def call():
        return {"resource": "e1"}

    entry = guarded.remote("t1", service="gcal", operation="create", resource="", summary="s",
                           prior_state=None, call=call)  # fmt: skip
    assert entry.service == "gcal"
    with pytest.raises(OutOfScope, match="gtasks"):
        guarded.remote("t1", service="gtasks", operation="create", resource="", summary="s",
                       prior_state=None, call=call)  # fmt: skip
    assert [e.service for e in journal.remote_entries("t1")] == ["gcal"]


def test_a_google_change_is_scoped_to_its_journal_service(tmp_path):
    """The gate's words name the service ("Google Calendar"); the journal keys it ("gcal")."""
    from vesper.capabilities.actions.gcal import EventChange
    from vesper.capabilities.actions.gtasks import TaskChange
    from vesper.safety.undo import REVERSERS

    class Plan:
        changes = [EventChange("create", "Standup", "Mon 12 Oct, 10:00-10:15"),
                   TaskChange("create", "buy milk")]  # fmt: skip

    services = TaskScope.of(Plan(), "t1", runs_root=tmp_path / "runs").services
    assert services == {"gcal", "gtasks"} and services <= set(REVERSERS)


def test_reading_the_journal_is_unchanged(journal, home, tmp_path):
    plan = FilePlan()
    guarded = scoped(journal, plan, tmp_path)
    assert guarded.directory == journal.directory
    assert guarded.entries("t1") == []


def test_the_scope_is_traced_by_count_and_digest_never_a_path(home, tmp_path):
    plan = FilePlan()
    plan.create_file(home / "new.txt", b"hello")
    plan.make_folder(home / "sub")
    detail = TaskScope.of(plan, "t1", runs_root=tmp_path / "runs").as_trace_detail()
    assert detail["paths"] == 2 and detail["services"] == []
    assert len(detail["digest"]) == 16 and str(home) not in str(detail)


# ------------------------------------------------------------------ on the request's row
@pytest.fixture(scope="module")
def registry():
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry

    return Registry.load(embedder=RealisticEmbedder())


def test_the_scope_is_on_the_requests_row_and_in_its_explanation(tmp_path, registry):
    from types import SimpleNamespace

    from test_interpreter import request
    from vesper.memory import explorer
    from vesper.memory import sqlite as db
    from vesper.memory.traces import TraceStore, TraceWriter

    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        world = SimpleNamespace(writer=writer, store=store, tmp=tmp_path)
        outcome = request(world, registry, f"make a folder named Scoped in {tmp_path}",
                          SimpleNamespace(client=lambda: None), understand=False,
                          confirm=lambda gate: True)  # fmt: skip
    assert outcome.status == "executed" and (tmp_path / "Scoped").is_dir()
    conn = db.connect(tmp_path / "t.sqlite", read_only=True)
    try:
        node = explorer.tree(conn, explorer.find(conn, outcome.trace_id))
    finally:
        conn.close()
    assert node["decision_detail"]["scope"]["paths"] == 1
    shown = explorer.explain(node, show_text=False)
    assert "scope          1 path named by the plan, services none" in shown
    assert str(tmp_path) not in shown


# ------------------------------------------------------------------ a queued job's yes lapses
@pytest.mark.parametrize(("answer", "lapses"), [("approved", True), ("pre_approved", True),
                                                ("not_asked", False)])  # fmt: skip
def test_only_a_recorded_yes_lapses(tmp_path, registry, answer, lapses):
    """A job nobody confirmed holds no yes to lapse: it goes on to its own checks (here, a
    capability that went away)."""
    from dataclasses import asdict
    from types import SimpleNamespace

    from vesper.core.orchestrator import CONFIRMED_FOR_S, run_job
    from vesper.memory.traces import TraceRecord, TraceWriter

    record = TraceRecord(entry_point="cli", side_effect_detail={"gate": {"answer": answer}})
    job = SimpleNamespace(id="j1", attempts=1, created_at=0.0, capability="gone.away",
                          version="1.0.0", params={}, plan={}, record=asdict(record))  # fmt: skip
    with TraceWriter(tmp_path / "t.sqlite") as writer:
        done = run_job(job, registry=registry, executor=None, writer=writer,
                       clock=lambda: CONFIRMED_FOR_S + 1.0)  # fmt: skip
    assert (done.status == "needs_input") is lapses
    assert ("changed or went away" in (done.reason or "")) is not lapses


# ------------------------------------------------------------------ every ACTION, by the executor
def overreaching_spec():
    data = dict(ACTION_SPEC, handler=dict(ACTION_SPEC["handler"],
                                          entrypoint="action_tools:overreaching"))  # fmt: skip
    return CapabilitySpec.from_mapping(data, source="test.yaml")


def test_an_action_that_touches_more_than_it_planned_is_stopped(journal, tmp_path):
    folder = tmp_path / "Downloads"
    folder.mkdir()
    (folder / "a.pdf").write_bytes(b"a")
    executor = Executor(runs_root=tmp_path / "runs")
    spec = overreaching_spec()
    planned = executor.plan_action(spec, {"folder": str(folder)})
    execution = executor.execute(spec, {"folder": str(folder)}, journal=journal, trace_id="t1",
                                 plan=planned.plan)  # fmt: skip
    assert execution.status is ExecutionStatus.FAILED
    assert "outside what was confirmed" in execution.reason
    assert not (folder / "unplanned.txt").exists()
    assert {entry.target_path.name for entry in journal.entries("t1")} == {"PDF", "a.pdf"}
