"""``calendar.agenda``: what is on the owner's calendar, read-only (Phase 5, Revision 5).

**Read-only, by construction.** It reads iCalendar (``.ics``) files the owner registered with
``vesper calendar add FILE`` (an export from Outlook, Google Calendar or any calendar app, or a
file one of them keeps in sync) and never writes one: there is no code here that could. Writing
an event (``calendar.create_event``) is a separate, later decision of the owner's (plan section
33's second wave), not a step from this.

Why a file and not Windows' own calendar store: the store is reached through WinRT with an
app-identity permission prompt, while an ``.ics`` file is the one format every calendar exports,
reads the same on any machine, and needs no permission vesper does not already have. Nothing
leaves the machine: no address is fetched (a subscription address carries a secret token, which
the egress gate would rightly refuse).

The parser is RFC 5545's essentials, tested on fixtures: folded lines, ``VEVENT`` blocks,
``DTSTART``/``DTEND``/``DURATION`` as a date, UTC or with a ``TZID`` (IANA names, and Windows
names through dateutil where Windows knows them; an unknown zone is read as local time and
said), all-day events, ``RRULE`` with ``EXDATE`` (expanded by ``dateutil.rrule``, at most 500
occurrences a series), ``RECURRENCE-ID`` overrides and ``STATUS:CANCELLED``. Text values are
unescaped (``\\,`` ``\\;`` ``\\n``).
"""

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any

from vesper.capabilities.errors import PreconditionError

MAX_OCCURRENCES = 500  # per recurring series, inside the window asked about
MAX_FILE_BYTES = 20_000_000
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
WINDOWS = ("today", "tomorrow", "week", *WEEKDAYS)


def sources_path() -> Path:
    from vesper.core import paths

    return paths.data_dir() / "calendar" / "calendars.json"


def registered() -> list[Path]:
    path = sources_path()
    if not path.is_file():
        return []
    return [Path(p) for p in json.loads(path.read_text(encoding="utf-8")).get("files", [])]


@dataclass(frozen=True, slots=True)
class Event:
    start: datetime  # naive local time
    end: datetime
    title: str
    location: str
    all_day: bool
    calendar: str  # the file's name

    def as_dict(self) -> dict[str, Any]:
        when = (
            "all day"
            if self.all_day
            else f"{self.start:%H:%M}-{self.end:%H:%M}"
            if self.start.date() == self.end.date()
            else f"{self.start:%a %H:%M}-{self.end:%a %H:%M}"
        )
        return {
            "day": f"{self.start:%a %d %b}",
            "when": when,
            "title": self.title or "(no title)",
            "location": self.location,
            "calendar": self.calendar,
            "start": self.start.isoformat(timespec="minutes"),
        }


# ------------------------------------------------------------------ parsing
_PARAM = re.compile(r'([A-Z-]+)=("[^"]*"|[^;:]*)')


def unfold(text: str) -> list[str]:
    """RFC 5545 3.1: a line beginning with a space or a tab continues the previous one."""
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        elif raw:
            lines.append(raw)
    return lines


def _split(line: str) -> tuple[str, dict[str, str], str]:
    head, _, value = line.partition(":")
    name, _, params = head.partition(";")
    return name.upper(), {k.upper(): v.strip('"') for k, v in _PARAM.findall(params)}, value


def _text(value: str) -> str:
    out, escaped = [], False
    for char in value:
        if escaped:
            out.append({"n": "\n", "N": "\n"}.get(char, char))
            escaped = False
        elif char == "\\":
            escaped = True
        else:
            out.append(char)
    return "".join(out).strip()


def _when(value: str, params: dict[str, str]) -> tuple[datetime, bool]:
    """(naive local datetime, all-day) for a DTSTART/DTEND/EXDATE value."""
    local, all_day, _ = _moment(value, params)
    return local, all_day


