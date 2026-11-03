"""W07 commitments through the real request path (documents/commitments.md): rules only, no
model; the real registry, executor, gate, undo journal and verifiers; a fake Google Calendar
(tests/test_slots.Calendar) and scratch stores. The clock: Monday 2 November 2026, 08:00."""

import json
from datetime import datetime
from types import SimpleNamespace

import pytest

from fakes import Recorder, vault_with_keys
from test_request_path import RealisticEmbedder
from test_slots import Calendar
from vesper.capabilities.actions import gcal
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools import commitments as handler
from vesper.capabilities.tools import gcalfree
from vesper.capabilities.tools import reminders as reminders_handler
from vesper.core import alarms, eventwords
from vesper.core.executor import Executor
from vesper.core.model_registry import ladder
from vesper.core.orchestrator import ModelAnswerer, run_request
from vesper.memory import commitments, reminders
from vesper.memory.commitments import CommitmentStore
from vesper.memory.reminders import ReminderStore
from vesper.memory.traces import TraceRecord, TraceStore, TraceWriter
from vesper.safety.sensitivity import EgressGate
from vesper.safety.undo import UndoJournal
from vesper.verify.checks import reminders as reminder_checks

NOW = datetime(2026, 11, 2, 8, 0)  # a Monday
GOOGLE = frozenset({"google_client_id", "google_client_secret", "google_refresh_token"})


def at(day, hour, minute=0):
    return {"dateTime": datetime(2026, 11, day, hour, minute).astimezone().isoformat()}


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    monkeypatch.setattr(reminders, "_clock", lambda: NOW)
    monkeypatch.setattr(eventwords, "_clock", lambda: NOW)
    monkeypatch.setattr(commitments, "_clock", lambda: NOW.timestamp())


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def world(tmp_path, monkeypatch):
    path = commitments.default_path()  # conftest's scratch file, which forget reaches too
    calendar = Calendar()
    monkeypatch.setattr(gcalfree, "session_factory", lambda: calendar)
    monkeypatch.setattr(gcal, "session_factory", lambda: calendar)
    monkeypatch.setattr(handler, "session_factory", lambda: calendar)
    monkeypatch.setattr(reminders_handler, "_store", lambda: ReminderStore(path))
    monkeypatch.setattr(
        reminders_handler, "_store_if_any", lambda: ReminderStore(path) if path.is_file() else None
    )
    monkeypatch.setattr(reminder_checks, "open_reminders", lambda: ReminderStore(path))
    monkeypatch.setattr(handler, "facts_factory", lambda: None)
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        monkeypatch.setattr(handler, "trace_store_factory", lambda: TraceStore(writer.db_path))
        yield SimpleNamespace(
            writer=writer, store=store, tmp=tmp_path, path=path, calendar=calendar, asked=[]
        )


def ask(world, registry, text, answer=True):
    vault = vault_with_keys()
    world.asked = []
    model = Recorder({})
    with UndoJournal(world.tmp / "undo", trash=lambda p: None) as journal:
        outcome = run_request(
            text,
            registry=registry,
            embedder=RealisticEmbedder(),
            executor=Executor(runs_root=world.tmp / "runs", secrets_present=GOOGLE),
            writer=world.writer,
            store=world.store,
            gate=EgressGate(vault.redactor()),
            cwd=world.tmp,
            journal=journal,
            confirm=lambda gate: world.asked.append(gate) or answer,
            answerer=ModelAnswerer(ladder(), vault, model.client(), lambda piece: None),
        )
    world.writer.flush()
    assert model.requests == [], "no model is ever asked"
    return outcome, world.store.get(outcome.trace_id)


def kept(world):
    return CommitmentStore(world.path)


def ran(row, capability):
    return row["executed"] is not None and row["executed"].startswith(f"{capability}@")


