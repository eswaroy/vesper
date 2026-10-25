"""W01: a browser task's goal, beyond "the steps it took were reported".

``task_ran_as_reported`` passes a task that finished and one that stopped and said why: both are
honest reports. Before W01 both then read "Done". Neither is: a task that stopped (a question, a
human check, a step that is the person's, a limit reached) leaves the rest to the person, and a
task that finished rests on the planner's own "done", which is never evidence (the roadmap's
W01: "instead of trusting the planner's done response"). ``task_reached_its_end`` says which.
"""

from types import SimpleNamespace

import pytest

from vesper.capabilities.spec import CapabilityClass
from vesper.core import goals
from vesper.core.executor import Attempt, Execution, ExecutionStatus
from vesper.verify.contract import CheckOutcome
from vesper.verify.dispatch import CheckRun, Verification
from vesper.verify.goal import Finding, GoalContext, GoalStatus, get_goal_check

NOW = 1_800_000_000.0
TASK = SimpleNamespace(
    id="browser.task", version="1.1.0", capability_class=CapabilityClass.ACTION,
    output_schema={"properties": {}}, steps=(), goal_checks=("task_reached_its_end",),
    intent=SimpleNamespace(examples=(), triggers=()),
)  # fmt: skip


def ran(result):
    run = CheckRun("task_ran_as_reported", CheckOutcome.PASSED, "reported", 1.0, False, 0.1)
    verification = Verification("browser.task", CheckOutcome.PASSED, 1.0, (run,), 0.1)
    attempt = Attempt(1, ExecutionStatus.SUCCEEDED, 1.0, None, value=result,
                      verification=verification)  # fmt: skip
    return Execution("browser.task", "1.1.0", ExecutionStatus.SUCCEEDED, {}, "r", None,
                     (attempt,), "said")  # fmt: skip


def outcome(**result):
    return {"steps": [{"kind": "open", "did": "opened amazon.in"}], "finished": False,
            "said": "", "question": "", "stopped": ""} | result  # fmt: skip


def verdict(**result):
    return goals.of_request(TASK, ran(outcome(**result)), trace_id="t", now=NOW)


def test_a_finished_task_rests_on_the_planners_word_and_is_not_confirmed():
    judged = verdict(finished=True, said="the first result is open")
    assert judged.status is GoalStatus.UNVERIFIABLE
    assert "the planner said it is done ('the first result is open')" in judged.summary()


def test_a_task_that_asks_a_question_is_over_to_you():
    judged = verdict(question="Which size?", stopped="a question for you")
    assert judged.status is GoalStatus.HANDED_OVER
    assert "Over to you: it asks you: Which size?" in judged.summary()


@pytest.mark.parametrize("stopped", [
    "the page asks you to prove you are a person: that is yours",
    "the next step would buy something: that one is yours to do",
    "the task reached its limit of 15 steps",
    "no next step: no usable answer",
    "the step could not be taken: the button is gone",
])  # fmt: skip
def test_a_task_that_stopped_leaves_the_rest_to_you(stopped):
    judged = verdict(stopped=stopped)
    assert judged.status is GoalStatus.HANDED_OVER
    assert f"Over to you: it stopped: {stopped}" in judged.summary()
    assert judged.summary().count(stopped) == 1  # said once, as the person's, not also unsure


def test_the_check_says_nothing_of_a_result_that_is_not_a_tasks():
    check = get_goal_check("task_reached_its_end")
    assert list(check({"done": "x"}, {}, GoalContext(spec=None))) == []


def test_a_finding_that_hands_over_makes_the_verdict_over_to_you_with_its_reason():
    finding = Finding("x", "a label", None, "sign in first", over_to_you=True)
    assert finding.over_to_you and not Finding("x", "a label", True, "why").over_to_you


def test_browser_task_and_routine_run_name_the_goal_check():
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry

    by_id = Registry.load(embedder=RealisticEmbedder()).by_id
    for capability in ("browser.task", "routine.run"):
        assert by_id[capability].goal_checks == ("task_reached_its_end",), capability
