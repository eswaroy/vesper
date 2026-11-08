"""W16: the learning capabilities' handlers (capabilities/tools/learning.py), on a scratch store
(conftest keeps every test off the owner's). No model, no network, no sandbox: code checks get
a stand-in runner."""

import pytest

from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.tools import learning as tools
from vesper.core import practice
from vesper.memory import learning


def _goal(topic="linear algebra", level="beginner", minutes=120, trace="t-goal"):
    return tools.goal(
        topic=topic, level=level, minutes_week=minutes, checkpoint_weeks=2, _request_id=trace
    )


def _store():
    return learning.LearningStore(key=None)


def test_a_goal_is_kept_with_its_track_and_said():
    result = _goal()
    assert result["goal_id"] and "linear algebra" in result["said"]
    assert "math" in result["said"] and "beginner" in result["said"]
    again = _goal()
    assert again["goal_id"] == result["goal_id"] and "already" in again["said"]


def test_a_critical_topic_is_refused_and_nothing_is_kept():
    with pytest.raises(PreconditionError):
        _goal(topic="my card 4111 1111 1111 1111")
    with _store() as store:
        assert store.goals() == []


def test_practice_matches_the_goals_track_and_level():
    """The roadmap's acceptance: practice matches the chosen goal and level."""
    for topic, level, track in (
        ("linear algebra", "intermediate", "math"),
        ("python", "advanced", "code"),
        ("transformers", "beginner", "concepts"),
        ("telugu", "intermediate", "language"),
    ):
        made = _goal(topic=topic, level=level)
        result = tools.practice(topic=topic, count=3, _request_id="t-practice")
        assert len(result["questions"]) == 3
        with _store() as store:
            for question in result["item_ids"]:
                item = store.item(question)
                assert (item.track, item.level, item.goal_id) == (track, level, made["goal_id"])
                assert item.skill in practice.skills(track, level)


def test_practice_starts_with_the_first_skill_not_yet_shown():
    _goal()
    result = tools.practice(topic="linear algebra", count=1, _request_id="t")
    with _store() as store:
        assert store.item(result["item_ids"][0]).skill == practice.skills("math", "beginner")[0]


def test_with_no_topic_the_one_goal_is_used_and_with_two_it_asks():
    _goal()
    assert tools.practice(topic="", count=1, _request_id="t")["item_ids"]
    _goal(topic="python")
    tools.answer(given="1", item=0, attempt=0, _request_id="t")  # the open question's goal
    result = tools.practice(topic="", count=1, _request_id="t")
    assert result["item_ids"]
    with _store() as store:
        store.conn.execute("DELETE FROM items")
    with pytest.raises(PreconditionError, match="which"):
        tools.practice(topic="", count=1, _request_id="t")


def test_practice_for_a_topic_with_no_goal_says_how_to_start_one():
    with pytest.raises(PreconditionError, match="I want to learn"):
        tools.practice(topic="chemistry", count=1, _request_id="t")


def test_an_answer_is_marked_with_feedback_and_kept_as_an_attempt():
    _goal()
    asked = tools.practice(topic="linear algebra", count=1, _request_id="t")
    number = asked["item_ids"][0]
    with _store() as store:
        item = store.item(number).as_practice()
    right = tools.answer(
        given=practice.shown_answer(item), item=0, attempt=0, _request_id="t-answer"
    )
    assert right["verdict"] == "correct" and right["item_id"] == number
    wrong = tools.answer(given="12345", item=number, attempt=0, _request_id="t-answer-2")
    assert wrong["verdict"] == "incorrect"
    assert practice.shown_answer(item) in wrong["said"]  # accurate feedback: the right answer
    with _store() as store:
        assert [a.verdict for a in store.attempts()] == ["correct", "incorrect"]


def test_no_open_question_is_said_never_guessed():
    _goal()
    with pytest.raises(PreconditionError, match="quiz me"):
        tools.answer(given="4", item=0, attempt=0, _request_id="t")


