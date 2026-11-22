"""Reminders and tasks: a plain list the owner keeps by asking (2026-10-09, the owner's request).

**Written only on an explicit ask** ("remind me to ...", "add a task: ...", "add ... to my to-do
list"; ``core/parameters.reminder_in_request``), the words and the due time read **by rules,
never a model**. Shaped like the facts memory (``memory/facts.py``): its own small store,
``data/reminders/reminders.sqlite``, encrypted with the trace store's key whenever the trace
store is; a reminder's id is in the result of the request that made it, so ``vesper forget`` and
``vesper purge`` of that request remove it (``safety/retention.py``).

**Never a guess about time** (``read_due``). Read: "today", "tonight", "tomorrow", "the day after
tomorrow", a weekday ("on friday", "by friday": the next one, today when today is that day), a
date written with its month ("12 october", "october 12th", "2026-10-12"), "in 20 minutes", "in 2
hours", "in 3 days", "in a week", a time with am or pm ("at 5pm", "5:30 pm"), a 24-hour time
("17:00", "09:30"), "noon". **Not read, and said**: a time with no am or pm ("at 5"), "next
friday" (this coming one, or the one after?), a numeric date ("10/12": day-month or
month-day?), "midnight" (the start or the end of a day?), and two days in one request. A time
alone that has passed today means tomorrow; a day with no time is due that day.

No alert fires at the due time: an alert is a trigger, and enabling one is the owner's
decision. The list puts what is overdue and due first.
"""

import re
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from datetime import time as clock_time
from pathlib import Path
from typing import Any

from vesper.core import paths
from vesper.memory import sqlite as db

REMINDERS_FILENAME = "reminders.sqlite"
MAX_CHARS = 300  # one reminder, not a document
MAX_OPEN = 500  # a list a person reads; past this, finish or cancel some first
STATUSES = ("open", "done", "cancelled")

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = (
    r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
# "tomorrow evening": the part of the day is kept in the words (vesper does not turn "evening"
# into an hour), and the day word with it, so the reminder still says what was meant.
_PART_OF_DAY = re.compile(r"\s+(?:morning|afternoon|evening|night)\b", re.IGNORECASE)
_NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
                 "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12, "fifteen": 15,
                 "twenty": 20, "thirty": 30, "forty-five": 45, "ninety": 90}  # fmt: skip


def default_path() -> Path:
    return paths.data_dir() / "reminders" / REMINDERS_FILENAME


def _clock() -> datetime:
    """Now, as the rules read it (tests set the moment here, never through a parameter)."""
    return datetime.now()


# ------------------------------------------------------------------ reading a due time
@dataclass(frozen=True, slots=True)
class Due:
    """A due time read from the words: a moment, or a day with no time."""

    at: datetime  # naive local time; midnight when ``has_time`` is false
    has_time: bool

    def iso(self) -> str:
        if self.has_time:
            return self.at.isoformat(timespec="minutes")
        return self.at.date().isoformat()

    def label(self) -> str:
        return f"{self.at:%a %d %b %H:%M}" if self.has_time else f"{self.at:%a %d %b}"


@dataclass(slots=True)
class Reading:
    due: Due | None = None
    spans: list[tuple[int, int]] = field(default_factory=list)  # the words it was read from
    notes: list[str] = field(default_factory=list)  # what was not read, and why


