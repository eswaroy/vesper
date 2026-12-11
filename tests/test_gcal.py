"""gcal.create_event, .move_event, .cancel_event (2026-10-09; google-integration-decision.md).

Nothing reaches Google: a fake calendar answers like the Calendar API (ids, etags, If-Match,
cancelled events), and the clock is fixed at Thursday 8 October 2026, 14:00."""

from datetime import date, datetime
from urllib.parse import parse_qs, urlsplit

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.actions import gcal
from vesper.capabilities.actions.filesystem import PlanError
from vesper.capabilities.errors import CapabilityError
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools.web import ServiceRefused
from vesper.core import eventwords
from vesper.safety.confirm import decide
from vesper.safety.side_effects import assess
from vesper.safety.undo import UndoJournal
from vesper.verify.checks.gcal import gcal_change_as_confirmed, gcal_change_journalled

NOW = datetime(2026, 10, 8, 14, 0)  # a Thursday
SECRETS = frozenset({"google_client_id", "google_client_secret", "google_refresh_token"})


def at(day: int, hour: int, minute: int = 0) -> dict:
    return {"dateTime": gcal._rfc3339(datetime(2026, 10, day, hour, minute))}  # noqa: SLF001


class FakeCalendar:
    """The owner's primary calendar, as the Calendar API answers for it."""

    def __init__(self):
        self.events: dict[str, dict] = {}
        self.calls: list[tuple[str, str, dict | None, dict]] = []
        self._next = 0

    def add(self, summary, start, end, *, others=(), organiser=True, repeating=False):
        self._next += 1
        event_id = f"ev{self._next}"
        self.events[event_id] = {
            "id": event_id, "etag": '"1"', "status": "confirmed", "summary": summary,
            "start": start, "end": end, "htmlLink": f"https://calendar.google.com/{event_id}",
            "organizer": {"self": organiser},
            "attendees": [{"email": "me@example.com", "self": True}]
            + [{"email": person} for person in others],
            **({"recurringEventId": "series1"} if repeating else {}),
        }  # fmt: skip
        return event_id

    def _bump(self, event):
        event["etag"] = f'"{int(event["etag"].strip(chr(34))) + 1}"'

    def call(self, method, url, body=None, *, headers=None):
        self.calls.append((method, url, body, dict(headers or {})))
        parts = urlsplit(url)
        path, query = parts.path, {k: v[0] for k, v in parse_qs(parts.query).items()}
        if method == "POST":
            self._next += 1
            event = {"id": f"ev{self._next}", "etag": '"1"', "status": "confirmed",
                     "htmlLink": f"https://calendar.google.com/ev{self._next}",
                     "organizer": {"self": True}, **body}  # fmt: skip
            self.events[event["id"]] = event
            return dict(event)
        if method == "GET" and path.endswith("/events"):
            low, high = (datetime.fromisoformat(query[k]) for k in ("timeMin", "timeMax"))
            words = query.get("q", "").lower().split()
            items = [
                dict(e) for e in self.events.values()
                if low <= _when(e) < high and all(w in e["summary"].lower() for w in words)
            ]  # fmt: skip
            return {"items": items}
        event = self.events.get(path.rsplit("/", 1)[-1])
        if event is None:
            raise ServiceRefused("www.googleapis.com", 404, "notFound")
        if method == "GET":
            return dict(event)
        if headers and headers.get("If-Match") not in (None, event["etag"]):
            raise ServiceRefused("www.googleapis.com", 412, "conditionNotMet")
        if method == "DELETE":
            event["status"] = "cancelled"
            self._bump(event)
            return {}
        event.update(body or {})
        self._bump(event)
        return dict(event)


def _when(event):
    value = event["start"]
    if value.get("dateTime"):
        return datetime.fromisoformat(value["dateTime"])
    return datetime.fromisoformat(value["date"]).astimezone()


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    from vesper.memory import reminders

    monkeypatch.setattr(eventwords, "_clock", lambda: NOW)
    monkeypatch.setattr(reminders, "_clock", lambda: NOW)


@pytest.fixture
def calendar(monkeypatch):
    fake = FakeCalendar()
    monkeypatch.setattr(gcal, "session_factory", lambda: fake)
    return fake


@pytest.fixture
def journal(tmp_path):
    with UndoJournal(tmp_path / "undo", trash=lambda p: None) as opened:
        yield opened


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


