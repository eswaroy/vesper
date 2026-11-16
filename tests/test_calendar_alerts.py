"""Google Calendar alerts (core/alarms.CalendarAlarm, `vesper google alerts`; 2026-10-16,
feature 6 of documents/jarvis-features.md): "Standup starts in 10 minutes."

Nothing here reads the owner's Google account or settings: the calendar is a fake, the clock
is set by each test, and conftest keeps the switch and the claims scratch."""

from datetime import datetime, timedelta

import pytest

from vesper.core import alarms, morning
from vesper.core.alarms import CalendarAlarm, EventAlert, calendar_alert_record
from vesper.core.morning import Event
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate

TEN = datetime(2026, 10, 16, 10, 0)


def item(title, start, *, id="e1", status="confirmed", declined=False, kind=None):
    found = {"id": id, "summary": title, "status": status, "start": {"dateTime": start}}
    if kind:
        found["eventType"] = kind
    if declined:
        found["attendees"] = [{"email": "x@example.com", "self": True,
                               "responseStatus": "declined"}]  # fmt: skip
    return found


class FakeGoogle:
    def __init__(self, items=()):
        self.items, self.calls, self.closed = list(items), [], False

    def call(self, method, url, body=None, **_):
        self.calls.append(url)
        return {"items": self.items}

    def close(self):
        self.closed = True


# ------------------------------------------------------------------ reading what is coming
def test_what_is_coming_is_read_with_its_kind_and_a_key_per_occurrence():
    google = FakeGoogle([
        item("Standup", "2026-10-16T10:10:00+05:30", id="a"),
        item("my therapy session", "2026-10-16T11:00:00+05:30", id="b"),
        item("Home", "2026-10-16T09:00:00+05:30", id="c", kind="workingLocation"),
        item("Away", "2026-10-16T12:00:00+05:30", id="d", kind="outOfOffice"),
        item("Old", "2026-10-16T12:30:00+05:30", id="e", status="cancelled"),
        item("Skip", "2026-10-16T13:00:00+05:30", id="f", declined=True),
    ])  # fmt: skip
    events = morning.calendar_between(google, TEN, TEN + timedelta(hours=3),
                                      EgressGate(Redactor()))  # fmt: skip
    assert [(e.title, e.kind) for e in events] == [
        ("Standup", "default"), (None, "default"), ("Away", "outOfOffice")]  # fmt: skip
    assert len({e.key for e in events}) == 3 and all(len(e.key) == 20 for e in events)
    assert "timeMin=2026-10-16T10%3A00%3A00" in google.calls[0]
    assert "timeMax=2026-10-16T13%3A00%3A00" in google.calls[0]
    moved = morning.calendar_between(
        FakeGoogle([item("Standup", "2026-10-16T10:40:00+05:30", id="a")]), TEN, TEN,
        EgressGate(Redactor()))  # fmt: skip
    assert moved[0].key != events[0].key  # moved: a new occurrence, said again


# ------------------------------------------------------------------ what is said
@pytest.mark.parametrize(("title", "minutes", "said"), [
    ("Standup", 10, "Standup starts in 10 minutes."),
    ("Standup", 1, "Standup starts in a minute."),
    ("Standup", 0, "Standup is starting now."),
    (None, 10, "A private event starts in 10 minutes."),
])  # fmt: skip
def test_the_sentence(title, minutes, said):
    alert = EventAlert("k", datetime(2026, 10, 16, 10, 30), title, minutes)
    assert alert.sentence() == said
    assert alert.body() == said[:-1] + " (10:30 am)."


# ------------------------------------------------------------------ the alarm
def switched(before=10, voice=True, enabled=True):
    return lambda: {"enabled": enabled, "before": before, "voice": voice}


class Clock:
    def __init__(self, now):
        self.now, self.tick = now, 0.0

    def __call__(self):
        return self.now

    def monotonic(self):
        return self.tick

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)
        self.tick += seconds


def at(hour, minute, title="Standup", key="k1", kind="default"):
    return Event(datetime(2026, 10, 16, hour, minute), title, key, kind)


