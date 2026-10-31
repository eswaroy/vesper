"""``gcal.create_event``, ``gcal.move_event``, ``gcal.cancel_event``: the owner's live Google
Calendar (2026-10-09; documents/google-integration-decision.md).

ACTIONs in two phases, like every ACTION here. **The plan** reads, and changes nothing:
- a create is composed from the request's own words (``core/eventwords``: no time without am or
  pm, attendees only as written email addresses);
- a move or a cancel **finds the real event first**, in the calendar itself (read-only). None
  found, or more than one, is a question, never a pick. An event the owner does not organise is
  refused (its organiser changes it).
The gate shows the event as Google holds it, with its time and who else is on it. **Apply**
makes exactly that change, once, through the undo journal's ``remote`` primitive, with
``If-Match``: an event that changed after the plan read it is never touched.

**Telling other people cannot be taken back.** An event with any other attendee makes Google
send an invitation, an update or a cancellation. The planned change says how many people
(``notifies``); the gate then raises the level to IRREVERSIBLE and always asks: no ``--yes``, no
trigger, no spoken yes. Such a change is journalled but never reversed. With nobody else on it,
``vesper undo`` deletes a created event, moves a moved one back, or restores a cancelled one,
each only if the event is still exactly as vesper left it (its etag).

Every call goes through ``google.Session`` (HIGH ceiling: a CRITICAL value never leaves).
"""

import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

from vesper.capabilities.actions.filesystem import PlanError
from vesper.capabilities.errors import CapabilityError

API = "https://www.googleapis.com/calendar/v3"
HOST = "www.googleapis.com"
SERVICE = "Google Calendar"
CALENDAR = "primary"
DEFAULT_MINUTES = 60
SEARCH_DAYS = 366
MAX_TITLE = 200
MAX_ATTENDEES = 50
LISTED = 5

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


# ------------------------------------------------------------------ what the gate shows
@dataclass(frozen=True, slots=True)
class EventChange:
    operation: str  # create | move | cancel
    title: str
    when: str  # "Fri 09 Oct, 10:00-11:00", "Mon 12 Oct, all day"
    before: str = ""  # a move: where it was
    attendees: tuple[str, ...] = ()  # the other people Google will tell
    repeating: bool = False
    note: str = ""
    service: str = SERVICE

    @property
    def notifies(self) -> int:
        return len(self.attendees)

    @property
    def target(self) -> Path:  # the gate's lists read ``describe``; this keeps as_dict honest
        return Path(SERVICE)

    def describe(self) -> str:
        once = ", this one time of a repeating event" if self.repeating else ""
        note = f" ({self.note})" if self.note else ""
        if self.operation == "create":
            said = f"create the event '{self.title}' in your {SERVICE}: {self.when}{note}"
        elif self.operation == "move":
            said = f"move '{self.title}'{once} in your {SERVICE} from {self.before} to {self.when}"
        else:
            said = f"cancel '{self.title}'{once} in your {SERVICE} ({self.when})"
        if self.attendees:
            verb = "invite" if self.operation == "create" else "and Google tells"
            said += f", {verb} {', '.join(self.attendees)}"
        return said

    def as_dict(self) -> dict[str, Any]:
        return {"operation": self.operation, "target": SERVICE, "notifies": self.notifies}


@dataclass(slots=True)
class EventPlan:
    operation: str
    changes: list[EventChange] = field(default_factory=list)
    body: dict[str, Any] = field(default_factory=dict)  # what is sent
    event_id: str = ""
    etag: str = ""  # the version the plan read: the change is made only to that one
    prior: dict[str, Any] | None = None  # what undo puts back
    summary: str = ""  # how the journal names it

    @property
    def notifies(self) -> int:
        return sum(change.notifies for change in self.changes)

    def as_trace_detail(self) -> dict[str, Any]:
        """For ``plan_json``: which event and when, how many are told; never the title."""
        title = self.changes[0].title if self.changes else ""
        return {"gcal": {
            "operation": self.operation, "event": self.event_id or None,
            "start": self.body.get("start"), "end": self.body.get("end"),
            "notifies": self.notifies,
            "title_sha256": hashlib.sha256(title.encode()).hexdigest(),
        }}  # fmt: skip


def event_egress(
    title: str = "", attendees: list[str] | None = None, **_: object
) -> list[tuple[str, str]]:
    """What a create sends, and where (shown as ``sends``; checked at the spec's ceiling)."""
    sends = [(f"the event '{title}' and its time", HOST)]
    if attendees:
        sends.append((f"the addresses {', '.join(attendees)}, whom Google then emails", HOST))
    return sends


