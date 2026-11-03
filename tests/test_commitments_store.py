"""W07's commitment store (memory/commitments.py): prerequisites, waiting, linked reminders with
explicit consequences, repeats that never duplicate, candidates that are not obligations."""

from datetime import date

import pytest

from vesper.core.recurrence import instant, read_rule, zone_named
from vesper.memory.commitments import CommitmentError, CommitmentStore

NY = "America/New_York"


@pytest.fixture
def store(tmp_path):
    with CommitmentStore(tmp_path / "reminders.sqlite") as kept:
        yield kept


def at(day: date, hm: str = "12:00") -> float:
    return instant(day, hm, zone_named(NY)).at


def test_finishing_a_prerequisite_unblocks_only_the_work_waiting_on_it_alone(store):
    results = store.add("results", sensitivity="NORMAL")
    data = store.add("clean the data", sensitivity="NORMAL")
    report = store.add("write the report", sensitivity="NORMAL", needs=[results.id, data.id])
    slides = store.add("slides", sensitivity="NORMAL", needs=[results.id])
    other = store.add("book flights", sensitivity="NORMAL")
    assert [c.id for c in store.blocked_by(report.id)] == [results.id, data.id]

    done, after = store.complete(results.id, evidence={"kind": "owner_said"})
    assert done.status == "done" and done.evidence == {"kind": "owner_said"}
    assert after.unblocked == [slides.id]
    assert after.still_blocked == [report.id]
    assert store.blocked_by(report.id)[0].id == data.id
    assert store.get(other.id).status == "open" and not store.blocked_by(other.id)


def test_cancelling_a_prerequisite_never_unblocks_and_says_who_waits_on_it(store):
    results = store.add("results", sensitivity="NORMAL")
    report = store.add("report", sensitivity="NORMAL", needs=[results.id])
    _, after = store.cancel(results.id, evidence={"kind": "owner_said"})
    assert after.orphaned == [report.id] and after.unblocked == []
    assert [c.id for c in store.blocked_by(report.id)] == [results.id]


def test_a_circle_of_prerequisites_is_refused_and_nothing_is_linked(store):
    a = store.add("a", sensitivity="NORMAL")
    b = store.add("b", sensitivity="NORMAL", needs=[a.id])
    c = store.add("c", sensitivity="NORMAL", needs=[b.id])
    with pytest.raises(CommitmentError, match="circle"):
        store.add_dependency(a.id, c.id)
    assert store.get(a.id).needs == ()
    with pytest.raises(CommitmentError, match="itself"):
        store.add_dependency(a.id, a.id)


def test_closing_a_linked_reminder_has_a_stated_consequence_and_finishes_nothing(store):
    report = store.add("experiment report", sensitivity="NORMAL")
    reminder = store.link_reminder(report.id, at(date(2026, 11, 6)), True)
    store.reminders.set_status(reminder, "done")
    said = store.reminder_closed(reminder, "done")
    assert said["effect"] == "kept_open" and "does not finish it" in said["said"]
    assert store.get(report.id).status == "open"
    assert store.get(report.id).reminder_id == reminder

    second = store.add("budget", sensitivity="NORMAL")
    other = store.link_reminder(second.id, at(date(2026, 11, 7)), False)
    store.reminders.set_status(other, "cancelled")
    said = store.reminder_closed(other, "cancelled")
    assert said["effect"] == "unlinked" and store.get(second.id).reminder_id is None
    assert store.get(second.id).status == "open"
    kinds = [h["kind"] for h in store.history(report.id)]
    assert kinds == ["created", "reminder_linked", "reminder_done"]


def test_finishing_a_commitment_closes_its_open_reminder_and_says_so(store):
    report = store.add("report", sensitivity="NORMAL")
    reminder = store.link_reminder(report.id, at(date(2026, 11, 6)), True)
    _, after = store.complete(report.id, evidence={"kind": "owner_said"})
    assert after.reminder == {"id": reminder, "status": "done"}
    assert store.reminders.get(reminder).status == "done"
    with pytest.raises(CommitmentError, match="done already"):
        store.complete(report.id, evidence={"kind": "owner_said"})


def test_a_second_reminder_for_one_commitment_is_refused(store):
    report = store.add("report", sensitivity="NORMAL")
    store.link_reminder(report.id, at(date(2026, 11, 6)), True)
    with pytest.raises(CommitmentError, match="has reminder"):
        store.link_reminder(report.id, at(date(2026, 11, 7)), True)


def test_waiting_on_a_person_ends_only_on_the_owners_word(store):
    data = store.add(
        "dataset", sensitivity="HIGH", waiting_on="Rahul", waiting_address="rahul@example.com"
    )
    assert data.status == "waiting" and data.waiting_since is not None
    ended = store.end_waiting(data.id, evidence={"kind": "owner_said"})
    assert ended.status == "open"
    with pytest.raises(CommitmentError, match="not waiting"):
        store.end_waiting(data.id, evidence={"kind": "owner_said"})