_RELATIVE_DAY = re.compile(
    r"\b(?:(?:the\s+)?day\s+after\s+tomorrow|tomorrow|today|tonight"
    r"|this\s+(?:morning|afternoon|evening))\b",
    re.IGNORECASE,
)
_NEXT_WEEKDAY = re.compile(r"\bnext\s+(" + "|".join(WEEKDAYS) + r")\b", re.IGNORECASE)
_WEEKDAY = re.compile(
    r"\b(?:(?:on|by|this|coming|this\s+coming)\s+)?(" + "|".join(WEEKDAYS) + r")\b", re.IGNORECASE
)
_DAY_MONTH = re.compile(
    rf"\b(?:(?:on|by)\s+)?(?:the\s+)?(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH}\b"
    r"(?:,?\s+(\d{4}))?",
    re.IGNORECASE,
)
_MONTH_DAY = re.compile(
    rf"\b(?:(?:on|by)\s+)?{_MONTH}\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(\d{{4}}))?",
    re.IGNORECASE,
)
_ISO_DATE = re.compile(r"\b(?:(?:on|by)\s+)?(\d{4})-(\d{2})-(\d{2})\b")
# Never a time: "8.50 am" is 8:50 (found live 2026-10-10: speech-to-text writes the dot). Only
# hour, dot, two-digit minutes and am/pm: "3.5 pm" stays unread, never "5 pm".
_NUMERIC_DATE = re.compile(
    r"\b(?!\d{1,2}\.\d{2}\s*(?:a\.?m|p\.?m))\d{1,2}[/.]\d{1,2}(?:[/.]\d{2,4})?\b", re.IGNORECASE
)
_IN_SPAN = re.compile(
    r"\bin\s+(\d{1,3}|an?|one|two|three|four|five|six|seven|eight|nine|ten|twelve|fifteen|twenty"
    r"|thirty|forty-five|ninety)\s+(minutes?|mins?|hours?|hrs?|days?|weeks?)\b",
    re.IGNORECASE,
)
# "8:50am", and "8.50am" / "8.50 a.m." as speech-to-text writes it: the am or pm makes it a time.
_TIME_12 = re.compile(
    r"\b(?:at\s+)?(\d{1,2})(?:[:.](\d{2}))?\s*(a\.?m\.?|p\.?m\.?)(?![a-z])", re.IGNORECASE
)
_TIME_24 = re.compile(r"\b(?:at\s+)?(\d{1,2}):(\d{2})\b(?!\s*(?:a\.?m|p\.?m))", re.IGNORECASE)
_NOON = re.compile(r"\b(?:at\s+)?(?:noon|midday)\b", re.IGNORECASE)
_MIDNIGHT = re.compile(r"\b(?:at\s+)?midnight\b", re.IGNORECASE)
_BARE_HOUR = re.compile(r"\bat\s+(\d{1,2})\b(?!\s*(?::|\d|a\.?m|p\.?m|%))", re.IGNORECASE)
# Said aloud, the part of the day settles am or pm ("tomorrow morning at 8", "tonight at 9",
# "at 10 at night"; 2026-10-24). Only when every part named agrees and the hour fits it.
_DAY_PART = re.compile(r"\b(?:in\s+the\s+|at\s+)?(morning|afternoon|evening|tonight|night)\b",
                       re.IGNORECASE)  # fmt: skip
_PART_HOURS = {"morning": range(5, 12), "afternoon": range(12, 18), "evening": range(17, 24),
               "tonight": range(18, 24), "night": range(18, 24)}  # fmt: skip
_HALF = re.compile(
    r"\bin\s+(?:(?P<half>half\s+an\s+hour)|(?:an?|one)\s+hour\s+and\s+a\s+half"
    r"|(?P<hours>\d{1,2}|two|three|four|five|six)\s+and\s+a\s+half\s+hours?)\b",
    re.IGNORECASE,
)


def _settled(hour: int, minute: int, parts: set[str]) -> tuple[int, int] | None:
    """The 24-hour time a 1-12 hour means given the parts of the day named, or None when
    none is named, they disagree, or the hour fits no part named."""
    if not parts or not 1 <= hour <= 12:
        return None
    for candidate in {hour % 12, hour % 12 + 12}:
        if all(candidate in _PART_HOURS[part] for part in parts):
            return candidate, minute
    return None


