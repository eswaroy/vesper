"""W16: progress from observed answers only (core/progress.py). Each test names the false claim
it prevents: mastery from time spent, mastery over conflicting evidence, a state with no reason."""

from vesper.core import progress

DAY = 86400.0


def _attempt(n, verdict, *, item=None, skill="dot product", at=None, corrected=""):
    return progress.Evidence(
        id=n,
        item_id=item if item is not None else n,
        skill=skill,
        verdict=verdict,
        corrected=corrected,
        at=at or n * 3600.0,
    )


def test_nothing_checked_is_not_started_whatever_else_happened():
    state = progress.skill_state([_attempt(1, "unchecked"), _attempt(2, "unchecked")])
    assert state.name == "not started" and state.evidence == []


def test_three_right_answers_on_two_questions_in_a_row_is_demonstrated_and_says_which():
    state = progress.skill_state(
        [
            _attempt(1, "correct", item=1),
            _attempt(2, "correct", item=2),
            _attempt(3, "correct", item=2),
        ]
    )
    assert state.name == "demonstrated"
    assert state.evidence == [1, 2, 3] and "3 right in a row" in state.why


def test_the_same_question_answered_three_times_is_not_demonstrated():
    state = progress.skill_state([_attempt(n, "correct", item=1) for n in (1, 2, 3)])
    assert state.name != "demonstrated" and "different questions" in state.why


def test_a_recent_wrong_answer_means_mixed_never_demonstrated():
    """The roadmap's acceptance: conflicting evidence does not produce a false mastery claim."""
    attempts = [
        _attempt(1, "correct", item=1),
        _attempt(2, "correct", item=2),
        _attempt(3, "correct", item=3),
        _attempt(4, "incorrect", item=4),
    ]
    state = progress.skill_state(attempts)
    assert state.name == "mixed" and 4 in state.evidence


def test_partly_right_is_not_right():
    attempts = [
        _attempt(1, "correct", item=1),
        _attempt(2, "partial", item=2),
        _attempt(3, "correct", item=3),
    ]
    assert progress.skill_state(attempts).name != "demonstrated"


def test_mostly_wrong_is_struggling():
    attempts = [_attempt(n, "incorrect", item=n) for n in (1, 2, 3)] + [
        _attempt(4, "correct", item=4)
    ]
    assert progress.skill_state(attempts).name == "struggling"


def test_the_owners_correction_wins_over_the_checker_and_is_said():
    attempts = [
        _attempt(1, "correct", item=1),
        _attempt(2, "correct", item=2),
        _attempt(3, "incorrect", item=3, corrected="correct"),
    ]
    state = progress.skill_state(attempts)
    assert state.name == "demonstrated" and "corrected by you" in state.why


def test_unchecked_answers_neither_help_nor_hurt():
    attempts = [
        _attempt(1, "correct", item=1),
        _attempt(2, "unchecked", item=2),
        _attempt(3, "correct", item=3),
        _attempt(4, "unchecked", item=4),
        _attempt(5, "correct", item=5),
    ]
    state = progress.skill_state(attempts)
    assert state.name == "demonstrated" and 2 not in state.evidence


def test_the_checkpoint_is_every_skill_of_the_level_demonstrated():
    ladder = ("vector addition", "dot product")
    done = [_attempt(n, "correct", item=n, skill="dot product") for n in (1, 2, 3)]
    report = progress.goal_report(ladder, done)
    assert (
        report["checkpoint"] is False and report["skills"]["vector addition"].name == "not started"
    )
    both = done + [_attempt(n, "correct", item=n, skill="vector addition") for n in (4, 5, 6)]
    assert progress.goal_report(ladder, both)["checkpoint"] is True


def test_a_level_up_is_proposed_only_at_the_checkpoint_with_its_evidence():
    ladder = ("dot product",)
    done = [_attempt(n, "correct", item=n) for n in (1, 2, 3)]
    proposals = progress.proposals(
        ladder, done, level="beginner", minutes_week=120, now=10 * 3600.0, last_practice=3 * 3600.0
    )
    assert [p.kind for p in proposals] == ["level_up"]
    assert proposals[0].evidence == [1, 2, 3]
    assert (
        progress.proposals(
            ladder,
            done,
            level="advanced",
            minutes_week=120,
            now=10 * 3600.0,
            last_practice=3 * 3600.0,
        )
        == []
    )


def test_struggling_proposes_easier_practice_never_a_silent_change():
    ladder = ("dot product",)
    attempts = [_attempt(n, "incorrect", item=n) for n in range(1, 7)]
    kinds = {
        p.kind
        for p in progress.proposals(
            ladder,
            attempts,
            level="intermediate",
            minutes_week=120,
            now=7 * 3600.0,
            last_practice=6 * 3600.0,
        )
    }
    assert kinds == {"level_down"}


def test_no_practice_for_two_weeks_proposes_a_lighter_pace():
    ladder = ("dot product",)
    attempts = [_attempt(1, "correct", item=1, at=0.0)]
    proposals = progress.proposals(
        ladder, attempts, level="beginner", minutes_week=180, now=15 * DAY, last_practice=0.0
    )
    assert [(p.kind, p.minutes_week) for p in proposals] == [("pace_down", 120)]


def test_time_spent_is_never_an_input():
    """There is no parameter for time spent: only answers and when they were given."""
    import inspect

    for function in (progress.skill_state, progress.goal_report, progress.proposals):
        names = set(inspect.signature(function).parameters)
        assert not names & {"minutes_spent", "time_spent", "duration", "seconds"}