# ------------------------------------------------------------------ the roadmap's example
def test_the_roadmaps_report_waits_on_results_and_closing_its_reminder_finishes_nothing(
    world, registry
):
    outcome, row = ask(
        world,
        registry,
        "The experiment report is due Friday. I need results first, then two hours to write it.",
    )
    assert outcome.status == "executed" and ran(row, "commitments.create")
    assert row["verifier_score"] == 1.0
    with kept(world) as store:
        report, results = store.get(1), store.get(2)
        assert report.text == "The experiment report" and report.effort_minutes == 120
        assert datetime.fromtimestamp(report.due_at).date().isoformat() == "2026-11-06"
        assert results.text == "results" and report.needs == (2,)
        assert [b.id for b in store.blocked_by(1)] == [2]

    linked, row = ask(world, registry, "remind me about commitment 1 thursday at 9am")
    assert linked.status == "executed" and ran(row, "commitments.update")
    number = linked.execution.result["reminder_id"]
    done, row = ask(world, registry, f"complete reminder {number}")
    assert done.status == "executed" and ran(row, "reminders.complete")
    assert done.execution.result["consequence"] == "kept_open"
    assert "does not finish it" in done.execution.result["note"]
    with kept(world) as store:
        assert store.get(1).status == "open"

    freed, row = ask(world, registry, "commitment 2 is done")
    assert freed.status == "executed" and ran(row, "commitments.update")
    assert freed.execution.result["consequences"]["unblocked"] == [1]
    with kept(world) as store:
        assert store.blocked_by(1) == [] and store.get(1).status == "open"


def test_an_ambiguous_day_is_a_question_and_nothing_is_kept(world, registry):
    outcome, _ = ask(world, registry, "the grant report is due next friday")
    assert outcome.status != "executed"
    assert not world.path.exists() or kept(world).all() == []


def test_one_off_reminders_and_tasks_stay_with_the_reminders(world, registry):
    for words in (
        "remind me to call mom tomorrow at 5pm",
        "add a task to finish the report by friday",
    ):
        outcome, row = ask(world, registry, words)
        assert ran(row, "reminders.create"), words
    with kept(world) as store:
        assert store.all() == []


def test_a_repeating_reminder_is_a_repeat_with_one_occurrence_and_its_reminder(world, registry):
    outcome, row = ask(world, registry, "remind me every friday at 5pm to submit the timesheet")
    assert outcome.status == "executed" and ran(row, "commitments.create")
    again, _ = ask(world, registry, "remind me every friday at 5pm to submit the timesheet")
    assert again.status == "executed"
    with kept(world) as store:
        series = store.series(outcome.execution.result["series_id"])
        assert [c.occurrence for c in store.occurrences(series.id)] == ["2026-11-06"]
        first = store.occurrences(series.id)[0]
        assert store.reminders.get(first.reminder_id).status == "open"


# ------------------------------------------------------------------ planning and booking
def test_a_plan_uses_real_free_time_and_books_only_after_a_yes(world, registry):
    world.calendar.events["busy"] = {
        "id": "busy",
        "etag": '"1"',
        "status": "confirmed",
        "summary": "Standup",
        "start": at(2, 9),
        "end": at(2, 12),
    }
    ask(world, registry, "add a commitment: grant proposal due wednesday at 5pm, 3 hours")
    planned, row = ask(world, registry, "plan my week")
    assert planned.status == "executed" and ran(row, "commitments.plan")
    proposals = planned.execution.result["proposals"]
    assert sum(_minutes(p) for p in proposals) == 180
    assert all(
        not (p["start"] < "2026-11-02T12:00" and p["end"] > "2026-11-02T09:00") for p in proposals
    )
    assert world.calendar.events.keys() == {"busy"}  # planning changed nothing

    declined, _ = ask(world, registry, "book the suggested blocks", answer=False)
    assert declined.status == "declined" and world.calendar.events.keys() == {"busy"}

    booked, row = ask(world, registry, "book the suggested blocks")
    assert booked.status == "executed" and ran(row, "commitments.book")
    assert row["verifier_score"] == 1.0
    made = [e for e in world.calendar.events if e != "busy"]
    assert len(made) == len(proposals)
    assert all(world.calendar.events[e]["transparency"] == "opaque" for e in made)
    [gate] = world.asked
    shown = " ".join(gate.writes)
    assert shown.count("Work on: grant proposal") == len(proposals), shown
    assert "for commitment 1" in shown

    twice, _ = ask(world, registry, "book the suggested blocks")
    assert twice.status != "executed"
    assert len([e for e in world.calendar.events if e != "busy"]) == len(proposals)


