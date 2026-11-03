"""Realistic day planning for commitments, by rules (W07, documents/commitments.md).

Pure and deterministic: given the open commitments, the calendar's busy times, the blocks
already booked for commitments and the owner's planning preferences, ``plan`` proposes work
blocks, says plainly what cannot fit and why, finds booked blocks a later event now overlaps
and proposes where each could move, and names the risks. No model, no network, no clock of
its own (``now`` is given). Nothing here changes a calendar: a proposal is booked only by
``commitments.book``, through the gate, one event at a time.

**How time is given out** (earliest deadline first, the textbook rule for meeting deadlines on
one worker, Liu & Layland 1973; ties by priority then age):

1. Prerequisites first: work is ordered so a commitment is planned after what it waits on, and
   its blocks start after theirs end. A prerequisite with no planned time (no effort said, no
   deadline, waiting on someone) leaves the work after it **tentative**, said.
2. A booked block counts toward its commitment's effort; a booked block an event now overlaps
   is a conflict, and the first free slot of its length before the deadline is proposed.
3. Blocks go into focus hours first, then the rest of the working day, between ``min_block``
   and ``max_block`` minutes, on the quarter hour, only on working days.
4. What does not fit says how much is missing and how much was free.

Waiting on a person, no effort, or no deadline: not planned, and said so.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any

QUARTER = 15
Span = tuple[datetime, datetime]
MAX_DAYS = 14


@dataclass(frozen=True, slots=True)
class Preferences:
    work: tuple[int, int] = (9 * 60, 18 * 60)  # minutes after midnight
    focus: tuple[int, int] | None = None  # preferred hours for work blocks
    workdays: frozenset[int] = frozenset({0, 1, 2, 3, 4})  # Monday = 0
    min_block: int = 30
    max_block: int = 120
    notes: tuple[str, ...] = ()  # where each value came from, or why one was not read

    def said(self) -> str:
        days = "every day" if len(self.workdays) == 7 else (
            "weekdays" if self.workdays == frozenset(range(5)) else
            ", ".join(("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")[d]
                      for d in sorted(self.workdays)))  # fmt: skip
        focus = f", focus {_hm(self.focus[0])}-{_hm(self.focus[1])}" if self.focus else ""
        return (f"working {_hm(self.work[0])}-{_hm(self.work[1])} {days}{focus}, blocks "
                f"{self.min_block}-{self.max_block} min")  # fmt: skip


@dataclass(frozen=True, slots=True)
class Work:
    """One open commitment, as the planner sees it."""

    id: int
    text: str
    due: datetime | None  # naive local
    due_has_time: bool
    effort: int | None  # minutes
    priority: str = "normal"
    start_after: datetime | None = None
    needs: tuple[int, ...] = ()  # prerequisites not done yet
    waiting: bool = False
    created: float = 0.0


@dataclass(frozen=True, slots=True)
class Booked:
    commitment_id: int
    event_id: str
    start: datetime
    end: datetime


@dataclass(frozen=True, slots=True)
class Proposal:
    number: int
    operation: str  # create | move
    commitment_id: int
    start: datetime
    end: datetime
    focus: bool
    event_id: str = ""  # a move: the booked block's event
    tentative: str = ""  # "after commitment 4 is done", when its prerequisite has no time

    def as_dict(self) -> dict[str, Any]:
        return {"number": self.number, "operation": self.operation,
                "commitment": self.commitment_id,
                "start": self.start.isoformat(timespec="minutes"),
                "end": self.end.isoformat(timespec="minutes"), "focus": self.focus,
                "event": self.event_id, "tentative": self.tentative}  # fmt: skip


@dataclass(slots=True)
class Outcome:
    commitment_id: int
    state: str  # fits | partly | cannot_fit | overdue | not_planned | tentative | booked
    reason: str
    planned: int = 0  # minutes proposed now
    booked: int = 0  # minutes already booked
    finish: datetime | None = None  # when its last block ends


@dataclass(slots=True)
class Plan:
    proposals: list[Proposal] = field(default_factory=list)
    outcomes: dict[int, Outcome] = field(default_factory=dict)
    conflicts: list[dict[str, Any]] = field(default_factory=list)
    risks: list[dict[str, Any]] = field(default_factory=list)
    free_minutes: int = 0
    horizon: tuple[date, date] | None = None


# ------------------------------------------------------------------ preferences
_CLOCK = re.compile(r"(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)?", re.I)
_RANGE = re.compile(r"(\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?)?)\s*(?:-|–|to|until|till)\s*"
                    r"(\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?)?)", re.I)  # fmt: skip
_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_MINUTES = re.compile(r"(\d{1,3})\s*(h|hours?|hrs?|m|min|mins|minutes?)\b", re.I)
KEYS = ("planning.work_hours", "planning.focus_hours", "planning.workdays",
        "planning.max_block", "planning.min_block")  # fmt: skip


def _minutes_of(written: str, pm_hint: bool | None) -> int | None:
    match = _CLOCK.fullmatch(written.strip())
    if match is None:
        return None
    hour, minute, half = int(match.group(1)), int(match.group(2) or 0), match.group(3)
    if minute > 59:
        return None
    if half:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if half.lower().startswith("p") else 0)
    elif hour > 24 or (match.group(2) is None and pm_hint is None):
        return None  # "9-5" with no am/pm and no 24-hour minutes: not guessed
    return hour * 60 + minute


def time_range(text: str) -> tuple[int, int] | None:
    """ "09:00-17:30", "9am to 5pm", "9am-12pm": a range of the day, or None (never guessed)."""
    match = _RANGE.search(text)
    if match is None:
        return None
    first, last = match.group(1), match.group(2)
    second_half = re.search(r"[ap]\.?m", last, re.I)
    hint = None if not second_half else second_half.group(0).lower().startswith("p")
    if not re.search(r"[ap]\.?m", first, re.I) and second_half and ":" not in first:
        # "1-3pm" is afternoon throughout, "9-5pm" and "9-12pm" begin in the morning.
        later = int(re.match(r"\d+", last.strip()).group(0))  # type: ignore[union-attr]
        same = int(first) < later and later != 12
        first += " " + (second_half.group(0) if same else ("am" if hint else "pm"))
    start, end = _minutes_of(first, hint), _minutes_of(last, hint)
    if start is None or end is None or not 0 <= start < end <= 24 * 60:
        return None
    return start, end


def workdays(text: str) -> frozenset[int] | None:
    lowered = text.lower()
    if re.search(r"\bevery\s*day\b|\bdaily\b|\ball\s+week\b", lowered):
        return frozenset(range(7))
    if re.search(r"\bweekdays?\b|\bmon(?:day)?\s*(?:-|to|–)\s*fri(?:day)?\b", lowered):
        return frozenset(range(5))
    found = {_DAYS.index(d[:3]) for d in re.findall(
        r"\b(mon|tue|wed|thu|fri|sat|sun)[a-z]*\b", lowered)}  # fmt: skip
    return frozenset(found) or None


def minutes(text: str) -> int | None:
    match = _MINUTES.search(text)
    if match is None:
        return None
    count = int(match.group(1))
    return count * 60 if match.group(2).lower().startswith("h") else count


def preferences(values: dict[str, str]) -> Preferences:
    """The planning preferences from the owner's keyed facts (W05: ``vesper memory keep
    "Work 9am-6pm" --key planning.work_hours``), each read by rule; one that cannot be read is
    left at its default and said."""
    base = Preferences()
    work, focus, days = base.work, base.focus, base.workdays
    low, high = base.min_block, base.max_block
    notes: list[str] = []

    def unread(key: str) -> None:
        notes.append(f"{key} was not read (say it like \"9am-6pm\", \"weekdays\", \"90 min\"), "
                     "so the default is used")  # fmt: skip

    if "planning.work_hours" in values:
        work = time_range(values["planning.work_hours"]) or (unread("planning.work_hours") or work)
    if "planning.focus_hours" in values:
        found = time_range(values["planning.focus_hours"])
        focus = found if found else (unread("planning.focus_hours") or focus)
    if "planning.workdays" in values:
        days = workdays(values["planning.workdays"]) or (unread("planning.workdays") or days)
    if "planning.max_block" in values:
        high = minutes(values["planning.max_block"]) or (unread("planning.max_block") or high)
    if "planning.min_block" in values:
        low = minutes(values["planning.min_block"]) or (unread("planning.min_block") or low)
    if low > high:
        notes.append("the shortest block is longer than the longest, so the defaults are used")
        low, high = base.min_block, base.max_block
    if focus is not None and not (work[0] <= focus[0] < focus[1] <= work[1]):
        notes.append("the focus hours are outside the working hours, so they are not used")
        focus = None
    return Preferences(work, focus, days, low, high, tuple(notes))


# ------------------------------------------------------------------ time arithmetic
def _hm(total: int) -> str:
    return f"{total // 60:02d}:{total % 60:02d}"


def _quarter(at: datetime) -> datetime:
    at = at.replace(second=0, microsecond=0)
    return at + timedelta(minutes=(-at.minute) % QUARTER)


def _length(first: datetime, last: datetime) -> int:
    return max(0, int((last - first).total_seconds() // 60))


def said_minutes(total: int) -> str:
    hours, rest = divmod(int(total), 60)
    if hours and rest:
        return f"{hours} h {rest} min"
    return f"{hours} h" if hours else f"{rest} min"


def deadline_of(work: Work, prefs: Preferences) -> datetime | None:
    """When the work must be finished: its time, or the end of the working day it is due."""
    if work.due is None:
        return None
    if work.due_has_time:
        return work.due
    return datetime.combine(work.due.date(), time()) + timedelta(minutes=prefs.work[1])


def free_time(now: datetime, last_day: date, busy: Sequence[Span],
              prefs: Preferences) -> list[Span]:  # fmt: skip
    """The working hours from now to the end of ``last_day``, without the busy times."""
    spans: list[Span] = []
    day = now.date()
    while day <= last_day:
        if day.weekday() in prefs.workdays:
            first = datetime.combine(day, time()) + timedelta(minutes=prefs.work[0])
            last = datetime.combine(day, time()) + timedelta(minutes=prefs.work[1])
            first = max(first, _quarter(now))
            if first < last:
                spans.append((first, last))
        day += timedelta(days=1)
    return _without(spans, busy)


def _without(spans: Iterable[Span],
             busy: Sequence[Span]) -> list[Span]:  # fmt: skip
    taken = sorted(busy)
    free: list[Span] = []
    for first, last in spans:
        cursor = first
        for start, end in taken:
            if end <= cursor or start >= last:
                continue
            if start > cursor:
                free.append((cursor, min(start, last)))
            cursor = max(cursor, end)
            if cursor >= last:
                break
        if cursor < last:
            free.append((cursor, last))
    return [(a, b) for a, b in free if b > a]


def _focus_part(span: Span, prefs: Preferences) -> Span | None:  # noqa: E501 - one signature
    if prefs.focus is None:
        return None
    day = datetime.combine(span[0].date(), time())
    first = max(span[0], day + timedelta(minutes=prefs.focus[0]))
    last = min(span[1], day + timedelta(minutes=prefs.focus[1]))
    return (first, last) if first < last else None


def _order(work: Sequence[Work]) -> list[Work]:
    """Prerequisites first, then earliest deadline, then priority, then the oldest."""
    rank = {"high": 0, "normal": 1, "low": 2}
    by_id = {w.id: w for w in work}

    def key(w: Work) -> tuple[Any, ...]:
        return (w.due is None, w.due or datetime.max, rank.get(w.priority, 1), w.created, w.id)

    placed: list[Work] = []
    seen: set[int] = set()

    def visit(item: Work, trail: frozenset[int]) -> None:
        if item.id in seen or item.id in trail:
            return
        for needed in sorted((by_id[n] for n in item.needs if n in by_id), key=key):
            visit(needed, trail | {item.id})
        seen.add(item.id)
        placed.append(item)

    for item in sorted(work, key=key):
        visit(item, frozenset())
    return placed


# ------------------------------------------------------------------ the plan
def plan(now: datetime, work: Sequence[Work], busy: Sequence[Span],
         booked: Sequence[Booked], prefs: Preferences, *,
         prerequisites_late: dict[int, list[int]] | None = None) -> Plan:  # fmt: skip
    """Proposals, outcomes, conflicts and risks for the open work (see the module's rules)."""
    result = Plan()
    deadlines = {w.id: deadline_of(w, prefs) for w in work}
    dated = [d for d in deadlines.values() if d is not None]
    last_day = min(max(dated).date(), now.date() + timedelta(days=MAX_DAYS)) if dated else (
        now.date() + timedelta(days=1))  # fmt: skip
    result.horizon = (now.date(), last_day)
    others_busy = list(busy)
    future_blocks = [b for b in booked if b.end > now]
    free = free_time(now, last_day, others_busy + [(b.start, b.end) for b in future_blocks],
                     prefs)  # fmt: skip
    result.free_minutes = sum(_length(a, b) for a, b in free)
    number = 0
    finish: dict[int, datetime | None] = {}
    by_id = {w.id: w for w in work}

    # Booked blocks first: a block an event now overlaps is a conflict, with a slot proposed.
    for block in future_blocks:
        clash = [(s, e) for s, e in others_busy if s < block.end and block.start < e]
        if not clash:
            continue
        owner = by_id.get(block.commitment_id)
        limit = deadlines.get(block.commitment_id) if owner else None
        size = _length(block.start, block.end)
        slot = _first_slot(free, now, limit, size, prefs)
        entry: dict[str, Any] = {"commitment": block.commitment_id, "event": block.event_id,
                                 "start": block.start.isoformat(timespec="minutes"),
                                 "end": block.end.isoformat(timespec="minutes")}  # fmt: skip
        if slot is None:
            entry["proposal"] = None
            entry["reason"] = f"no free {said_minutes(size)} before its deadline"
        else:
            number += 1
            free = _take(free, slot)
            proposal = Proposal(number, "move", block.commitment_id, slot[0], slot[1],
                                _in_focus(slot, prefs), block.event_id)  # fmt: skip
            result.proposals.append(proposal)
            entry["proposal"] = number
        result.conflicts.append(entry)

    for item in _order(work):
        limit = deadlines[item.id]
        mine = [b for b in booked if b.commitment_id == item.id]
        booked_minutes = sum(_length(b.start, b.end) for b in mine)
        outcome = Outcome(item.id, "not_planned", "", booked=booked_minutes)
        result.outcomes[item.id] = outcome
        finish[item.id] = max((b.end for b in mine), default=None)
        if item.waiting:
            outcome.reason = "it waits on someone: planned once they come back to you"
            continue
        if limit is not None and limit <= now:
            outcome.state, outcome.reason = "overdue", f"it was due {limit:%a %d %b %H:%M}"
            continue
        if item.effort is None:
            outcome.reason = 'no effort was said ("commitment N takes 2 hours")'
            continue
        if limit is None:
            outcome.reason = "it has no deadline, so no time is set aside for it"
            continue
        remaining = item.effort - booked_minutes
        if remaining <= 0:
            outcome.state, outcome.reason = "booked", "its effort is booked already"
            outcome.finish = finish[item.id]
            continue
        earliest = max(now, item.start_after or now)
        unplanned: list[int] = []
        for needed in item.needs:
            ends = finish.get(needed)
            if ends is None:
                unplanned.append(needed)
            else:
                earliest = max(earliest, ends)
        available = sum(_length(max(a, earliest), min(b, limit)) for a, b in free
                        if b > earliest and a < limit)  # fmt: skip
        pieces = _allocate(free, earliest, limit, remaining, prefs)
        free = _taken_all(free, pieces)
        got = sum(_length(a, b) for a, b in pieces)
        tentative = ""
        if unplanned:
            tentative = "after " + ", ".join(f"commitment {n}" for n in unplanned) + " is done"
        for piece in pieces:
            number += 1
            focused = _in_focus(piece, prefs)
            result.proposals.append(
                Proposal(number, "create", item.id, *piece, focused, tentative=tentative)
            )
        outcome.planned = got
        outcome.finish = max([p[1] for p in pieces] + [b.end for b in mine], default=None)
        finish[item.id] = outcome.finish
        missing = remaining - got
        if missing > 0:
            outcome.state = "cannot_fit" if not got else "partly"
            outcome.reason = (
                f"it needs {said_minutes(remaining)} more and only {said_minutes(available)} "
                f"is free before {limit:%a %d %b %H:%M}"
                + (f" once {', '.join(f'commitment {n}' for n in item.needs)} is done"
                   if item.needs else "")
            )  # fmt: skip
        elif tentative:
            outcome.state, outcome.reason = "tentative", f"planned {tentative}"
        else:
            outcome.state = "fits"
            outcome.reason = f"planned in {len(pieces)} block{'s' if len(pieces) != 1 else ''}"
    result.risks = risks(now, work, result, prefs, prerequisites_late or {})
    return result


def _in_focus(span: Span, prefs: Preferences) -> bool:
    part = _focus_part(span, prefs)
    return part is not None and part == span


def _first_slot(
    free: list[Span],
    earliest: datetime,
    limit: datetime | None,
    size: int,
    prefs: Preferences,
) -> Span | None:  # noqa: E501 - one signature
    for first, last in free:
        start = _quarter(max(first, earliest))
        end = start + timedelta(minutes=size)
        if end <= last and (limit is None or end <= limit):
            return start, end
    return None


def _allocate(free: list[Span], earliest: datetime, limit: datetime,
              remaining: int, prefs: Preferences) -> list[Span]:  # fmt: skip
    """Blocks for ``remaining`` minutes: focus hours first, then the rest of the day."""
    pieces: list[Span] = []
    spans = [(max(a, earliest), min(b, limit)) for a, b in free if b > earliest and a < limit]
    spans = [(_quarter(a), b) for a, b in spans if _quarter(a) < b]
    passes = []
    if prefs.focus is not None:
        passes.append([part for span in spans if (part := _focus_part(span, prefs))])
    passes.append(spans)
    for candidates in passes:
        for first, last in candidates:
            for taken_first, taken_last in pieces:  # never twice the same minutes
                if taken_first < last and first < taken_last:
                    first = max(first, taken_last)
            cursor = _quarter(first)
            while remaining > 0 and cursor < last:
                room = _length(cursor, last)
                size = min(remaining, prefs.max_block, room)
                size -= size % QUARTER if size > QUARTER else 0
                if size < min(prefs.min_block, remaining) or size <= 0:
                    break
                piece = (cursor, cursor + timedelta(minutes=size))
                if any(a < piece[1] and piece[0] < b for a, b in pieces):
                    break
                pieces.append(piece)
                remaining -= size
                cursor = piece[1]
            if remaining <= 0:
                return sorted(pieces)
    return sorted(pieces)


def _take(free: list[Span], span: Span
          ) -> list[Span]:  # fmt: skip
    return _without(free, [span])


def _taken_all(free: list[Span],
               pieces: list[Span]) -> list[Span]:  # fmt: skip
    return _without(free, pieces) if pieces else free


# ------------------------------------------------------------------ risks
def risks(now: datetime, work: Sequence[Work], result: Plan | None, prefs: Preferences,
          prerequisites_late: dict[int, list[int]]) -> list[dict[str, Any]]:  # fmt: skip
    """What threatens a deadline, each with its kind and the commitments it concerns."""
    found: list[dict[str, Any]] = []
    by_id = {w.id: w for w in work}
    for item in work:
        limit = deadline_of(item, prefs)
        late = prerequisites_late.get(item.id, [])
        if late:
            found.append({"kind": "prerequisite_late", "commitment": item.id, "because": late})
        if limit is None:
            continue
        if limit <= now:
            found.append({"kind": "overdue", "commitment": item.id})
            continue
        if item.waiting and limit - now <= timedelta(days=2):
            found.append({"kind": "waiting_near_deadline", "commitment": item.id})
        outcome = result.outcomes.get(item.id) if result is not None else None
        if outcome is not None and outcome.state in ("cannot_fit", "partly"):
            found.append({"kind": "does_not_fit", "commitment": item.id})
        for needed in item.needs:
            other = by_id.get(needed)
            other_limit = deadline_of(other, prefs) if other is not None else None
            ends = result.outcomes[needed].finish if (
                result is not None and needed in result.outcomes) else None  # fmt: skip
            if other_limit is not None and other_limit > limit:
                found.append({"kind": "prerequisite_due_after", "commitment": item.id,
                              "because": [needed]})  # fmt: skip
            elif ends is not None and ends > limit:
                found.append({"kind": "prerequisite_finishes_after", "commitment": item.id,
                              "because": [needed]})  # fmt: skip
    return found


def working_minutes(now: datetime, until: datetime, prefs: Preferences) -> int:
    """Working minutes between two moments if nothing else were on the calendar (an upper
    bound: the risk alarm's measure, which reads no calendar)."""
    if until <= now:
        return 0
    spans = free_time(now, until.date(), [], prefs)
    return sum(_length(a, min(b, until)) for a, b in spans if a < until)
