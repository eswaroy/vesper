"""The morning briefing (core/morning.py, core/alarms.MorningAlarm, `vesper briefing morning`;
2026-10-16, feature 5 of documents/jarvis-features.md).

Nothing here reads the owner's Google account, reminders or settings: the calendar and Gmail
are a fake session, the reminder store is a scratch file, the clock is set by each test, and
conftest keeps the switch and each day's claim scratch."""

from contextlib import contextmanager
from datetime import date, datetime

import pytest

from vesper.core import alarms, morning
from vesper.core.alarms import MorningAlarm, morning_record, start_morning_alarm
from vesper.core.morning import Day, Due, Event
from vesper.memory import reminders
from vesper.memory.reminders import ReminderStore

FRIDAY = date(2026, 10, 16)
EIGHT = datetime(2026, 10, 16, 8, 0, 30)


def event(title, start=None, *, status="confirmed", declined=False, day=None):
    item = {"summary": title, "status": status,
            "start": {"dateTime": start} if start else {"date": day or "2026-10-16"}}  # fmt: skip
    if declined:
        item["attendees"] = [{"email": "x@example.com", "self": True,
                              "responseStatus": "declined"}]  # fmt: skip
    return item


class FakeGoogle:
    """The owner's Google account as two answers: today's events and the inbox label."""

    def __init__(self, items=(), unread=0, fail_on=None):
        self.items, self.unread, self.fail_on = list(items), unread, fail_on
        self.calls, self.closed = [], False

    def call(self, method, url, body=None, **_):
        self.calls.append((method, url))
        if self.fail_on and self.fail_on in url:
            raise RuntimeError("Google said no")
        if "/calendars/" in url:
            return {"items": self.items}
        return {"messagesUnread": self.unread}

    def close(self):
        self.closed = True


# ------------------------------------------------------------------ saying it
def test_the_day_is_said_in_sentences_private_titles_hidden():
    day = Day(FRIDAY, events=[Event(datetime(2026, 10, 16, 10), "the design review"),
                              Event(datetime(2026, 10, 16, 13, 30), "lunch with the team"),
                              Event(datetime(2026, 10, 16, 16), None), Event(None, "Hackathon")],
              due=[Due(datetime(2026, 10, 16, 17), "call the bank"), Due(None, None)],
              overdue=1, unread=5)  # fmt: skip
    assert morning.compose(day, now=datetime(2026, 10, 16, 8)) == (
        "Good morning. It's Friday the 16th of October. You have four events today: the design "
        "review at 10 am, lunch with the team at 1:30 pm, a private event at 4 pm, and Hackathon "
        "all day. Two reminders are due today: call the bank at 5 pm and a personal one. "
        "One earlier reminder is overdue. You have five unread emails."
    )


def test_a_quiet_day_and_an_unread_count_of_none():
    assert morning.compose(Day(FRIDAY, unread=0), now=datetime(2026, 10, 16, 14)) == (
        "Good afternoon. It's Friday the 16th of October. Your calendar is clear today. "
        "No unread email."
    )


def test_without_google_it_says_why_and_still_gives_the_reminders():
    day = Day(FRIDAY, due=[Due(datetime(2026, 10, 16, 9, 5), "water the plants")],
              google="I'm offline, so I couldn't check your calendar or mail.")  # fmt: skip
    said = morning.compose(day, now=datetime(2026, 10, 16, 20))
    assert said == (
        "Good evening. It's Friday the 16th of October. One reminder is due today: water the "
        "plants at 9:05 am. I'm offline, so I couldn't check your calendar or mail."
    )
    assert "clear" not in said


def test_past_five_events_the_rest_are_counted():
    events = [Event(datetime(2026, 10, 16, 9 + n), f"meeting {n}") for n in range(7)]
    said = morning.compose(Day(FRIDAY, events=events), now=EIGHT)
    assert "seven events today" in said and "meeting 4 at 1 pm, and two more." in said
    assert "meeting 5" not in said


@pytest.mark.parametrize(("day", "words"), [(1, "1st"), (2, "2nd"), (3, "3rd"), (4, "4th"),
                                            (11, "11th"), (12, "12th"), (13, "13th"),
                                            (21, "21st"), (22, "22nd"), (31, "31st")])  # fmt: skip
