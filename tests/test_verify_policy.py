"""Repair, escalate or surface — and the cases where each of those would be wrong."""

import pytest

from vesper.verify.contract import CheckOutcome
from vesper.verify.dispatch import CheckRun, Verification
from vesper.verify.policy import MAX_REPAIRS, Action, next_action, repair_brief


def verification(*runs: CheckRun) -> Verification:
    outcomes = {run.outcome for run in runs}
    if CheckOutcome.FAILED in outcomes:
        outcome = CheckOutcome.FAILED
    elif CheckOutcome.BROKEN in outcomes:
        outcome = CheckOutcome.BROKEN
    else:
        outcome = CheckOutcome.PASSED
    return Verification("pdf.to_docx", outcome, 0.0, runs, 1.0)


def passing(name="a"):
    return CheckRun(name, CheckOutcome.PASSED, "fine", 1.0, False, 0.1)


def failing(name="pages", reason="0-page docx", *, repairable=True):
    return CheckRun(name, CheckOutcome.FAILED, reason, 0.0, repairable, 0.1)


def broken(name="pages", reason="TypeError: bad check"):
    return CheckRun(name, CheckOutcome.BROKEN, reason, 0.0, False, 0.1)


def test_a_passing_verification_is_accepted():
    decision = next_action(verification(passing()))
    assert decision.action is Action.ACCEPT
    assert not decision.escalates


def test_a_repairable_failure_repairs_first():
    decision = next_action(verification(failing()), repairs_so_far=0)
    assert decision.action is Action.REPAIR
    assert "attempt 1 of 2" in decision.reason
    assert "0-page docx" in decision.reason  # the specific reason travels with it


def test_repair_is_capped_and_then_escalates_exactly_once():
    # A third attempt is a signal, not a fix.
    assert (
        next_action(verification(failing()), repairs_so_far=MAX_REPAIRS).action is Action.ESCALATE
    )


def test_an_unrepairable_failure_escalates_without_wasting_repairs():
    decision = next_action(verification(failing(repairable=False)))
    assert decision.action is Action.ESCALATE
    assert "not repairable by retry" in decision.reason


def test_one_unrepairable_failure_makes_the_whole_verification_unrepairable():
    combined = verification(failing("a"), failing("b", repairable=False))
    assert next_action(combined).action is Action.ESCALATE


def test_a_broken_check_surfaces_rather_than_escalating():
    # Our code failed, not the output. A stronger model cannot fix our bug, and
    # escalating spends money to learn nothing.
    decision = next_action(verification(broken()))
    assert decision.action is Action.SURFACE
    assert "could not be verified" in decision.reason


def test_with_no_higher_tier_a_failure_surfaces_with_a_diagnosis():
    decision = next_action(verification(failing(repairable=False)), can_escalate=False)
    assert decision.action is Action.SURFACE
    assert "0-page docx" in decision.reason


def test_with_no_higher_tier_repairs_still_run_first():
    decision = next_action(verification(failing()), repairs_so_far=0, can_escalate=False)
    assert decision.action is Action.REPAIR

    exhausted = next_action(verification(failing()), repairs_so_far=2, can_escalate=False)
    assert exhausted.action is Action.SURFACE
    assert "no higher tier" in exhausted.reason


def test_every_unhappy_decision_carries_the_underlying_reason():
    # Whatever the route -- repair, escalate or surface -- the person and the next
    # tier both see what the check actually said. Never a bare error.
    cases = {
        "0-page docx": [verification(failing()), verification(failing(repairable=False))],
        "bad check": [verification(broken())],
    }
    for expected, group in cases.items():
        for case in group:
            for repairs in (0, MAX_REPAIRS):
                for can_escalate in (True, False):
                    decision = next_action(case, repairs_so_far=repairs, can_escalate=can_escalate)
                    assert decision.action is not Action.ACCEPT
                    assert expected in decision.reason, decision


def test_the_repair_brief_is_the_reasons_verbatim():
    # Paraphrasing a check's reason is how a repair loop starts fixing the wrong thing.
    brief = repair_brief(verification(failing("pages", "produced a 0-page docx")))
    assert brief == "- pages: produced a 0-page docx"


@pytest.mark.parametrize("action", list(Action))
def test_every_action_is_a_plain_string_for_the_trace(action):
    assert isinstance(action.value, str)
