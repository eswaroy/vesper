"""W01: the requested outcome, verified apart from the operation that ran.

The roadmap's acceptance, case by case: completion is claimed with an empty step history, a
missing output, wrong content, stale evidence or an unmet constraint, and each claim is rejected;
valid partial work is reported as partial; a failed ACTION is never repeated as a repair.
"""

import json

import pytest

from vesper.capabilities.spec import CapabilitySpec
from vesper.core.executor import ExecutionStatus, Executor
from vesper.safety.undo import UndoJournal
from vesper.verify.contract import CheckResult, check
from vesper.verify.goal import (
    Evidence,
    GoalContract,
    GoalStatus,
    Kind,
    Origin,
    Requirement,
    State,
    assess,
)

NOW = 1_800_000_000.0
CELL = Requirement("capability:xlsx.set_cell", "the cell set")
SUMMARY = Requirement("ask:summary", "the summary you asked for")
COVERS = Requirement(
    "constraint:formula_covers_data", "the formula covers the data", Kind.CONSTRAINT
)


def seen(requirement, holds=True, *, origin=Origin.CHECK, at=NOW, valid_for_s=None, why="checked"):
    return Evidence(
        requirement=requirement.id, origin=origin, holds=holds, reason=why, step="t1",
        capability="xlsx.set_cell@1.2.0", observed_at=at, valid_for_s=valid_for_s,
    )  # fmt: skip


def test_every_requirement_met_and_fresh_is_completed():
    verdict = assess(GoalContract((CELL, COVERS)), [seen(CELL), seen(COVERS)], now=NOW)
    assert verdict.status is GoalStatus.COMPLETED
    assert verdict.accepts_completion
    assert verdict.done == ("the cell set", "the formula covers the data")


def test_an_empty_step_history_is_never_completed():
    verdict = assess(GoalContract((CELL,)), [], now=NOW)
    assert verdict.status is GoalStatus.NOT_DONE
    assert not verdict.accepts_completion
    assert verdict.not_done == ("the cell set",)


def test_a_steps_own_report_is_not_evidence():
    """The planner's "done", or a handler saying it did it, is a claim, not a check."""
    verdict = assess(GoalContract((CELL,)), [seen(CELL, origin=Origin.REPORT)], now=NOW)
    assert verdict.status is GoalStatus.NOT_DONE
    assert "its own report" in verdict.requirements[0].reason


def test_evidence_for_something_not_asked_counts_for_nothing():
    verdict = assess(GoalContract((CELL,)), [seen(SUMMARY)], now=NOW)
    assert verdict.status is GoalStatus.NOT_DONE


def test_a_missing_output_contradicts_the_claim(tmp_path):
    made = tmp_path / "report.docx"
    made.write_bytes(b"the report")
    evidence = Evidence.of_artifact(
        CELL.id, made, step="t1", capability="doc.convert@1.1.0", observed_at=NOW
    )
    made.unlink()  # gone before the final check: the earlier check proves nothing now
    verdict = assess(GoalContract((CELL,)), [evidence], now=NOW)
    assert verdict.status is GoalStatus.CONTRADICTED
    assert "no longer there" in verdict.requirements[0].reason


def test_an_output_changed_since_it_was_checked_is_not_proof(tmp_path):
    made = tmp_path / "report.docx"
    made.write_bytes(b"the report")
    evidence = Evidence.of_artifact(
        CELL.id, made, step="t1", capability="doc.convert@1.1.0", observed_at=NOW
    )
    made.write_bytes(b"something else entirely")
    verdict = assess(GoalContract((CELL,)), [evidence], now=NOW)
    assert verdict.status is GoalStatus.UNVERIFIABLE
    assert verdict.requirements[0].state is State.STALE
    assert "changed since" in verdict.requirements[0].reason


def test_an_unchanged_output_still_holds_at_the_final_check(tmp_path):
    made = tmp_path / "report.docx"
    made.write_bytes(b"the report")
    evidence = Evidence.of_artifact(
        CELL.id, made, step="t1", capability="doc.convert@1.1.0", observed_at=NOW
    )
    assert assess(GoalContract((CELL,)), [evidence], now=NOW + 5).status is GoalStatus.COMPLETED


def test_wrong_content_contradicts_the_claim():
    wrong = seen(CELL, holds=False, why="C7 holds 12, the rows add up to 15")
    verdict = assess(GoalContract((CELL,)), [wrong], now=NOW)
    assert verdict.status is GoalStatus.CONTRADICTED
    assert verdict.contradicted == (("the cell set", "C7 holds 12, the rows add up to 15"),)


def test_stale_evidence_is_not_proof():
    """A calendar read-back from an hour ago does not show the event as it is now."""
    old = seen(CELL, origin=Origin.READBACK, at=NOW - 3600, valid_for_s=900)
    verdict = assess(GoalContract((CELL,)), [old], now=NOW)
    assert verdict.status is GoalStatus.UNVERIFIABLE
    assert verdict.requirements[0].state is State.STALE


def test_an_unchecked_constraint_is_never_completed():
    verdict = assess(GoalContract((CELL, COVERS)), [seen(CELL)], now=NOW)
    assert verdict.status is GoalStatus.PARTIAL
    assert not verdict.accepts_completion