def test_code_is_unchecked_without_the_sandbox_and_checked_again_when_asked(monkeypatch):
    _goal(topic="python")
    asked = tools.practice(topic="python", count=1, _request_id="t")
    with _store() as store:
        item = store.item(asked["item_ids"][0])
    entry = practice.exercise(item.answer["key"])

    def no_sandbox(request):
        raise practice.CannotRun("Docker Desktop is not running")

    monkeypatch.setattr(practice, "run_in_container", no_sandbox)
    first = tools.answer(given=entry["solution"], item=0, attempt=0, _request_id="t")
    assert first["verdict"] == "unchecked" and "Docker Desktop" in first["said"]

    def sandbox(request):
        return {
            "cases": [{"ok": True, "got": c["expected"], "error": ""} for c in request["cases"]]
        }

    monkeypatch.setattr(practice, "run_in_container", sandbox)
    again = tools.answer(given="", item=0, attempt=first["attempt_id"], _request_id="t")
    assert again["verdict"] == "correct" and again["attempt_id"] == first["attempt_id"]


def test_progress_is_explained_by_the_attempts_it_rests_on():
    _goal()
    for _ in range(3):
        asked = tools.practice(topic="linear algebra", count=1, _request_id="t")
        with _store() as store:
            item = store.item(asked["item_ids"][0]).as_practice()
        tools.answer(given=practice.shown_answer(item), item=0, attempt=0, _request_id="t")
    report = tools.progress(topic="linear algebra")
    first_skill = practice.skills("math", "beginner")[0]
    assert f"{first_skill}: demonstrated" in report["said"]
    assert "attempts" in report["said"]


def test_a_correction_changes_the_state_and_is_kept_beside_the_verdict():
    _goal()
    asked = tools.practice(topic="linear algebra", count=1, _request_id="t")
    result = tools.answer(given="12345", item=0, attempt=0, _request_id="t")
    fixed = tools.correct(
        attempt=result["attempt_id"], verdict="correct", why="I checked it again", _request_id="t"
    )
    assert "corrected" in fixed["said"]
    with _store() as store:
        kept = store.attempt(result["attempt_id"])
    assert kept.verdict == "incorrect" and kept.corrected == "correct"
    assert asked["item_ids"][0] == kept.item_id


def test_a_level_up_is_proposed_then_applied_only_when_accepted():
    made = _goal()
    with _store() as store:
        store.set_goal(made["goal_id"], level="advanced")  # one-skill check below is simpler
    with _store() as store:
        store.set_goal(made["goal_id"], level="beginner")
    ladder = practice.skills("math", "beginner")
    for skill in ladder:
        for seed in range(3):
            with _store() as store:
                item = practice.make_item("math", "beginner", skill, seed=seed)
                number = store.add_item(made["goal_id"], item, seed=seed, source_trace="t")
                store.add_attempt(
                    number,
                    practice.shown_answer(item),
                    practice.Verdict("correct", "Right.", "exact numbers"),
                )
    report = tools.progress(topic="linear algebra")
    assert "learning change" in report["said"]
    with _store() as store:
        [proposal] = store.proposals(made["goal_id"])
        assert store.goal(made["goal_id"]).level == "beginner"  # nothing changed by itself
    done = tools.adjust(change=proposal.id, accept=True, _request_id="t")
    assert "intermediate" in done["said"]
    with _store() as store:
        assert store.goal(made["goal_id"]).level == "intermediate"


def test_a_declined_change_changes_nothing():
    made = _goal()
    with _store() as store:
        from vesper.core.progress import Proposal

        number = store.add_proposal(made["goal_id"], Proposal("pace_down", "x", minutes_week=60))
    tools.adjust(change=number, accept=False, _request_id="t")
    with _store() as store:
        assert store.goal(made["goal_id"]).minutes_week == 120


