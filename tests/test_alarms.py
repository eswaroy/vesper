"""Reminders said when they fall due (core/alarms.py; 2026-10-10, the owner's request).

No toast is shown, no voice speaks and the owner's store is never read: every channel is a
fake, the store is a scratch file, and the clock is set by each test."""

import sqlite3
from datetime import datetime

import pytest

from vesper.core import alarms
from vesper.core.alarms import Alert, ReminderAlarm, alert_record, start_reminder_alarm
from vesper.memory import reminders
from vesper.memory.reminders import Due, ReminderStore

ONE_PM = datetime(2026, 10, 11, 13, 0)
NINE = datetime(2026, 10, 11, 9, 0)


def at(moment: datetime) -> float:
    return moment.timestamp()


@pytest.fixture
def store_path(tmp_path, monkeypatch):
    path = tmp_path / "reminders.sqlite"
    monkeypatch.setattr(reminders, "default_path", lambda: path)
    monkeypatch.setattr(reminders, "store_key", lambda: None)
    return path


def keep(path, text, due, *, made, sensitivity="NORMAL"):
    """A reminder made at ``made`` (its creation time decides whether a morning has gone)."""
    with pytest.MonkeyPatch.context() as clock:
        clock.setattr(reminders.time, "time", lambda: at(made))
        with ReminderStore(path) as store:
            return store.add(text, due, sensitivity=sensitivity)


# ------------------------------------------------------------------ the store's claim
def test_a_reminder_is_claimed_once_when_its_time_comes(store_path):
    keep(store_path, "call the plumber", Due(ONE_PM, True), made=NINE)
    rules = {"day_hour": 9, "missed_within_s": 12 * 3600}
    with ReminderStore(store_path) as store:
        assert store.claim_due(at(datetime(2026, 10, 11, 12, 59)), **rules) == []  # not yet
        [due] = store.claim_due(at(ONE_PM), **rules)
        assert due.text == "call the plumber"
        assert store.claim_due(at(datetime(2026, 10, 11, 13, 5)), **rules) == []  # said once


def test_two_open_front_doors_never_say_the_same_reminder_twice(store_path):
    keep(store_path, "call the plumber", Due(ONE_PM, True), made=NINE)
    rules = {"day_hour": 9, "missed_within_s": 3600}
    with ReminderStore(store_path) as page, ReminderStore(store_path) as tray:
        first = page.claim_due(at(ONE_PM), **rules)
        second = tray.claim_due(at(ONE_PM), **rules)
    assert len(first) + len(second) == 1


def test_a_day_with_no_time_is_said_at_nine_and_never_for_a_morning_already_gone(
    store_path,
):
    day = Due(datetime(2026, 10, 11), False)
    early = keep(store_path, "pay rent", day, made=datetime(2026, 10, 10, 20))  # fmt: skip
    late = keep(store_path, "water plants", day, made=datetime(2026, 10, 11, 15))  # fmt: skip
    rules = {"day_hour": 9, "missed_within_s": 12 * 3600}
    with ReminderStore(store_path) as store:
        assert store.claim_due(at(datetime(2026, 10, 11, 8, 59)), **rules) == []
        assert [r.id for r in store.claim_due(at(datetime(2026, 10, 11, 9)), **rules)] == [early]
        assert store.claim_due(at(datetime(2026, 10, 11, 16)), **rules) == []  # made after 9
        assert store.get(late).alerted_at is None


def test_one_missed_long_ago_is_left_to_the_briefing_and_reopening_says_it_again(
    store_path,
):
    number = keep(store_path, "call the bank", Due(ONE_PM, True), made=NINE)
    rules = {"day_hour": 9, "missed_within_s": 12 * 3600}
    with ReminderStore(store_path) as store:
        assert store.claim_due(at(datetime(2026, 10, 12, 9)), **rules) == []  # 20 hours late
        assert len(store.claim_due(at(datetime(2026, 10, 11, 14)), **rules)) == 1
        store.set_status(number, "done")
        store.set_status(number, "open")
        assert store.get(number).alerted_at is None
        assert len(store.claim_due(at(datetime(2026, 10, 11, 14, 1)), **rules)) == 1


def test_a_store_from_before_gains_the_column(tmp_path):
    path = tmp_path / "old.sqlite"
    with sqlite3.connect(path) as old:
        old.execute(
            "CREATE TABLE reminders (id INTEGER PRIMARY KEY, text TEXT NOT NULL, due_at REAL,"
            " due_has_time INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL,"
            " status TEXT NOT NULL DEFAULT 'open', closed_at REAL, sensitivity TEXT NOT NULL)"
        )
        old.execute("INSERT INTO reminders(text, due_at, due_has_time, created_at, sensitivity)"
                    " VALUES ('old one', ?, 1, 1.0, 'NORMAL')", (at(ONE_PM),))  # fmt: skip
    old.close()
    with ReminderStore(path) as store:
        assert store.get(1).alerted_at is None
        rules = {"day_hour": 9, "missed_within_s": 3600}
        assert len(store.claim_due(at(ONE_PM), **rules)) == 1