def test_the_date_is_said_as_people_say_it(day, words):
    said = morning.compose(Day(date(2026, 10, day)), now=EIGHT)
    assert f"the {words} of October." in said


TIMES = [(0, 0, "midnight"), (12, 0, "noon"), (10, 0, "10 am"), (13, 30, "1:30 pm"),
         (0, 15, "12:15 am"), (23, 5, "11:05 pm")]  # fmt: skip


@pytest.mark.parametrize(("hour", "minute", "words"), TIMES)
def test_times_are_said_as_people_say_them(hour, minute, words):
    assert morning.spoken_time(datetime(2026, 10, 16, hour, minute)) == words


def test_the_notification_holds_counts_never_a_title():
    day = Day(FRIDAY, events=[Event(None, "Hackathon"), Event(datetime(2026, 10, 16, 10), "x")],
              due=[Due(None, "call the bank")], unread=2)  # fmt: skip
    line = morning.summary(day)
    assert line == "Today: two events, the first at 10 am; one reminder due; two unread emails."
    assert "bank" not in line and "Hackathon" not in line
    unread = Day(FRIDAY, google="I couldn't check your calendar or mail just now.")
    assert morning.summary(unread) == "No reminders due today. Calendar and mail not checked."


# ------------------------------------------------------------------ reading the day
def test_the_calendar_is_read_for_today_with_declined_and_cancelled_left_out():
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    google = FakeGoogle([event("Design review", "2026-10-16T10:00:00+05:30"),
                         event("my therapy session", "2026-10-16T12:00:00+05:30"),
                         event("call ravi@example.com", "2026-10-16T15:00:00+05:30"),
                         event("Old plan", "2026-10-16T11:00:00+05:30", status="cancelled"),
                         event("Not going", "2026-10-16T14:00:00+05:30", declined=True),
                         event("Hackathon")])  # fmt: skip
    events = morning.calendar_today(google, FRIDAY, EgressGate(Redactor()))
    assert [e.title for e in events] == ["Design review", None, None, "Hackathon"]
    assert events[-1].start is None  # all day
    method, url = google.calls[0]
    assert method == "GET" and "/calendars/primary/events?" in url
    assert "singleEvents=true" in url and "orderBy=startTime" in url
    assert "timeMin=2026-10-16T00%3A00%3A00" in url and "timeMax=2026-10-17T00%3A00%3A00" in url


def test_unread_mail_is_one_label_read_a_count_only():
    google = FakeGoogle(unread=7)
    assert morning.unread_mail(google) == 7
    assert google.calls == [("GET", morning.GMAIL_INBOX)]
    assert morning.GMAIL_INBOX.endswith("/users/me/labels/INBOX")


@pytest.fixture
def store_path(tmp_path, monkeypatch):
    path = tmp_path / "reminders.sqlite"
    monkeypatch.setattr(reminders, "default_path", lambda: path)
    monkeypatch.setattr(reminders, "store_key", lambda: None)
    return path


def keep(path, text, due, *, sensitivity="NORMAL"):
    with ReminderStore(path) as store:
        return store.add(text, due, sensitivity=sensitivity)


def test_reminders_due_today_in_order_with_overdue_ones_counted(store_path):
    keep(store_path, "call the bank", reminders.Due(datetime(2026, 10, 16, 17), True))
    keep(store_path, "water the plants", reminders.Due(datetime(2026, 10, 16, 9), True))
    keep(store_path, "pick up the parcel", reminders.Due(datetime(2026, 10, 16), False))
    keep(store_path, "see my doctor", reminders.Due(datetime(2026, 10, 16, 11), True),
         sensitivity="HIGH")  # fmt: skip
    keep(store_path, "renew the domain", reminders.Due(datetime(2026, 10, 14, 9), True))
    keep(store_path, "plan the trip", reminders.Due(datetime(2026, 10, 18), False))
    keep(store_path, "someday", None)
    with ReminderStore(store_path) as store:
        due, overdue = morning.reminders_today(store, EIGHT)
    assert [(d.at.hour if d.at else None, d.words) for d in due] == [
        (9, "water the plants"),
        (11, None),
        (17, "call the bank"),
        (None, "pick up the parcel"),
    ]
    assert overdue == 1