def focus_egress(window: str = "", title: str = "", **_: object) -> list[tuple[str, str]]:
    """What a focus block sends: the window's times to read the calendar, then the event."""
    return [(f"the times {window or 'of today'}, to find a free slot", HOST),
            (f"the event '{title or 'Focus time'}' and its time", HOST)]  # fmt: skip


def find_egress(event: str = "", **_: object) -> list[tuple[str, str]]:
    """What a move or cancel sends: the words to find the event, then the change itself."""
    return [(f"the words '{event}' to find the event, then the change", HOST)]


# ------------------------------------------------------------------ times
def _rfc3339(at: datetime) -> str:
    return at.astimezone().isoformat(timespec="seconds")


def _start_of(value: dict[str, Any]) -> datetime | date:
    """A Google start or end as local time (naive), or a date for an all-day event."""
    if value.get("dateTime"):
        return datetime.fromisoformat(value["dateTime"]).astimezone().replace(tzinfo=None)
    return date.fromisoformat(value["date"])


def _when(start: datetime | date, end: datetime | date) -> str:
    if isinstance(start, datetime) and isinstance(end, datetime):
        if start.date() == end.date():
            return f"{start:%a %d %b}, {start:%H:%M}-{end:%H:%M}"
        return f"{start:%a %d %b %H:%M} - {end:%a %d %b %H:%M}"
    last = end - timedelta(days=1) if isinstance(end, date) else end
    if last == start:
        return f"{start:%a %d %b}, all day"
    return f"{start:%a %d %b} - {last:%a %d %b}, all day"


def _value(at: datetime | date, keep: dict[str, Any] | None = None) -> dict[str, Any]:
    if isinstance(at, datetime):
        value = {"dateTime": _rfc3339(at)}
        if keep and keep.get("timeZone"):
            value["timeZone"] = keep["timeZone"]  # a repeating event keeps its own zone
        return value
    return {"date": at.isoformat()}


def _others(event: dict[str, Any]) -> tuple[str, ...]:
    """The people on an event besides the owner: Google tells each of them of a change."""
    return tuple(
        str(person.get("email") or "").lower()
        for person in event.get("attendees") or []
        if not person.get("self") and not person.get("resource") and person.get("email")
    )


def _check_words(text: str) -> None:
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate, Sensitivity, exceeds

    result = EgressGate(Redactor()).classify(text)
    if exceeds(result.level, Sensitivity.HIGH):
        raise PlanError(
            f"this would put something rated {result.level} ({', '.join(result.kinds)}) in your "
            "calendar; vesper never sends that. Take it out and ask again"
        )


# ------------------------------------------------------------------ creating
def plan_create(
    title: str, start: str, minutes: int = 0, attendees: list[str] | None = None
) -> EventPlan:
    """The one event to make, exactly. No network."""
    from vesper.core.eventwords import EMAIL

    title = " ".join(str(title or "").split())
    if not title:
        raise PlanError("say what the event is")
    if len(title) > MAX_TITLE:
        raise PlanError(f"an event's name here is at most {MAX_TITLE} characters")
    people = tuple(dict.fromkeys(str(a).strip().lower() for a in attendees or []))
    if len(people) > MAX_ATTENDEES:
        raise PlanError(f"at most {MAX_ATTENDEES} people are invited from here")
    bad = [person for person in people if not EMAIL.fullmatch(person)]
    if bad:
        raise PlanError(f"{', '.join(bad)} is not an email address; people are invited by address")
    _check_words(" ".join((title, *people)))
    try:
        begins: datetime | date = (
            date.fromisoformat(start) if len(start) == 10 else datetime.fromisoformat(start)
        )
    except (TypeError, ValueError):
        raise PlanError(f"{start!r} is not a time vesper can read") from None
    note = ""
    if isinstance(begins, datetime):
        length = int(minutes or 0)
        if length <= 0:
            length, note = DEFAULT_MINUTES, "1 hour: no length was said"
        if length > 24 * 60:
            raise PlanError("an event here lasts at most a day")
        ends: datetime | date = begins + timedelta(minutes=length)
        if begins < _now():
            note = ", ".join(filter(None, (note, "it is in the past")))
    else:
        if minutes:
            raise PlanError("a length needs a start time: say when it starts, with am or pm")
        ends = begins + timedelta(days=1)
    body: dict[str, Any] = {"summary": title, "start": _value(begins), "end": _value(ends)}
    if people:
        body["attendees"] = [{"email": person} for person in people]
    change = EventChange("create", title, _when(begins, ends), attendees=people, note=note)
    summary = f"event '{title}', {_when(begins, ends)}"
    return EventPlan("create", [change], body, summary=summary)


