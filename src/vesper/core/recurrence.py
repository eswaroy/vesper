"""Repeating commitments and the clock they keep (W07, documents/commitments.md).

**A rule is read from the words, never guessed** (``read_rule``): "every day", "every weekday",
"every monday", "every monday and thursday", "every other friday", "every 2 weeks on tuesday",
"every week on friday", "every month on the 15th", "every 3 days", "daily", "weekly on monday".
A time, when said, must be one the reminders' rules read ("at 9am", "at 17:30"); "at 9" with no
am or pm, a week with no day ("every week") and a month with no date ("monthly") are
questions. A date past the 28th is kept, and a month without it is skipped (said).

**Two kinds of time** (decided 2026-11-03, the owner's delegation; recorded in the handover):

- A deadline is an **instant**: "due friday at 5pm" set in Kolkata stays that moment when the
  owner travels; it is shown in the zone the machine is in now, with the zone it was set in
  when the two differ.
- A repeating commitment keeps **wall-clock time** in its zone: "every monday at 9am" is 9:00
  wherever the series' zone is. ``local`` (the default) follows the machine, so a habit moves
  with the owner; a named zone (``Europe/London``) stays there.

**Daylight saving** (``instant``): a wall time that does not exist (clocks go forward) is moved
on by the gap and said; a wall time that happens twice (clocks go back) is the first of the two,
and said. Never silently an hour off.
"""

import json
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, tzinfo
from typing import Any

from vesper.memory.reminders import WEEKDAYS

MAX_INTERVAL = 52
_DAY = "|".join(WEEKDAYS)
_NUMBER = {"other": 2, "second": 2, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
           "seven": 7, "ten": 10, "fourteen": 14}  # fmt: skip
_COUNT = r"(?P<n>\d{1,2}|other|second|two|three|four|five|six|seven|ten|fourteen)"
_DAYS_LIST = rf"(?P<days>(?:{_DAY})s?(?:\s*(?:,|and|&)\s*(?:{_DAY})s?)*)"
_MONTHDAY = r"(?:the\s+)?(?P<md>\d{1,2})(?:st|nd|rd|th)?"
_FORMS = (
    # "daily" only as the repeat itself, never an adjective: "set a daily reminder", "stretch
    # daily", "daily at 7am"; "read the daily news" is not a repeat.
    (
        "daily",
        re.compile(
            r"\b(?:every\s+day|each\s+day|every\s+single\s+day|daily(?=\s*(?:$|[,.;!]"
            r"|at\b|reminders?\b|to\b|about\b|that\b|from\b|starting\b|until\b)))",
            re.I,
        ),
    ),  # fmt: skip
    ("weekdays", re.compile(r"\b(?:every\s+weekday|each\s+weekday|on\s+weekdays)\b", re.I)),
    ("every_n_days", re.compile(rf"\bevery\s+{_COUNT}\s+days\b", re.I)),
    ("every_n_weeks", re.compile(rf"\bevery\s+{_COUNT}\s+weeks?\s+on\s+{_DAYS_LIST}\b", re.I)),
    ("other_day", re.compile(rf"\bevery\s+{_COUNT}\s+{_DAYS_LIST}\b", re.I)),
    (
        "weekly_on",
        re.compile(rf"\b(?:every\s+week|weekly|each\s+week)\s+on\s+{_DAYS_LIST}\b", re.I),
    ),  # fmt: skip
    ("on_days", re.compile(rf"\b(?:every|each)\s+{_DAYS_LIST}\b", re.I)),
    (
        "monthly_on",
        re.compile(rf"\b(?:every\s+month|monthly|each\s+month)\s+on\s+{_MONTHDAY}\b", re.I),
    ),  # fmt: skip
    ("on_monthday", re.compile(rf"\bon\s+{_MONTHDAY}\s+of\s+(?:every|each)\s+month\b", re.I)),
)
_VAGUE = re.compile(r"\b(?:every\s+week|weekly|each\s+week|every\s+month|monthly|each\s+month|"
                    r"every\s+year|yearly|annually|every\s+other\s+week)\b", re.I)  # fmt: skip
TIME = re.compile(
    r"\b(?:at\s+)?(?:\d{1,2}(?:[:.]\d{2})?\s*(?:a\.?m\.?|p\.?m\.?)|\d{1,2}:\d{2}"
    r"|noon|midday|midnight)(?![\w])|\bat\s+\d{1,2}\b(?!\s*(?::|\d))",
    re.I,
)


class RuleError(ValueError):
    """The words say a repeat vesper will not guess: the message is the question to ask."""


