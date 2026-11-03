"""W07 realistic planning (core/dayplan.py): actual free time, focus preferences, effort and
deadline; prerequisites first; infeasible plans say why; conflicts propose a move."""

from datetime import datetime, timedelta

import pytest

from vesper.core import dayplan
from vesper.core.dayplan import Booked, Preferences, Work, plan, preferences, time_range

MON = datetime(2026, 11, 2, 8, 0)  # Monday 08:00
FRI = datetime(2026, 11, 6)
PREFS = Preferences(focus=(9 * 60, 12 * 60))


def d(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 11, day, hour, minute)


def within_free_time(result, busy, prefs=PREFS):
    for p in result.proposals:
        assert p.start.weekday() in prefs.workdays
        assert prefs.work[0] <= p.start.hour * 60 + p.start.minute
        assert p.end.hour * 60 + p.end.minute <= prefs.work[1]
        assert not any(s < p.end and p.start < e for s, e in busy), p
        assert prefs.min_block <= (p.end - p.start).total_seconds() / 60 <= prefs.max_block
    spans = sorted((p.start, p.end) for p in result.proposals)
    assert all(a[1] <= b[0] for a, b in zip(spans, spans[1:], strict=False))


def test_the_roadmaps_report_waits_on_results_and_is_planned_after_them():
    results = Work(1, "results", d(5, 17), True, 180)
    report = Work(2, "experiment report", FRI, False, 120, needs=(1,))
    busy = [(d(2, 9), d(2, 12)), (d(3, 9), d(3, 10))]
    result = plan(MON, [report, results], busy, [], PREFS)
    within_free_time(result, busy)
    first = [p for p in result.proposals if p.commitment_id == 1]
    second = [p for p in result.proposals if p.commitment_id == 2]
    assert sum((p.end - p.start).seconds for p in first) == 180 * 60
    assert sum((p.end - p.start).seconds for p in second) == 120 * 60
    assert min(p.start for p in second) >= max(p.end for p in first)
    assert result.outcomes[2].state == "fits" and result.outcomes[1].state == "fits"


def test_work_after_a_prerequisite_with_no_time_is_tentative_and_says_why():
    results = Work(1, "results", None, False, None)
    report = Work(2, "report", FRI, False, 120, needs=(1,))
    result = plan(MON, [results, report], [], [], PREFS)
    assert result.outcomes[1].state == "not_planned" and "no effort" in result.outcomes[1].reason
    assert result.outcomes[2].state == "tentative"
    assert all(p.tentative == "after commitment 1 is done" for p in result.proposals)


def test_blocks_go_into_focus_hours_first():
    result = plan(MON, [Work(1, "paper", FRI, False, 180)], [], [], PREFS)
    assert all(p.focus for p in result.proposals)
    assert result.proposals[0].start == d(2, 9) and result.proposals[0].end == d(2, 11)


def test_an_infeasible_plan_says_how_much_is_missing_and_how_much_was_free():
    busy = [(d(2, 9), d(2, 17, 30))]
    result = plan(d(2, 8), [Work(1, "grant", d(2, 18), True, 120)], busy, [], PREFS)
    outcome = result.outcomes[1]
    assert outcome.state == "partly" and outcome.planned == 30
    assert "needs 2 h more and only 30 min is free before Mon 02 Nov 18:00" in outcome.reason
    assert {"kind": "does_not_fit", "commitment": 1} in result.risks


def test_nothing_free_at_all_cannot_fit():
    busy = [(d(2, 8), d(2, 18))]
    result = plan(d(2, 8), [Work(1, "grant", d(2, 18), True, 60)], busy, [], PREFS)
    assert result.outcomes[1].state == "cannot_fit" and result.proposals == []


def test_waiting_no_effort_no_deadline_and_overdue_are_said_not_planned():
    work = [
        Work(1, "dataset", FRI, False, 60, waiting=True),
        Work(2, "taxes", FRI, False, None),
        Work(3, "reading", None, False, 60),
        Work(4, "late", d(1, 12), True, 60),
    ]
    result = plan(MON, work, [], [], PREFS)
    assert result.proposals == []
    assert "waits on someone" in result.outcomes[1].reason
    assert "no effort" in result.outcomes[2].reason
    assert "no deadline" in result.outcomes[3].reason
    assert result.outcomes[4].state == "overdue"