# ------------------------------------------------------------------ the words
@pytest.mark.parametrize(("words", "title", "start", "minutes", "people"), [
    ("add dentist appointment to my calendar on friday at 10am", "dentist appointment",
     "2026-10-09T10:00", None, ()),
    ("put lunch with sam on my calendar tomorrow from 1pm to 2:30pm", "lunch with sam",
     "2026-10-09T13:00", 90, ()),
    ("create a calendar event called project review on 12 october at 11am for 45 minutes",
     "project review", "2026-10-12T11:00", 45, ()),
    ("schedule a meeting with bob@example.com and amy@example.org tomorrow at 3pm", "meeting",
     "2026-10-09T15:00", None, ("bob@example.com", "amy@example.org")),
    ("add holiday to my calendar on 20 october", "holiday", "2026-10-20", None, ()),
    # E5 (2026-12-09): "set" and "arrange" a meeting, as a Telugu request read as English said it
    ("set a team meeting for tomorrow at 3pm", "team meeting", "2026-10-09T15:00", None, ()),
    ("arrange a call with the design team on friday at 10am", "call with the design team",
     "2026-10-09T10:00", None, ()),
])  # fmt: skip
def test_a_new_event_is_read_by_rules(words, title, start, minutes, people):
    found = eventwords.new_event(words, NOW)
    assert (found.title, found.start.iso(), found.minutes, found.attendees) == (
        title, start, minutes, people)  # fmt: skip


def test_an_unclear_time_is_never_guessed():
    found = eventwords.new_event("add team offsite to my calendar on friday at 5", NOW)
    assert not found.start.has_time and "am or pm" in found.notes[0]


@pytest.mark.parametrize("words", [
    "add buy milk to my to-do list", "schedule the nightly backup at 2am",
    "what's on my calendar today", "add a reminder to my calendar for the dentist",
    "set a reminder for the team meeting", "set an alarm for my meeting at 6am",
    "set the meeting notes aside",
])  # fmt: skip
def test_what_is_not_an_event_is_never_one(words):
    assert eventwords.new_event(words, NOW) is None


@pytest.mark.parametrize(("words", "event", "to"), [
    ("move my dentist appointment to monday at 2pm", "my dentist appointment", "monday at 2pm"),
    ("reschedule the team sync on my calendar to 4pm", "the team sync", "4pm"),
    ("postpone the trip to paris to 20 october", "the trip to paris", "20 october"),
])  # fmt: skip
def test_a_move_splits_the_event_from_its_new_time(words, event, to):
    move = eventwords.move_asked(words, NOW)
    assert (move.event, move.to) == (event, to)


@pytest.mark.parametrize("words", [
    "move the files to the backup folder", "move report.pdf to monday",
    "cancel my netflix subscription", "cancel the dentist reminder",
    "delete the meeting notes file",
])  # fmt: skip
def test_files_tasks_and_subscriptions_are_never_calendar_changes(words):
    assert eventwords.move_asked(words, NOW) is None and eventwords.cancel_ref(words) is None


@pytest.mark.parametrize(("to", "start", "expected"), [
    ("4pm", datetime(2026, 10, 9, 10), datetime(2026, 10, 9, 16)),  # a time keeps the day
    ("monday", datetime(2026, 10, 9, 10), datetime(2026, 10, 12, 10)),  # a day keeps the time
    ("monday at 2pm", datetime(2026, 10, 9, 10), datetime(2026, 10, 12, 14)),
    ("saturday", date(2026, 10, 9), date(2026, 10, 10)),  # all day stays all day
])  # fmt: skip
def test_a_new_time_keeps_what_it_does_not_say(to, start, expected):
    assert eventwords.new_start(to, start, now=NOW)[0] == expected


def test_a_new_time_without_am_or_pm_is_a_question():
    moved, notes = eventwords.new_start("5", datetime(2026, 10, 9, 10), now=NOW)
    assert moved is None and "am or pm" in notes[0]