# ------------------------------------------------------------------ the alarm
def test_each_channel_hears_once_and_a_failing_one_stops_nothing(store_path):
    keep(store_path, "call the plumber", Due(ONE_PM, True), made=NINE)
    keep(
        store_path, "see the doctor about my knee", Due(ONE_PM, True), made=NINE, sensitivity="HIGH"
    )
    heard, traced = [], []

    def broken(alert):
        raise OSError("no speaker")

    alarm = ReminderAlarm(
        lambda: ReminderStore(store_path), [heard.append, broken],
        trace=lambda alert, failed: traced.append(failed), clock=lambda: at(ONE_PM),
    )  # fmt: skip
    plain, personal = alarm.check()
    assert heard == [plain, personal] and alarm.check() == []
    assert plain.sentence() == "Reminder: call the plumber."
    assert personal.words is None and "knee" not in personal.sentence() + personal.title()
    assert personal.sentence().startswith("You have a reminder due, number 2.")
    assert traced == [["broken: OSError"], ["broken: OSError"]]


def test_a_reminder_said_late_says_when_it_was_due():
    late = Alert(4, "call the plumber", "Sun 11 Oct 13:00", late_s=3 * 3600)
    assert late.sentence() == "Reminder: call the plumber. It was due at Sun 11 Oct 13:00."


def test_no_store_yet_means_nothing_to_say():
    assert ReminderAlarm(lambda: None, [pytest.fail]).check() == []


def test_the_row_holds_no_words():
    record = alert_record(Alert(3, "call the plumber", "Sun 11 Oct 13:00", 12.0), [])
    assert record.raw_text == "reminder alert" and record.entry_point == "schedule"
    assert record.executed == "maintenance.reminder_alert"
    assert "plumber" not in str(record.params_json) + str(record.decision_detail)


# ------------------------------------------------------------------ the front doors' wiring
class Writer:
    def __init__(self):
        self.rows = []

    def submit(self, record, **_):
        self.rows.append(record)
        return True


def test_the_front_door_alarm_says_shows_and_traces(store_path):
    shown, said, page, writer = [], [], [], Writer()
    alarm = start_reminder_alarm(writer, say=said.append, page=page.append,
                                 toast=lambda title, body: shown.append(body))  # fmt: skip
    alarm.stop()  # the test looks itself, at a moment it chooses
    keep(store_path, "call the plumber", Due(ONE_PM, True), made=NINE)
    alarm.clock = lambda: at(ONE_PM)
    alarm.check()
    assert shown == said == ["Reminder: call the plumber."]
    assert page[0]["type"] == "reminder" and page[0]["words"] == "call the plumber"
    assert [row.executed for row in writer.rows] == ["maintenance.reminder_alert"]


def test_the_owners_switches_turn_it_off_or_quiet(store_path):
    assert start_reminder_alarm(Writer(), settings={"enabled": False, "voice": True}) is None
    said = []
    alarm = start_reminder_alarm(Writer(), say=said.append, toast=lambda *a: None,
                                 settings={"enabled": True, "voice": False})  # fmt: skip
    alarm.stop()
    assert len(alarm.channels) == 1  # the notification only


def test_vesper_reminders_alerts_switches_and_says_what_it_does(capsys):
    from vesper.cli.main import main

    assert main(["reminders", "alerts"]) == 0
    assert "said aloud and shown as a notification" in capsys.readouterr().out
    assert main(["reminders", "alerts", "--voice", "off"]) == 0
    assert alarms.read_settings() == {"enabled": True, "voice": False}
    assert main(["reminders", "alerts", "off"]) == 0
    assert "not said when due" in capsys.readouterr().out
    assert alarms.read_settings()["enabled"] is False


def test_a_kept_reminder_says_when_it_will_be_said():
    from vesper.capabilities.tools.reminders import _alert_note

    timed, day = Due(ONE_PM, True), Due(datetime(2026, 10, 12), False)
    assert _alert_note(timed, "NORMAL") == (
        "said aloud and shown as a notification at Sun 11 Oct 13:00 while vesper ui, the tray "
        "or vesper voice is open"
    )
    assert "Mon 12 Oct 09:00 (personal: only that a reminder is due)" in _alert_note(day, "HIGH")
    alarms.write_settings({"enabled": False, "voice": True})
    assert _alert_note(timed, "NORMAL").startswith("alerts are off")
