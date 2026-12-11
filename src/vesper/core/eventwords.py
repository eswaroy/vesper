"""The words of a Google Calendar change, read by rules (2026-10-09, ``gcal.*``).

Never a model and never a guess (documents/google-integration-decision.md): a time is read by the
reminders' rules (``memory/reminders.read_due``: no time without am or pm, no numeric date, no
"next friday"), attendees are only email addresses written in the request (never a name turned
into an address), and an event to move or cancel is named by its words and, optionally, its day;
which real event that is, ``gcal.*``'s plan finds in the calendar itself. A request that names no
event-like thing ("cancel my subscription", "move the files to backup") is not a calendar change.
"""

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from vesper.memory.reminders import Due, matches, names_a_day, read_due, without

EMAIL = re.compile(r"(?<![\w.%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
_ASK = r"^\s*(?:please\s+)?(?:(?:can|could|would|will)\s+you\s+)?(?:please\s+)?(?:vesper[,\s]+)?"
_CAL = r"(?:(?:my|the|our)\s+)?(?:google\s+)?calendar"
# Things a calendar holds; one of them, or the word "calendar", makes a move or cancel a calendar
# change ("cancel lunch with sam on friday"), and keeps files, tasks and subscriptions out.
EVENT_WORDS = (
    "meeting", "meetings", "appointment", "appointments", "event", "events", "call", "calls",
    "lunch", "dinner", "breakfast", "brunch", "coffee", "interview", "session", "class",
    "lesson", "standup", "stand-up", "sync", "catch-up", "catchup", "review", "party", "demo",
    "webinar", "workshop", "one-on-one", "1:1", "consultation", "checkup", "check-up", "visit",
    "flight", "booking", "reservation", "game", "practice", "rehearsal", "ceremony", "trip",
    "vacation", "holiday", "birthday",
)  # fmt: skip
_EVENT_WORD = re.compile(r"(?<![\w-])(?:" + "|".join(map(re.escape, EVENT_WORDS)) + r")(?![\w-])",
                         re.IGNORECASE)  # fmt: skip
_CALENDAR = re.compile(r"\bcalendar\b", re.IGNORECASE)
# What is never a calendar event: a reminder or a task (reminders.*), a file, a subscription.
_NOT_EVENTS = re.compile(
    r"\b(?:reminders?|tasks?|to-?dos?|todos?|files?|folders?|documents?|subscriptions?|"
    r"orders?|accounts?|jobs?|downloads?|apps?|emails?|e-mails?|backups?|alarms?|timers?|"
    r"notes|messages?|photos?|pictures?|memberships?)\b|\.\w{2,4}\b|[\\/]",
    re.IGNORECASE,
)

_CREATE_EVENT = re.compile(
    _ASK + r"(?:add|create|make|schedule|put|set\s+up|book)\s+(?:(?:an?|new)\s+)*(?:google\s+)?"
    r"calendar\s+(?:event|entry|appointment)\b\s*(?:called|named|titled|for|:)?\s*(?P<body>.+)$",
    re.IGNORECASE | re.DOTALL,
)
_CREATE_TO_CALENDAR = re.compile(
    _ASK + r"(?:add|put|schedule|book|create|make|set\s+up|block(?:\s+out)?|write|enter|mark"
    r"|note(?:\s+down)?|jot(?:\s+down)?|pencil(?:\s+in)?)\s+(?P<body>.+?)\s+"
    r"(?:to|on|in|into|onto)\s+" + _CAL + r"\b(?P<after>.*)$",
    re.IGNORECASE | re.DOTALL,
)
_SCHEDULE_THING = re.compile(
    # "set a"/"arrange a" (E5, 2026-12-09): how a Telugu request read as English says "schedule";
    # a bare "set" only before "a"/"an" ("set the meeting notes aside" is no event)
    _ASK + r"(?:schedule|book|set\s+up|(?:set|arrange)(?=\s+an?\s))\s+"
    r"(?P<body>(?:(?:an?|the|my)\s+)?(?:\w+\s+){0,2}?"
    r"(?:meeting|appointment|call|interview|session|catch-?up|sync|event|consultation)\b.*)$",
    re.IGNORECASE | re.DOTALL,
)
_MOVE = re.compile(
    _ASK + r"(?:move|reschedule|push|shift|postpone|bring\s+forward|change\s+the\s+time\s+of)"
    r"\s+(?P<rest>.+)$",
    re.IGNORECASE | re.DOTALL,
)
_CANCEL = re.compile(
    _ASK + r"(?:cancel|delete|remove|drop|call\s+off|scrap|clear)\s+(?P<rest>.+)$",
    re.IGNORECASE | re.DOTALL,
)
_TO = re.compile(r"\s+(?:to|until|till)\s+", re.IGNORECASE)
_FROM_CALENDAR = re.compile(r"\s+(?:from|on|in|off)\s+" + _CAL + r"\b", re.IGNORECASE)

_HOURS = r"(?:hours?|hrs?)"
_MINUTES = r"(?:minutes?|mins?)"
_LENGTH = re.compile(
    rf"\bfor\s+(?:(?P<num>\d+(?:\.\d+)?|an?|one|two|three|four)\s+(?P<unit>{_HOURS}|{_MINUTES})"
    rf"(?P<half>\s+and\s+a\s+half)?|(?P<halfhour>half\s+an?\s+hour))\b",
    re.IGNORECASE,
)
_CLOCK = r"\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?)|\d{1,2}:\d{2}"
_RANGE = re.compile(
    rf"\b(?:from\s+|between\s+)?(?P<start>{_CLOCK})\s*(?:-|–|to|until|till|and)\s*(?P<end>{_CLOCK})",
    re.IGNORECASE,
)
_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4}
# Words that name no particular event: dropped from a reference before it is matched.
_FILLER = frozenset({
    "my", "the", "a", "an", "this", "that", "our", "on", "at", "in", "for", "from", "of", "with",
    "google", "calendar", "event", "events", "appointment", "appointments", "meeting", "meetings",
    "today", "tomorrow", "please", "it", "and", "to",
})  # fmt: skip