def test_gather_reads_google_and_closes_its_session():
    google = FakeGoogle([event("Standup", "2026-10-16T09:30:00+05:30")], unread=3)
    day = morning.gather(EIGHT, session_factory=lambda: google, reminders=lambda: None)
    assert day.google == "" and day.unread == 3 and len(day.events) == 1
    assert google.closed


def test_offline_or_signed_out_or_refused_is_said_never_raised():
    offline = morning.gather(EIGHT, session_factory=lambda: FakeGoogle(), reminders=lambda: None,
                             offline=True)  # fmt: skip
    assert offline.google.startswith("I'm offline")

    from vesper.capabilities.tools.google import NotSignedIn

    def signed_out():
        raise NotSignedIn("vesper is not signed in to Google")

    out = morning.gather(EIGHT, session_factory=signed_out, reminders=lambda: None)
    assert "Google isn't signed in (vesper google auth)" in out.google

    google = FakeGoogle(fail_on="labels")
    refused = morning.gather(EIGHT, session_factory=lambda: google, reminders=lambda: None)
    assert refused.google == "I couldn't check your calendar or mail just now."
    assert google.closed


def test_a_reminder_store_that_cannot_be_read_leaves_the_rest():
    def broken():
        raise OSError("locked")

    day = morning.gather(EIGHT, session_factory=lambda: FakeGoogle(unread=1), reminders=broken)
    assert day.due == [] and day.overdue == 0 and day.unread == 1


def test_by_default_a_test_never_reaches_the_owners_google():
    day = morning.gather(EIGHT)  # conftest refuses the real session
    assert day.google == "I couldn't check your calendar or mail just now."


def test_vespers_own_news_only_when_it_needs_the_owner():
    from vesper.cli.briefing import Briefing

    def report(failed, pct):
        return lambda since: Briefing(since=since, jobs_failed=failed, used_pct=pct)

    assert morning.vesper_news(0.0, gather_report=report(0, 10.0)) == ""
    assert morning.vesper_news(0.0, gather_report=report(2, 75.0)) == (
        "Two jobs failed since the last briefing. Model spend is at 75% of the month's budget."
    )

    def broken(since):
        raise RuntimeError("store locked")

    assert morning.vesper_news(0.0, gather_report=broken) == ""


# ------------------------------------------------------------------ the alarm
def switched(at="08:00", enabled=True):
    return lambda: {"enabled": enabled, "at": at}


def alarm_at(moment, given, tmp_path, *, settings=None):
    return MorningAlarm(lambda: given.append(moment), settings=settings or switched(),
                        claims=tmp_path / "claims", clock=lambda: moment)  # fmt: skip


def test_off_by_default_and_until_switched_on(tmp_path):
    assert alarms.read_morning() == {"enabled": False, "at": "08:00"}
    given = []
    assert not alarm_at(EIGHT, given, tmp_path, settings=alarms.read_morning).check()
    assert given == []


def test_given_once_at_its_time_and_again_the_next_day(tmp_path):
    given = []
    assert not alarm_at(datetime(2026, 10, 16, 7, 59), given, tmp_path).check()
    assert alarm_at(EIGHT, given, tmp_path).check()
    assert not alarm_at(datetime(2026, 10, 16, 8, 1), given, tmp_path).check()
    assert alarm_at(datetime(2026, 10, 17, 8, 0, 10), given, tmp_path).check()
    assert len(given) == 2


def test_missed_by_more_than_the_window_waits_for_tomorrow(tmp_path):
    given = []
    assert alarm_at(datetime(2026, 10, 16, 11, 59), given, tmp_path).check()  # opened late
    assert not alarm_at(datetime(2026, 10, 17, 12, 1), given, tmp_path).check()


def test_two_front_doors_open_together_give_it_once(tmp_path):
    given = []
    first, second = alarm_at(EIGHT, given, tmp_path), alarm_at(EIGHT, given, tmp_path)
    assert [first.check(), second.check()] == [True, False]
    assert len(given) == 1


def test_a_failing_briefing_or_setting_never_stops_the_alarm(tmp_path):
    def broken():
        raise RuntimeError("no voice")

    alarm = MorningAlarm(broken, settings=switched(), claims=tmp_path, clock=lambda: EIGHT)
    assert alarm.check()  # given, though it failed: today's claim is spent

    def unreadable():
        raise OSError("disk")

    assert not MorningAlarm(broken, settings=unreadable, claims=tmp_path,
                            clock=lambda: EIGHT).check()  # fmt: skip


