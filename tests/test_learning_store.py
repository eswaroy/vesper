"""W16: the learning store (memory/learning.py): goals, materials, items, attempts, corrections
and proposals, with forget reaching everything a request made."""

import pytest

from vesper.core import practice, progress
from vesper.memory import learning


@pytest.fixture
def store(tmp_path):
    with learning.LearningStore(tmp_path / "learning.sqlite") as kept:
        yield kept


def _goal(store, topic="linear algebra", **kw):
    goal, _ = store.add_goal(
        topic,
        practice.track_of(topic),
        kw.pop("level", "beginner"),
        kw.pop("minutes_week", 120),
        source_trace=kw.pop("trace", "t1"),
    )
    return goal


def test_a_goal_is_kept_once_per_topic_and_said_when_it_was_already_there(store):
    first, made = store.add_goal("Linear Algebra", "math", "beginner", 120, source_trace="t1")
    again, made_again = store.add_goal(
        "linear  algebra", "math", "beginner", 120, source_trace="t2"
    )
    assert made and not made_again and first.id == again.id
    assert [g.topic for g in store.goals()] == ["Linear Algebra"]


def test_goals_are_found_by_their_words(store):
    algebra = _goal(store)
    python = _goal(store, "python")
    assert store.find_goals("quiz me on linear algebra") == [algebra]
    assert store.find_goals("give me a python exercise") == [python]
    assert store.find_goals("quiz me") == []


def test_the_open_item_is_the_newest_one_not_yet_answered(store):
    goal = _goal(store)
    first = store.add_item(
        goal.id, practice.make_item("math", "beginner", "mean", seed=1), seed=1, source_trace="t2"
    )
    second = store.add_item(
        goal.id, practice.make_item("math", "beginner", "mean", seed=2), seed=2, source_trace="t3"
    )
    assert store.open_item().id == second
    verdict = practice.Verdict("correct", "Right.", "exact numbers")
    store.add_attempt(second, "3", verdict, source_trace="t4")
    assert store.open_item().id == first
    item = store.item(first)
    assert item.prompt.startswith("What is the mean")
    assert item.as_practice().answer == store.item(first).as_practice().answer


def test_attempts_become_progress_evidence_with_the_owners_correction(store):
    goal = _goal(store)
    item = store.add_item(
        goal.id, practice.make_item("math", "beginner", "mean", seed=1), seed=1, source_trace="t2"
    )
    attempt = store.add_attempt(
        item, "4", practice.Verdict("incorrect", "No.", "exact numbers"), source_trace="t3"
    )
    store.correct(attempt, "correct", "I wrote 4.0, the same")
    [evidence] = store.evidence(goal.id)
    assert isinstance(evidence, progress.Evidence)
    assert evidence.verdict == "incorrect" and evidence.corrected == "correct"
    row = store.attempt(attempt)
    assert row.corrected_why == "I wrote 4.0, the same" and row.corrected_at > 0


def test_a_correction_must_be_a_verdict(store):
    goal = _goal(store)
    item = store.add_item(
        goal.id, practice.make_item("math", "beginner", "mean", seed=1), seed=1, source_trace="t2"
    )
    attempt = store.add_attempt(
        item, "4", practice.Verdict("incorrect", "No.", "x"), source_trace="t3"
    )
    with pytest.raises(learning.LearningError):
        store.correct(attempt, "brilliant", "")


def test_a_proposal_is_kept_once_while_open_and_decided_once(store):
    goal = _goal(store)
    proposal = progress.Proposal(
        "level_up", "every beginner skill is demonstrated", [1, 2, 3], level="intermediate"
    )
    first = store.add_proposal(goal.id, proposal)
    assert store.add_proposal(goal.id, proposal) == first
    assert [p.id for p in store.proposals(goal.id)] == [first]
    decided = store.decide(first, accept=True)
    assert decided.state == "accepted" and decided.level == "intermediate"
    with pytest.raises(learning.LearningError):
        store.decide(first, accept=False)


def test_materials_keep_their_excerpts_and_whether_each_may_leave(store):
    goal = _goal(store, "transformers")
    material = store.add_material(
        goal.id,
        "paper",
        "1706.03762",
        "Attention Is All You Need",
        [
            ("3.2 Attention", "Attention is a function.", "NORMAL", False),
            ("Notes", "private words", "HIGH", True),
        ],
        source_trace="t2",
    )
    excerpts = store.excerpts(goal.id)
    assert [e["material_id"] for e in excerpts] == [material.id, material.id]
    assert [(e["may_leave"]) for e in excerpts] == [True, False]
    assert excerpts[0]["title"] == "Attention Is All You Need > 3.2 Attention"


def test_forgetting_a_request_removes_exactly_what_it_made(store):
    goal = _goal(store, trace="made-goal")
    item = store.add_item(
        goal.id,
        practice.make_item("math", "beginner", "mean", seed=1),
        seed=1,
        source_trace="made-item",
    )
    store.add_attempt(
        item, "4", practice.Verdict("incorrect", "No.", "x"), source_trace="made-attempt"
    )
    assert store.forget_traces({"made-attempt"}) == 1
    assert store.attempts(goal.id) == [] and store.item(item) is not None
    store.forget_traces({"made-goal"})
    assert store.goals() == [] and store.item(item) is None


def test_deleting_a_goal_removes_its_whole_history(store):
    goal = _goal(store)
    item = store.add_item(
        goal.id, practice.make_item("math", "beginner", "mean", seed=1), seed=1, source_trace="t2"
    )
    store.add_attempt(item, "4", practice.Verdict("incorrect", "No.", "x"), source_trace="t3")
    counts = store.delete_goal(goal.id)
    assert counts == {"goals": 1, "items": 1, "attempts": 1, "materials": 0, "proposals": 0}
    assert store.goals() == []


def test_the_store_is_encrypted_with_the_trace_key_when_given(tmp_path):
    from vesper.memory import sqlite as db

    key = "ab" * 32
    with learning.LearningStore(tmp_path / "secret.sqlite", key=key) as kept:
        _goal(kept)
    assert db.is_encrypted(tmp_path / "secret.sqlite")