def test_a_plan_fits_the_time_the_owner_gave():
    _goal(minutes=150)
    plan = tools.plan(topic="linear algebra")
    assert plan["sessions"] * plan["minutes_each"] <= 150
    assert "schedule my linear algebra practice" in plan["said"]


def test_scheduling_keeps_a_repeating_commitment_linked_to_the_goal():
    made = _goal(minutes=120)
    result = tools.schedule(
        topic="linear algebra", rule="every monday and thursday at 7pm", _request_id="t-schedule"
    )
    assert result["series_id"] and result["commitment_ids"]
    with _store() as store:
        assert store.goal(made["goal_id"]).series_id == result["series_id"]
    from vesper.capabilities.tools import commitments

    with commitments._store() as kept:
        series = kept.series(result["series_id"])
    assert series.effort_minutes == 60 and "linear algebra" in series.text
    with pytest.raises(PreconditionError, match="already"):
        tools.schedule(topic="linear algebra", rule="every friday", _request_id="t")


def test_a_rule_the_repeat_reader_cannot_read_is_a_question():
    _goal()
    with pytest.raises(PreconditionError):
        tools.schedule(topic="linear algebra", rule="every week", _request_id="t")


def test_history_lists_attempts_with_their_numbers_and_corrections():
    _goal()
    tools.practice(topic="linear algebra", count=1, _request_id="t")
    result = tools.answer(given="12345", item=0, attempt=0, _request_id="t")
    tools.correct(attempt=result["attempt_id"], verdict="correct", why="", _request_id="t")
    listing = tools.history(topic="")
    assert listing["count"] == 1
    assert f"attempt {result['attempt_id']}" in listing["attempts"][0]
    assert "you: correct" in listing["attempts"][0]


def test_materials_from_a_folder_are_kept_and_make_cited_questions(tmp_path, monkeypatch):
    from vesper.memory.corpus import sources

    monkeypatch.setattr(sources, "program_folders", lambda: [])  # pytest's folder is in AppData
    folder = tmp_path / "notes"
    folder.mkdir()
    (folder / "attention.md").write_text(
        "# Attention\n\nSelf-attention is a mechanism that relates every position of a "
        "sequence to every other position to compute a representation.\n",
        encoding="utf-8",
    )
    (folder / "secrets.txt").write_text("hunter2", encoding="utf-8")
    _goal(topic="transformers")
    added = tools.add_material(topic="transformers", path=str(folder), _request_id="t-mat")
    assert added["files"] == 1 and added["excerpts"] >= 1  # the credential-named file is skipped
    with _store() as store:
        goal = store.find_goals("transformers")[0]
        assert store.materials(goal.id)[0].kind == "folder"
    asked = tools.practice(topic="transformers", count=2, _request_id="t")
    with _store() as store:
        origins = {store.item(n).origin for n in asked["item_ids"]}
    assert "material" in origins
    assert "from your materials" in asked["said"]


def test_a_relative_or_missing_path_is_refused(tmp_path):
    _goal(topic="transformers")
    with pytest.raises(PreconditionError):
        tools.add_material(topic="transformers", path="notes", _request_id="t")
    with pytest.raises(PreconditionError):
        tools.add_material(topic="transformers", path=str(tmp_path / "gone"), _request_id="t")


def test_an_answer_is_marked_as_typed_but_kept_with_critical_values_masked():
    _goal()
    tools.practice(topic="linear algebra", count=1, _request_id="t")
    tools.answer(given="4111 1111 1111 1111", item=0, attempt=0, _request_id="t")
    with _store() as store:
        [kept] = store.attempts()
    assert "4111 1111 1111 1111" not in kept.answer and "[PII:payment_card]" in kept.answer


def test_the_longest_topic_the_words_name_is_the_goal():
    _goal(topic="python")
    web = _goal(topic="python web")
    result = tools.practice(topic="python web", count=1, _request_id="t")
    assert result["goal_id"] == web["goal_id"]