def test_a_repeat_keeps_one_open_occurrence_however_often_it_is_asked(store, tmp_path):
    rule = read_rule("timesheet every friday at 5pm", zone=NY)
    now = at(date(2026, 11, 3))  # a Tuesday
    series, first, _ = store.add_series(
        "submit the timesheet",
        rule,
        sensitivity="NORMAL",
        starts=date(2026, 11, 3),
        remind=True,
        now=now,
    )
    assert first.occurrence == "2026-11-06" and first.reminder_id is not None
    for _ in range(3):
        assert store.materialize(series.id, now).next_occurrence is None
    with CommitmentStore(tmp_path / "reminders.sqlite") as another:  # a second process
        assert another.materialize(series.id, now).next_occurrence is None
    assert [c.occurrence for c in store.occurrences(series.id)] == ["2026-11-06"]

    _, after = store.complete(first.id, evidence={"kind": "owner_said"}, now=now)
    nxt = store.get(after.next_occurrence)
    assert nxt.occurrence == "2026-11-13" and nxt.reminder_id not in (None, first.reminder_id)
    assert store.reminders.get(first.reminder_id).status == "done"


def test_occurrences_missed_while_away_are_counted_not_stacked(store):
    rule = read_rule("stretch every day at 8am", zone=NY)
    start = at(date(2026, 6, 1), "07:00")
    series, first, _ = store.add_series(
        "stretch", rule, sensitivity="NORMAL", starts=date(2026, 6, 1), now=start
    )
    later = at(date(2026, 6, 11), "10:00")
    _, after = store.complete(first.id, evidence={"kind": "owner_said"}, now=later)
    assert after.missed == 10  # 2nd to 11th June (8:00 had passed at 10:00 on the 11th)
    assert store.get(after.next_occurrence).occurrence == "2026-06-12"
    assert len(store.occurrences(series.id)) == 2


def test_skipping_an_occurrence_records_the_exception_and_moves_on(store):
    rule = read_rule("review every monday", zone=NY)
    now = at(date(2026, 11, 2), "08:00")
    series, first, _ = store.add_series(
        "weekly review", rule, sensitivity="NORMAL", starts=date(2026, 11, 2), now=now
    )
    _, after = store.cancel(first.id, evidence={"kind": "skipped"}, now=now)
    assert store.series(series.id).skipped == ("2026-11-02",)
    assert store.get(after.next_occurrence).occurrence == "2026-11-09"


def test_a_repeat_that_ends_stops_making_occurrences(store):
    rule = read_rule("standup every day at 9am", zone=NY)
    now = at(date(2026, 11, 2), "08:00")
    series, first, _ = store.add_series(
        "standup",
        rule,
        sensitivity="NORMAL",
        starts=date(2026, 11, 2),
        until=date(2026, 11, 2),
        now=now,
    )
    _, after = store.complete(first.id, evidence={"kind": "owner_said"}, now=now)
    assert after.series_ended and after.next_occurrence is None
    assert not store.series(series.id).active


def test_candidates_are_not_obligations_until_accepted(store):
    made, already = store.add_candidates(
        [
            {"text": "send the slides", "ref": "t1#1", "sensitivity": "NORMAL"},
            {"text": "review the budget", "ref": "t1#2", "sensitivity": "NORMAL"},
        ],
        source="mail",
        source_trace_id="trace-capture",
    )
    again, repeated = store.add_candidates(
        [{"text": "send the slides", "ref": "t1#1", "sensitivity": "NORMAL"}], source="mail"
    )
    assert len(made) == 2 and already == 0 and again == [] and repeated == 1
    assert store.all() == []
    candidate, number = store.decide_candidate(made[0].id, True, source_trace_id="trace-accept")
    assert candidate.status == "accepted" and store.get(number).text == "send the slides"
    rejected, none = store.decide_candidate(made[1].id, False)
    assert rejected.status == "rejected" and none is None
    assert [c.text for c in store.all()] == ["send the slides"]
    with pytest.raises(CommitmentError, match="accepted already"):
        store.decide_candidate(made[0].id, False)


def test_forgetting_a_request_takes_what_it_made_and_leaves_the_rest(store):
    kept = store.add("keep me", sensitivity="NORMAL", source_trace_id="other")
    gone = store.add("forget me", sensitivity="NORMAL", source_trace_id="forgotten")
    reminder = store.link_reminder(gone.id, at(date(2026, 11, 6)), True)
    store.add_dependency(kept.id, gone.id)
    store.add_block(gone.id, "event-1", 1.0, 2.0, source_trace_id="forgotten")
    assert store.remove_traces(["forgotten"]) >= 1
    assert store.get(gone.id) is None and store.reminders.get(reminder) is None
    assert store.get(kept.id).needs == () and store.blocks() == []
    later = store.add("new", sensitivity="NORMAL")
    assert later.id > gone.id  # numbers are never reused


def test_an_update_changes_only_the_named_fields_and_checks_them(store):
    report = store.add("report", sensitivity="NORMAL")
    changed = store.update(report.id, priority="high", effort_minutes=120)
    assert changed.priority == "high" and changed.effort_minutes == 120
    with pytest.raises(CommitmentError, match="priority"):
        store.update(report.id, priority="huge")
    with pytest.raises(ValueError, match="not a commitment field"):
        store.update(report.id, text="other words")


def test_the_store_shares_the_reminders_file_and_leaves_its_table_alone(tmp_path):
    from vesper.memory.reminders import ReminderStore

    path = tmp_path / "reminders.sqlite"
    with ReminderStore(path) as reminders:
        number = reminders.add("old reminder", None, sensitivity="NORMAL")
    with CommitmentStore(path) as store:
        assert store.reminders.get(number).text == "old reminder"
    with ReminderStore(path) as reminders:
        assert [r.id for r in reminders.all()] == [number]
