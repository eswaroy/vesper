"""W16: the learning checks (verify/checks/learning.py) pass what the store holds and catch a
result that says otherwise: a question at the wrong level, a verdict that is not the stored one,
a progress state the rules do not give, an excerpt that may not leave, a citation not given."""

from vesper.capabilities.models.explain import GENERATED_NOTE
from vesper.capabilities.tools import learning as tools
from vesper.core import practice
from vesper.memory import learning
from vesper.verify.checks import learning as checks
from vesper.verify.contract import CheckContext

CONTEXT = CheckContext(spec=None)  # these checks read the store, never the spec


def _ok(result):
    return result.passed


def test_practice_at_the_goals_level_passes_and_another_level_fails():
    tools.goal(topic="linear algebra", level="beginner", _request_id="t")
    result = tools.practice(topic="linear algebra", count=2, _request_id="t")
    assert _ok(checks.practice_matches_the_goal(result, {}, CONTEXT))
    with learning.LearningStore(key=None) as store:
        store.conn.execute("UPDATE items SET level='advanced' WHERE id=?",
                           (result["item_ids"][0],))  # fmt: skip
    assert not _ok(checks.practice_matches_the_goal(result, {}, CONTEXT))


def test_a_verdict_that_is_not_the_stored_one_fails():
    tools.goal(topic="linear algebra", _request_id="t")
    tools.practice(topic="linear algebra", count=1, _request_id="t")
    result = tools.answer(given="12345", item=0, attempt=0, _request_id="t")
    params = {"given": "12345"}
    assert _ok(checks.answer_marked_as_kept(result, params, CONTEXT))
    assert not _ok(checks.answer_marked_as_kept({**result, "verdict": "correct"}, params, CONTEXT))


def test_a_stored_verdict_its_rules_disagree_with_fails():
    tools.goal(topic="linear algebra", _request_id="t")
    tools.practice(topic="linear algebra", count=1, _request_id="t")
    result = tools.answer(given="12345", item=0, attempt=0, _request_id="t")
    with learning.LearningStore(key=None) as store:
        store.conn.execute("UPDATE attempts SET verdict='correct'")
    tampered = {**result, "verdict": "correct"}
    assert not _ok(checks.answer_marked_as_kept(tampered, {"given": "12345"}, CONTEXT))


def test_a_progress_state_the_rules_do_not_give_fails():
    tools.goal(topic="linear algebra", _request_id="t")
    result = tools.progress(topic="linear algebra")
    assert _ok(checks.learning_progress_holds(result, {}, CONTEXT))
    first = practice.skills("math", "beginner")[0]
    lied = result["said"].replace(f"{first}: not started", f"{first}: demonstrated")
    assert not _ok(checks.learning_progress_holds({**result, "said": lied}, {}, CONTEXT))


def test_an_excerpt_that_may_not_leave_given_on_fails():
    made = tools.goal(topic="transformers", _request_id="t")
    with learning.LearningStore(key=None) as store:
        store.add_material(
            made["goal_id"],
            "file",
            "x",
            "n.md",
            [
                ("A", "attention relates positions", "NORMAL", False),
                ("B", "attention and my private health notes", "HIGH", True),
            ],
        )
        rows = store.excerpts(made["goal_id"])
    good = {"excerpts": [{"n": 1, "title": rows[0]["title"], "text": rows[0]["text"]}]}
    bad = {"excerpts": [{"n": 1, "title": rows[1]["title"], "text": rows[1]["text"]}]}
    assert _ok(checks.learning_excerpts_may_leave(good, {}, CONTEXT))
    assert not _ok(checks.learning_excerpts_may_leave(bad, {}, CONTEXT))


def test_an_explanation_citing_what_was_not_given_fails_and_generated_must_say_so():
    params = {"excerpts": [{"n": 1, "title": "t", "text": "x"}]}
    assert _ok(
        checks.explanation_cites_its_excerpts(
            {"answer": "A [1].", "mode": "materials"}, params, CONTEXT
        )
    )
    assert not _ok(
        checks.explanation_cites_its_excerpts(
            {"answer": "A [2].", "mode": "materials"}, params, CONTEXT
        )
    )
    assert not _ok(
        checks.explanation_cites_its_excerpts({"answer": "A.", "mode": "generated"}, {}, CONTEXT)
    )
    assert _ok(
        checks.explanation_cites_its_excerpts(
            {"answer": f"A.\n\n{GENERATED_NOTE}", "mode": "generated"}, {}, CONTEXT
        )
    )


def test_a_plan_over_the_time_given_fails():
    tools.goal(topic="linear algebra", minutes_week=120, _request_id="t")
    result = tools.plan(topic="linear algebra")
    assert _ok(checks.study_plan_fits(result, {}, CONTEXT))
    assert not _ok(checks.study_plan_fits({**result, "minutes_each": 200}, {}, CONTEXT))


def test_a_goal_whose_stored_topic_differs_fails():
    result = tools.goal(topic="linear algebra", _request_id="t")
    assert _ok(checks.learning_goal_is_kept(result, {"topic": "linear algebra"}, CONTEXT))
    assert not _ok(checks.learning_goal_is_kept(result, {"topic": "calculus"}, CONTEXT))