@dataclass(frozen=True, slots=True)
class Rule:
    """A repeat, as stored: frequency, interval, weekdays (0 = Monday) or day of the month, an
    optional wall time ("09:00"), and the zone it keeps (``local`` or an IANA name)."""

    freq: str  # daily | weekly | monthly
    interval: int = 1
    weekdays: tuple[int, ...] = ()
    monthday: int | None = None
    at: str | None = None  # "HH:MM", or None for a day with no time
    zone: str = "local"
    notes: tuple[str, ...] = field(default=(), compare=False)

    def as_json(self) -> str:
        return json.dumps({"freq": self.freq, "interval": self.interval,
                           "weekdays": list(self.weekdays), "monthday": self.monthday,
                           "at": self.at, "zone": self.zone}, sort_keys=True)  # fmt: skip

    @classmethod
    def from_json(cls, text: str) -> "Rule":
        data = json.loads(text)
        return cls(str(data["freq"]), int(data.get("interval") or 1),
                   tuple(int(d) for d in data.get("weekdays") or ()), data.get("monthday"),
                   data.get("at"), str(data.get("zone") or "local"))  # fmt: skip

    def said(self) -> str:
        """The rule in words, as the owner reads it back."""
        every = "every" if self.interval == 1 else f"every {self.interval}"
        if self.freq == "daily":
            words = "every day" if self.interval == 1 else f"every {self.interval} days"
        elif self.freq == "weekly":
            names = [WEEKDAYS[d].capitalize() for d in self.weekdays]
            if list(self.weekdays) == [0, 1, 2, 3, 4] and self.interval == 1:
                words = "every weekday"
            else:
                weeks = "" if self.interval == 1 else " weeks on"
                words = f"{every}{weeks} " + " and ".join(names)
        else:
            months = "month" if self.interval == 1 else f"{self.interval} months"
            words = f"every {months} on the {_ordinal(int(self.monthday or 1))}"
        at = f" at {self.at}" if self.at else ""
        zone = "" if self.zone == "local" else f" ({self.zone} time)"
        return words + at + zone


def _ordinal(number: int) -> str:
    suffix = "th" if 10 <= number % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(number % 10,
                                                                                  "th")  # fmt: skip
    return f"{number}{suffix}"


def _weekdays(text: str) -> tuple[int, ...]:
    found = re.findall(_DAY, text.lower())
    return tuple(sorted({WEEKDAYS.index(day) for day in found}))


def _count(word: str) -> int:
    return int(word) if word.isdigit() else _NUMBER[word.lower()]


def rule_span(text: str, *, vague: bool = True) -> tuple[int, int] | None:
    """Where the words say a repeat, or None: what the request's grammar takes out."""
    for _, pattern in _FORMS:
        match = pattern.search(text)
        if match:
            return match.span()
    match = _VAGUE.search(text) if vague else None
    return match.span() if match else None


def read_rule(text: str, *, zone: str = "local") -> Rule:
    """The repeat the words state, or ``RuleError`` with the question to ask."""
    for form, pattern in _FORMS:
        match = pattern.search(text)
        if match is None:
            continue
        groups = match.groupdict()
        notes: list[str] = []
        if form == "daily":
            rule = Rule("daily")
        elif form == "weekdays":
            rule = Rule("weekly", weekdays=(0, 1, 2, 3, 4))
        elif form == "every_n_days":
            rule = Rule("daily", interval=_count(groups["n"]))
        elif form in ("every_n_weeks", "other_day"):
            rule = Rule("weekly", interval=_count(groups["n"]), weekdays=_weekdays(groups["days"]))
        elif form in ("weekly_on", "on_days"):
            rule = Rule("weekly", weekdays=_weekdays(groups["days"]))
        else:
            day = int(groups["md"])
            if not 1 <= day <= 31:
                raise RuleError(f"the {groups['md']} is not a day of a month")
            if day > 28:
                notes.append(f"a month without a {_ordinal(day)} has no occurrence")
            rule = Rule("monthly", monthday=day)
        if not 1 <= rule.interval <= MAX_INTERVAL:
            raise RuleError(f"a repeat here is at most every {MAX_INTERVAL} days or weeks")
        at = _time(text)
        return Rule(rule.freq, rule.interval, rule.weekdays, rule.monthday, at, zone, tuple(notes))
    if _VAGUE.search(text):
        raise RuleError('say which day it repeats on: "every week on friday", "every month on '
                        'the 1st"; a yearly repeat is not kept here')  # fmt: skip
    raise RuleError('say how it repeats: "every day", "every monday", "every month on the 1st"')