def alarm(tmp_path, events, clock, *, settings=None, said=None, shown=None, page=None,
          rows=None, fetch=None):  # fmt: skip
    reads = []

    def read(now):
        reads.append(now)
        return list(events)

    made = CalendarAlarm(
        show=lambda title, body: (shown if shown is not None else []).append((title, body)),
        page=page.append if page is not None else None,
        say=said.append if said is not None else None,
        trace=rows.append if rows is not None else None,
        fetch=fetch or read, settings=settings or switched(), claims=tmp_path / "alerted",
        clock=clock, monotonic=clock.monotonic, offline=lambda: False,
    )  # fmt: skip
    made.reads = reads
    return made


def test_off_by_default_and_nothing_is_read_while_off(tmp_path):
    assert alarms.read_calendar_alerts() == {"enabled": False, "before": 10, "voice": True}
    clock = Clock(datetime(2026, 10, 16, 9, 50))
    off = alarm(tmp_path, [at(10, 0)], clock, settings=alarms.read_calendar_alerts)
    assert off.check() == [] and off.reads == []


def test_said_once_ten_minutes_before_on_every_channel(tmp_path):
    clock = Clock(datetime(2026, 10, 16, 9, 49, 50))
    said, shown, page, rows = [], [], [], []
    watch = alarm(tmp_path, [at(10, 0)], clock, said=said, shown=shown, page=page, rows=rows)
    assert watch.check() == []  # 10 min 10 s before
    clock.advance(15)
    (alert,) = watch.check()
    assert said == ["Standup starts in 10 minutes."]
    assert shown == [("Calendar", "Standup starts in 10 minutes (10 am).")]
    assert page == [{"type": "calendar", "title": "Calendar",
                     "body": "Standup starts in 10 minutes (10 am)."}]  # fmt: skip
    (row,) = rows
    assert row.executed == "maintenance.calendar_alert" and row.entry_point == "schedule"
    assert row.params_json == {"minutes": 10, "private": False, "failed": []}
    assert "Standup" not in str(row.params_json) + str(row.decision_detail)
    clock.advance(15)
    assert watch.check() == [] and len(said) == 1  # once


def test_google_is_read_every_five_minutes_not_every_look(tmp_path):
    clock = Clock(datetime(2026, 10, 16, 8, 0))
    watch = alarm(tmp_path, [], clock)
    for _ in range(20):  # 5 minutes of looks, every 15 s
        watch.check()
        clock.advance(15)
    assert len(watch.reads) == 1
    watch.check()
    assert len(watch.reads) == 2


def test_found_late_it_says_the_minutes_left_and_never_long_after(tmp_path):
    clock = Clock(datetime(2026, 10, 16, 9, 56, 30))
    said = []
    watch = alarm(tmp_path, [at(10, 0), at(9, 57, "Retro", "k2"), at(9, 50, "Old", "k3")],
                  clock, said=said)  # fmt: skip
    watch.check()
    assert said == ["Standup starts in 4 minutes.", "Retro starts in a minute."]
    clock.advance(60)
    watch.check()
    assert said[2:] == []  # Old began 7 minutes ago: past the two minutes it is still said


def test_a_private_title_is_never_said_or_shown(tmp_path):
    clock = Clock(datetime(2026, 10, 16, 9, 50))
    said, shown, rows = [], [], []
    watch = alarm(tmp_path, [at(10, 0, None)], clock, said=said, shown=shown, rows=rows)
    watch.check()
    assert said == ["A private event starts in 10 minutes."]
    assert shown == [("Calendar", "A private event starts in 10 minutes (10 am).")]
    assert rows[0].params_json["private"] is True


def test_all_day_out_of_office_and_unkeyed_events_are_not_announced(tmp_path):
    clock = Clock(datetime(2026, 10, 16, 9, 55))
    said = []
    events = [Event(None, "Hackathon", "k1"), at(10, 0, "Away", "k2", kind="outOfOffice"),
              at(10, 0, "No id", "")]  # fmt: skip
    alarm(tmp_path, events, clock, said=said).check()
    assert said == []


