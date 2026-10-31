"""The executor and ACTIONs: plan read-only, apply only a confirmed plan, verify on disk."""

import pytest

from vesper.capabilities.spec import CapabilitySpec
from vesper.core.enums import Tier
from vesper.core.executor import ExecutionStatus, Executor
from vesper.safety.undo import UndoJournal

ACTION_SPEC = {
    "id": "test.sort_by_extension",
    "version": "1.0.0",
    "class": "ACTION",
    "intent": {
        "description": "Sort a folder's files into folders by extension",
        "examples": [
            "sort this folder by extension",
            "put files into folders by type",
            "group files by extension",
        ],
    },
    "input_schema": {
        "type": "object",
        "required": ["folder"],
        "properties": {"folder": {"type": "string", "format": "dir-path", "must_exist": True}},
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "planned": {"type": "integer"},
            "applied": {"type": "array", "display": "changes"},
            "skipped": {"type": "array", "display": "skipped"},
            "journal": {"type": "string", "display": "hidden"},
            "moved": {"type": "integer"},
        },
    },
    "side_effects": "FILESYSTEM_WRITE",
    "reversible": True,
    "confirmation": "CONFIRM",
    "verifier": ["changes_are_journalled", "changes_took_effect", "every_planned_change_applied"],
    "handler": {"entrypoint": "action_tools:sort_by_extension", "sandbox": False},
}


def action_spec(**handler):
    data = dict(ACTION_SPEC, handler=dict(ACTION_SPEC["handler"], **handler))
    return CapabilitySpec.from_mapping(data, source="test.yaml")


@pytest.fixture
def folder(tmp_path):
    root = tmp_path / "Downloads ñ"
    root.mkdir()
    for name in ("a.pdf", "b.PDF", "c.jpg", "notes"):
        (root / name).write_bytes(name.encode())
    return root


@pytest.fixture
def journal(tmp_path):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    with UndoJournal(tmp_path / "undo", trash=lambda p: p.rename(bin_ / p.name)) as opened:
        yield opened


@pytest.fixture
def executor(tmp_path):
    return Executor(runs_root=tmp_path / "runs")


def test_planning_is_read_only_and_exact(executor, folder):
    before = sorted(p.name for p in folder.iterdir())
    planned = executor.plan_action(action_spec(), {"folder": str(folder)})
    assert planned.planned
    assert sorted(p.name for p in folder.iterdir()) == before
    assert [c.operation for c in planned.changes] == ["mkdir"] * 3 + ["move"] * 4


def test_the_confirmed_plan_is_applied_journalled_and_verified(executor, folder, journal):
    spec = action_spec()
    planned = executor.plan_action(spec, {"folder": str(folder)})
    execution = executor.execute(
        spec, {"folder": str(folder)}, journal=journal, trace_id="t1", plan=planned.plan
    )
    assert execution.succeeded, execution.reason
    assert execution.tier is Tier.ACTION
    assert execution.as_trace_fields()["tier"] == Tier.ACTION
    assert (folder / "PDF" / "a.pdf").exists() and (folder / "OTHER" / "notes").exists()
    assert execution.result["moved"] == 4
    assert execution.verification.passed
    assert all(result.reversed for result in journal.undo("t1"))
    assert sorted(p.name for p in folder.iterdir()) == ["a.pdf", "b.PDF", "c.jpg", "notes"]


def test_an_action_never_runs_without_journal_trace_and_plan(executor, folder, journal):
    spec = action_spec()
    plan = executor.plan_action(spec, {"folder": str(folder)}).plan
    for missing in ({"journal": None}, {"trace_id": None}, {"plan": None}):
        call = {"journal": journal, "trace_id": "t1", "plan": plan} | missing
        execution = executor.execute(spec, {"folder": str(folder)}, **call)
        assert execution.status is ExecutionStatus.REFUSED
    assert not (folder / "PDF").exists()


def test_a_partial_run_fails_verification_and_says_what_it_left(executor, folder, journal):
    spec = action_spec()
    planned = executor.plan_action(spec, {"folder": str(folder)})
    (folder / "c.jpg").unlink()  # vanished between confirmation and running
    execution = executor.execute(
        spec, {"folder": str(folder)}, journal=journal, trace_id="t1", plan=planned.plan
    )
    assert execution.status is ExecutionStatus.VERIFICATION_FAILED
    assert "1 of 7 planned change(s) were not made" in execution.reason
    assert len(execution.attempts) == 1  # never retried: moving files again is no repair
    assert (folder / "PDF" / "a.pdf").exists()  # the rest was done, and is undoable
    assert journal.undoable() == ["t1"]


def test_a_refusal_while_planning_is_a_precondition(executor, tmp_path):
    missing = tmp_path / "nowhere"
    planned = executor.plan_action(action_spec(), {"folder": str(missing)})
    assert planned.status is ExecutionStatus.INVALID_PARAMS  # must_exist, caught first
    planned = executor.plan_action(action_spec(), {"folder": "C:\\Windows"})
    assert planned.status is ExecutionStatus.PRECONDITION_FAILED
    assert "system folder" in planned.reason


def test_a_planner_bug_is_a_failure_not_a_crash(executor, folder):
    spec = action_spec(entrypoint="action_tools:broken_action")
    planned = executor.plan_action(spec, {"folder": str(folder)})
    assert planned.status is ExecutionStatus.FAILED and "planner has a bug" in planned.reason


def test_a_handler_without_plan_and_apply_is_refused(executor, folder):
    spec = action_spec(entrypoint="executor_tools:write_text")
    planned = executor.plan_action(spec, {"folder": str(folder)})
    assert planned.status is ExecutionStatus.FAILED
    assert "needs plan() and apply()" in planned.reason


def test_a_remote_timeout_is_an_unclear_effect_that_waits_for_the_owner(executor, folder, journal):
    spec = action_spec(entrypoint="action_tools:remote_timeout")
    planned = executor.plan_action(spec, {"folder": str(folder)})
    execution = executor.execute(
        spec, {"folder": str(folder)}, journal=journal, trace_id="t1", plan=planned.plan
    )

    assert str(execution.status) == "effect_unclear"
    assert "cannot tell whether it was made" in execution.reason
    [remote] = journal.remote_entries("t1")
    assert remote.status == "pending"
    [operation] = journal.ledger.waiting()
    assert operation.state == "interrupted" and operation.traced is False


def test_the_result_reads_as_changes_not_a_dict_dump(executor, folder, journal, capsys):
    import argparse
    from types import SimpleNamespace

    from vesper.cli.request import _print_success

    spec = action_spec()
    planned = executor.plan_action(spec, {"folder": str(folder)})
    execution = executor.execute(
        spec, {"folder": str(folder)}, journal=journal, trace_id="t1", plan=planned.plan
    )
    _print_success(SimpleNamespace(execution=execution, deliveries=()), spec, argparse.Namespace())
    shown = capsys.readouterr().out
    assert "Changed (7; vesper undo puts them back):" in shown
    assert f"in {folder}" in shown  # the folder once...
    assert (
        "move a.pdf -> PDF\\a.pdf" in shown or "move a.pdf -> PDF/a.pdf" in shown
    )  # ...then relative
    assert "journal" not in shown and "{'operation'" not in shown