def _moment(value: str, params: dict[str, str]) -> tuple[datetime, bool, datetime | None]:
    """(naive local datetime, all-day, the moment in its own zone or None when it has none:
    a date, or a floating time). ValueError when the value is not a date or a time."""
    value = value.strip()
    if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", value):
        return datetime.combine(datetime.strptime(value[:8], "%Y%m%d").date(), time()), True, None
    utc = value.endswith("Z")
    moment = datetime.strptime(value.rstrip("Z")[:15], "%Y%m%dT%H%M%S")
    if utc:
        from datetime import UTC

        aware = moment.replace(tzinfo=UTC)
        return aware.astimezone().replace(tzinfo=None), False, aware
    zone = _zone(params.get("TZID"))
    if zone is not None:
        aware = moment.replace(tzinfo=zone)
        return aware.astimezone().replace(tzinfo=None), False, aware
    return moment, False, None  # floating time, or a zone nobody here knows: read as local


def _zone(name: str | None) -> Any:
    if not name:
        return None
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(name)
    except Exception:  # noqa: BLE001 - not an IANA name: try Windows' own names
        from dateutil import tz

        return tz.gettz(name)


def _duration(value: str) -> timedelta:
    match = re.fullmatch(
        r"([+-]?)P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", value.strip()
    )
    if not match:
        return timedelta(0)
    sign, weeks, days, hours, minutes, seconds = match.groups()
    delta = timedelta(
        weeks=int(weeks or 0), days=int(days or 0), hours=int(hours or 0),
        minutes=int(minutes or 0), seconds=int(seconds or 0),
    )  # fmt: skip
    return -delta if sign == "-" else delta


def parse(
    text: str, calendar: str, start: datetime, end: datetime, problems: list[str] | None = None
) -> list[Event]:
    """Every event of one calendar overlapping [start, end), recurring ones expanded. An event
    whose dates cannot be read is left out and counted in ``problems`` (Phase 5 review: one
    malformed event made the whole agenda fail)."""
    series: list[dict[str, Any]] = []
    overrides: dict[tuple[str, datetime], dict[str, Any]] = {}
    current: dict[str, Any] | None = None
    unreadable = 0
    for line in unfold(text):
        name, params, value = _split(line)
        if name == "BEGIN" and value.upper() == "VEVENT":
            current = {"exdates": []}
        elif name == "END" and value.upper() == "VEVENT" and current is not None:
            if current.get("broken"):
                unreadable += 1
            elif "start" in current:
                if "recurrence" in current:
                    overrides[(current.get("uid", ""), current["recurrence"])] = current
                else:
                    series.append(current)
            current = None
        elif current is None:
            continue
        else:
            try:
                _read_property(current, name, params, value)
            except ValueError:
                current["broken"] = True
    events: list[Event] = []
    for item in [*series, *overrides.values()]:
        try:
            events.extend(_occurrences(item, overrides, start, end))
        except (ValueError, TypeError, OverflowError):  # a recurrence rule dateutil cannot read
            unreadable += 1
    if unreadable and problems is not None:
        problems.append(f"{calendar}: {unreadable} event(s) could not be read")
    return [
        Event(s, e, title, location, all_day, calendar)
        for s, e, title, location, all_day in sorted(
            {(ev.start, ev.end, ev.title, ev.location, ev.all_day) for ev in events}
        )
    ]


def _read_property(current: dict[str, Any], name: str, params: dict[str, str], value: str) -> None:
    if name == "DTSTART":
        current["start"], current["all_day"], current["start_zoned"] = _moment(value, params)
    elif name == "DTEND":
        current["end"], _ = _when(value, params)
    elif name == "DURATION":
        current["duration"] = _duration(value)
    elif name == "SUMMARY":
        current["title"] = _text(value)
    elif name == "LOCATION":
        current["location"] = _text(value)
    elif name == "UID":
        current["uid"] = value.strip()
    elif name == "RRULE":
        current["rrule"] = value.strip()
    elif name == "EXDATE":
        current["exdates"] += [_when(v, params)[0] for v in value.split(",") if v.strip()]
    elif name == "RECURRENCE-ID":
        current["recurrence"], _ = _when(value, params)
    elif name == "STATUS":
        current["cancelled"] = value.strip().upper() == "CANCELLED"