@pytest.mark.parametrize("day", ["next monday", "on 31 february", "on 10/12"])
def test_a_day_that_was_not_read_never_leaves_its_time_on_another_day(day):
    """Found 2026-10-24: "add a meeting next monday at 9am to my calendar" was planned for
    tomorrow at 9:00, and a move "to next friday at 9am" for a Sunday."""
    found = eventwords.new_event(f"add a team meeting {day} at 9am to my calendar", NOW)
    assert found.start is None and any("not" in note for note in found.notes)
    moved, notes = eventwords.new_start(f"{day} at 9am", datetime(2026, 10, 9, 10), now=NOW)
    assert moved is None and notes


# ------------------------------------------------------------------ plans and the gate
def gate_for(registry, capability, plan, text):
    spec = registry.get(capability)
    return decide(spec, assess(text, spec.side_effects), {}, changes=plan.changes)


def test_an_event_for_the_owner_alone_asks_once_and_can_be_undone(registry):
    plan = gcal.plan_create("dentist", "2026-10-09T10:00")
    assert plan.body["start"]["dateTime"].startswith("2026-10-09T10:00:00")
    assert plan.changes[0].note == "1 hour: no length was said"
    gate = gate_for(registry, "gcal.create_event", plan, "add dentist to my calendar")
    assert gate.required and not gate.always and gate.reversible
    assert "it changes your Google Calendar" in gate.reasons
    assert gate.undo == "vesper undo puts it back"
    assert gate.writes == ("create the event 'dentist' in your Google Calendar: Fri 09 Oct, "
                           "10:00-11:00 (1 hour: no length was said)",)  # fmt: skip


def test_inviting_anyone_always_asks_and_cannot_be_undone(registry):
    plan = gcal.plan_create("sync", "2026-10-09T15:00", 30, ["a@example.com", "b@example.org"])
    gate = gate_for(registry, "gcal.create_event", plan, "schedule a sync")
    assert gate.always and not gate.reversible and str(gate.level) == "IRREVERSIBLE"
    assert "this will notify 2 other people and cannot be taken back" in gate.reasons
    assert gate.undo.startswith("it cannot be taken back")


def test_an_all_day_event_and_what_a_plan_refuses():
    plan = gcal.plan_create("holiday", "2026-10-20")
    assert plan.body["start"] == {"date": "2026-10-20"} and plan.body["end"] == {
        "date": "2026-10-21"}  # fmt: skip
    for args, said in (
        (("pay card 4111 1111 1111 1111", "2026-10-09T10:00"), "never sends that"),
        (("lunch", "2026-10-09T10:00", 0, ["not-an-address"]), "not an email address"),
        (("holiday", "2026-10-20", 120), "a length needs a start time"),
        (("", "2026-10-09T10:00"), "say what the event is"),
    ):
        with pytest.raises(PlanError, match=said):
            gcal.plan_create(*args)


def test_a_move_finds_the_one_real_event_and_keeps_its_length(calendar, registry):
    calendar.add("Dentist", at(9, 10), at(9, 10, 45))
    calendar.add("Team sync", at(9, 16), at(9, 17))
    plan = gcal.plan_move("my dentist appointment", "monday at 2pm")
    assert plan.event_id == "ev1" and plan.etag == '"1"'
    assert plan.changes[0].describe() == (
        "move 'Dentist' in your Google Calendar from Fri 09 Oct, 10:00-10:45 to Mon 12 Oct, "
        "14:00-14:45")  # fmt: skip
    assert plan.prior == {"start": at(9, 10), "end": at(9, 10, 45)}
    method, url, _, _ = calendar.calls[0]
    assert method == "GET" and "q=dentist" in url  # read first, changed nothing


def test_none_or_several_is_a_question_never_a_pick(calendar):
    calendar.add("Lunch with Sam", at(9, 13), at(9, 14))
    calendar.add("Lunch with Ana", at(10, 13), at(10, 14))
    with pytest.raises(PlanError, match="2 events match 'lunch'"):
        gcal.plan_cancel("lunch")
    with pytest.raises(PlanError, match="no event in your Google Calendar"):
        gcal.plan_cancel("dentist appointment")
    assert gcal.plan_cancel("lunch with ana").event_id == "ev2"
    assert gcal.plan_cancel("lunch tomorrow").event_id == "ev1"  # its day decides


def test_an_event_someone_else_organises_is_refused(calendar):
    calendar.add("Board meeting", at(9, 9), at(9, 10), organiser=False)
    with pytest.raises(PlanError, match="organised by someone else"):
        gcal.plan_cancel("board meeting")


