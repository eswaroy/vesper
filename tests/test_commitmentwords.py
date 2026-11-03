"""W07 commitments in words (core/commitmentwords.py): narrow forms, read by rule; an ambiguous
day stays a question; look-alikes are never commitments."""

from datetime import datetime

import pytest

from vesper.core.commitmentwords import effort_of, parse
from vesper.memory import reminders

NOW = datetime(2026, 11, 3, 10, 0)  # a Tuesday


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    monkeypatch.setattr(reminders, "_clock", lambda: NOW)


def made(words):
    found = parse(words, NOW)
    assert found is not None and found[0] == "commitments.create", (words, found)
    return found[1]


def test_the_roadmaps_sentence_is_one_commitment_with_its_prerequisite_and_effort():
    params = made(
        "The experiment report is due Friday. I need results first, then two hours to write it."
    )
    assert params["text"] == "The experiment report"
    assert params["due"] == "2026-11-06" and params["due_note"] == ""
    assert params["needs"] == ["results"] and params["effort"] == 120


@pytest.mark.parametrize(
    ("words", "expected"),
    [
        (
            "add a commitment: grant proposal due friday at 5pm, 3 hours, high priority",
            {
                "text": "grant proposal",
                "due": "2026-11-06T17:00",
                "effort": 180,
                "priority": "high",
            },
        ),
        (
            "deadline: tax filing by 15 november, low priority",
            {"text": "tax filing", "due": "2026-11-15", "priority": "low"},
        ),
        (
            "the slides are due thursday, after commitment 4, for project atlas",
            {"text": "the slides", "due": "2026-11-05", "needs": ["#4"], "project": "atlas"},
        ),
        (
            "the dataset review is due monday, waiting on Rahul for the data",
            {"text": "the dataset review", "due": "2026-11-09", "waiting": "Rahul"},
        ),
        (
            "add a commitment to finish the paper by friday, starting thursday, 90 minutes",
            {"text": "finish the paper", "start": "2026-11-05", "effort": 90},
        ),
        (
            "the report is due friday and takes two hours to write and an hour to review",
            {"effort": 180},
        ),
        (
            "add a commitment: budget once the numbers are in, due friday",
            {"text": "budget", "needs": ["numbers"], "due": "2026-11-06"},
        ),
    ],
)
def test_details_are_read_by_rule(words, expected):
    params = made(words)
    for key, value in expected.items():
        assert params[key] == value, (key, params)


@pytest.mark.parametrize(
    ("words", "text", "repeat"),
    [
        (
            "remind me every monday at 9am to water the plants",
            "water the plants",
            "every monday at 9am",
        ),
        (
            "remind me to submit the timesheet every friday at 5pm",
            "submit the timesheet",
            "every friday at 5pm",
        ),
        ("add a recurring commitment: weekly report every friday", "weekly report", "every friday"),
        ("set a daily reminder to drink water", "drink water", "daily"),
    ],
)
def test_a_repeat_is_kept_as_a_repeating_commitment(words, text, repeat):
    params = made(words)
    assert params["text"] == text and params["repeat"] == repeat


def test_a_repeating_reminder_asks_for_its_reminders():
    assert made("remind me every day at 7am to take my pills")["remind"] is True
    assert made("add a recurring commitment: report every friday")["remind"] is False


@pytest.mark.parametrize(
    "words",
    [
        "the report is due next friday",
        "the report is due 11/06",
        "the report is due at 5",
        "the report is due whenever",
    ],
)
def test_a_day_vesper_would_have_to_guess_stays_a_question(words):
    params = made(words)
    assert params["due"] == "" and params["due_note"]


