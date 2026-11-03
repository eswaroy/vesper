"""W07 repeats and the clock (core/recurrence.py): rules read from words, never guessed;
deadlines are instants, repeats keep wall time; daylight saving is never silently an hour off."""

from datetime import UTC, date, datetime

import pytest

from vesper.core import recurrence as rec
from vesper.core.recurrence import Rule, RuleError, instant, next_after, read_rule, zone_named

NEW_YORK = "America/New_York"


@pytest.mark.parametrize(
    ("words", "said"),
    [
        ("every day", "every day"),
        ("daily at 7am", "every day at 07:00"),
        ("every weekday at 9:30am", "every weekday at 09:30"),
        ("every monday", "every Monday"),
        ("every monday and thursday at 5pm", "every Monday and Thursday at 17:00"),
        ("every other friday", "every 2 weeks on Friday"),
        ("every 2 weeks on tuesday", "every 2 weeks on Tuesday"),
        ("every week on friday at 17:00", "every Friday at 17:00"),
        ("every month on the 15th", "every month on the 15th"),
        ("on the 1st of every month", "every month on the 1st"),
        ("every 3 days", "every 3 days"),
        ("weekly on mondays", "every Monday"),
    ],
)
def test_a_repeat_is_read_from_the_words(words, said):
    assert read_rule(f"submit the timesheet {words}").said() == said


@pytest.mark.parametrize(
    ("words", "asked"),
    [
        ("every week", "which day"),
        ("monthly", "which day"),
        ("every year", "which day"),
        ("every monday at 9", "am or pm"),
        ("sometimes", "how it repeats"),
    ],
)
def test_a_repeat_vesper_would_have_to_guess_is_a_question(words, asked):
    with pytest.raises(RuleError, match=asked):
        read_rule(f"water the plants {words}")


def test_a_late_day_of_the_month_is_kept_and_its_missing_months_said():
    rule = read_rule("pay rent every month on the 31st")
    assert rule.monthday == 31 and "no occurrence" in rule.notes[0]
    days = rec.dates(rule, date(2026, 1, 1), limit=3)
    assert days == [date(2026, 1, 31), date(2026, 3, 31), date(2026, 5, 31)]


def test_the_rule_round_trips_through_its_stored_form():
    rule = read_rule("standup every weekday at 9:30am", zone=NEW_YORK)
    assert Rule.from_json(rule.as_json()) == rule


def test_a_wall_time_that_does_not_exist_moves_on_by_the_gap_and_says_so():
    zone = zone_named(NEW_YORK)  # 2026-03-08 02:00 -> 03:00
    found = instant(date(2026, 3, 8), "02:30", zone)
    assert datetime.fromtimestamp(found.at, UTC).astimezone(zone).strftime("%H:%M") == "03:30"
    assert "does not exist" in found.note


def test_a_wall_time_that_happens_twice_is_the_first_and_says_so():
    zone = zone_named(NEW_YORK)  # 2026-11-01 02:00 -> 01:00
    found = instant(date(2026, 11, 1), "01:30", zone)
    assert datetime.fromtimestamp(found.at, UTC).utcoffset() is not None
    assert datetime.fromtimestamp(found.at, UTC).strftime("%H:%M") == "05:30"  # EDT, -4
    assert "happens twice" in found.note


def test_a_repeat_keeps_its_wall_time_across_a_daylight_saving_change():
    rule = read_rule("standup every day at 9am", zone=NEW_YORK)
    zone = zone_named(NEW_YORK)
    before = instant(date(2026, 3, 7), rule.at, zone).at
    after = instant(date(2026, 3, 9), rule.at, zone).at
    assert rec.wall(before, zone).strftime("%H:%M") == rec.wall(after, zone).strftime("%H:%M")
    assert after - before == 2 * 86400 - 3600  # the clocks went forward between them


def test_the_next_occurrence_counts_missed_ones_instead_of_stacking_them():
    rule = read_rule("stretch every day at 8am", zone=NEW_YORK)
    zone = zone_named(NEW_YORK)
    now = instant(date(2026, 6, 11), "10:00", zone).at  # ten days after the last one closed
    day, missed = next_after(rule, date(2026, 6, 1), date(2026, 6, 1), now)
    assert day == date(2026, 6, 12) and missed == 10


def test_skipped_days_and_the_end_date_are_respected():
    rule = read_rule("review every monday", zone=NEW_YORK)
    days = rec.dates(
        rule, date(2026, 11, 2), skip=frozenset({"2026-11-09"}), until=date(2026, 11, 30)
    )
    assert days == [date(2026, 11, 2), date(2026, 11, 16), date(2026, 11, 23), date(2026, 11, 30)]


def test_an_unknown_zone_is_refused_not_read_as_local():
    with pytest.raises(RuleError, match="not a time zone"):
        zone_named("Mars/Olympus_Mons")