def test_the_calendar_changing_after_the_plan_refuses_the_booking(world, registry):
    ask(world, registry, "add a commitment: slides due tuesday at 5pm, 1 hour")
    planned, _ = ask(world, registry, "plan my week")
    first = planned.execution.result["proposals"][0]
    start = datetime.fromisoformat(first["start"])
    world.calendar.events["new"] = {
        "id": "new",
        "etag": '"1"',
        "status": "confirmed",
        "summary": "Interview",
        "start": at(start.day, start.hour, start.minute),
        "end": at(start.day, start.hour + 1, start.minute),
    }
    refused, _ = ask(world, registry, "book the suggested blocks")
    assert refused.status != "executed"
    assert world.calendar.events.keys() == {"new"}


def test_a_meeting_over_a_booked_block_is_a_conflict_with_a_move_through_the_gate(world, registry):
    ask(world, registry, "add a commitment: paper review due friday at 5pm, 2 hours")
    ask(world, registry, "plan my week")
    ask(world, registry, "book the suggested blocks")
    block = kept(world).blocks()[0]
    start = datetime.fromtimestamp(block.start)
    world.calendar.events["clash"] = {
        "id": "clash",
        "etag": '"1"',
        "status": "confirmed",
        "summary": "Board meeting",
        "start": at(start.day, start.hour, start.minute),
        "end": at(start.day, start.hour + 1, start.minute),
    }
    checked, _ = ask(world, registry, "check my work blocks")
    conflicts = checked.execution.result["conflicts"]
    assert len(conflicts) == 1 and conflicts[0]["event"] == block.event_id
    moved, row = ask(world, registry, "apply the rescheduling")
    assert moved.status == "executed" and ran(row, "commitments.book")
    event = world.calendar.events[block.event_id]
    assert event["start"]["dateTime"] != at(start.day, start.hour, start.minute)["dateTime"]
    after = kept(world).blocks()[0]
    assert after.event_id == block.event_id and after.start != block.start


def test_undoing_a_booking_deletes_the_event_and_the_next_plan_forgets_its_block(world, registry):
    from vesper.safety.undo import UndoJournal

    ask(world, registry, "add a commitment: budget due tuesday at 5pm, 1 hour")
    ask(world, registry, "plan my week")
    booked, _ = ask(world, registry, "book the suggested blocks")
    event_id = kept(world).blocks()[0].event_id
    with UndoJournal(world.tmp / "undo", trash=lambda p: None) as journal:
        journal.undo(booked.trace_id)
    assert world.calendar.events[event_id]["status"] == "cancelled"
    ask(world, registry, "plan my week")
    assert kept(world).blocks() == []


# ------------------------------------------------------------------ candidates from mail
def _triage(world, items):
    from vesper.core.enums import Outcome, ResolutionPath

    record = TraceRecord(
        entry_point="cli",
        raw_text="sort my email",
        resolution_path=ResolutionPath.TRIGGER,
        propensity=1.0,
        matched_capability="gmail.triage",
        executed="gmail.triage@1.1.0",
        outcome=Outcome.EXECUTED,
        output_text=json.dumps({"items": items}),
    )
    world.writer.submit(record)
    world.writer.flush()