def test_two_front_doors_say_it_once(tmp_path):
    clock = Clock(datetime(2026, 10, 16, 9, 50))
    said = []
    first = alarm(tmp_path, [at(10, 0)], clock, said=said)
    second = alarm(tmp_path, [at(10, 0)], clock, said=said)
    assert len(first.check()) == 1 and second.check() == []
    assert said == ["Standup starts in 10 minutes."]


def test_the_owners_lead_and_voice_switch(tmp_path):
    clock = Clock(datetime(2026, 10, 16, 9, 45))
    said, shown = [], []
    watch = alarm(tmp_path, [at(10, 0)], clock, said=said, shown=shown,
                  settings=switched(before=15, voice=False))  # fmt: skip
    assert len(watch.check()) == 1
    assert said == [] and shown == [("Calendar", "Standup starts in 15 minutes (10 am).")]


def test_a_failing_channel_is_recorded_and_stops_nothing(tmp_path):
    clock = Clock(datetime(2026, 10, 16, 9, 50))
    said, rows = [], []

    def broken(title, body):
        raise OSError("no notifications")

    watch = alarm(tmp_path, [at(10, 0)], clock, said=said, rows=rows)
    watch.show = broken
    watch.check()
    assert said == ["Standup starts in 10 minutes."]
    assert rows[0].params_json["failed"] == ["notification: OSError"]


def test_signed_out_is_said_once_quietly_and_tried_again_later(tmp_path):
    from vesper.capabilities.tools.google import NotSignedIn

    clock = Clock(datetime(2026, 10, 16, 9, 0))
    said, shown, rows, tries = [], [], [], []

    def signed_out(now):
        tries.append(now)
        raise NotSignedIn("vesper is not signed in to Google")

    watch = alarm(tmp_path, [], clock, said=said, shown=shown, rows=rows, fetch=signed_out)
    watch.check()
    clock.advance(600)
    watch.check()  # ten minutes on: not asked again yet
    assert len(tries) == 1 and watch.paused == alarms.SIGNED_OUT
    assert said == [] and shown[0][0] == "Calendar alerts paused" and len(shown) == 1
    assert rows[0].outcome == "failed" and rows[0].params_json == {"paused": "signed_out"}
    clock.advance(1800)
    watch.check()
    assert len(tries) == 2 and len(shown) == 1  # tried again; said only once


def test_unreachable_keeps_what_was_read_and_offline_asks_nothing(tmp_path):
    clock = Clock(datetime(2026, 10, 16, 9, 40))
    said, answers = [], [[at(10, 0)]]

    def flaky(now):
        if answers:
            return answers.pop()
        raise ConnectionError("no route")

    watch = alarm(tmp_path, [], clock, said=said, fetch=flaky)
    watch.check()
    clock.advance(600)
    watch.check()  # Google unreachable now: the event read before is still said
    assert watch.paused == "unreachable" and said == ["Standup starts in 10 minutes."]

    offline = alarm(tmp_path, [at(11, 0, key="k9")], Clock(datetime(2026, 10, 16, 10, 50)))
    offline.offline = lambda: True
    assert offline.check() == [] and offline.reads == []


def test_switching_it_off_forgets_what_was_read(tmp_path):
    clock = Clock(datetime(2026, 10, 16, 9, 0))
    state = {"enabled": True, "before": 10, "voice": True}
    session = FakeGoogle()
    watch = alarm(tmp_path, [at(10, 0)], clock, settings=lambda: dict(state))
    watch._session = session
    watch.check()
    assert watch.events
    state["enabled"] = False
    watch.check()
    assert watch.events == [] and session.closed