@pytest.mark.parametrize(
    ("words", "operation", "which", "value"),
    [
        ("commitment 3 is done", "done", "#3", ""),
        ("mark commitment 3 as complete", "done", "#3", ""),
        ("I finished commitment 12", "done", "#12", ""),
        ("the experiment report commitment is done", "done", "experiment report", ""),
        ("cancel commitment 3", "cancel", "#3", ""),
        ("skip commitment 4", "skip", "#4", ""),
        ("stop the recurring commitment 4", "stop", "#4", ""),
        ("commitment 3 takes 2 hours", "effort", "#3", "120"),
        ("make commitment 3 high priority", "priority", "#3", "high"),
        ("commitment 3 is waiting on Rahul", "waiting", "#3", "Rahul"),
        ("commitment 3 is no longer waiting", "not_waiting", "#3", ""),
        ("Rahul replied about commitment 3", "not_waiting", "#3", "Rahul"),
        ("commitment 5 depends on commitment 3", "needs", "#5", "#3"),
        ("commitment 5 no longer depends on commitment 3", "unneeds", "#5", "#3"),
        ("commitment 3 is now due thursday", "due", "#3", "2026-11-05"),
        ("move commitment 3 to friday at 2pm", "due", "#3", "2026-11-06T14:00"),
        ("remind me about commitment 3 thursday at 9am", "remind", "#3", "2026-11-05T09:00"),
        ("link commitment 3 to the replies to draft 2", "watch", "#3", "#2"),
    ],
)
def test_a_change_names_its_commitment(words, operation, which, value):
    found = parse(words, NOW)
    assert found is not None and found[0] == "commitments.update", found
    assert (found[1]["operation"], found[1]["which"], found[1]["value"]) == (
        operation,
        which,
        value,
    )


@pytest.mark.parametrize(
    ("words", "capability", "key", "value"),
    [
        ("what are my commitments", "commitments.list", "which", "open"),
        ("what am I waiting on", "commitments.list", "which", "waiting"),
        ("what's blocked", "commitments.list", "which", "blocked"),
        ("show my commitment candidates", "commitments.list", "which", "candidates"),
        ("plan my week", "commitments.plan", "scope", "week"),
        ("plan my day", "commitments.plan", "scope", "day"),
        ("when should I work on commitment 3", "commitments.plan", "which", "#3"),
        (
            "can I still finish the grant proposal in time",
            "commitments.plan",
            "which",
            "grant proposal",
        ),
        ("check my work blocks", "commitments.plan", "which", ""),
        ("book the suggested blocks", "commitments.book", "proposals", "all"),
        ("book blocks 1 and 3", "commitments.book", "proposals", "1,3"),
        ("apply the rescheduling", "commitments.book", "proposals", "all"),
        (
            "turn the action items into commitment candidates",
            "commitments.capture",
            "source",
            "mail",
        ),
        ("accept candidate 2", "commitments.decide", "number", 2),
        ("snooze reminder 3 for 10 minutes", "reminders.snooze", "until", "2026-11-03T10:10"),
        ("snooze it until 5pm", "reminders.snooze", "until", "2026-11-03T17:00"),
    ],
)
def test_seeing_planning_booking_and_snoozing_are_read_by_rule(words, capability, key, value):
    found = parse(words, NOW)
    assert found is not None and found[0] == capability and found[1][key] == value, found


@pytest.mark.parametrize(
    "words",
    [
        "what is due today",
        "is the report due friday?",
        "the rent is due on my calendar friday",
        "when is the report due",
        "remind me to call mom tomorrow at 5pm",
        "add a task to finish the report by friday",
        "the dentist reminder is due tomorrow",
        "what are commitments in finance",
        "make a commitment to yourself",
        "plan a trip to japan",
        "book a table for two",
        "block 2 hours of focus time tomorrow",
        "what should I eat today",
        "how do I plan my week better",
        "mark the dry cleaning reminder done",
        "explain what a deliverable is",
    ],
)
def test_look_alikes_are_never_commitments(words):
    assert parse(words, NOW) is None, parse(words, NOW)


def test_effort_counts_every_stated_part_and_never_a_due_span():
    assert effort_of("two hours to write and 30 minutes to review") == 150
    assert effort_of("an hour and a half") == 90
    assert effort_of("half an hour") == 30
    assert effort_of("done in 2 hours") is None
