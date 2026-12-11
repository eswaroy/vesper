"""Free time and focus time in Google Calendar (2026-10-17, feature 9 of the engineer features):
gcal.free_slots and gcal.block_focus, and the words they are read from (core/slotwords.py).

Nothing reaches Google: a fake calendar answers like the Calendar API, returning every event that
overlaps the window asked (Google's timeMin bounds an event's end, timeMax its start), making,
reading and deleting events with etags and If-Match. The clock is fixed at Thursday 8 October
2026, 14:00."""

from datetime import date, datetime
from urllib.parse import parse_qs, urlsplit

import pytest

from vesper.capabilities.actions import gcal
from vesper.capabilities.actions.filesystem import PlanError
from vesper.capabilities.tools import gcalfree
from vesper.capabilities.tools.web import ServiceRefused
from vesper.core import eventwords
from vesper.core import slotwords as sw
from vesper.safety.undo import UndoJournal
from vesper.verify.checks.gcal import (
    free_slots_hold,
    gcal_change_as_confirmed,
    gcal_change_journalled,
)

NOW = datetime(2026, 10, 8, 14, 0)  # a Thursday


def stamp(day, hour, minute=0):
    return {"dateTime": datetime(2026, 10, day, hour, minute).astimezone().isoformat()}


def _bounds(event):
    def moment(value):
        if "dateTime" in value:
            return datetime.fromisoformat(value["dateTime"])
        return datetime.fromisoformat(value["date"]).astimezone()

    return moment(event["start"]), moment(event["end"])


class Calendar:
    """The owner's primary calendar: listing what overlaps a window, making and deleting."""

    def __init__(self, events=()):
        self.events = {}
        self.calls = []
        for number, event in enumerate(events, start=1):
            self.events[f"ev{number}"] = {"id": f"ev{number}", "etag": '"1"',
                                          "status": "confirmed", **event}  # fmt: skip

    def call(self, method, url, body=None, *, headers=None):
        self.calls.append((method, url, body))
        parts = urlsplit(url)
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        if method == "GET" and parts.path.endswith("/events"):
            low = datetime.fromisoformat(query["timeMin"])
            high = datetime.fromisoformat(query["timeMax"])
            items = [dict(e) for e in self.events.values()
                     if _bounds(e)[0] < high and _bounds(e)[1] > low]  # fmt: skip
            return {"items": sorted(items, key=lambda e: _bounds(e)[0])}
        if method == "POST":
            event_id = f"ev{len(self.events) + 1}"
            made = {"id": event_id, "etag": '"1"', "status": "confirmed",
                    "htmlLink": f"https://calendar.google.com/{event_id}",
                    "organizer": {"self": True}, **body}  # fmt: skip
            self.events[event_id] = made
            return dict(made)
        event = self.events.get(parts.path.rsplit("/", 1)[-1])
        if event is None:
            raise ServiceRefused("www.googleapis.com", 404, "NOT_FOUND")
        if method == "GET":
            return dict(event)
        if headers and headers.get("If-Match") not in (None, event["etag"]):
            raise ServiceRefused("www.googleapis.com", 412, "FAILED_PRECONDITION")
        if method == "DELETE":
            event["status"] = "cancelled"
            event["etag"] = '"2"'
            return {}
        event.update(body or {})
        return dict(event)


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    from vesper.memory import reminders

    monkeypatch.setattr(eventwords, "_clock", lambda: NOW)
    monkeypatch.setattr(reminders, "_clock", lambda: NOW)


def use(monkeypatch, calendar):
    monkeypatch.setattr(gcalfree, "session_factory", lambda: calendar)
    monkeypatch.setattr(gcal, "session_factory", lambda: calendar)
    return calendar


@pytest.fixture
def journal(tmp_path):
    with UndoJournal(tmp_path / "undo", trash=lambda p: None) as opened:
        yield opened


# ------------------------------------------------------------------ the words
@pytest.mark.parametrize(("words", "asked"), [
    ("when am I free tomorrow", True),
    ("do I have a free hour on friday afternoon", True),
    ("what's my availability next week", True),
    ("am I free at 3pm tomorrow", True),
    ("find me 2 free hours this week", True),
    ("any free slots on monday morning", True),
    ("what should I do in my free time this weekend", False),
    ("what's the availability of the rtx 4090", False),
    ("is the rtx 4090 available in stores", False),
    ("free up space on my disk", False),
    ("is colab free", False),
    ("how much free gpu memory do I have", False),
    ("block 2 hours of focus time tomorrow", False),  # focus is blocked, not asked about
    ("am I free", False),  # no time named: too loose to read as the calendar
    # E5 (2026-12-09): a Telugu request read as English said it this way
    ("what time am I free tomorrow", True),
    ("what time is tomorrow free on my google calendar", True),
    ("what time is the free webinar on friday", False),
])  # fmt: skip
def test_free_time_asked(words, asked):
    assert (sw.free_asked(words) is not None) is asked