def test_weekends_and_hours_outside_work_are_never_planned():
    sat = datetime(2026, 11, 7, 8, 0)
    result = plan(sat, [Work(1, "draft", d(9, 18), True, 90)], [], [], PREFS)
    assert all(p.start.date() == d(9, 9).date() for p in result.proposals)


def test_a_booked_block_counts_toward_its_effort():
    booked = [Booked(1, "e1", d(3, 14), d(3, 16))]
    result = plan(MON, [Work(1, "report", FRI, False, 180)], [], booked, PREFS)
    assert result.outcomes[1].booked == 120
    assert sum((p.end - p.start).seconds for p in result.proposals) == 60 * 60
    assert not any(p.start < d(3, 16) and d(3, 14) < p.end for p in result.proposals)


def test_a_booked_block_an_event_now_overlaps_is_a_conflict_with_a_move_proposed():
    booked = [Booked(1, "e1", d(3, 14), d(3, 16))]
    busy = [(d(3, 15), d(3, 16))]  # a meeting arrived on top of the block
    result = plan(MON, [Work(1, "report", FRI, False, 120)], busy, booked, PREFS)
    (conflict,) = result.conflicts
    assert conflict["event"] == "e1" and conflict["proposal"] == 1
    move = result.proposals[0]
    assert move.operation == "move" and move.event_id == "e1"
    assert (move.end - move.start) == timedelta(hours=2)
    assert not any(s < move.end and move.start < e for s, e in busy)


def test_no_conflict_when_nothing_overlaps():
    booked = [Booked(1, "e1", d(3, 14), d(3, 16))]
    result = plan(MON, [Work(1, "report", FRI, False, 120)], [(d(3, 9), d(3, 10))], booked, PREFS)
    assert result.conflicts == [] and result.proposals == []


def test_a_prerequisite_due_after_the_work_is_a_risk():
    work = [Work(1, "results", d(9, 17), True, 60), Work(2, "report", FRI, False, 60, needs=(1,))]
    result = plan(MON, work, [], [], PREFS)
    assert {"kind": "prerequisite_due_after", "commitment": 2, "because": [1]} in result.risks


def test_earlier_deadlines_get_the_earlier_time():
    work = [Work(1, "later", d(6, 18), True, 120), Work(2, "sooner", d(2, 18), True, 120)]
    result = plan(MON, work, [], [], PREFS)
    sooner = min(p.start for p in result.proposals if p.commitment_id == 2)
    later = min(p.start for p in result.proposals if p.commitment_id == 1)
    assert sooner < later


@pytest.mark.parametrize(
    ("words", "minutes"),
    [
        ("Work 9am-6pm", (540, 1080)),
        ("09:00-17:30", (540, 1050)),
        ("1-3pm", (780, 900)),
        ("9-5pm", (540, 1020)),
        ("9am to 12pm", (540, 720)),
        ("9-12pm", (540, 720)),
        ("9-5", None),
        ("whenever", None),
    ],
)
def test_a_range_of_the_day_is_read_by_rule_and_never_guessed(words, minutes):
    assert time_range(words) == minutes


def test_preferences_come_from_keyed_facts_and_an_unreadable_one_is_said():
    prefs = preferences(
        {
            "planning.work_hours": "I work 10am-7pm",
            "planning.focus_hours": "focus 10am-1pm",
            "planning.workdays": "mon, tue, thu",
            "planning.max_block": "90 min",
            "planning.min_block": "whenever",
        }
    )
    assert prefs.work == (600, 1140) and prefs.focus == (600, 780)
    assert prefs.workdays == frozenset({0, 1, 3}) and prefs.max_block == 90
    assert prefs.min_block == 30 and "planning.min_block was not read" in prefs.notes[0]


def test_focus_hours_outside_working_hours_are_not_used():
    prefs = preferences({"planning.work_hours": "9am-5pm", "planning.focus_hours": "6pm-8pm"})
    assert prefs.focus is None and "outside the working hours" in prefs.notes[0]


def test_working_minutes_is_an_upper_bound_with_no_calendar():
    assert dayplan.working_minutes(d(2, 8), d(3, 12), Preferences()) == 9 * 60 + 3 * 60
