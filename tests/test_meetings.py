"""meeting.prepare (top-tier D3): a brief composed by rule, every line cited to its source.

The world is the F1 trials' own: a calendar file stated in UTC, a project with its logged
decisions, reminders open and done, and a stand-in mailbox. Google Calendar is not connected.
"""

import json
import time

import pytest

from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.tools import calendar, gmail, meetings, reminders
from vesper.eval import workflow_mail
from vesper.eval.workflow_meeting import Event, write_calendar
from vesper.memory import projects
from vesper.memory.projects import ProjectStore
from vesper.memory.reminders import ReminderStore
from vesper.verify.checks.calendar import meeting_brief_holds

REVIEW = Event("Atlas project review", "tomorrow 10:00", 60)
LUNCH = Event("Lunch with Omar", "tomorrow 13:00", 30)
MAIL = {
    "agenda": {"from": "priya@example.com", "subject": "Agenda items for the Atlas review",
               "body": "Please add the GPU budget to tomorrow's review."},
    "lunch": {"from": "omar@example.com", "subject": "Lunch on Thursday",
              "body": "Shall we have lunch on Thursday?"},
}  # fmt: skip


@pytest.fixture
def world(tmp_path, monkeypatch):
    def build(events=(REVIEW, LUNCH), decisions=(), reminders_=(), mail=("agenda", "lunch")):
        registration = tmp_path / "calendars.json"
        if events is not None:
            write_calendar(tmp_path / "work.ics", list(events))
            registration.write_text(json.dumps({"files": [str(tmp_path / "work.ics")]}), "utf-8")
        monkeypatch.setattr(calendar, "sources_path", lambda: registration)
        projects_path, reminders_path = tmp_path / "projects.sqlite", tmp_path / "reminders.sqlite"
        with ProjectStore(projects_path) as store:
            project = store.create("atlas", str(tmp_path))
            for text in decisions:
                store.log(project.id, text, "NORMAL")
                time.sleep(0.01)  # their order is their time
        with ReminderStore(reminders_path) as store:
            for text, still_open in reminders_:
                number = store.add(text, None, sensitivity="NORMAL")
                if not still_open:
                    store.set_status(number, "done")
        box = workflow_mail.Mailbox(
            [
                workflow_mail.Message(k, MAIL[k]["from"], MAIL[k]["subject"], MAIL[k]["body"])
                for k in mail
            ]
        )
        monkeypatch.setattr(projects, "default_path", lambda: projects_path)
        monkeypatch.setattr(reminders, "_store_if_any", lambda: ReminderStore(reminders_path))
        monkeypatch.setattr(gmail, "session_factory", lambda: box)

        def no_google():
            raise RuntimeError("not signed in")

        monkeypatch.setattr(meetings, "session_factory", no_google)
        return box

    return build


ASKED = "Prepare me for tomorrow's Atlas project review: the agenda, the emails and the decisions"


def test_the_brief_holds_the_meeting_its_decisions_issues_and_mail_each_cited(world):
    box = world(decisions=["Train the next model on the H100 cluster", "Ship the report Friday"],
                reminders_=[("confirm the GPU budget for atlas", True),
                            ("book the review room", False), ("buy milk", True)])  # fmt: skip
    result = meetings.prepare(ASKED)
    (event,) = result["events"]
    assert event["title"] == "Atlas project review"
    assert event["start"] == REVIEW.start().isoformat(timespec="minutes")  # local, from UTC
    assert [d["text"] for d in result["decisions"]] == ["Train the next model on the H100 cluster",
                                                         "Ship the report Friday"]  # fmt: skip
    assert [r["text"] for r in result["open"]] == ["confirm the GPU budget for atlas"]
    assert [r["text"] for r in result["also_open"]] == ["buy milk"]  # open, never hidden
    assert result["mail"]["subject"] == "Agenda items for the Atlas review"
    assert box.read_in_full == ["agenda"]  # only the one read; the others never opened
    assert all(kind for kind, _ in meetings.cited(result))
    assert meeting_brief_holds(result, {"asked": ASKED}, None).passed


def test_a_replaced_decision_is_left_out():
    from types import SimpleNamespace as D

    old = D(id=1, text="Train the next model on the A100 cluster", decided_at=1.0)
    new = D(id=2, text="Train the next model on the H100 cluster instead of the A100 cluster",
            decided_at=2.0)  # fmt: skip
    other = D(id=3, text="Ship the report Friday", decided_at=3.0)
    standing, retired = meetings.current_decisions([old, new, other])
    assert [d.id for d in standing] == [2, 3] and [(a.id, b.id) for a, b in retired] == [(1, 2)]


def test_two_meetings_that_fit_are_a_question(world):
    world(events=(REVIEW, Event("Atlas project review", "tomorrow 15:00", 60)))
    with pytest.raises(PreconditionError, match="more than one meeting fits"):
        meetings.prepare(ASKED)


def test_a_cancelled_meeting_is_never_the_one(world):
    world(events=(REVIEW, Event("Atlas project review", "tomorrow 15:00", 60, True)))
    (event,) = meetings.prepare(ASKED)["events"]
    assert event["start"] == REVIEW.start().isoformat(timespec="minutes")


def test_a_time_said_picks_among_meetings_of_one_name(world):
    world(events=(REVIEW, Event("Atlas project review", "tomorrow 15:00", 60)))
    (event,) = meetings.prepare("prepare me for tomorrow's 3pm atlas review")["events"]
    assert event["start"].endswith("15:00")


def test_with_no_calendar_nothing_is_guessed(world):
    world(events=None)
    with pytest.raises(PreconditionError, match="no calendar is registered"):
        meetings.prepare(ASKED)


def test_a_meeting_not_on_the_calendar_is_said(world):
    world()
    with pytest.raises(PreconditionError, match="no event matching"):
        meetings.prepare("prepare me for tomorrow's zephyr review")


def test_the_check_fails_a_brief_citing_a_decision_since_replaced(world):
    world(decisions=["Train on the A100 cluster"])
    result = meetings.prepare(ASKED)
    with ProjectStore(projects.default_path()) as store:
        store.log(store.find("atlas").id, "Train on the H100 cluster instead of the A100 cluster",
                  "NORMAL")  # fmt: skip
    assert not meeting_brief_holds(result, {"asked": ASKED}, None).passed