@pytest.mark.parametrize(("words", "asked", "title"), [
    ("block 2 hours of focus time tomorrow morning", True, "Focus time"),
    ("protect an hour for deep work on friday", True, "Deep work"),
    ("can you reserve 90 minutes of focus time on monday", True, "Focus time"),
    ("block focus time this afternoon", True, "Focus time"),
    ("block this number", False, None),
    ("what is focus time in google calendar", False, None),
    ("how do I focus better", False, None),
])  # fmt: skip
def test_focus_asked(words, asked, title):
    assert (sw.focus_asked(words) is not None) is asked
    if asked:
        assert sw.focus_title(words) == title


@pytest.mark.parametrize(("words", "minutes"), [
    ("a free hour", 60), ("30 minutes", 30), ("2 hours", 120), ("90 minutes", 90),
    ("half an hour", 30), ("an hour and a half", 90), ("nothing said", 45),
])  # fmt: skip
def test_lengths(words, minutes):
    assert sw.minutes(words, 45) == minutes


def test_windows():
    tomorrow = sw.window("when am I free tomorrow", NOW)
    assert tomorrow.days == (date(2026, 10, 9),) and (tomorrow.start, tomorrow.end) == (540, 1080)
    morning = sw.window("free slots on monday morning", NOW)
    assert morning.days == (date(2026, 10, 12),) and (morning.start, morning.end) == (540, 720)
    week = sw.window("availability next week", NOW)
    assert week.days[0] == date(2026, 10, 12) and len(week.days) == 5
    this_week = sw.window("free time this week", NOW)
    assert this_week.days == (date(2026, 10, 8), date(2026, 10, 9))  # today and friday are left
    between = sw.window("free between 2pm and 5pm on friday", NOW)
    assert (between.start, between.end) == (14 * 60, 17 * 60)
    unread = sw.window("free between 2 and 5 on friday", NOW)  # no am or pm: never guessed
    assert (unread.start, unread.end) == (540, 1080)
    late = sw.window("when am I free", datetime(2026, 10, 8, 19, 0))
    assert late.days == (date(2026, 10, 9),) and late.said.startswith("tomorrow")
    days, start, end = sw.parse(tomorrow.as_param())
    assert days == [date(2026, 10, 9)] and (start, end) == (540, 1080)
    assert sw.window("when am I free next friday", NOW).notes  # never a guess between two


# ------------------------------------------------------------------ free slots
def test_free_slots_around_what_google_counts_as_busy(monkeypatch):
    use(monkeypatch, Calendar([
        {"summary": "Standup", "start": stamp(9, 9, 30), "end": stamp(9, 10)},
        {"summary": "Review", "start": stamp(9, 13), "end": stamp(9, 15)},
        {"summary": "Lunch", "start": stamp(9, 12), "end": stamp(9, 13),
         "transparency": "transparent"},
        {"summary": "Declined", "start": stamp(9, 16), "end": stamp(9, 17),
         "attendees": [{"email": "me@x.com", "self": True, "responseStatus": "declined"}]},
        {"summary": "Holiday", "start": {"date": "2026-10-09"}, "end": {"date": "2026-10-10"},
         "transparency": "transparent"},
        {"summary": "Late night", "start": stamp(8, 23), "end": stamp(9, 9, 15)},
        {"summary": "Desk", "start": stamp(9, 10), "end": stamp(9, 11),
         "eventType": "workingLocation"},
    ]))  # fmt: skip
    window = sw.window("when am I free tomorrow", NOW).as_param()
    found = gcalfree.free_slots(asked="when am I free", window=window, minutes=30)
    assert found["slots"] == ["Fri 09 Oct 10:00-13:00 (3 h)", "Fri 09 Oct 15:00-18:00 (3 h)"]
    assert found["said"].startswith("Free 30 minutes or more, Fri 09 Oct, 9:00-18:00:")
    assert free_slots_hold(found, {}, None).passed


def test_an_all_day_event_shown_as_busy_takes_the_day(monkeypatch):
    use(monkeypatch, Calendar([{"summary": "Offsite", "start": {"date": "2026-10-09"},
                                "end": {"date": "2026-10-10"}}]))  # fmt: skip
    found = gcalfree.free_slots(window=sw.window("free tomorrow", NOW).as_param())
    assert found["slots"] == [] and found["said"].startswith("No free 30 minutes")


def test_today_starts_now_on_the_quarter_hour(monkeypatch):
    use(monkeypatch, Calendar())
    monkeypatch.setattr(gcalfree, "_now", lambda: datetime(2026, 10, 8, 14, 7))
    found = gcalfree.free_slots(window=sw.window("free today", NOW).as_param())
    assert found["slots"] == ["Thu 08 Oct 14:15-18:00 (3 h 45 min)"]


def test_one_moment_free_or_busy(monkeypatch):
    use(monkeypatch, Calendar([{"summary": "Dentist", "start": stamp(9, 15), "end": stamp(9, 16)}]))
    busy = gcalfree.free_slots(at="2026-10-09T15:30")
    assert busy["free"] is False and "'Dentist' 15:00-16:00" in busy["said"]
    free = gcalfree.free_slots(at="2026-10-09T11:00")
    assert free["free"] is True and free["said"].endswith("until 15:00.")


