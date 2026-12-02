"""Words that ask vesper to prepare for a meeting (top-tier D3), read by rule."""

import pytest

from vesper.core import meetingwords as mw


@pytest.mark.parametrize("words", [
    "Prepare me for tomorrow's Atlas project review: the agenda, the relevant emails, our "
    "current decisions and the open issues.",
    "write me a brief for tomorrow's atlas project review with the agenda, the emails, the "
    "decisions and the open issues",
    "prepare for my 3pm meeting",
    "get me ready for the design sync on friday",
    "brief me for the standup tomorrow",
    "what should I know before my call with Omar today",
    "make an agenda for tomorrow's budget review",
])  # fmt: skip
def test_preparing_for_a_meeting_is_asked_for(words):
    assert mw.prepare_asked(words)


@pytest.mark.parametrize("words", [
    "prepare a presentation about transformers",
    "write a brief on retrieval augmented generation",
    "what's on my calendar tomorrow",
    "what is a standup meeting",
    "brief me",
    "prepare the quarterly report as a word document",
    "schedule a meeting with sam tomorrow at 3pm",
    "cancel my meeting tomorrow",
    "how do I prepare for a job interview",
])  # fmt: skip
def test_other_requests_are_not(words):
    assert mw.prepare_asked(words) is None


@pytest.mark.parametrize(("words", "day"), [
    ("prepare me for tomorrow's atlas review", "tomorrow"),
    ("brief me for the standup today", "today"),
    ("get me ready for the design sync on friday", "friday"),
    ("prepare for my next meeting", "week"),
])  # fmt: skip
def test_the_day_is_read_from_the_words(words, day):
    assert mw.day(words) == day


def test_the_meeting_is_named_by_its_own_words_and_a_time():
    named = mw.naming("Prepare me for tomorrow's Atlas project review: the agenda and the emails")
    assert named.words == ("atlas", "project")
    assert named.at is None
    assert mw.naming("prepare for my 3pm meeting").at == (15, 0)
    assert mw.naming("prepare for my 10:30 am call").at == (10, 30)


@pytest.mark.parametrize(("title", "matches"), [
    ("Atlas project review", True),
    ("atlas sync", True),
    ("Lunch with Omar", False),
    ("Project kickoff", False),  # one generic word in common is not the meeting named
])  # fmt: skip
def test_an_event_matches_when_it_shares_the_meetings_own_words(title, matches):
    named = mw.naming("prepare me for tomorrow's atlas project review")
    assert mw.matches(named, title) is matches
