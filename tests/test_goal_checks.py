"""W01: goal checks, what a spec says to look at beyond its own output checks.

A spec's ``verifier`` says whether the operation's output is right; its ``goal_checks`` say
whether the request it served is met (a total that covers its column, a draft that says
"attached" and has nothing attached). Each check returns findings, or nothing when it does not
apply; each finding is a constraint on the request's goal verdict. A goal check that raises can
say nothing, and that is never a pass.
"""

from types import SimpleNamespace

import pytest

from vesper.capabilities.registry import startup_problems
from vesper.capabilities.spec import CapabilitySpec, SpecError
from vesper.core import goals
from vesper.core.executor import Attempt, Execution, ExecutionStatus
from vesper.verify.contract import CheckOutcome
from vesper.verify.dispatch import CheckRun, Verification
from vesper.verify.goal import Finding, GoalContext, GoalStatus, goal_check

NOW = 1_800_000_000.0
SPEC = {
    "id": "test.write_total",
    "version": "1.0.0",
    "class": "TOOL",
    "intent": {
        "description": "Write a total into a sheet",
        "examples": ["write the total", "put the sum in", "total the column"],
    },
    "input_schema": {
        "type": "object",
        "required": ["column"],
        "properties": {"column": {"type": "string"}},
    },
    "output_schema": {"type": "object", "properties": {"written": {"type": "string"}}},
    "side_effects": "NONE",
    "reversible": True,
    "confirmation": "AUTO",
    "verifier": ["output_matches_schema"],
    "handler": {"entrypoint": "executor_tools:echo", "sandbox": False},
}


def spec(**changes):
    return CapabilitySpec.from_mapping(dict(SPEC, **changes), source="test.yaml")


@goal_check("w01_test_total_covers")
def _covers(result, params, context):
    if result.get("written") is None:
        return ()  # nothing written: the check does not apply
    holds = result["written"] == "=SUM(C2:C6)"
    return (Finding("formula_covers_its_column", "the total covers the column's numbers",
                    holds, "C2:C6 holds every number" if holds else "C6 is left out"),)  # fmt: skip


@goal_check("w01_test_sees_context")
def _context(result, params, context):
    return (Finding("context_seen", "the context reached the check",
                    context.words == "do the same for oct" and context.earlier == {"x": 1},
                    f"words {context.words!r}, earlier {context.earlier!r}"),)  # fmt: skip


@goal_check("w01_test_breaks")
def _breaks(result, params, context):
    raise KeyError("sheet")


def ran(value, status=ExecutionStatus.SUCCEEDED):
    passed = status is ExecutionStatus.SUCCEEDED
    run = CheckRun("output_matches_schema", CheckOutcome.PASSED if passed else CheckOutcome.FAILED,
                   "shape", 1.0 if passed else 0.0, False, 0.1)  # fmt: skip
    verification = Verification("test.write_total", run.outcome, run.score, (run,), 0.1)
    attempt = Attempt(1, status, 1.0, None, value=value, verification=verification)
    return Execution("test.write_total", "1.0.0", status, {}, "r1", None, (attempt,), "said")


# ------------------------------------------------------------------ the spec field
def test_a_spec_may_name_goal_checks_and_none_is_the_default():
    assert spec().goal_checks == ()
    assert spec(goal_checks=["w01_test_total_covers"]).goal_checks == ("w01_test_total_covers",)


@pytest.mark.parametrize("bad", ["w01_test_total_covers", ["a", "a"], [""], [3]])
def test_goal_checks_must_be_a_list_of_distinct_names(bad):
    with pytest.raises(SpecError, match="goal_checks"):
        spec(goal_checks=bad)


def test_the_registry_refuses_a_goal_check_nothing_registers():
    problems = startup_problems([spec(goal_checks=["w01_no_such_goal_check"])])
    assert any("goal_checks names no such goal check: w01_no_such_goal_check" in p
               for p in problems)  # fmt: skip


# ------------------------------------------------------------------ on the verdict
def test_a_finding_that_holds_is_a_met_constraint():
    checked = spec(goal_checks=["w01_test_total_covers"])
    verdict = goals.of_request(checked, ran({"written": "=SUM(C2:C6)"}), trace_id="t", now=NOW)
    assert verdict.status is GoalStatus.COMPLETED
    assert [r["id"] for r in verdict.as_trace_detail()["requirements"]] == [
        "capability:test.write_total", "constraint:formula_covers_its_column"]  # fmt: skip


def test_a_finding_that_does_not_hold_contradicts_the_goal():
    checked = spec(goal_checks=["w01_test_total_covers"])
    verdict = goals.of_request(checked, ran({"written": "=SUM(C2:C5)"}), trace_id="t", now=NOW)
    assert verdict.status is GoalStatus.CONTRADICTED
    assert verdict.contradicted == (("the total covers the column's numbers", "C6 is left out"),)


def test_a_check_that_does_not_apply_adds_nothing():
    checked = spec(goal_checks=["w01_test_total_covers"])
    verdict = goals.of_request(checked, ran({"written": None}), trace_id="t", now=NOW)
    assert verdict.status is GoalStatus.COMPLETED
    assert len(verdict.requirements) == 1


def test_a_goal_check_that_breaks_can_say_nothing_and_is_never_a_pass():
    checked = spec(goal_checks=["w01_test_breaks"])
    verdict = goals.of_request(checked, ran({"written": "x"}), trace_id="t", now=NOW)
    assert verdict.status is GoalStatus.UNVERIFIABLE
    assert "w01_test_breaks broke (KeyError" in verdict.summary()


def test_no_goal_check_runs_on_an_output_that_failed_its_own_checks():
    checked = spec(goal_checks=["w01_test_breaks"])
    failed = ran({"written": "x"}, ExecutionStatus.VERIFICATION_FAILED)
    verdict = goals.of_request(checked, failed, trace_id="t", now=NOW)
    assert verdict.status is GoalStatus.CONTRADICTED and len(verdict.requirements) == 1


def test_a_goal_check_is_given_the_words_and_the_request_it_repeats():
    checked = spec(goal_checks=["w01_test_sees_context"])
    verdict = goals.of_request(checked, ran({"written": "x"}), trace_id="t", now=NOW,
                               text="do the same for oct", earlier={"x": 1},
                               registry=SimpleNamespace(by_id={}))  # fmt: skip
    assert verdict.status is GoalStatus.COMPLETED, verdict.summary()


def test_a_finding_needs_a_reason_and_a_label():
    with pytest.raises(ValueError, match="reason"):
        Finding("x", "a label", True, " ")
    with pytest.raises(ValueError, match="label"):
        Finding("x", "", True, "why")


def test_the_context_defaults_to_no_words_and_no_earlier_request():
    context = GoalContext(spec=None)
    assert context.words == "" and context.earlier is None