def _clock() -> datetime:
    return datetime.now()


def now() -> datetime:
    """This machine's local time, naive (the seam the tests fix)."""
    return _clock()


# ------------------------------------------------------------------ creating
@dataclass(slots=True)
class NewEvent:
    """What a "make an event" request says: its title, when, how long, and who else."""

    title: str
    start: Due | None
    minutes: int | None  # None: no length was said (a timed event then lasts an hour)
    attendees: tuple[str, ...]
    notes: list[str] = field(default_factory=list)


def new_event(request: str, now: datetime | None = None) -> NewEvent | None:
    """The event a request asks to make, or None when it does not ask for one."""
    text = " ".join(request.split())
    found = (
        _CREATE_EVENT.match(text) or _CREATE_TO_CALENDAR.match(text) or _SCHEDULE_THING.match(text)
    )
    if found is None or "reminder" in text.lower():
        return None
    now = now or _clock()
    notes: list[str] = []
    spans: list[tuple[int, int]] = []
    minutes: int | None = None

    length = _LENGTH.search(text)
    if length is not None:
        spans.append(length.span())
        if length.group("halfhour"):
            minutes = 30
        else:
            raw = length.group("num").lower()
            amount = float(raw) if raw[0].isdigit() else float(_WORDS[raw])
            if length.group("half"):
                amount += 0.5
            minutes = round(amount * (60 if length.group("unit").lower().startswith("h") else 1))

    blanked = text
    start: Due | None = None
    span_range = _RANGE.search(text)
    if span_range is not None:
        spans.append(span_range.span())
        first, last = (_time_of(span_range.group(g)) for g in ("start", "end"))
        if first is None or last is None:
            notes.append(f'"{span_range.group(0)}" was not set: say am or pm for both times')
        elif last <= first:
            notes.append(f'"{span_range.group(0)}" ends before it starts')
        else:
            minutes = (last[0] * 60 + last[1]) - (first[0] * 60 + first[1])
        blanked = text[: span_range.start()] + " " * len(span_range.group(0)) + text[
            span_range.end():]  # fmt: skip
        day = read_due(blanked, now)
        notes.extend(day.notes)
        spans.extend(day.spans)
        if first is not None and last is not None and last > first:
            if day.due is not None and day.due.has_time:
                notes.append("a time range and another time are both named: say one")
            else:
                midnight = datetime.combine(now.date(), datetime.min.time())
                base = day.due.at if day.due is not None else midnight
                at = base.replace(hour=first[0], minute=first[1])
                if day.due is None and at <= now:
                    at += timedelta(days=1)  # a time alone that has passed today: tomorrow
                start = Due(at, True)
    else:
        reading = read_due(text, now)
        notes.extend(reading.notes)
        spans.extend(reading.spans)
        start = reading.due

    attendees = tuple(dict.fromkeys(email.lower() for email in EMAIL.findall(text)))
    title = _title(text, found.start("body"), found.end("body"), spans)
    return NewEvent(title or "", start, minutes, attendees, notes)