def test_a_private_title_is_never_said(monkeypatch):
    use(monkeypatch, Calendar([{"summary": "therapy for my anxiety", "start": stamp(9, 15),
                                "end": stamp(9, 16)}]))  # fmt: skip
    found = gcalfree.free_slots(at="2026-10-09T15:30")
    assert "a private event" in found["said"] and "anxiety" not in found["said"]


def test_the_check_catches_a_slot_over_a_busy_event(monkeypatch):
    use(monkeypatch, Calendar([{"summary": "Review", "start": stamp(9, 13), "end": stamp(9, 15)}]))
    found = gcalfree.free_slots(window=sw.window("free tomorrow", NOW).as_param())
    tampered = dict(found, spans=[{"start": "2026-10-09T12:00", "end": "2026-10-09T14:00"}],
                    slots=["made up"])  # fmt: skip
    assert free_slots_hold(found, {}, None).passed
    assert not free_slots_hold(tampered, {}, None).passed


# ------------------------------------------------------------------ focus time
def test_focus_time_goes_in_the_first_free_slot_and_undo_takes_it_back(monkeypatch, journal):
    calendar = use(monkeypatch, Calendar([
        {"summary": "Standup", "start": stamp(9, 9), "end": stamp(9, 9, 30)},
        {"summary": "Review", "start": stamp(9, 10), "end": stamp(9, 11)},
    ]))  # fmt: skip
    morning = sw.window("block 2 hours of focus time tomorrow morning", NOW).as_param()
    with pytest.raises(PlanError, match="no free 120 minutes"):  # 9:30-10 and 11-12 only
        gcal.block_focus.plan(asked="block", window=morning, minutes=120)
    window = sw.window("block 2 hours of focus time tomorrow", NOW).as_param()
    plan = gcal.block_focus.plan(asked="block", window=window, minutes=120, title="Focus time")
    [change] = plan.changes
    assert change.when == "Fri 09 Oct, 11:00-13:00" and change.attendees == ()
    assert "the first free 120 minutes there" in change.note
    assert plan.body["transparency"] == "opaque"
    result = gcal.block_focus.apply(plan, journal=journal, trace_id="t-focus")
    assert gcal_change_as_confirmed(result, {}, None).passed
    assert gcal_change_journalled(result, {}, None).passed
    made = result["changed"][0]["event"]
    assert calendar.events[made]["summary"] == "Focus time"
    journal.undo("t-focus")
    assert calendar.events[made]["status"] == "cancelled"


def test_focus_at_the_time_said_notes_what_it_overlaps(monkeypatch):
    use(monkeypatch, Calendar([{"summary": "Review", "start": stamp(9, 10), "end": stamp(9, 11)}]))
    plan = gcal.block_focus.plan(asked="block", start="2026-10-09T10:30", minutes=60)
    assert plan.changes[0].when == "Fri 09 Oct, 10:30-11:30"
    assert "it overlaps 'Review'" in plan.changes[0].note


def test_no_room_for_focus_is_a_plan_error(monkeypatch):
    use(monkeypatch, Calendar([{"summary": "All day", "start": stamp(9, 8), "end": stamp(9, 19)}]))
    with pytest.raises(PlanError, match="no free 60 minutes"):
        gcal.block_focus.plan(asked="block", window=sw.window("tomorrow", NOW).as_param(),
                              minutes=60)  # fmt: skip


def test_no_length_said_is_an_hour_and_the_gate_says_so(monkeypatch):
    use(monkeypatch, Calendar())
    plan = gcal.block_focus.plan(asked="block", window=sw.window("tomorrow", NOW).as_param())
    assert plan.changes[0].when == "Fri 09 Oct, 09:00-10:00"
    assert "1 hour: no length was said" in plan.changes[0].note


# ------------------------------------------------------------------ parameters from the words
def test_the_words_fill_the_parameters():
    from vesper.capabilities.registry import Registry
    from vesper.core.parameters import extract

    registry = Registry.load()
    focus = extract(registry.get("gcal.block_focus"),
                    "block 2 hours of focus time tomorrow morning", cwd=None)  # fmt: skip
    assert focus.complete and focus.params["minutes"] == 120
    assert focus.params["window"] == "2026-10-09@09:00-12:00" and "start" not in focus.params
    timed = extract(registry.get("gcal.block_focus"),
                    "block focus time on friday at 2pm for 90 minutes", cwd=None)  # fmt: skip
    assert timed.params["start"] == "2026-10-09T14:00" and timed.params["minutes"] == 90
    free = extract(registry.get("gcal.free_slots"), "am I free at 3pm tomorrow", cwd=None)
    assert free.complete and free.params["at"] == "2026-10-09T15:00"
    unread = extract(registry.get("gcal.free_slots"), "when am I free next friday", cwd=None)
    assert not unread.complete  # "next friday" is a question, never a guess
