"""``gcal.free_slots``: when the owner is free in their Google Calendar (2026-10-17, feature 9 of
documents/engineer-features.md; ``documents/google-integration-decision.md``).

Read-only: the calendar's events in the window (``calendar.events``, already granted), the busy
ones taken out of the hours asked, what is left at least as long as asked. **Busy** is what
Google says is busy: an event shown as "free" (``transparency: transparent``, as all-day events
are by default), one the owner declined, a cancelled one and a working-location note never
are; an out-of-office block always is. Rules only, no model. ``gcal.block_focus`` places its
block in the first such slot.

A title is said only when the egress gate rates it NORMAL ("a private event" otherwise: the
calendar alerts' rule), because the sentence may be spoken.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any
from urllib.parse import urlencode

from vesper.capabilities.errors import PreconditionError

API = "https://www.googleapis.com/calendar/v3"
HOST = "www.googleapis.com"
SERVICE = "Google Calendar"
MAX_EVENTS = 1000
PAGE = 250
QUARTER = 15  # a slot starts on the quarter hour

# Seam for the tests: something with ``call(method, url, body=None, *, headers=None)``.
session_factory: Any = None


def _session() -> Any:
    if session_factory is not None:
        return session_factory()
    from vesper.capabilities.tools.google import Session

    return Session()


def _now() -> datetime:
    from vesper.core.eventwords import now

    return now()


@dataclass(frozen=True, slots=True)
class Busy:
    start: datetime
    end: datetime
    title: str  # as the owner's calendar holds it; said only when NORMAL
    event_id: str = ""  # W07: which event, so commitments' own work blocks are told apart


def _local(value: dict[str, Any]) -> datetime:
    if value.get("dateTime"):
        return datetime.fromisoformat(value["dateTime"]).astimezone().replace(tzinfo=None)
    return datetime.combine(date.fromisoformat(value["date"]), time())


def is_busy(event: dict[str, Any]) -> bool:
    """Does Google count this event as busy for the owner?"""
    if event.get("status") == "cancelled" or not event.get("start") or not event.get("end"):
        return False
    if event.get("transparency") == "transparent":
        return False
    if event.get("eventType") == "workingLocation":
        return False
    for person in event.get("attendees") or []:
        if person.get("self") and person.get("responseStatus") == "declined":
            return False
    return True


def busy_between(session: Any, first: datetime, last: datetime) -> list[Busy]:
    """The busy events overlapping [first, last), from the primary calendar."""
    found: list[Busy] = []
    token = ""
    while True:
        query = {"singleEvents": "true", "orderBy": "startTime", "maxResults": str(PAGE),
                 "timeMin": first.astimezone().isoformat(timespec="seconds"),
                 "timeMax": last.astimezone().isoformat(timespec="seconds")}  # fmt: skip
        if token:
            query["pageToken"] = token
        answer = session.call("GET", f"{API}/calendars/primary/events?{urlencode(query)}")
        for event in answer.get("items") or []:
            if is_busy(event):
                found.append(Busy(_local(event["start"]), _local(event["end"]),
                                  str(event.get("summary") or "(no title)"),
                                  str(event.get("id") or "")))  # fmt: skip
        token = str(answer.get("nextPageToken") or "")
        if not token or len(found) >= MAX_EVENTS:
            return sorted(found, key=lambda busy: (busy.start, busy.end))


def _quarter(at: datetime) -> datetime:
    """Up to the next quarter hour (a slot never starts at 10:07)."""
    at = at.replace(second=0, microsecond=0)
    extra = (-at.minute) % QUARTER
    return at + timedelta(minutes=extra)


def windows(
    days: list[date], start: int, end: int, now: datetime
) -> list[tuple[datetime, datetime]]:
    """Each day's hours as moments, the past cut off (today starts now, on the quarter hour)."""
    found = []
    for day in days:
        first = datetime.combine(day, time()) + timedelta(minutes=start)
        last = datetime.combine(day, time()) + timedelta(minutes=end)
        first = max(first, _quarter(now))
        if first < last:
            found.append((first, last))
    return found


def free_in(spans: list[tuple[datetime, datetime]], busy: list[Busy],
            minutes: int) -> list[tuple[datetime, datetime]]:  # fmt: skip
    """The parts of ``spans`` no busy event covers, each at least ``minutes`` long."""
    free: list[tuple[datetime, datetime]] = []
    for first, last in spans:
        cursor = first
        for event in busy:
            if event.end <= cursor or event.start >= last:
                continue
            if event.start > cursor:
                free.append((cursor, min(event.start, last)))
            cursor = max(cursor, event.end)
            if cursor >= last:
                break
        if cursor < last:
            free.append((cursor, last))
    need = timedelta(minutes=minutes)
    return [(a, b) for a, b in free if b - a >= need]