def test_a_repeating_event_says_only_this_time(calendar):
    calendar.add("Standup", at(9, 9), at(9, 9, 15), repeating=True)
    plan = gcal.plan_cancel("the standup on friday")
    assert "this one time of a repeating event" in plan.changes[0].describe()


# ------------------------------------------------------------------ applying, checking, undoing
def test_a_create_is_journalled_read_back_and_undone(calendar, journal):
    plan = gcal.plan_create("dentist", "2026-10-09T10:00", 45)
    result = gcal.create_event.apply(plan, journal=journal, trace_id="t1")
    assert result["done"].startswith("Created the event 'dentist'")
    assert result["done"].endswith("vesper undo deletes it.")
    assert result["link"] == "https://calendar.google.com/ev1"
    assert "sendUpdates=none" in calendar.calls[0][1]
    for check in (gcal_change_as_confirmed, gcal_change_journalled):
        assert check(result, {}, None).passed
    [step] = journal.plan("t1")
    assert step.possible and step.action == "delete the event"
    [undone] = journal.undo("t1")
    assert undone.reversed and calendar.events["ev1"]["status"] == "cancelled"


def test_an_invitation_is_sent_and_never_undone(calendar, journal):
    plan = gcal.plan_create("sync", "2026-10-09T15:00", 30, ["a@example.com"])
    result = gcal.create_event.apply(plan, journal=journal, trace_id="t1")
    assert "sendUpdates=all" in calendar.calls[0][1]
    assert "cannot be taken back" in result["done"]
    assert gcal_change_journalled(result, {}, None).passed
    assert journal.plan("t1") == [] and journal.undoable() == []


def test_a_move_is_made_only_to_the_version_that_was_shown(calendar, journal):
    calendar.add("Dentist", at(9, 10), at(9, 11))
    plan = gcal.plan_move("dentist", "4pm")
    calendar.events["ev1"]["etag"] = '"2"'  # changed in Google Calendar after the plan read it
    with pytest.raises(CapabilityError, match="changed in Google Calendar after vesper read it"):
        gcal.move_event.apply(plan, journal=journal, trace_id="t1")
    assert calendar.events["ev1"]["start"] == at(9, 10)
    assert journal.remote_entries("t1")[0].status == "failed"


def test_a_move_and_its_undo(calendar, journal):
    calendar.add("Dentist", at(9, 10), at(9, 11))
    result = gcal.move_event.apply(gcal.plan_move("dentist", "4pm"), journal=journal,
                                   trace_id="t1")  # fmt: skip
    assert calendar.events["ev1"]["start"] == at(9, 16)
    _, _, _, headers = calendar.calls[-1]
    assert headers == {"If-Match": '"1"'}
    assert gcal_change_as_confirmed(result, {}, None).passed
    [step] = journal.plan("t1")
    assert step.action == "move it back to Fri 09 Oct, 10:00-11:00"
    assert journal.undo("t1")[0].reversed and calendar.events["ev1"]["start"] == at(9, 10)


def test_a_cancel_and_its_undo_and_an_edit_since_is_left_alone(calendar, journal):
    calendar.add("Dentist", at(9, 10), at(9, 11))
    result = gcal.cancel_event.apply(gcal.plan_cancel("dentist"), journal=journal, trace_id="t1")
    assert calendar.events["ev1"]["status"] == "cancelled"
    assert gcal_change_as_confirmed(result, {}, None).passed
    [step] = journal.plan("t1")
    assert step.action == "restore the event"
    calendar.events["ev1"]["etag"] = '"9"'  # someone touched it since
    [left] = journal.undo("t1")
    assert not left.reversed and "changed in Google Calendar after vesper changed it" in left.reason
    calendar.events["ev1"]["etag"] = journal.remote_entries("t1")[0].after_state["etag"]
    assert journal.undo("t1")[0].reversed and calendar.events["ev1"]["status"] == "confirmed"