def _starts(item: dict[str, Any], first: datetime) -> Iterator[datetime]:
    """A series' start times as naive local times, in order. **Expanded in the event's own
    zone** (Phase 5 review): a weekly 09:00 meeting kept in New York is 09:00 there on every
    date, so it moves by an hour here when New York changes its clocks; expanded in local time
    it would have kept the old hour. A date or a floating time, or a rule dateutil cannot read
    with a zone (a non-UTC UNTIL), is expanded as local wall time, as before."""
    from dateutil.rrule import rrulestr

    zoned = item.get("start_zoned")
    rule = None
    if zoned is not None:
        try:
            rule = rrulestr(item["rrule"], dtstart=zoned)
        except (ValueError, TypeError):
            rule = None  # built here, never retried mid-way: no occurrence is given twice
    if rule is not None:
        for moment in rule.xafter(zoned - timedelta(seconds=1), count=None, inc=True):
            yield moment.astimezone().replace(tzinfo=None)
        return
    rule = rrulestr(item["rrule"], dtstart=first, ignoretz=True)
    yield from rule.xafter(first - timedelta(seconds=1), count=None, inc=True)


def _occurrences(
    item: dict[str, Any], overrides: dict[tuple[str, datetime], dict[str, Any]],
    start: datetime, end: datetime,
) -> Iterator[Event]:  # fmt: skip
    if item.get("cancelled"):
        return
    first: datetime = item["start"]
    length = (
        item["end"] - first
        if "end" in item
        else item.get("duration", timedelta(days=1) if item.get("all_day") else timedelta(0))
    )
    starts: list[datetime]
    if "rrule" in item and "recurrence" not in item:
        starts = []
        for moment in _starts(item, first):
            if moment >= end:
                break
            overridden = (item.get("uid", ""), moment) in overrides
            if moment + length > start and moment not in item["exdates"] and not overridden:
                starts.append(moment)
            if len(starts) >= MAX_OCCURRENCES:
                break
    else:
        starts = [first] if first < end and first + length > start else []
    for moment in starts:
        yield Event(moment, moment + length, item.get("title", ""), item.get("location", ""),
                    bool(item.get("all_day")), "")  # fmt: skip


# ------------------------------------------------------------------ the capability
def window(day: str, now: datetime | None = None) -> tuple[datetime, datetime]:
    now = now or datetime.now()
    today = datetime.combine(now.date(), time())
    if day == "tomorrow":
        return today + timedelta(days=1), today + timedelta(days=2)
    if day == "week":
        return today, today + timedelta(days=7)
    if day in WEEKDAYS:  # the next one, or today when today is that day
        ahead = (WEEKDAYS.index(day) - today.weekday()) % 7
        return today + timedelta(days=ahead), today + timedelta(days=ahead + 1)
    return today, today + timedelta(days=1)


def _clock() -> datetime:
    return datetime.now()  # tests set the day here, never through a parameter


def agenda(day: str = "today") -> dict[str, Any]:
    """The events of the registered calendars in the window ``day`` names, soonest first."""
    if day not in WINDOWS:
        raise PreconditionError(f"day must be one of {', '.join(WINDOWS)}")
    files = registered()
    if not files:
        raise PreconditionError(
            "no calendar is registered: export your calendar as an .ics file and run "
            "`vesper calendar add FILE` (vesper only ever reads it)"
        )
    start, end = window(day, _clock())
    events: list[Event] = []
    unreadable: list[str] = []
    for path in files:
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                unreadable.append(f"{path.name}: larger than 20 MB")
                continue
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            unreadable.append(f"{path.name}: could not be read")
            continue
        found = parse(text, path.name, start, end, unreadable)
        events += [Event(e.start, e.end, e.title, e.location, e.all_day, path.name) for e in found]
    events.sort(key=lambda e: (e.start, e.title))
    return {
        "events": [event.as_dict() for event in events],
        "count": len(events),
        "window": f"{start:%a %d %b} to {end - timedelta(minutes=1):%a %d %b}",
        "calendars": [p.name for p in files],
        "unreadable": unreadable,
    }