def read_due(text: str, now: datetime | None = None) -> Reading:
    """The due time the words state, the spans it was read from, and what was not read."""
    now = now or _clock()
    today = datetime.combine(now.date(), clock_time())
    found = Reading()
    days: list[tuple[datetime, tuple[int, int]]] = []
    kept_in_words: set[tuple[int, int]] = set()  # read, but left in the reminder's words
    taken: list[tuple[int, int]] = []

    def free(span: tuple[int, int]) -> bool:
        return not any(s < span[1] and span[0] < e for s, e in taken)

    # A day named but not read. Its time is never kept on another day (2026-10-24: "next monday
    # at 9am" was set for tomorrow at 9:00, the day refused and the time kept).
    day_refused = False
    for match in _NEXT_WEEKDAY.finditer(text):
        taken.append(match.span())
        day_refused = True
        found.notes.append(f'"{match.group(0)}" was not set: it can mean this coming '
                           f"{match.group(1).capitalize()} or the one after; say "
                           f'"on {match.group(1).lower()}" or a date')  # fmt: skip
    for match in _NUMERIC_DATE.finditer(text):
        if free(match.span()):
            taken.append(match.span())
            day_refused = True
            found.notes.append(f'"{match.group(0)}" was not read: write the month, such as '
                               '"12 october"')  # fmt: skip
    for match in _MIDNIGHT.finditer(text):
        taken.append(match.span())
        found.notes.append('"midnight" was not set: say "11:59 pm" or the next day')
    for match in _RELATIVE_DAY.finditer(text):
        word = " ".join(match.group(0).lower().split())
        ahead = 2 if word.endswith("after tomorrow") else 1 if word == "tomorrow" else 0
        days.append((today + timedelta(days=ahead), match.span()))
        taken.append(match.span())
        if _PART_OF_DAY.match(text, match.end()):
            kept_in_words.add(match.span())
    for match in _WEEKDAY.finditer(text):
        if not free(match.span()):
            continue
        ahead = (WEEKDAYS.index(match.group(1).lower()) - today.weekday()) % 7
        days.append((today + timedelta(days=ahead), match.span()))
        taken.append(match.span())
    for pattern, order in ((_DAY_MONTH, "dm"), (_MONTH_DAY, "md"), (_ISO_DATE, "iso")):
        for match in pattern.finditer(text):
            if not free(match.span()):
                continue
            taken.append(match.span())
            date = _date(match, order, today)
            if date is None:
                found.notes.append(f'"{match.group(0).strip()}" is not a date')
                day_refused = True
                continue
            days.append((date, match.span()))

    moment: datetime | None = None
    moment_span: tuple[int, int] | None = None
    for match in _HALF.finditer(text):
        minutes = (30 if match.group("half")
                   else _count(match.group("hours")) * 60 + 30 if match.group("hours")
                   else 90)  # fmt: skip
        taken.append(match.span())
        moment, moment_span = now + timedelta(minutes=minutes), match.span()
    for match in _IN_SPAN.finditer(text):
        if not free(match.span()):
            continue
        count = _count(match.group(1))
        unit = match.group(2).lower()
        delta = (timedelta(minutes=count) if unit.startswith("m")
                 else timedelta(hours=count) if unit.startswith("h")
                 else timedelta(days=count) if unit.startswith("d")
                 else timedelta(weeks=count))  # fmt: skip
        taken.append(match.span())
        if unit[0] in "mh":
            moment, moment_span = now + delta, match.span()
        else:
            days.append((today + delta, match.span()))

    hour_minute: tuple[int, int] | None = None
    time_spans: list[tuple[int, int]] = []
    day_parts = list(_DAY_PART.finditer(text))
    parts = {match.group(1).lower() for match in day_parts}
    settled_by_part = False
    for match in _TIME_12.finditer(text):
        if not free(match.span()):
            continue
        hour, minute = int(match.group(1)), int(match.group(2) or 0)
        if not 1 <= hour <= 12 or minute > 59:
            found.notes.append(f'"{match.group(0).strip()}" is not a time')
            taken.append(match.span())
            continue
        pm = match.group(3).lower().startswith("p")
        hour_minute = ((hour % 12) + (12 if pm else 0), minute)
        time_spans.append(match.span())
        taken.append(match.span())
    for match in _TIME_24.finditer(text):
        if not free(match.span()):
            continue
        taken.append(match.span())
        hour, minute = int(match.group(1)), int(match.group(2))
        written = match.group(0).split(":")[0].strip().split()[-1]
        if hour > 23 or minute > 59:
            found.notes.append(f'"{match.group(0).strip()}" is not a time')
        elif hour >= 13 or written.startswith("0") or hour == 0:
            hour_minute = (hour, minute)
            time_spans.append(match.span())
        elif settled := _settled(hour, minute, parts):
            hour_minute, settled_by_part = settled, True
            time_spans.append(match.span())
        else:
            found.notes.append(f'"{match.group(0).strip()}" was not set: say am or pm, or a '
                               '24-hour time such as 17:30')  # fmt: skip
    for match in _NOON.finditer(text):
        if free(match.span()):
            hour_minute = (12, 0)
            time_spans.append(match.span())
            taken.append(match.span())
    for match in _BARE_HOUR.finditer(text):
        if free(match.span()):
            taken.append(match.span())
            if settled := _settled(int(match.group(1)), 0, parts):
                hour_minute, settled_by_part = settled, True
                time_spans.append(match.span())
                continue
            found.notes.append(f'"{match.group(0)}" was not set: say am or pm (such as "at '
                               f'{match.group(1)}pm") or a 24-hour time')  # fmt: skip

    distinct_days = sorted({day for day, _ in days})
    if day_refused and (hour_minute is not None or moment is not None or distinct_days):
        found.notes.append("the day was not read, so no due time was set")
        found.spans = []
        return found
    if len(distinct_days) > 1:
        found.notes.append("two different days are named, so no due time was set")
        found.spans = []
        return found
    if moment is not None and (distinct_days or hour_minute):
        found.notes.append(f'"{text[moment_span[0]:moment_span[1]]}" and another time are both '
                           "named, so no due time was set")  # fmt: skip
        return found
    if moment is not None:
        found.due = Due(moment.replace(second=0, microsecond=0), True)
        found.spans = [moment_span]
        return found
    if len(time_spans) > 1:
        found.notes.append("two times are named, so no due time was set")
        return found
    day = distinct_days[0] if distinct_days else None
    if hour_minute is not None:
        base = day or today
        at = base.replace(hour=hour_minute[0], minute=hour_minute[1])
        if day is None and at <= now:
            at += timedelta(days=1)  # a time alone that has passed today: tomorrow
        elif at <= now:
            found.notes.append(f"{at:%a %d %b %H:%M} has already passed: it is due at once")
        found.due = Due(at, True)
    elif day is not None:
        found.due = Due(day, False)
    if found.due is not None:
        if settled_by_part and found.due.has_time:
            # The part of the day was read into the time: it leaves the words with it.
            kept_in_words = set()
            time_spans = time_spans + [match.span() for match in day_parts]
        found.spans = [span for _, span in days if span not in kept_in_words] + time_spans
    return found