def _time_of(written: str) -> tuple[int, int] | None:
    """(hour, minute) of "3pm", "10:30 am" or "17:30"; None for "3" or "9:30" (am or pm?)."""
    found = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)?", written.strip(),
                         re.IGNORECASE)  # fmt: skip
    if found is None:
        return None
    hour, minute = int(found.group(1)), int(found.group(2) or 0)
    if minute > 59:
        return None
    if found.group(3):
        if not 1 <= hour <= 12:
            return None
        return (hour % 12) + (12 if found.group(3).lower().startswith("p") else 0), minute
    if found.group(2) is not None and (hour >= 13 or written.strip().startswith("0")):
        return (hour, minute) if hour <= 23 else None
    return None


def _title(text: str, start: int, end: int, spans: list[tuple[int, int]]) -> str | None:
    """The event's name: the body's words without the time, the length and the invitees."""
    inside = [
        (max(a, start) - start, min(b, end) - start) for a, b in spans if a < end and b > start
    ]
    words = without(text[start:end], inside)
    words = EMAIL.sub(" ", words)
    words = re.sub(r"\b(?:with|and|invite|inviting)\b(?=\s*(?:,|\band\b|$))", " ", words,
                   flags=re.IGNORECASE)  # fmt: skip
    words = re.sub(r"\bwith\s+(?=(?:about|re|regarding|on|for)\b)", "", words, flags=re.IGNORECASE)
    words = re.sub(r"(?:\s*(?:,|\band\b|\bwith\b|\binvite\b|\binviting\b))+\s*$", "", words,
                   flags=re.IGNORECASE)  # fmt: skip
    words = re.sub(r"^(?:(?:a|an|the|my|our)\s+)", "", " ".join(words.split()), flags=re.IGNORECASE)
    words = words.strip(" ,.;:!-'\"")
    return words or None


# ------------------------------------------------------------------ moving and cancelling
@dataclass(slots=True)
class EventRef:
    """An event named by its words: which words, on which day or at which time, if said."""

    text: str  # as written, without the change's own words
    words: tuple[str, ...]  # what its title must contain
    emails: tuple[str, ...]  # who must be on it
    day: date | None
    at: datetime | None
    notes: list[str] = field(default_factory=list)

    def matches(self, title: str, emails: set[str], start: datetime | date | None) -> bool:
        if self.words and not matches(" ".join(self.words), title):
            return False
        if not set(self.emails) <= emails:
            return False
        when = start.date() if isinstance(start, datetime) else start
        if self.day is not None and when != self.day:
            return False
        return not (self.at is not None and isinstance(start, datetime) and (
            start.hour, start.minute) != (self.at.hour, self.at.minute))  # fmt: skip