def test_settings_keep_only_what_they_should(tmp_path):
    path = tmp_path / "morning.json"
    alarms.write_morning({"enabled": True, "at": "07:30"}, path)
    assert alarms.read_morning(path) == {"enabled": True, "at": "07:30"}
    path.write_text('{"enabled": "yes", "at": "25:00"}', encoding="utf-8")
    assert alarms.read_morning(path) == {"enabled": False, "at": "08:00"}
    assert alarms.clock_time("7:05") == (7, 5) and alarms.clock_time("8") is None


class Writer:
    def __init__(self):
        self.rows = []

    def submit(self, record, **_):
        self.rows.append(record)
        return True


def test_the_front_door_alarm_shows_publishes_says_and_traces(monkeypatch):
    day = Day(FRIDAY, events=[Event(datetime(2026, 10, 16, 10), "Design review")], unread=1)
    monkeypatch.setattr(alarms, "morning_text", lambda **_: ("Good morning. It's Friday.", day))
    shown, page, said, writer = [], [], [], Writer()

    def broken_page(message):
        raise ConnectionError("page closed")

    alarm = start_morning_alarm(writer, say=said.append, page=broken_page,
                                toast=lambda title, body: shown.append((title, body)))  # fmt: skip
    alarm.stop()  # the test looks itself, at a moment it chooses
    alarm.settings, alarm.clock = switched(), lambda: EIGHT
    assert alarm.check()
    assert shown == [("Good morning", "Today: one event, the first at 10 am; one unread email.")]
    assert said == ["Good morning. It's Friday."]
    (row,) = writer.rows
    assert row.executed == "maintenance.morning_briefing" and row.entry_point == "schedule"
    assert row.params_json["failed"] == ["page: ConnectionError"]
    assert row.params_json["how"] == "time"

    alarm2 = start_morning_alarm(Writer(), page=page.append, toast=lambda *a: None)
    alarm2.stop()
    alarm2.settings, alarm2.clock = switched(), lambda: datetime(2026, 10, 17, 8, 0, 5)
    assert alarm2.check()
    assert page == [{"type": "briefing", "text": "Good morning. It's Friday."}]


def test_the_row_holds_counts_never_a_word():
    day = Day(FRIDAY, events=[Event(None, "Design review"), Event(None, None)],
              due=[Due(None, "call the bank")], overdue=2, unread=4)  # fmt: skip
    record = morning_record(day, [], entry_point="voice", how="asked", latency_ms=12)
    assert record.raw_text == "morning briefing" and record.entry_point == "voice"
    assert record.params_json == {
        "events": 2, "private": 1, "due": 1, "overdue": 2, "unread": 4, "google": "read",
        "how": "asked", "failed": [],
    }  # fmt: skip
    assert "Design" not in str(record.params_json) + str(record.decision_detail)
    assert "bank" not in str(record.params_json) + str(record.decision_detail)


def test_asking_for_it_gives_the_day_marks_it_given_and_traces(monkeypatch):
    from vesper.cli import briefing as briefing_cli

    assert briefing_cli.last_briefing() is None
    writer = Writer()
    said = alarms.give_briefing(writer, entry_point="ui_voice")
    assert said.startswith("Good ") and "couldn't check your calendar" in said
    assert briefing_cli.last_briefing() is not None
    (row,) = writer.rows
    assert row.entry_point == "ui_voice" and row.params_json["how"] == "asked"
    assert row.params_json["google"] == "not read"


# ------------------------------------------------------------------ the command
@contextmanager
def no_store():
    yield Writer()


def test_vesper_briefing_morning_switches_and_says_what_it_does(capsys, monkeypatch):
    from vesper.cli import briefing as briefing_cli
    from vesper.cli.main import main

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 10, 16, 6, 0)

    monkeypatch.setattr(briefing_cli, "datetime", Clock)
    assert main(["briefing", "morning"]) == 0
    assert "The morning briefing is off." in capsys.readouterr().out
    assert main(["briefing", "morning", "7:30"]) == 0
    out = capsys.readouterr().out
    assert "on: at 07:30 each day" in out and "a private event's title is never said" in out
    assert "tomorrow" not in out  # 6 am: today's is still to come
    assert alarms.read_morning() == {"enabled": True, "at": "07:30"}
    assert main(["briefing", "morning", "off"]) == 0
    assert alarms.read_morning() == {"enabled": False, "at": "07:30"}
    assert main(["briefing", "morning", "on"]) == 0
    assert alarms.read_morning() == {"enabled": True, "at": "07:30"}
    assert main(["briefing", "morning", "25:00"]) == 2
    assert "not a 24-hour time" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["briefing", "today"])  # argparse: only "morning" takes a value