# ------------------------------------------------------------------ finding a real event
def find_event(session: Any, words: str) -> dict[str, Any]:
    """The one event in the owner's calendar these words name; a question otherwise."""
    from vesper.core.eventwords import event_ref

    ref = event_ref(words, _now())
    if ref.notes and ref.day is None:
        raise PlanError("; ".join(ref.notes))
    today = datetime.combine(_now().date(), datetime.min.time())
    if ref.day is not None:
        first = datetime.combine(ref.day, datetime.min.time())
        last, window = first + timedelta(days=1), f"on {first:%a %d %b}"
    else:
        first, last, window = today, today + timedelta(days=SEARCH_DAYS), "in the next year"
    query = {"singleEvents": "true", "orderBy": "startTime", "maxResults": "50",
             "timeMin": _rfc3339(first), "timeMax": _rfc3339(last)}  # fmt: skip
    if ref.words:
        query["q"] = " ".join(ref.words)
    answer = session.call("GET", f"{API}/calendars/{CALENDAR}/events?{urlencode(query)}")
    found = []
    for event in answer.get("items") or []:
        if event.get("status") == "cancelled" or not event.get("start"):
            continue
        people = {str(p.get("email") or "").lower() for p in event.get("attendees") or []}
        if ref.matches(str(event.get("summary") or ""), people, _start_of(event["start"])):
            found.append(event)
    if not found:
        raise PlanError(
            f"no event in your {SERVICE} {window} matches '{ref.text}': check its name or day"
        )
    if len(found) > 1:
        listed = "; ".join(_named(e) for e in found[:LISTED])
        more = f" and {len(found) - LISTED} more" if len(found) > LISTED else ""
        raise PlanError(
            f"{len(found)} events match '{ref.text}': {listed}{more}. Say which: its day, its "
            "time, or more of its words"
        )
    event = found[0]
    if not (event.get("organizer") or {}).get("self"):
        raise PlanError(
            f"'{event.get('summary')}' is organised by someone else: change it in {SERVICE}, "
            "or ask its organiser"
        )
    return event


def _named(event: dict[str, Any]) -> str:
    when = _when(_start_of(event["start"]), _start_of(event["end"]))
    return f"'{event.get('summary') or '(no title)'}' {when}"


def plan_move(event: str, to: str) -> EventPlan:
    """The real event, and where it goes. Reads the calendar; changes nothing."""
    from vesper.core.eventwords import new_start

    found = find_event(_session(), event)
    start, end = _start_of(found["start"]), _start_of(found["end"])
    moved, notes = new_start(to, start, now=_now())
    if moved is None:
        raise PlanError("; ".join(notes))
    if moved == start:
        raise PlanError(f"'{found.get('summary')}' is already at {_when(start, end)}")
    moved_end = moved + (end - start)  # the same length
    title = str(found.get("summary") or "(no title)")
    change = EventChange(
        "move", title, _when(moved, moved_end), before=_when(start, end),
        attendees=_others(found), repeating=bool(found.get("recurringEventId")),
    )  # fmt: skip
    body = {"start": _value(moved, found["start"]), "end": _value(moved_end, found["end"])}
    prior = {"start": found["start"], "end": found["end"]}
    return EventPlan("move", [change], body, str(found["id"]), str(found.get("etag") or ""),
                     prior, f"event '{title}', moved from {_when(start, end)}")  # fmt: skip


def plan_cancel(event: str) -> EventPlan:
    """The real event to cancel. Reads the calendar; changes nothing."""
    found = find_event(_session(), event)
    start, end = _start_of(found["start"]), _start_of(found["end"])
    title = str(found.get("summary") or "(no title)")
    change = EventChange("cancel", title, _when(start, end), attendees=_others(found),
                         repeating=bool(found.get("recurringEventId")))  # fmt: skip
    return EventPlan("cancel", [change], {}, str(found["id"]), str(found.get("etag") or ""),
                     {"status": found.get("status") or "confirmed"},
                     f"event '{title}', {_when(start, end)}")  # fmt: skip


# ------------------------------------------------------------------ applying
def _event_url(event_id: str, updates: str) -> str:
    return f"{API}/calendars/{CALENDAR}/events/{quote(event_id, safe='')}?sendUpdates={updates}"