def _is_event(text: str, *, timed: bool = False) -> bool:
    """A thing a calendar holds: an event word or "calendar", or (``timed``) anything given a
    day or time ("reschedule my haircut to sunday") that names no file, task or subscription."""
    if _NOT_EVENTS.search(EMAIL.sub(" ", text)):
        return False
    return timed or bool(_EVENT_WORD.search(text) or _CALENDAR.search(text))


def event_ref(written: str, now: datetime | None = None) -> EventRef:
    text = _FROM_CALENDAR.sub("", written).strip()
    reading = read_due(text, now or _clock())
    words = [
        w for w in re.findall(r"[\w'-]+", EMAIL.sub(" ", without(text, reading.spans)).lower())
        if w not in _FILLER and not w.isdigit()
    ]  # fmt: skip
    due = reading.due
    return EventRef(
        text=text,
        words=tuple(dict.fromkeys(words)),
        emails=tuple(email.lower() for email in EMAIL.findall(text)),
        day=due.at.date() if due is not None else None,
        at=due.at if due is not None and due.has_time else None,
        notes=list(reading.notes),
    )


def cancel_ref(request: str) -> str | None:
    """The words naming the event to cancel, or None when this is not a calendar cancel."""
    found = _CANCEL.match(" ".join(request.split()))
    if found is None:
        return None
    named_when = read_due(found.group("rest"), _clock()).due is not None
    if not _is_event(found.group("rest"), timed=named_when):
        return None
    return _FROM_CALENDAR.sub("", found.group("rest")).strip(" .!?")


@dataclass(slots=True)
class Move:
    event: str  # the words naming the event
    to: str  # the words naming its new time


def move_asked(request: str, now: datetime | None = None) -> Move | None:
    """The event to move and the words of its new time; None when this is not a calendar move.

    The last "to" whose remainder reads as a day or a time splits the two ("move lunch with
    the team to friday at 1pm"), so a "to" inside a title ("trip to paris") stays in it."""
    found = _MOVE.match(" ".join(request.split()))
    if found is None:
        return None
    rest = found.group("rest").strip(" .!?")
    splits = list(_TO.finditer(rest))
    for split in reversed(splits):
        target = rest[split.end() :]
        reading = read_due(target, now or _clock())
        if reading.due is None and not reading.notes:
            continue
        return _move(rest[: split.start()], target, timed=reading.due is not None)
    if splits:  # no new time it can read ("to 5"): still a move, and the plan asks for one
        return _move(rest[: splits[-1].start()], rest[splits[-1].end() :], timed=False)
    return None


def _move(event: str, target: str, *, timed: bool) -> Move | None:
    if not event.strip() or not _is_event(event, timed=timed):
        return None
    return Move(_FROM_CALENDAR.sub("", event).strip(), target.strip())


def new_start(
    to: str, start: datetime | date, *, now: datetime | None = None
) -> tuple[datetime | date | None, list[str]]:
    """Where "to ..." puts an event that now starts at ``start``: a time alone keeps its day
    ("to 4pm"), a day alone keeps its time ("to monday"), both say both. Never a guess."""
    now = now or _clock()
    reading = read_due(to, now)
    if reading.due is None:
        if re.fullmatch(r"\d{1,2}", to.strip()):
            return None, [f'"{to.strip()}" was not set: say am or pm (such as "{to.strip()}pm") '
                          "or a 24-hour time"]  # fmt: skip
        return None, reading.notes or ['say the new time, such as "to 4pm" or "to monday at 2pm"']
    due, has_day = reading.due, names_a_day(to)
    if isinstance(start, datetime):
        if due.has_time and not has_day:
            return start.replace(hour=due.at.hour, minute=due.at.minute), reading.notes
        if not due.has_time:
            return due.at.replace(hour=start.hour, minute=start.minute), reading.notes
        return due.at, reading.notes
    if due.has_time:  # an all-day event given a time: that is a different kind of event
        return None, ['it is an all-day event: say only the new day, such as "to monday"']
    return due.at.date(), reading.notes