def test_switched_on_after_todays_time_the_first_is_tomorrow(capsys, monkeypatch, tmp_path):
    from vesper.cli import briefing as briefing_cli
    from vesper.cli.main import main

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 10, 16, 9, 0)

    monkeypatch.setattr(briefing_cli, "datetime", Clock)
    assert main(["briefing", "morning", "08:00"]) == 0
    assert "The first is tomorrow at 08:00" in capsys.readouterr().out
    given = []
    alarm = MorningAlarm(lambda: given.append(1), settings=alarms.read_morning,
                         clock=lambda: datetime(2026, 10, 16, 9, 0, 30))  # fmt: skip
    assert not alarm.check() and given == []  # today's was claimed when it was switched on


def test_vesper_briefing_morning_now_prints_the_day_and_traces(capsys, monkeypatch):
    from vesper.cli import briefing as briefing_cli
    from vesper.cli.main import main

    rows = []

    @contextmanager
    def writer():
        sink = Writer()
        yield sink
        rows.extend(sink.rows)

    monkeypatch.setattr(briefing_cli, "_trace_writer", writer)
    assert main(["briefing", "morning", "now"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Good ") and "couldn't check your calendar or mail" in out
    (row,) = rows
    assert row.entry_point == "cli" and row.params_json["how"] == "command"


# ------------------------------------------------------------------ the front doors
def test_the_tray_and_the_page_start_it_with_their_own_voice_and_notice(monkeypatch, capsys):
    from types import SimpleNamespace

    from vesper.cli import tray, ui

    calls = []
    monkeypatch.setattr(alarms, "start_morning_alarm",
                        lambda writer, **kw: calls.append((writer, kw)) or "alarm")  # fmt: skip
    writer = Writer()
    runner = SimpleNamespace(session=SimpleNamespace(writer=writer))
    voice = SimpleNamespace(announce=lambda text: None)
    assert tray._morning_alarm(runner, voice) == "alarm"
    assert calls[-1] == (writer, {"say": voice.announce})
    assert tray._morning_alarm(runner, None) == "alarm"
    assert calls[-1][1]["say"] is alarms.say_once  # Windows' voice once, while not listening

    app = SimpleNamespace(voice=SimpleNamespace(announce=lambda text: None))
    hub = SimpleNamespace(publish=lambda message: None)
    assert ui._morning_alarm(runner, app, hub) == "alarm"
    assert calls[-1] == (writer, {"say": app.voice.announce, "page": hub.publish})

    def broken(writer, **kw):
        raise OSError("disk")

    monkeypatch.setattr(alarms, "start_morning_alarm", broken)
    assert tray._morning_alarm(runner, voice) is None
    assert ui._morning_alarm(runner, app, hub) is None
    assert capsys.readouterr().err.count("the morning briefing will not be given: OSError") == 2


def test_brief_me_on_the_tray_and_the_page_is_traced_by_their_writer(monkeypatch):
    from types import SimpleNamespace

    from vesper.api.voice import PageVoice
    from vesper.cli.tray import VoiceHost

    asked = []

    def give(writer, *, entry_point):
        asked.append((writer, entry_point))
        return "ok"

    monkeypatch.setattr(alarms, "give_briefing", give)
    writer = Writer()
    runner = SimpleNamespace(session=SimpleNamespace(writer=writer))
    tray_voice = VoiceHost.__new__(VoiceHost)
    tray_voice.runner = runner
    assert tray_voice._brief() == "ok" and asked[-1] == (writer, "voice")
    page_voice = PageVoice.__new__(PageVoice)
    page_voice.app = SimpleNamespace(runner=runner)
    assert page_voice._brief() == "ok" and asked[-1] == (writer, "ui_voice")