def _time(text: str) -> str | None:
    """The wall time said with the repeat, by the reminders' rules; a time they would not set
    ("at 9") is a question."""
    from vesper.memory.reminders import read_due

    match = TIME.search(text)
    if match is None:
        return None
    # A fixed afternoon keeps "a time alone that has passed today" from moving it a day.
    reading = read_due(match.group(0), datetime(2000, 1, 3, 0, 1))
    if reading.due is None or not reading.due.has_time:
        raise RuleError("; ".join(reading.notes) or f'"{match.group(0)}" is not a time')
    return f"{reading.due.at:%H:%M}"


# ------------------------------------------------------------------ zones and instants
def zone_named(name: str) -> tzinfo:
    """``local`` is the machine's own zone (Windows' rules); anything else an IANA name."""
    if not name or name == "local":
        from dateutil import tz

        local = tz.tzlocal()
        if local is None:  # pragma: no cover - Windows always reports a zone
            raise RuleError("this machine reports no time zone")
        return local
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise RuleError(f"{name!r} is not a time zone vesper knows (like Europe/London)") from None


@dataclass(frozen=True, slots=True)
class Instant:
    at: float  # epoch seconds
    note: str = ""  # a wall time moved or chosen across a daylight-saving change


def instant(day: date, at: str | None, zone: tzinfo) -> Instant:
    """The moment a wall time on a day is in ``zone``; a day with no time is its start."""
    from dateutil import tz

    hours, minutes = (int(part) for part in (at or "00:00").split(":"))
    wall = datetime.combine(day, time(hours, minutes)).replace(tzinfo=zone)
    if not tz.datetime_exists(wall):
        moved = tz.resolve_imaginary(wall)
        return Instant(moved.timestamp(), f"{day:%a %d %b} {at} does not exist (the clocks go "
                                          f"forward): it is {moved:%H:%M} instead")  # fmt: skip
    if tz.datetime_ambiguous(wall):
        first = tz.enfold(wall, fold=0)
        return Instant(first.timestamp(), f"{day:%a %d %b} {at} happens twice (the clocks go "
                                          "back): the first one")  # fmt: skip
    return Instant(wall.timestamp())


def wall(at: float, zone: tzinfo) -> datetime:
    """An instant as the wall clock in ``zone`` shows it (naive)."""
    return datetime.fromtimestamp(at, UTC).astimezone(zone).replace(tzinfo=None)


# ------------------------------------------------------------------ occurrences
def dates(rule: Rule, start: date, after: date | None = None, *, limit: int = 400,
          skip: frozenset[str] = frozenset(), until: date | None = None) -> list[date]:  # fmt: skip
    """The rule's days from ``start`` (inclusive), after ``after`` when given, without the
    skipped ones, at most ``limit`` and never past ``until``."""
    from dateutil import rrule as rr

    freq = {"daily": rr.DAILY, "weekly": rr.WEEKLY, "monthly": rr.MONTHLY}[rule.freq]
    kwargs: dict[str, Any] = {"dtstart": datetime.combine(start, time()),
                              "interval": rule.interval}  # fmt: skip
    if rule.weekdays:
        kwargs["byweekday"] = [rr.weekday(d) for d in rule.weekdays]
    if rule.monthday:
        kwargs["bymonthday"] = rule.monthday
    if until is not None:
        kwargs["until"] = datetime.combine(until, time())
    found: list[date] = []
    for moment in rr.rrule(freq, **kwargs):
        day = moment.date()
        if (after is not None and day <= after) or day.isoformat() in skip:
            continue
        found.append(day)
        if len(found) >= limit:
            break
    return found


def next_after(rule: Rule, start: date, after: date | None, now: float, *,
               skip: frozenset[str] = frozenset(), until: date | None = None,
               grace_s: float = 0.0) -> tuple[date | None, int]:  # fmt: skip
    """The next occurrence not yet past (``now - grace_s``), and how many were missed before it.

    "Missed" occurrences fell between the last one closed and now: they are counted and said,
    never stacked up as overdue copies (a daily habit away ten days is one occurrence, today's).
    """
    zone = zone_named(rule.zone)
    missed = 0
    for day in dates(rule, start, after, skip=skip, until=until):
        if rule.at is not None:
            due = instant(day, rule.at, zone).at
            passed = due < now - grace_s
        else:
            passed = day < wall(now, zone).date()
        if not passed:
            return day, missed
        missed += 1
    return None, missed