def test_vespers_own_reversed_changes_never_block_an_earlier_undo(calendar, journal):
    """The live check's sequence (2026-10-09): created, moved, moved back, cancelled, restored;
    then undoing the create was refused as "changed since", by vesper's own reversals."""
    made = gcal.create_event.apply(gcal.plan_create("live check", "2026-10-30T09:00"),
                                   journal=journal, trace_id="create")  # fmt: skip
    event_id = made["changed"][0]["event"]
    gcal.move_event.apply(gcal.plan_move("live check", "11am"), journal=journal, trace_id="move")
    assert journal.undo("move")[0].reversed
    gcal.cancel_event.apply(gcal.plan_cancel("live check"), journal=journal, trace_id="cancel")
    assert journal.undo("cancel")[0].reversed
    [undone] = journal.undo("create")
    assert undone.reversed, undone.reason
    assert calendar.events[event_id]["status"] == "cancelled"


def test_an_edit_by_anyone_else_after_a_reversal_still_blocks_the_undo(calendar, journal):
    gcal.create_event.apply(gcal.plan_create("live check", "2026-10-30T09:00"),
                            journal=journal, trace_id="create")  # fmt: skip
    gcal.move_event.apply(gcal.plan_move("live check", "11am"), journal=journal, trace_id="move")
    assert journal.undo("move")[0].reversed
    calendar.events["ev1"]["summary"] = "renamed in Google Calendar"
    calendar._bump(calendar.events["ev1"])  # noqa: SLF001 - the fake's own version counter
    [left] = journal.undo("create")
    assert not left.reversed and "changed in Google Calendar" in left.reason


def test_a_check_fails_when_google_holds_something_else():
    change = {"operation": "create", "planned": {"summary": "a", "start": at(9, 10),
                                                 "end": at(9, 11), "notifies": 0},
              "confirmed": {"summary": "b", "start": at(9, 10), "end": at(9, 11),
                            "attendees": []}}  # fmt: skip
    verdict = gcal_change_as_confirmed({"changed": [change]}, {}, None)
    assert not verdict.passed and "another name" in verdict.reason
    told = {
        "changed": [{**change, "planned": {**change["planned"], "notifies": 1}}],
        "journal": {"id": 1, "status": "done", "reversible": True},
    }
    assert not gcal_change_journalled(told, {}, None).passed


# ------------------------------------------------------------------ the request path
def ask(text, registry, tmp_path, confirm):
    from vesper.core.executor import Executor
    from vesper.core.orchestrator import run_request
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        outcome = run_request(
            text, registry=registry, embedder=RealisticEmbedder(),
            executor=Executor(runs_root=tmp_path / "runs", secrets_present=SECRETS),
            writer=writer, store=store, gate=EgressGate(Redactor()), cwd=tmp_path,
            confirm=confirm, journal=UndoJournal(tmp_path / "undo", trash=lambda p: None),
        )  # fmt: skip
        writer.flush()
        return outcome, store.get(outcome.trace_id)


def test_add_to_my_calendar_runs_after_go_ahead(calendar, registry, tmp_path):
    asked = []
    outcome, row = ask("add dentist appointment to my google calendar on friday at 10am",
                       registry, tmp_path, lambda gate: asked.append(gate) or True)  # fmt: skip
    assert outcome.status == "executed", outcome.reason
    assert row["executed"].startswith("gcal.create_event@") and row["verifier_score"] == 1.0
    [gate] = asked
    assert not gate.always and "it changes your Google Calendar" in gate.reasons
    assert calendar.events["ev1"]["summary"] == "dentist appointment"


def test_a_no_changes_nothing_in_the_calendar(calendar, registry, tmp_path):
    outcome, _ = ask("schedule a meeting with ana@example.com tomorrow at 3pm", registry,
                     tmp_path, lambda gate: False)  # fmt: skip
    assert outcome.status == "declined" and calendar.events == {}


def test_an_invitation_is_never_pre_approved(calendar, registry, tmp_path):
    from vesper.core.executor import Executor
    from vesper.core.orchestrator import run_request
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        outcome = run_request(
            "schedule a meeting with ana@example.com tomorrow at 3pm", registry=registry,
            embedder=RealisticEmbedder(),
            executor=Executor(runs_root=tmp_path / "runs", secrets_present=SECRETS),
            writer=writer, store=store, gate=EgressGate(Redactor()), cwd=tmp_path,
            confirm=lambda gate: pytest.fail("there is no terminal here"), pre_approved=True,
            entry_point="api", journal=UndoJournal(tmp_path / "undo", trash=lambda p: None),
        )  # fmt: skip
    assert outcome.status == "declined" and calendar.events == {}  # --yes cannot cover it