def length(span: tuple[datetime, datetime]) -> str:
    total = int((span[1] - span[0]).total_seconds() // 60)
    hours, minutes = divmod(total, 60)
    if hours and minutes:
        return f"{hours} h {minutes} min"
    return f"{hours} h" if hours else f"{minutes} min"


def slot_said(span: tuple[datetime, datetime]) -> str:
    return f"{span[0]:%a %d %b} {span[0]:%H:%M}-{span[1]:%H:%M} ({length(span)})"


def said_title(title: str) -> str:
    """The event's title when the egress gate rates it NORMAL, else "a private event"."""
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate, Sensitivity, exceeds

    level = EgressGate(Redactor()).classify(title).level
    return "a private event" if exceeds(level, Sensitivity.NORMAL) else f"'{title}'"


def free_slots(
    asked: str = "", window: str = "", minutes: int = 30, at: str = ""
) -> dict[str, Any]:
    """gcal.free_slots' handler: the free slots in the window, or whether one moment is free."""
    from vesper.core import slotwords

    now = _now()
    try:
        days, start, end = slotwords.parse(window) if window else (None, 0, 0)
    except ValueError as error:
        raise PreconditionError(str(error)) from None
    if days is None:
        default = slotwords.window("", now)
        days, start, end = list(default.days), default.start, default.end
    session = _session()
    if at:
        moment = datetime.fromisoformat(at)
        busy = busy_between(session, moment - timedelta(hours=12), moment + timedelta(hours=12))
        covering = [b for b in busy if b.start <= moment < b.end]
        if covering:
            names = ", ".join(f"{said_title(b.title)} {b.start:%H:%M}-{b.end:%H:%M}"
                              for b in covering)  # fmt: skip
            said = f"At {moment:%H:%M} on {moment:%a %d %b} you are busy: {names}."
            return {"said": said, "free": False, "at": moment.isoformat(timespec="minutes"),
                    "slots": [], "busy": [_span(b) for b in covering]}  # fmt: skip
        after = [b.start for b in busy if b.start > moment]
        until = min(after) if after else None
        said = f"At {moment:%H:%M} on {moment:%a %d %b} you are free" + (
            f", until {until:%H:%M}." if until and until.date() == moment.date() else "."
        )
        return {"said": said, "free": True, "at": moment.isoformat(timespec="minutes"),
                "slots": [], "busy": []}  # fmt: skip
    spans = windows(days, start, end, now)
    if not spans:
        raise PreconditionError("those hours have already passed: name a later day or time")
    busy = busy_between(session, spans[0][0], spans[-1][1])
    slots = free_in(spans, busy, minutes)
    listed = [slot_said(span) for span in slots]
    hours_said = f"{start // 60}:{start % 60:02d}-{end // 60}:{end % 60:02d}"
    first, last = days[0], days[-1]
    when = f"{first:%a %d %b}" if first == last else f"{first:%a %d %b} to {last:%a %d %b}"
    if slots:
        said = (
            f"Free {minutes} minutes or more, {when}, {hours_said}: "
            + _joined([f"{s[0]:%a} {s[0]:%H:%M}-{s[1]:%H:%M}" for s in slots[:8]])
            + (f", and {len(slots) - 8} more" if len(slots) > 8 else "")
            + "."
        )
    else:
        said = f"No free {minutes} minutes {when}, {hours_said}: every part of it is taken."
    spans_said = [{"start": a.isoformat(timespec="minutes"), "end": b.isoformat(timespec="minutes")}
                  for a, b in slots]  # fmt: skip
    return {"said": said, "slots": listed, "spans": spans_said, "free": bool(slots),
            "window": window or _param(days, start, end), "minutes": minutes,
            "busy": [_span(b) for b in busy]}  # fmt: skip


def _param(days: list[date], start: int, end: int) -> str:
    """The window as its parameter reads (``slotwords.Window.as_param``), for the check."""
    first, last = days[0], days[-1]
    span = first.isoformat() if first == last else f"{first.isoformat()}..{last.isoformat()}"
    return f"{span}@{start // 60:02d}:{start % 60:02d}-{end // 60:02d}:{end % 60:02d}"


def _span(busy: Busy) -> dict[str, str]:
    """A busy interval for the check: its times, never its title."""
    return {"start": busy.start.isoformat(timespec="minutes"),
            "end": busy.end.isoformat(timespec="minutes")}  # fmt: skip


def _joined(parts: list[str]) -> str:
    if len(parts) <= 1:
        return "".join(parts)
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def free_egress(window: str = "", **_: object) -> list[tuple[str, str]]:
    """What leaves: the window's times, to read the calendar's events in it."""
    return [(f"the times {window or 'of today'}, to read your calendar's events", HOST)]