def names_a_day(text: str) -> bool:
    """Do the words name a day ("tomorrow", "monday", "12 october", "in 3 days"), not only a
    time? ``gcal.move_event`` reads "to 4pm" as the event's own day and "to monday" as its own
    time (2026-10-09)."""
    days = (_RELATIVE_DAY, _WEEKDAY, _DAY_MONTH, _MONTH_DAY, _ISO_DATE, _NEXT_WEEKDAY)
    in_days = any(m.group(2).lower().startswith(("d", "w")) for m in _IN_SPAN.finditer(text))
    return in_days or any(pattern.search(text) for pattern in days)


def _count(word: str) -> int:
    return int(word) if word.isdigit() else _NUMBER_WORDS[word.lower()]


def _date(match: re.Match[str], order: str, today: datetime) -> datetime | None:
    try:
        if order == "iso":
            return datetime(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        if order == "dm":
            day, month, year = match.group(1), match.group(2), match.group(3)
        else:
            month, day, year = match.group(1), match.group(2), match.group(3)
        number = _MONTHS.index(month[:3].lower()) + 1
        if year:
            return datetime(int(year), number, int(day))
        date = datetime(today.year, number, int(day))
        return date if date >= today else datetime(today.year + 1, number, int(day))
    except ValueError:  # 31 February, and the like
        return None


def without(text: str, spans: Iterable[tuple[int, int]]) -> str:
    """The words with the due-time phrases taken out, and the connector left hanging."""
    kept, last = [], 0
    for start, end in sorted(spans):
        kept.append(text[last:start])
        last = max(last, end)
    kept.append(text[last:])
    words = " ".join("".join(kept).split())
    words = re.sub(r"\s+(?:on|by|at|for|in|from)\s*$", "", words, flags=re.IGNORECASE)
    words = re.sub(r"\s+(?:on|by|at|for|in|from)\s+(?=[,.;])", "", words, flags=re.IGNORECASE)
    return words.strip(" ,.;:!-")


# ------------------------------------------------------------------ reading the request
_ASK = (
    r"^\s*(?:please\s+|hey\s+)?(?:vesper[,\s]+)?(?:please\s+)?"
    r"(?:(?:can|could|would|will)\s+you\s+)?(?:please\s+)?"
)
_END = r"\s*[.!?]*\s*$"
_LIST_NAME = (
    r"(?:tasks?|task\s+list|to-?do(?:\s+list)?|todos?(?:\s+list)?|reminders?(?:\s+list)?"
    r"|list\s+of\s+tasks)"
)
# "remind me to/about/that/of X", a time allowed first ("remind me tomorrow to X"): the words
# between "remind me" and "to" must all be a time, so "remind me what to buy" is not a reminder.
_REMIND_ME = re.compile(
    _ASK + r"remind\s+me\s+(?P<before>[^\n]{0,40}?)\b(?:to|about|that|of)\s+(?P<body>.+?)" + _END,
    re.IGNORECASE | re.DOTALL,
)
_REMIND_ME_LEAD = re.compile(_ASK + r"remind\s+me\s+", re.IGNORECASE)
# "add a task: X", "add a todo to X", "set a reminder for X", "create a reminder to X". A time
# may stand before the noun or between it and the connector ("set a 7am reminder to X", "set a
# reminder at 7am today that X": found live 2026-10-10, spoken). As with "remind me ... to",
# what stands there must all be a time, or the next pattern is tried. "the" and "my" count as
# "a" ("can you set the reminder at 8.50am today that ...", found live the same day).
_ADD_A_TASK = re.compile(
    _ASK + r"(?:add|create|make|set|put|new)\s+(?:me\s+)?(?:a\s+|an\s+|the\s+|my\s+)?(?:new\s+)?"
    r"(?P<pre>[^\n]{0,24}?)(?:task|to-?do|todo|reminder)(?:\s+item)?(?P<before>[^\n]{0,40}?)\s*"
    r"(?::|-|\bto\b|\bfor\b|\babout\b|\bthat\b)\s*(?P<body>.+?)" + _END,
    re.IGNORECASE | re.DOTALL,
)
# "add X to my to-do list", "put X on my task list"; "add X to google tasks" too (2026-10-17):
# kept as a reminder, which tasks.sync_google puts in the owner's Google Tasks list when asked
_ADD_TO_LIST = re.compile(
    _ASK
    + r"(?:add|put)\s+(?P<body>.+?)\s+(?:to|on|onto)\s+(?:my\s+)?(?:google\s+)?"
    + _LIST_NAME
    + r"(?P<after>[^\n]*?)"
    + _END,
    re.IGNORECASE | re.DOTALL,
)
# "task: X", "new task: X", "todo: X"
_LABEL = re.compile(
    r"^\s*(?:new\s+)?(?:task|to-?do|todo|reminder)\s*:\s*(?P<body>.+?)" + _END,
    re.IGNORECASE | re.DOTALL,
)
# A calendar is gcal.*'s, never a reminder: "add a reminder to my calendar" asks for an event.
_CALENDAR = re.compile(r"\bcalendar\b", re.IGNORECASE)
_QUESTION = re.compile(r"(?:what|how|who|whom|when|where|why|which)\b", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class Asked:
    """What a request asks to be reminded of: the words, the due time, and what was not read;
    or, instead of a time, a place (2026-11-22): said when the phone arrives at or leaves it."""

    text: str
    due: Due | None
    notes: tuple[str, ...]
    place: str = ""
    place_on: str = ""  # "arrive" or "leave"


# Where a reminder is said instead of when (2026-11-22, core/nodes.py): "when I get home", "once I
# arrive at work", "when I'm back at the office", "as soon as I reach the station", "when I leave
# work". The place is one to three words, ended by the sentence or by what follows it ("... to call
# mom"). Whether the owner named it is the handler's question, never the reader's.
_WHEN_I = r"\b(?:when|once|as\s+soon\s+as)\s+i"
_SPOT = r"(?:the\s+|my\s+)?(?P<place>[a-z][a-z0-9'-]*(?:\s+[a-z0-9'-]+){0,2}?)"
_SPOT_END = r"(?=\s*(?:$|[,.;!?]|\b(?:to|that|about|and|then|please)\b))"
_PLACES = (
    ("arrive", re.compile(
        _WHEN_I + r"(?:'m|\s+am|\s+get|\s+come|\s+go|\s+arrive|\s+reach)\s+(?:back\s+)?"
        r"(?P<place>home)\b", re.IGNORECASE)),
    ("arrive", re.compile(
        _WHEN_I + r"(?:\s+(?:get|go|come)\s+(?:back\s+)?to|\s+arrive\s+(?:back\s+)?(?:at|in)"
        r"|\s+reach|(?:'m|\s+am)\s+(?:back\s+)?(?:at|in))\s+" + _SPOT + _SPOT_END,
        re.IGNORECASE)),
    ("leave", re.compile(
        r"\b(?:when|once|as\s+soon\s+as|as)\s+i\s+(?:leave|get\s+out\s+of|head\s+out\s+of)\s+"
        + _SPOT + _SPOT_END, re.IGNORECASE)),
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class Spot:
    place: str
    on: str  # "arrive" or "leave"
    span: tuple[int, int]

    def label(self) -> str:
        return f"when you {'get' if self.on == 'arrive' else 'leave'}" + (
            " home" if self.place == "home" and self.on == "arrive" else f" {self.place}"
        )


def read_place(text: str) -> Spot | None:
    """The place a reminder waits for, by rule; None when the words name none."""
    text = text.replace("’", "'")
    for on, pattern in _PLACES:
        found = pattern.search(text)
        if found is not None:
            place = " ".join(found.group("place").lower().split())
            return Spot(place, on, (found.start(), found.end()))
    return None


def place_label(place: str, on: str) -> str:
    return Spot(place, on, (0, 0)).label()


def _placed(found: "Asked | None", spot: Spot | None) -> "Asked | None":
    """The reminder with its place, the place's words taken out of what is said."""
    if found is None:
        return None
    text = found.text
    if spot is None:
        spot = read_place(text)
        if spot is not None and found.due is None:
            text = without(text.replace("’", "'"), [spot.span])
    if spot is None:
        return found
    if found.due is not None:  # a time and a place: said at its time, the place left in its words
        return Asked(found.text, found.due, (*found.notes, "a time and a place together are not "
                     "kept: it is said at its time"))  # fmt: skip
    if not text:
        return None
    return Asked(text, None, found.notes, spot.place, spot.on)


def asked(request: str, now: datetime | None = None) -> Asked | None:
    """The reminder a request asks for, by rule; None when it asks for none."""
    if _CALENDAR.search(request):
        return None
    now = now or _clock()
    lead = _REMIND_ME_LEAD.match(request)
    if lead is not None:  # "remind me when I get to the station to ...": its "to" is the place's
        after = request[lead.end() :].replace("’", "'")
        spot = read_place(after)
        if spot is not None and spot.span[0] == 0:
            found = asked(request[: lead.end()] + after[spot.span[1] :].lstrip(" ,"), now)
            return _placed(found, spot) if found is not None else None
    match = _REMIND_ME.match(request)
    if match is not None and _QUESTION.match(match.group("body")):
        return None  # "remind me of what you said": asks about the past, not for a reminder
    if match is not None:
        before = match.group("before")
        spot = read_place(before)  # "remind me when I get home to ..." (2026-11-22)
        rest = without(before.replace("’", "'"), [spot.span]) if spot is not None else before
        if rest.strip():
            leading = read_due(rest, now)
            if leading.due is None or without(rest, leading.spans):
                return None  # "remind me what to ..." is a question, not a reminder
        whole = f"{before} {match.group('body')}"
        reading = read_due(whole, now)
        offset = len(before) + 1
        body_spans = [(s - offset, e - offset) for s, e in reading.spans if s >= offset]
        return _placed(_asked(without(match.group("body"), body_spans), reading), spot)
    for pattern in (_ADD_A_TASK, _LABEL, _ADD_TO_LIST):
        match = pattern.match(request)
        if match is None:
            continue
        parts = match.groupdict()
        lead = " ".join(f"{parts.get('pre') or ''} {parts.get('before') or ''}".split())
        if lead:
            leading = read_due(lead, now)
            if leading.due is None or without(lead, leading.spans):
                continue  # "make a task list for me": what stands there is not a time
        body = match.group("body")
        after = parts.get("after") or ""
        offset = len(lead) + 1 if lead else 0
        reading = read_due(f"{lead} {body} {after}" if lead else f"{body} {after}", now)
        body_spans = [
            (s - offset, e - offset)
            for s, e in reading.spans
            if s >= offset and e - offset <= len(body)
        ]
        return _placed(_asked(without(body, body_spans), reading), None)
    return None


def _asked(text: str, reading: Reading) -> Asked | None:
    words = re.sub(r"^(?:to|that|about|of)\s+", "", text.strip(), flags=re.IGNORECASE).strip()
    if not words:
        return None
    return Asked(words, reading.due, tuple(reading.notes))


# "reminder 3", "task #2", "#4": the number vesper shows in the list.
_REF_NUMBER = re.compile(
    r"\b(?:reminder|task|to-?do|todo|item)\s*(?:number\s*|no\.?\s*|#\s*)?(\d{1,4})\b|#(\d{1,4})\b",
    re.IGNORECASE,
)
_REF_WORD = re.compile(r"\b(?:reminders?|tasks?|to-?dos?|todos?)\b", re.IGNORECASE)
_REF_NOISE = frozenset({
    "a", "about", "already", "an", "as", "can", "cancel", "check", "clear", "complete",
    "completed", "could", "delete", "did", "do", "done", "drop", "finish", "finished", "for",
    "forget", "from", "get", "got", "have", "i", "i'm", "i've", "is", "it", "it's", "item",
    "list", "mark", "mind", "my", "never", "number", "of", "off", "on", "one", "please", "remove",
    "reminder", "reminders", "rid", "scrap", "set", "task", "tasks", "that", "the", "this",
    "tick", "to", "to-do", "to-dos", "todo", "todos", "vesper", "was", "with", "you",
    # Words that ask to see the list, never name one reminder (audit 2026-10-10: "can you show
    # my to-do list" named "show", so reminders.complete was offered, and ran).
    "show", "what", "which", "are", "see", "view", "tell", "me", "left", "overdue", "all",
    "including", "ones", "open", "pending", "remaining", "any", "there",
})  # fmt: skip


def reference(request: str) -> str | None:
    """Which reminder a request means: ``#3`` for a number, else the words naming it, else
    None. Words only (the resolver asks it on every request): the handler finds the reminder."""
    if not _REF_WORD.search(request):
        return None
    number = _REF_NUMBER.search(request)
    if number is not None:
        return f"#{number.group(1) or number.group(2)}"
    words = [w for w in re.findall(r"[a-z0-9][a-z0-9'-]*", request.lower()) if w not in _REF_NOISE]
    return " ".join(words) or None


def matches(reference_words: str, text: str) -> bool:
    """Every word of the reference is in the reminder's words (plurals forgiven)."""

    def stem(word: str) -> str:
        return word[:-1] if len(word) > 3 and word.endswith("s") else word

    have = {stem(w) for w in re.findall(r"[a-z0-9][a-z0-9'-]*", text.lower())}
    wanted = [stem(w) for w in reference_words.split()]
    return bool(wanted) and all(word in have for word in wanted)


# ------------------------------------------------------------------ the store
@dataclass(frozen=True, slots=True)
class Reminder:
    id: int
    text: str
    due_at: float | None  # epoch seconds of the moment, or of the day's start
    due_has_time: bool
    created_at: float
    status: str  # open | done | cancelled
    closed_at: float | None
    sensitivity: str
    alerted_at: float | None = None  # when it was said as due (core/alarms.py), once
    place: str = ""  # said when the phone arrives at or leaves it, instead of at a time
    place_on: str = ""  # "arrive" or "leave"

    @property
    def due(self) -> Due | None:
        if self.due_at is None:
            return None
        return Due(datetime.fromtimestamp(self.due_at), self.due_has_time)

    def alert_moment(self, day_hour: int) -> float | None:
        """When it should be said: its time, or ``day_hour`` o'clock on a day with no time."""
        due = self.due
        if due is None:
            return None
        if due.has_time:
            return due.at.timestamp()
        return due.at.replace(hour=day_hour, minute=0, second=0, microsecond=0).timestamp()

    def overdue(self, now: datetime) -> bool:
        due = self.due
        if due is None or self.status != "open":
            return False
        return due.at < now if due.has_time else due.at.date() < now.date()

    def as_item(self, now: datetime | None = None) -> dict[str, Any]:
        """One line of the ``reminders`` display (and the result a capability returns)."""
        now = now or _clock()
        due = self.due
        return {
            "id": self.id,
            "text": self.text,
            "due": due.label()
            if due
            else place_label(self.place, self.place_on)
            if (self.place)
            else "",
            "due_iso": due.iso() if due else "",
            "status": self.status,
            "overdue": self.overdue(now),
        }


class ReminderStore:
    def __init__(self, path: Path | str | None = None, *, key: Any = None) -> None:
        self.path = Path(path) if path is not None else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = db.connect(self.path, key)
        with db.transaction(self.conn):
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS reminders ("
                " id INTEGER PRIMARY KEY, text TEXT NOT NULL, due_at REAL,"
                " due_has_time INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL,"
                " status TEXT NOT NULL DEFAULT 'open'"
                " CHECK (status IN ('open','done','cancelled')),"
                " closed_at REAL, sensitivity TEXT NOT NULL)"
            )
            # 2026-10-10 (alerts): when a reminder was said as due. Additive: an older store
            # gains it, and every reminder in it starts unalerted.
            columns = {r["name"] for r in self.conn.execute("PRAGMA table_info(reminders)")}
            if "alerted_at" not in columns:
                self.conn.execute("ALTER TABLE reminders ADD COLUMN alerted_at REAL")
            # 2026-11-22 (core/nodes.py): a place instead of a time. Additive, as alerted_at.
            if "place" not in columns:
                self.conn.execute("ALTER TABLE reminders ADD COLUMN place TEXT")
                self.conn.execute("ALTER TABLE reminders ADD COLUMN place_on TEXT")

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "ReminderStore":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def add(self, text: str, due: Due | None, *, sensitivity: str, place: str = "",
            place_on: str = "") -> int:  # fmt: skip
        if place and (due is not None or place_on not in ("arrive", "leave")):
            raise ValueError("a reminder waits for a time or for arriving at or leaving a place")
        with db.transaction(self.conn):
            cursor = self.conn.execute(
                "INSERT INTO reminders(text, due_at, due_has_time, created_at, sensitivity,"
                " place, place_on) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (text, due.at.timestamp() if due else None, int(bool(due and due.has_time)),
                 time.time(), sensitivity, place or None, place_on or None),
            )  # fmt: skip
        return int(cursor.lastrowid)

    def get(self, reminder_id: int) -> Reminder | None:
        row = self.conn.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
        return _reminder(row) if row is not None else None

    def all(self, status: str | None = None) -> list[Reminder]:
        if status is None:
            rows = self.conn.execute("SELECT * FROM reminders ORDER BY id").fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM reminders WHERE status = ? ORDER BY id", (status,)
            ).fetchall()
        return [_reminder(row) for row in rows]

    def count_open(self) -> int:
        return int(
            self.conn.execute("SELECT count(*) FROM reminders WHERE status = 'open'").fetchone()[0]
        )

    def find_open(self, text: str) -> Reminder | None:
        return next((r for r in self.all("open") if r.text.casefold() == text.casefold()), None)

    def set_status(self, reminder_id: int, status: str) -> Reminder:
        """Done, cancelled, or open again (reopening clears when it was closed)."""
        if status not in STATUSES:
            raise ValueError(f"{status!r} is not a reminder status")
        closed = None if status == "open" else time.time()
        with db.transaction(self.conn):
            changed = self.conn.execute(  # reopened: it may be said as due again
                "UPDATE reminders SET status = ?, closed_at = ?,"
                " alerted_at = CASE WHEN ? = 'open' THEN NULL ELSE alerted_at END WHERE id = ?",
                (status, closed, status, reminder_id),
            ).rowcount
        found = self.get(reminder_id) if changed else None
        if found is None:
            raise LookupError(f"there is no reminder {reminder_id}")
        return found

    def snooze(self, reminder_id: int, until: float) -> Reminder:
        """Due again at ``until`` (W07): said once more then, never twice for one time."""
        found = self.get(reminder_id)
        if found is None:
            raise LookupError(f"there is no reminder {reminder_id}")
        if found.status != "open":
            raise ValueError(f"reminder {reminder_id} is {found.status}: reopen it first")
        with db.transaction(self.conn):
            self.conn.execute(
                "UPDATE reminders SET due_at = ?, due_has_time = 1, alerted_at = NULL"
                " WHERE id = ? AND status = 'open'",
                (until, reminder_id),
            )
        return self.get(reminder_id)  # type: ignore[return-value]

    def last_said(self, since: float) -> Reminder | None:
        """The reminder said as due most recently, since ``since`` ("snooze it")."""
        row = self.conn.execute(
            "SELECT * FROM reminders WHERE alerted_at IS NOT NULL AND alerted_at >= ?"
            " AND status = 'open' ORDER BY alerted_at DESC, id DESC LIMIT 1",
            (since,),
        ).fetchone()
        return _reminder(row) if row is not None else None

    def remove(self, ids: Iterable[int]) -> int:
        removed = 0
        with db.transaction(self.conn):
            for reminder_id in ids:
                removed += self.conn.execute(
                    "DELETE FROM reminders WHERE id = ?", (reminder_id,)
                ).rowcount
        return removed

    def claim_due(self, now: float, *, day_hour: int, missed_within_s: float) -> list[Reminder]:
        """The open reminders that have fallen due and were never said, each claimed once.

        Due means its moment (``Reminder.alert_moment``) has come, the reminder was made before
        it ("remind me today to ..." at 3 pm is not said at once for a 9 am morning), and it is
        no older than ``missed_within_s`` (a reminder missed while vesper was closed is said on
        start within that; older ones are left to the briefing). The claim is one conditional
        UPDATE per reminder, so two vesper processes never say the same one twice."""
        rows = self.conn.execute(
            "SELECT * FROM reminders WHERE status = 'open' AND alerted_at IS NULL"
            " AND due_at IS NOT NULL AND due_at <= ?",
            (now,),
        ).fetchall()
        claimed: list[Reminder] = []
        for reminder in map(_reminder, rows):
            moment = reminder.alert_moment(day_hour)
            if moment is None or moment > now or moment < reminder.created_at:
                continue
            if now - moment > missed_within_s:
                continue
            with db.transaction(self.conn):
                taken = self.conn.execute(
                    "UPDATE reminders SET alerted_at = ?"
                    " WHERE id = ? AND alerted_at IS NULL AND status = 'open'",
                    (now, reminder.id),
                ).rowcount
            if taken == 1:
                claimed.append(reminder)
        return claimed

    def claim_place(self, events: Iterable[dict[str, Any]], now: float) -> list[Reminder]:
        """The open reminders waiting for one of ``events`` (core/nodes.recent: place, event,
        at), each claimed once: only by an event after it was made, one conditional UPDATE."""
        claimed: list[Reminder] = []
        for found in events:
            rows = self.conn.execute(
                "SELECT * FROM reminders WHERE status = 'open' AND alerted_at IS NULL"
                " AND place = ? AND place_on = ? AND created_at < ?",
                (found.get("place"), found.get("event"), float(found.get("at") or 0)),
            ).fetchall()
            for reminder in map(_reminder, rows):
                with db.transaction(self.conn):
                    taken = self.conn.execute(
                        "UPDATE reminders SET alerted_at = ?"
                        " WHERE id = ? AND alerted_at IS NULL AND status = 'open'",
                        (now, reminder.id),
                    ).rowcount
                if taken == 1:
                    claimed.append(reminder)
        return claimed


def _reminder(row: Any) -> Reminder:
    keys = row.keys()
    return Reminder(row["id"], row["text"], row["due_at"], bool(row["due_has_time"]),
                    row["created_at"], row["status"], row["closed_at"],
                    row["sensitivity"], row["alerted_at"],
                    (row["place"] if "place" in keys else None) or "",
                    (row["place_on"] if "place_on" in keys else None) or "")  # fmt: skip


def ordered(reminders: Iterable[Reminder], now: datetime | None = None) -> list[Reminder]:
    """Open ones first: overdue, then by due time, then those with none; closed ones after."""
    now = now or _clock()

    def key(reminder: Reminder) -> tuple[int, int, float, int]:
        open_first = 0 if reminder.status == "open" else 1
        overdue = 0 if reminder.overdue(now) else 1
        due = reminder.due_at if reminder.due_at is not None else float("inf")
        return (open_first, overdue, due, reminder.id)

    return sorted(reminders, key=key)


def store_key() -> Any:
    from vesper.memory.traces import default_db_path

    return db.stored_key() if db.is_encrypted(default_db_path()) else None


def open_if_any(*, key: Any = None) -> ReminderStore | None:
    """The reminder store when one exists (something was asked for), else None."""
    path = default_path()
    if not path.is_file():
        return None
    return ReminderStore(path, key=key)


def reminder_ids_in(outputs: Iterable[str | None]) -> list[int]:
    """The ids ``reminders.create`` results hold (``reminder_id``): forget and purge.

    Only the request that **made** a reminder carries ``reminder_id``; marking one done or
    cancelling it names it as ``reminder``, so forgetting that later request leaves it alone.
    A request that made several (``reminders.from_mail``, 2026-10-17) carries ``reminder_ids``."""
    import json

    found: list[int] = []
    for output in outputs:
        if not output or '"reminder_id' not in output:
            continue
        try:
            data = json.loads(output)
            value, values = data.get("reminder_id"), data.get("reminder_ids")
        except (ValueError, AttributeError):
            continue
        if isinstance(value, int):
            found.append(value)
        if isinstance(values, list):
            found.extend(v for v in values if isinstance(v, int))
    return found