def test_promises_in_mail_begin_as_candidates_and_become_work_only_when_accepted(world, registry):
    _triage(
        world,
        [
            {"item": 1, "action": "send Priya the revised slides", "due": "friday"},
            {"item": 2, "action": "review the budget"},
        ],
    )
    captured, row = ask(world, registry, "turn the action items into commitment candidates")
    assert captured.status == "executed" and ran(row, "commitments.capture")
    assert captured.execution.result["candidate_ids"] == [1, 2]
    listed, _ = ask(world, registry, "what are my commitments")
    assert listed.execution.result["count"] == 0
    again, _ = ask(world, registry, "turn the action items into commitment candidates")
    assert again.execution.result["candidate_ids"] == [] and again.execution.result["already"] == 2
    accepted, row = ask(world, registry, "accept candidate 1")
    assert accepted.status == "executed" and ran(row, "commitments.decide")
    with kept(world) as store:
        [work] = store.all()
        assert work.text == "send Priya the revised slides"
        assert datetime.fromtimestamp(work.due_at).date().isoformat() == "2026-11-06"


# ------------------------------------------------------------------ snoozes, alerts, forgetting
def test_snoozing_the_reminder_just_said_makes_it_due_again_and_said_again(world, registry):
    with ReminderStore(world.path) as store:
        number = store.add(
            "stretch", reminders.Due(datetime(2026, 11, 2, 7, 55), True), sensitivity="NORMAL"
        )
        store.conn.execute("UPDATE reminders SET created_at = ?", (NOW.timestamp() - 3600,))
        claimed = store.claim_due(NOW.timestamp(), day_hour=9, missed_within_s=3600)
        assert [r.id for r in claimed] == [number]
    snoozed, row = ask(world, registry, "snooze it for 10 minutes")
    assert snoozed.status == "executed" and ran(row, "reminders.snooze")
    with ReminderStore(world.path) as store:
        again = store.get(number)
        assert again.due.iso() == "2026-11-02T08:10" and again.alerted_at is None
        later = datetime(2026, 11, 2, 8, 11).timestamp()
        assert [r.id for r in store.claim_due(later, day_hour=9, missed_within_s=3600)] == [number]


def test_a_risk_is_said_once_and_a_personal_one_without_its_words(world, registry):
    ask(world, registry, "add a commitment: results due monday at 9am")
    ask(world, registry, "the report is due tuesday, after commitment 1, 20 hours")
    said = []
    alarm = alarms.CommitmentRiskAlarm(
        lambda: kept(world), [said.append], clock=lambda: datetime(2026, 11, 2, 10).timestamp()
    )
    first = alarm.check()
    kinds = {(r.commitment_id, r.kind) for r in first}
    assert kinds == {(1, "overdue"), (2, "prerequisite_late"), (2, "does_not_fit")}
    assert alarm.check() == []  # each risk once
    assert all(r.words is not None for r in first)
    assert alarms.read_commitment_alerts()["enabled"] is False  # off until the owner says


def test_forgetting_the_request_that_made_a_commitment_removes_it_and_its_reminder(world, registry):
    from vesper.safety import derived
    from vesper.safety.retention import forget

    made, _ = ask(world, registry, "remind me every day at 7am to take my pills")
    other, _ = ask(world, registry, "add a commitment: keep this due friday")
    with kept(world) as store:
        reminder = store.occurrences(made.execution.result["series_id"])[0].reminder_id
    report = forget(
        world.store.db_path,
        made.trace_id[:8],
        world.tmp / "backups",
        world.tmp / "runs",
        [],
        trash=lambda path: None,
        derived=derived.stores(),
    )
    assert report.derived.get("commitments, repeats, candidates and work blocks it kept")
    with kept(world) as store:
        assert [c.text for c in store.all()] == ["keep this"]
        assert store.reminders.get(reminder) is None


def _minutes(proposal):
    return int(
        (
            datetime.fromisoformat(proposal["end"]) - datetime.fromisoformat(proposal["start"])
        ).total_seconds()
        // 60
    )
