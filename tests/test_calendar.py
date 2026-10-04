"""calendar.agenda (Phase 5, Revision 5): read-only, from registered .ics files.

The fixture is a week of events around Monday 2026-10-05: a weekly series with an exception and
a moved occurrence, a cancelled event, an all-day holiday, a time-zoned event, folded lines and
escaped text. The clock is set by the test, never the machine's."""

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.tools import calendar
from vesper.verify.checks.calendar import agenda_matches_calendar

SAMPLE = Path(__file__).parent / "fixtures" / "calendar" / "sample.ics"
MONDAY = datetime(2026, 10, 5, 8, 0)


@pytest.fixture
def registered(tmp_path, monkeypatch):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(calendar, "_clock", lambda: MONDAY)
    calendar.sources_path().parent.mkdir(parents=True)
    calendar.sources_path().write_text(f'{{"files": ["{SAMPLE.as_posix()}"]}}', encoding="utf-8")
    return tmp_path


def test_today_lists_the_series_and_the_time_zoned_event(registered):
    result = calendar.agenda("today")
    titles = [e["title"] for e in result["events"]]
    review = datetime(2026, 10, 5, 9, 0, tzinfo=ZoneInfo("America/New_York")).astimezone()
    assert "Team standup" in titles and "Design review, phase 5" in titles  # \, unescaped
    standup = next(e for e in result["events"] if e["title"] == "Team standup")
    assert standup["when"] == "09:30-09:45" and standup["location"] == "Room 2"
    found = next(e for e in result["events"] if e["title"].startswith("Design review"))
    assert found["start"] == review.replace(tzinfo=None).isoformat(timespec="minutes")
    assert agenda_matches_calendar(result, {}, None).passed


def test_tomorrow_skips_the_cancelled_and_shows_the_all_day(registered):
    result = calendar.agenda("tomorrow")
    titles = [e["title"] for e in result["events"]]
    assert "Dentist" not in titles  # STATUS:CANCELLED
    assert titles[0] == "Holiday" and result["events"][0]["when"] == "all day"
    lunch = next(e for e in result["events"] if e["title"] == "Lunch with Sam")
    assert lunch["location"] == "Cafe; downtown"


def test_the_week_honours_the_exception_and_the_moved_occurrence(registered):
    events = calendar.agenda("week")["events"]
    standups = [(e["start"], e["title"]) for e in events if e["title"].startswith("Team standup")]
    assert ("2026-10-07T09:30", "Team standup") not in standups  # EXDATE
    assert ("2026-10-09T11:00", "Team standup (moved)") in standups  # RECURRENCE-ID
    assert ("2026-10-09T09:30", "Team standup") not in standups  # replaced, not doubled
    assert ("2026-10-05T09:30", "Team standup") in standups


def test_nothing_registered_says_how(tmp_path, monkeypatch):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    with pytest.raises(PreconditionError, match="vesper calendar add"):
        calendar.agenda()


def test_the_check_refuses_an_invented_appointment(registered):
    result = calendar.agenda("today")
    invented = {
        **result,
        "events": [*result["events"], {"start": "2026-10-05T15:00", "title": "Made up",
                                       "calendar": SAMPLE.name}],
    }  # fmt: skip
    verdict = agenda_matches_calendar(invented, {}, None)
    assert not verdict.passed and "in no calendar file" in verdict.reason


def test_folded_lines_are_joined():
    lines = calendar.unfold("DESCRIPTION:A long line that is folded\r\n  across two.\r\nX:1")
    assert lines == ["DESCRIPTION:A long line that is folded across two.", "X:1"]


def test_vesper_calendar_registers_only_an_ics_and_never_writes_it(tmp_path, monkeypatch, capsys):
    from vesper.cli.main import main

    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    (tmp_path / "data").mkdir()
    before = SAMPLE.read_bytes()
    assert main(["calendar", "add", str(SAMPLE)]) == 0
    assert calendar.registered() == [SAMPLE]
    not_ics = tmp_path / "notes.txt"
    not_ics.write_text("hello", encoding="utf-8")
    assert main(["calendar", "add", str(not_ics)]) == 1
    assert main(["calendar", "remove", str(SAMPLE)]) == 0
    assert calendar.registered() == [] and SAMPLE.read_bytes() == before


def test_the_spoken_answer_names_the_first_events():
    from vesper.core.voice import spoken_result

    result = {"events": [{"when": "09:30-09:45", "title": "Team standup"}]}
    assert spoken_result(result) == "You have 1: 09:30-09:45, Team standup."
    assert spoken_result({"events": []}) == "Nothing is on your calendar then."


def test_a_weekday_named_is_the_next_one(registered):
    friday = calendar.window("friday", MONDAY)
    assert friday[0] == datetime(2026, 10, 9) and friday[1] == datetime(2026, 10, 10)
    assert calendar.window("monday", MONDAY)[0] == datetime(2026, 10, 5)  # today is Monday
    events = calendar.agenda("friday")["events"]
    assert [e["title"] for e in events] == ["Team standup (moved)"]


# ------------------------------------------------------------------ the Phase 5 review
NEW_YORK_WEEKLY = """BEGIN:VCALENDAR
BEGIN:VEVENT
UID:sync@example
DTSTART;TZID=America/New_York:20261026T090000
DTEND;TZID=America/New_York:20261026T093000
RRULE:FREQ=WEEKLY;COUNT=3
SUMMARY:Sync with New York
END:VEVENT
END:VCALENDAR
"""


def test_a_series_kept_in_another_zone_follows_its_clock_changes():
    """New York leaves daylight time on 2026-11-01: the 09:00 meeting there moves here."""
    window = (datetime(2026, 10, 1), datetime(2026, 12, 1))
    found = calendar.parse(NEW_YORK_WEEKLY, "work.ics", *window)
    zone = ZoneInfo("America/New_York")
    expected = [
        datetime(2026, 10, 26, 9, 0, tzinfo=zone).astimezone().replace(tzinfo=None),
        datetime(2026, 11, 2, 9, 0, tzinfo=zone).astimezone().replace(tzinfo=None),
        datetime(2026, 11, 9, 9, 0, tzinfo=zone).astimezone().replace(tzinfo=None),
    ]
    assert [event.start for event in found] == expected


def test_one_unreadable_event_does_not_hide_the_others():
    text = NEW_YORK_WEEKLY.replace(
        "END:VCALENDAR",
        "BEGIN:VEVENT\nUID:broken\nDTSTART:not-a-date\nSUMMARY:Broken\nEND:VEVENT\nEND:VCALENDAR",
    )
    problems: list[str] = []
    found = calendar.parse(text, "work.ics", datetime(2026, 10, 1), datetime(2026, 12, 1), problems)
    assert len(found) == 3 and problems == ["work.ics: 1 event(s) could not be read"]