def test_the_real_reader_uses_the_owners_session_and_the_gate(tmp_path, monkeypatch):
    google = FakeGoogle([item("Standup", "2026-10-16T10:10:00+05:30")])
    monkeypatch.setattr(morning, "_google_session", lambda: google)
    watch = CalendarAlarm(show=lambda *a: None, settings=switched(),
                          claims=tmp_path, clock=lambda: TEN, offline=lambda: False)  # fmt: skip
    watch.check()
    assert [e.title for e in watch.events] == ["Standup"]
    assert len(google.calls) == 1
    watch.stop()
    assert google.closed


def test_by_default_a_test_never_reaches_the_owners_google(tmp_path):
    shown = []
    watch = CalendarAlarm(show=lambda title, body: shown.append(title), settings=switched(),
                          claims=tmp_path, clock=lambda: TEN, offline=lambda: False)  # fmt: skip
    assert watch.check() == [] and watch.paused == "unreachable"  # conftest refused the session


def test_settings_keep_only_what_they_should(tmp_path):
    path = tmp_path / "calendar.json"
    alarms.write_calendar_alerts({"enabled": True, "before": 5, "voice": False}, path)
    assert alarms.read_calendar_alerts(path) == {"enabled": True, "before": 5, "voice": False}
    path.write_text('{"enabled": 1, "before": 500, "voice": "no"}', encoding="utf-8")
    assert alarms.read_calendar_alerts(path) == {"enabled": False, "before": 10, "voice": True}


def test_the_row_holds_no_title_time_or_id():
    alert = EventAlert("abc123", datetime(2026, 10, 16, 10, 30), "Design review", 10)
    record = calendar_alert_record(alert, ["voice: OSError"])
    flat = str(record.params_json) + str(record.decision_detail) + record.raw_text
    assert "Design" not in flat and "abc123" not in flat and "10:30" not in flat


# ------------------------------------------------------------------ the command
def test_vesper_google_alerts_switches_and_says_what_it_does(capsys):
    from vesper.cli.main import main

    assert main(["google", "alerts"]) == 0
    assert "Calendar alerts are off." in capsys.readouterr().out
    assert main(["google", "alerts", "on"]) == 0
    out = capsys.readouterr().out
    assert "Calendar alerts are on" in out and "10 minutes before it starts" in out
    assert "Google is not signed in" in out  # a scratch home: no grant recorded
    assert main(["google", "alerts", "--before", "5", "--voice", "off"]) == 0
    assert alarms.read_calendar_alerts() == {"enabled": True, "before": 5, "voice": False}
    assert "shown as a notification 5 minutes before" in capsys.readouterr().out
    assert main(["google", "alerts", "off"]) == 0
    assert alarms.read_calendar_alerts()["enabled"] is False
    with pytest.raises(SystemExit):
        main(["google", "alerts", "--before", "0"])


def test_the_front_doors_start_it_and_one_that_cannot_start_stops_nothing(monkeypatch):
    from types import SimpleNamespace

    writer = SimpleNamespace(submit=lambda row: None)
    started = []

    def starter(name):
        def start(writer, *, say=None, page=None, **kw):
            started.append((name, say, page))
            return name

        return start

    names = ("start_reminder_alarm", "start_morning_alarm", "start_calendar_alarm",
             "start_kaggle_alarm", "start_github_alarm", "start_canary_alarm",
             "start_night_shift")  # fmt: skip
    for name in names:
        monkeypatch.setattr(alarms, name, starter(name))
    say, page = (lambda text: None), (lambda message: None)
    running, problems = alarms.start_alarms(writer, say=say, page=page)
    policy = running[0]
    policy.stop()
    assert running[1:] == list(names)
    assert problems == [] and all(s is None and p is None for _, s, p in started)

    def broken(writer, **kw):
        raise OSError("disk")

    monkeypatch.setattr(alarms, "start_calendar_alarm", broken)
    running, problems = alarms.start_alarms(writer, say=say)
    running[0].stop()
    assert running[1:] == ["start_reminder_alarm", "start_morning_alarm", "start_kaggle_alarm",
                       "start_github_alarm", "start_canary_alarm", "start_night_shift"]  # fmt: skip
    assert problems == ["calendar alerts will not be given: OSError"]