def _guarded(call: Any) -> Any:
    from vesper.capabilities.tools.web import ServiceRefused

    try:
        return call()
    except ServiceRefused as error:
        if error.status == 412:
            raise ChangedBeforeApply(
                f"the event changed in {SERVICE} after vesper read it; nothing was changed. "
                "Ask again to see it as it is now"
            ) from None
        raise


class ChangedBeforeApply(CapabilityError):
    """Google's precondition response proves this mutation did not run."""

    remote_not_applied = True


class EventAction:
    """The three handlers share this: calling plans; ``apply`` makes exactly that plan, once."""

    operation = ""

    def __call__(self, **params: Any) -> EventPlan:
        return self.plan(**params)

    def plan(self, **params: Any) -> EventPlan:
        raise NotImplementedError

    def apply(self, plan: EventPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        session = _session()
        updates = "all" if plan.notifies else "none"
        confirmed: dict[str, Any] = {}

        def change() -> dict[str, Any]:
            if plan.operation == "create":
                made = session.call(
                    "POST", f"{API}/calendars/{CALENDAR}/events?sendUpdates={updates}", plan.body
                )
                confirmed.update(made)
                return {"resource": made.get("id"), "etag": made.get("etag")}
            if plan.operation == "move":
                moved = _guarded(lambda: session.call(
                    "PATCH", _event_url(plan.event_id, updates), plan.body,
                    headers={"If-Match": plan.etag},
                ))  # fmt: skip
                confirmed.update(moved)
                return {"resource": plan.event_id, "etag": moved.get("etag")}
            _guarded(lambda: session.call(
                "DELETE", _event_url(plan.event_id, updates), headers={"If-Match": plan.etag}
            ))  # fmt: skip
            gone = session.call("GET", _event_url(plan.event_id, "none").split("?")[0])
            confirmed.update(gone)
            return {"resource": plan.event_id, "etag": gone.get("etag")}

        entry = journal.remote(
            trace_id, service="gcal", operation=plan.operation,
            resource=plan.event_id or "(new)", summary=plan.summary, prior_state=plan.prior,
            call=change, reversible=not plan.notifies,
        )  # fmt: skip
        return _result(plan, confirmed, entry)


def _result(plan: EventPlan, confirmed: dict[str, Any], entry: Any) -> dict[str, Any]:
    change = plan.changes[0]
    if plan.notifies:
        undo = f"It cannot be taken back: {SERVICE} has told {change.notifies} other people."
    else:
        undo = {"create": "vesper undo deletes it.", "move": "vesper undo moves it back.",
                "cancel": "vesper undo restores it."}[plan.operation]  # fmt: skip
    did = {"create": "Created", "move": "Moved", "cancel": "Cancelled"}[plan.operation]
    said = change.describe().split(" ", 1)[1]  # "the event 'x' in your Google Calendar: ..."
    return {
        "done": f"{did} {said}. {undo}",
        "link": confirmed.get("htmlLink") or "",
        "changed": [
            {
                "operation": plan.operation,
                "event": confirmed.get("id") or plan.event_id,
                "planned": {
                    "summary": change.title,
                    "start": plan.body.get("start"),
                    "end": plan.body.get("end"),
                    "notifies": change.notifies,
                },  # fmt: skip
                "confirmed": {
                    "summary": confirmed.get("summary"),
                    "start": confirmed.get("start"),
                    "end": confirmed.get("end"),
                    "status": confirmed.get("status"),
                    "attendees": sorted(_others(confirmed)) if plan.operation == "create" else None,
                },
            }
        ],  # fmt: skip
        "journal": {"id": entry.id, "status": entry.status, "reversible": entry.reversible},
    }


class CreateEvent(EventAction):
    operation = "create"

    def plan(self, title: str = "", start: str = "", minutes: int = 0,
             attendees: list[str] | None = None) -> EventPlan:  # fmt: skip
        return plan_create(title, start, minutes, attendees)


class MoveEvent(EventAction):
    operation = "move"

    def plan(self, event: str = "", to: str = "") -> EventPlan:
        return plan_move(event, to)


class CancelEvent(EventAction):
    operation = "cancel"

    def plan(self, event: str = "") -> EventPlan:
        return plan_cancel(event)


class BlockFocus(EventAction):
    """``gcal.block_focus`` (2026-10-17, feature 9 of documents/engineer-features.md): focus time
    made as an event nobody else is on, in the first free slot of the window as long as asked
    (``gcal.free_slots``' own arithmetic), or at the time the words say. The gate shows the exact
    time before anything is made; ``vesper undo`` deletes it, as it does any event vesper made."""

    operation = "create"

    def plan(self, asked: str = "", window: str = "", minutes: int = 0, start: str = "",
             title: str = "") -> EventPlan:  # fmt: skip
        from dataclasses import replace

        from vesper.capabilities.tools import gcalfree
        from vesper.core import slotwords

        length = max(15, min(int(minutes or slotwords.FOCUS_MINUTES), slotwords.MAX_MINUTES))
        session = _session()
        if start:
            try:
                begins = datetime.fromisoformat(start)
            except ValueError:
                raise PlanError(f"{start!r} is not a time vesper can read") from None
            busy = gcalfree.busy_between(session, begins, begins + timedelta(minutes=length))
            where = (
                "it overlaps " + ", ".join(gcalfree.said_title(b.title) for b in busy[:3])
                if busy
                else ""
            )
        else:
            now = _now()
            try:
                days, first, last = slotwords.parse(window) if window else (None, 0, 0)
            except ValueError as error:
                raise PlanError(str(error)) from None
            if days is None:
                default = slotwords.window("", now)
                days, first, last = list(default.days), default.start, default.end
            spans = gcalfree.windows(days, first, last, now)
            if not spans:
                raise PlanError("those hours have already passed: name a later day or time")
            busy = gcalfree.busy_between(session, spans[0][0], spans[-1][1])
            slots = gcalfree.free_in(spans, busy, length)
            if not slots:
                raise PlanError(
                    f"no free {length} minutes in that window ({spans[0][0]:%a %d %b} "
                    f"{first // 60}:{first % 60:02d}-{last // 60}:{last % 60:02d}): name another "
                    "day, other hours or a shorter time"
                )
            begins = slots[0][0]
            where = f"the first free {length} minutes there"
        if not minutes:
            where = ", ".join(filter(None, ("1 hour: no length was said", where)))
        plan = plan_create(title or "Focus time", begins.isoformat(timespec="minutes"), length)
        plan.body["transparency"] = "opaque"  # busy: the point of blocking it
        plan.body["description"] = "Focus time, blocked by vesper."
        change = plan.changes[0]
        plan.changes[0] = replace(change, note=", ".join(filter(None, (change.note, where))))
        return plan


create_event = CreateEvent()
move_event = MoveEvent()
cancel_event = CancelEvent()
block_focus = BlockFocus()


# ------------------------------------------------------------------ vesper undo
class Reverser:
    """Takes back a change to an event nobody else is on, only if it is as vesper left it."""

    def describe(self, entry: Any) -> str:
        if entry.operation == "move":
            before = entry.prior_state or {}
            when = _when(_start_of(before["start"]), _start_of(before["end"])) if before else ""
            return f"move it back to {when}" if when else "move it back"
        return {"create": "delete the event", "cancel": "restore the event"}.get(
            entry.operation, "take it back"
        )

    def _now_as(self, entry: Any) -> dict[str, Any]:
        from vesper.capabilities.tools.web import ServiceRefused

        try:
            return _session().call("GET", _event_url(entry.resource, "none").split("?")[0])
        except ServiceRefused as error:
            if error.status in (404, 410):
                return {}
            raise

    def check(self, entry: Any) -> str:
        now = self._now_as(entry)
        if not now:
            return f"it is gone from {SERVICE}"
        cancelled = now.get("status") == "cancelled"
        if entry.operation == "cancel" and not cancelled:
            return f"it is no longer cancelled in {SERVICE}"
        if entry.operation != "cancel" and cancelled:
            return f"it was cancelled in {SERVICE} since"
        if now.get("etag") != (entry.after_state or {}).get("etag"):
            return f"it was changed in {SERVICE} after vesper changed it; it is left as it is"
        return ""

    def reverse(self, entry: Any) -> dict[str, Any] | None:
        """The compensating call, made only to the version vesper left; returns what it left."""
        session = _session()
        url = _event_url(entry.resource, "none")
        version = {"If-Match": str((entry.after_state or {}).get("etag") or "")}
        if entry.operation == "create":
            _guarded(lambda: session.call("DELETE", url, headers=version))
            return None
        if entry.operation == "move":
            prior = entry.prior_state or {}
            back = {"start": prior["start"], "end": prior["end"]}
            return _guarded(lambda: session.call("PATCH", url, back, headers=version))
        restore = {"status": "confirmed"}
        return _guarded(lambda: session.call("PATCH", url, restore, headers=version))


def reverser() -> Reverser:
    return Reverser()