def test_a_broken_constraint_contradicts_the_claim():
    left_out = seen(COVERS, holds=False, why="C6 holds a number the range leaves out")
    verdict = assess(GoalContract((CELL, COVERS)), [seen(CELL), left_out], now=NOW)
    assert verdict.status is GoalStatus.CONTRADICTED


def test_inconclusive_evidence_cannot_establish_the_goal():
    unsure = seen(COVERS, holds=None, why="C4 in the summed range is empty")
    verdict = assess(GoalContract((CELL, COVERS)), [seen(CELL), unsure], now=NOW)
    assert verdict.status is GoalStatus.UNVERIFIABLE
    assert verdict.requirements[1].state is State.INCONCLUSIVE


def test_valid_partial_work_is_reported_accurately():
    papers = Requirement("capability:arxiv.search", "papers found")
    verdict = assess(GoalContract((papers, SUMMARY)), [seen(papers)], now=NOW)
    assert verdict.status is GoalStatus.PARTIAL
    assert verdict.done == ("papers found",)
    assert verdict.not_done == ("the summary you asked for",)
    assert verdict.summary() == "Done: papers found. Not done: the summary you asked for."


def test_a_quality_score_never_satisfies_or_overrides_a_hard_requirement():
    failed = seen(CELL, holds=False, why="the cell is empty")
    praised = seen(CELL, origin=Origin.QUALITY)
    assert assess(GoalContract((CELL,)), [failed, praised], now=NOW).status is (
        GoalStatus.CONTRADICTED
    )
    assert assess(GoalContract((CELL,)), [praised], now=NOW).status is GoalStatus.NOT_DONE


def test_a_quality_requirement_is_met_only_by_a_quality_assessment():
    tone = Requirement("quality:tone", "a friendly tone", Kind.QUALITY)
    assert assess(GoalContract((tone,)), [seen(tone, origin=Origin.QUALITY)], now=NOW).status is (
        GoalStatus.COMPLETED
    )


def test_handed_over_is_its_own_outcome():
    verdict = assess(
        GoalContract((CELL, SUMMARY)), [seen(CELL)], now=NOW, handed_over="sign in to the site"
    )
    assert verdict.status is GoalStatus.HANDED_OVER
    assert "sign in to the site" in verdict.summary()


def test_a_contract_with_nothing_to_check_is_not_completed():
    verdict = assess(GoalContract(()), [seen(CELL)], now=NOW)
    assert verdict.status is GoalStatus.UNVERIFIABLE
    assert not verdict.accepts_completion


def test_evidence_needs_a_reason():
    with pytest.raises(ValueError, match="reason"):
        seen(CELL, why="  ")


def test_requirement_ids_are_unique():
    with pytest.raises(ValueError, match="twice"):
        GoalContract((CELL, CELL))


def test_the_trace_detail_holds_no_words_only_ids_and_states():
    wrong = seen(CELL, holds=False, why="C7 holds 12, the rows add up to 15")
    detail = assess(GoalContract((CELL, SUMMARY)), [wrong], now=NOW).as_trace_detail()
    encoded = json.dumps(detail)
    assert detail["status"] == "contradicted"
    assert detail["requirements"] == [
        {"id": "capability:xlsx.set_cell", "kind": "deliverable", "state": "contradicted",
         "origins": ["check"]},
        {"id": "ask:summary", "kind": "deliverable", "state": "missing", "origins": []},
    ]  # fmt: skip
    assert "C7" not in encoded and "the cell set" not in encoded and "summary you" not in encoded


# ------------------------------------------------- a failed ACTION is never repeated as a repair


@check("w01_test_fails_repairably")
def _fails_repairably(result, params, context):
    return CheckResult.failed("a retry might help, says the check", repairable=True)


ACTION = {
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
    },  # fmt: skip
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
    "verifier": ["changes_are_journalled", "w01_test_fails_repairably"],
    "handler": {"entrypoint": "action_tools:sort_by_extension", "sandbox": False},
}


def test_a_failed_action_is_never_repeated_even_when_its_check_says_a_retry_might_help(
    tmp_path, monkeypatch
):
    from vesper.core import executor as executor_module

    applied: list[int] = []
    real = executor_module._action_handler

    class Counting:
        """The real handler, with every apply counted: a repeat would show here."""

        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def apply(self, *args, **kwargs):
            applied.append(1)
            return self._inner.apply(*args, **kwargs)

    monkeypatch.setattr(executor_module, "_action_handler", lambda spec: Counting(real(spec)))
    folder = tmp_path / "Downloads"
    folder.mkdir()
    for name in ("a.pdf", "b.jpg"):
        (folder / name).write_bytes(name.encode())
    spec = CapabilitySpec.from_mapping(ACTION, source="test.yaml")
    executor = Executor(runs_root=tmp_path / "runs")
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    with UndoJournal(tmp_path / "undo", trash=lambda p: p.rename(bin_ / p.name)) as journal:
        plan = executor.plan_action(spec, {"folder": str(folder)}).plan
        execution = executor.execute(
            spec, {"folder": str(folder)}, journal=journal, trace_id="t1", plan=plan
        )
        assert execution.status is ExecutionStatus.VERIFICATION_FAILED
        assert applied == [1]  # applied once: the check's "retry might help" is not a licence
        assert len(execution.attempts) == 1
        assert len(journal.plan("t1")) == 4  # two folders made, two files moved: once each
