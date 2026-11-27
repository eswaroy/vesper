"""The morning briefing, said aloud (2026-10-16, feature 5; documents/jarvis-features.md section 5).

"Good morning. It's Friday the 17th of October. You have three events today: the design review
at 10 am, lunch at 1 pm, and a private event at 4 pm. Two reminders are due today: call the bank
at 5 pm, and a personal one. You have five unread emails." What vesper itself did is added only
when it needs the owner (a job that failed, spend near the cap).

**What it reads**: today's events on the owner's Google Calendar (``gcal``'s own session and
address), the open reminders due today or overdue (``memory/reminders.py``), and how many emails
are unread in the inbox (one Gmail label read: a count, never a sender or a subject). Nothing is
sent to any model; the only calls are to the owner's own Google account, at its HIGH ceiling, and,
when the owner follows research topics (2026-10-17), the research radar's public sources for how
many papers and releases are new (``research.morning_line``: a count, the listing shared with the
digest; nothing is marked seen). With a project active (2026-10-17, feature 7), its standup in a
sentence (``projects.morning_line``: this machine only).

**What is said**: an event's title when the egress gate rates it NORMAL; otherwise "a private
event", as a personal reminder is "a personal one" (``core/alarms.py``'s rule): a briefing is
heard by whoever is in the room and a notification can show on the lock screen. Events the owner
declined, and cancelled ones, are left out.

**When**: when the owner asks ("brief me", "give me a briefing"), and, only if they switch it on
(``vesper briefing morning 08:00``), once each morning at that time while ``vesper ui``, ``vesper
tray`` or ``vesper voice`` is open (``core/alarms.MorningAlarm``). Without Google signed in, or
offline, it says so in a sentence and gives the rest.
"""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

LISTED = 5  # events named; the rest counted
_ORDINAL = {1: "st", 2: "nd", 3: "rd", 21: "st", 22: "nd", 23: "rd", 31: "st"}
_WORDS = ("no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")
GMAIL_INBOX = "https://gmail.googleapis.com/gmail/v1/users/me/labels/INBOX"


@dataclass(frozen=True, slots=True)
class Event:
    start: datetime | None  # local; None for an all-day event
    title: str | None  # None: a private event (not NORMAL)
    key: str = ""  # the event's id and start, hashed: which occurrence (calendar alerts' claims)
    kind: str = "default"  # Google's eventType: default, focusTime, outOfOffice, ...


@dataclass(frozen=True, slots=True)
class Due:
    at: datetime | None  # local; None for a reminder due today with no time
    words: str | None  # None: a personal reminder


@dataclass(slots=True)
class Day:
    day: date
    events: list[Event] = field(default_factory=list)
    due: list[Due] = field(default_factory=list)
    overdue: int = 0
    unread: int | None = None
    google: str = ""  # "" when read; else why not, in words
    runs_active: int = 0  # Kaggle runs vesper started that are still going (2026-10-16)
    runs_ended: list[tuple[str | None, str]] = field(default_factory=list)  # (title, status)
    research: str = ""  # the research radar's count of what is new (2026-10-17); "" when none
    project: str = ""  # the active project's standup in a sentence (2026-10-17); "" when none
    vesper: str = ""  # a sentence about vesper's own work, when it needs the owner
    night: str = ""  # what the night shift ran (S10, 2026-11-16); "" when nothing ran
    github: str = ""  # reviews waiting and issues assigned, counts only (2026-11-27); "" when none

    def as_counts(self) -> dict[str, Any]:
        """Numbers only, for the trace."""
        return {"events": len(self.events),
                "private": sum(1 for e in self.events if e.title is None),
                "due": len(self.due), "overdue": self.overdue, "unread": self.unread,
                "google": "read" if not self.google else "not read",
                "runs_active": self.runs_active, "runs_ended": len(self.runs_ended)}  # fmt: skip


# ------------------------------------------------------------------ reading the day
def _local(value: dict[str, Any]) -> datetime | None:
    """A Calendar start as local time; None for an all-day event."""
    if "dateTime" in value:
        moment = datetime.fromisoformat(value["dateTime"].replace("Z", "+00:00"))
        return moment.astimezone().replace(tzinfo=None)
    return None


def calendar_today(session: Any, day: date, gate: Any) -> list[Event]:
    """Today's events on the owner's primary calendar, in order, private titles hidden."""
    first = datetime.combine(day, datetime.min.time())
    return calendar_between(session, first, first + timedelta(days=1), gate)


def calendar_between(session: Any, first: datetime, last: datetime, gate: Any) -> list[Event]:
    """The events on the owner's primary calendar that overlap ``first`` to ``last``, in order
    (recurring ones expanded by Google): cancelled ones, ones the owner declined and working
    locations left out; a title the egress gate rates above NORMAL is None."""
    from vesper.capabilities.actions.gcal import API, CALENDAR, _rfc3339
    from vesper.safety.sensitivity import Sensitivity

    query = {"singleEvents": "true", "orderBy": "startTime", "maxResults": "50",
             "timeMin": _rfc3339(first), "timeMax": _rfc3339(last)}  # fmt: skip
    answer = session.call("GET", f"{API}/calendars/{CALENDAR}/events?{urlencode(query)}")
    events = []
    for item in answer.get("items") or []:
        if item.get("status") == "cancelled" or not item.get("start"):
            continue
        kind = str(item.get("eventType") or "default")
        if kind == "workingLocation":  # where the owner works that day, not something to attend
            continue
        mine = [p for p in item.get("attendees") or [] if p.get("self")]
        if mine and mine[0].get("responseStatus") == "declined":
            continue
        title = " ".join(str(item.get("summary") or "").split())[:120]
        shown = title if title and gate.classify(title).level == Sensitivity.NORMAL else None
        events.append(Event(_local(item["start"]), shown, _key(item), kind))
    return events


def _key(item: dict[str, Any]) -> str:
    """One occurrence of one event: its id and start, hashed (a moved event is a new one)."""
    start = item["start"].get("dateTime") or item["start"].get("date") or ""
    return hashlib.sha256(f"{item.get('id', '')}|{start}".encode()).hexdigest()[:20]


def unread_mail(session: Any) -> int:
    """How many emails in the inbox are unread: one label read, a count only."""
    answer = session.call("GET", GMAIL_INBOX)
    return int(answer.get("messagesUnread") or 0)


def reminders_today(store: Any, now: datetime) -> tuple[list[Due], int]:
    """(open reminders due today, how many are overdue from before today)."""
    due, overdue = [], 0
    for reminder in store.all("open"):
        moment = reminder.due
        if moment is None:
            continue
        if moment.at.date() < now.date():
            overdue += 1
        elif moment.at.date() == now.date():
            words = reminder.text if reminder.sensitivity == "NORMAL" else None
            due.append(Due(moment.at if moment.has_time else None, words))
    due.sort(key=lambda d: d.at or datetime.combine(now.date(), datetime.max.time()))
    return due, overdue


def runs_today(store: Any, now: datetime, gate: Any) -> tuple[int, list[tuple[str | None, str]]]:
    """(Kaggle runs vesper started still going, runs that ended in the last day: (title or
    None when private, status)). vesper's own registry: nothing is read from Kaggle here."""
    from vesper.safety.sensitivity import Sensitivity

    day_ago = now.timestamp() - 86_400
    active, ended = 0, []
    for run in store.all():
        if run.active:
            active += 1
        elif run.ended_at is not None and run.ended_at >= day_ago:
            title = run.title if gate.classify(run.title).level == Sensitivity.NORMAL else None
            ended.append((title, run.status))
    return active, ended


def gather(now: datetime | None = None, *, session_factory: Callable[[], Any] | None = None,
           reminders: Callable[[], Any] | None = None, gate: Any = None,
           offline: bool | None = None, runs: Callable[[], Any] | None = None,
           research: Callable[[], str] | None = None,
           project: Callable[[], str] | None = None,
           night: Callable[[], str] | None = None,
           github: Callable[[], str] | None = None) -> Day:  # fmt: skip
    """Today, read: the calendar and mail through the owner's Google account (when signed in
    and online), the reminders from vesper's own store. Never raises: what cannot be read is said
    in ``google``, or left out."""
    from vesper.core import network

    now = now or datetime.now()
    day = Day(now.date())
    if gate is None:
        from vesper.safety.redaction import Redactor
        from vesper.safety.sensitivity import EgressGate

        gate = EgressGate(Redactor())
    store = None
    try:
        store = (reminders or _reminder_store)()
        if store is not None:
            with store:
                day.due, day.overdue = reminders_today(store, now)
    except Exception:  # noqa: BLE001 - a store that cannot be read now is read next time
        day.due, day.overdue = [], 0
    try:
        run_store = (runs or _run_store)()
        if run_store is not None:
            with run_store:
                day.runs_active, day.runs_ended = runs_today(run_store, now, gate)
    except Exception:  # noqa: BLE001 - the day is said without the runs
        day.runs_active, day.runs_ended = 0, []
    try:  # this machine only: the project's own git history and vesper's own stores
        day.project = (project or _project_line)()
    except Exception:  # noqa: BLE001 - the day is said without it
        day.project = ""
    try:  # S10: vesper's own log of the night's runs, on this machine
        day.night = (night or _night_line)()
    except Exception:  # noqa: BLE001 - the day is said without it
        day.night = ""
    if offline if offline is not None else network.offline_now():
        day.google = "I'm offline, so I couldn't check your calendar or mail."
        return day
    try:  # GitHub: how many reviews wait and issues are assigned; never which (2026-11-27)
        day.github = (github or _github_line)()
    except Exception:  # noqa: BLE001 - the day is said without it
        day.github = ""
    try:  # how many new papers and releases; never which (the digest, asked, lists them)
        day.research = (research or _research_line)()
    except Exception:  # noqa: BLE001 - the day is said without it
        day.research = ""
    try:
        session = (session_factory or _google_session)()
    except Exception as error:  # noqa: BLE001 - said in a sentence
        day.google = _why(error)
        return day
    try:
        day.events = calendar_today(session, now.date(), gate)
        day.unread = unread_mail(session)
    except Exception as error:  # noqa: BLE001 - said in a sentence; the rest is still given
        day.google = _why(error)
    finally:
        close = getattr(session, "close", None)
        if close is not None:
            close()
    return day


def _google_session() -> Any:
    from vesper.capabilities.tools.google import Session

    return Session()


def _reminder_store() -> Any:
    from vesper.memory import reminders

    return reminders.open_if_any(key=reminders.store_key())


def _night_line() -> str:
    from vesper.jobs.nightshift import overnight_sentence

    return overnight_sentence()


def _github_line() -> str:
    from vesper.capabilities.tools.ghread import morning_line

    return morning_line()


def _research_line() -> str:
    from vesper.capabilities.tools.research import morning_line

    return morning_line()


def _project_line() -> str:
    from vesper.capabilities.tools.projects import morning_line

    return morning_line()


def _run_store() -> Any:
    from vesper.memory import kaggleruns

    return kaggleruns.open_if_any(key=kaggleruns.store_key())


def _briefing_report(since: float) -> Any:
    from vesper.cli.briefing import gather

    return gather(since)


def _why(error: Exception) -> str:
    from vesper.capabilities.tools.google import NotSignedIn

    if isinstance(error, NotSignedIn):
        return ("I couldn't check your calendar or mail: Google isn't signed in "
                "(vesper google auth).")  # fmt: skip
    return "I couldn't check your calendar or mail just now."


# ------------------------------------------------------------------ saying it
def spoken_time(at: datetime) -> str:
    """10 am, 1:30 pm, noon, midnight."""
    if at.hour == 12 and at.minute == 0:
        return "noon"
    if at.hour == 0 and at.minute == 0:
        return "midnight"
    hour = at.hour % 12 or 12
    suffix = "am" if at.hour < 12 else "pm"
    return f"{hour} {suffix}" if at.minute == 0 else f"{hour}:{at.minute:02d} {suffix}"


def _count(number: int, noun: str) -> str:
    word = _WORDS[number] if number < len(_WORDS) else str(number)
    return f"{word} {noun}{'' if number == 1 else 's'}"


def _listing(items: list[str]) -> str:
    if len(items) <= 2:
        return " and ".join(items)
    return ", ".join(items[:-1]) + ", and " + items[-1]


def compose(day: Day, *, now: datetime | None = None) -> str:
    """The briefing as sentences, for a voice (and a notification)."""
    now = now or datetime.now()
    greeting = ("Good morning." if now.hour < 12 else "Good afternoon." if now.hour < 18
                else "Good evening.")  # fmt: skip
    suffix = _ORDINAL.get(day.day.day, "th")
    parts = [greeting, f"It's {day.day:%A} the {day.day.day}{suffix} of {day.day:%B}."]
    if not day.google:
        if not day.events:
            parts.append("Your calendar is clear today.")
        else:
            named = []
            for event in day.events[:LISTED]:
                what = event.title or "a private event"
                when = f"at {spoken_time(event.start)}" if event.start else "all day"
                named.append(f"{what} {when}")
            more = len(day.events) - LISTED
            if more > 0:
                named.append(f"{_WORDS[more] if more < len(_WORDS) else more} more")
            parts.append(f"You have {_count(len(day.events), 'event')} today: "
                         f"{_listing(named)}.")  # fmt: skip
    if day.due:
        said = []
        for due in day.due[:LISTED]:
            what = due.words.rstrip(".") if due.words else "a personal one"
            said.append(f"{what} at {spoken_time(due.at)}" if due.at else what)
        verb = "is" if len(day.due) == 1 else "are"
        parts.append(f"{_count(len(day.due), 'reminder').capitalize()} {verb} due today: "
                     f"{_listing(said)}.")  # fmt: skip
    if day.overdue:
        verb = "is" if day.overdue == 1 else "are"
        parts.append(f"{_count(day.overdue, 'earlier reminder').capitalize()} {verb} overdue.")
    if not day.google:
        if day.unread:
            parts.append(f"You have {_count(day.unread, 'unread email')}.")
        elif day.unread == 0:
            parts.append("No unread email.")
    else:
        parts.append(day.google)
    parts.extend(_runs_said(day))
    if day.project:
        parts.append(day.project)
    if day.research:
        parts.append(day.research)
    if day.github:
        parts.append(day.github)
    if day.vesper:
        parts.append(day.vesper)
    if day.night:
        parts.append(day.night)
    return " ".join(parts)


def _runs_said(day: Day) -> list[str]:
    """The Kaggle runs vesper started: those that ended in the last day, and those still going."""
    said = []
    endings = {"complete": "finished", "error": "failed", "cancel_acknowledged": "was cancelled"}
    for title, status in day.runs_ended[:3]:
        who = f"Your Kaggle run {title}" if title else "A Kaggle run of yours"
        said.append(f"{who} {endings.get(status, 'ended')}.")
    if len(day.runs_ended) > 3:
        said.append(f"{_count(len(day.runs_ended) - 3, 'more run').capitalize()} ended too.")
    if day.runs_active:
        verb = "is" if day.runs_active == 1 else "are"
        count = _count(day.runs_active, "Kaggle run")
        said.append(f"{count[0].upper()}{count[1:]} {verb} still running.")
    return said


def summary(day: Day) -> str:
    """The notification's line: counts and the first event's time, never a title or a word (a
    notification can show on the lock screen; the voice and the page carry the rest)."""
    said = []
    if not day.google:
        first = next((e.start for e in day.events if e.start is not None), None)
        events = _count(len(day.events), "event")
        said.append(f"{events}, the first at {spoken_time(first)}" if first is not None
                    else events)  # fmt: skip
    if day.due:
        said.append(f"{_count(len(day.due), 'reminder')} due")
    if day.overdue:
        said.append(f"{_count(day.overdue, 'reminder')} overdue")
    if not day.google and day.unread is not None:
        said.append(_count(day.unread, "unread email"))
    text = "Today: " + "; ".join(said) + "." if said else "No reminders due today."
    return text + (" Calendar and mail not checked." if day.google else "")


def vesper_news(since: float, *, gather_report: Callable[[float], Any] | None = None) -> str:
    """vesper's own work since ``since``, only where it needs the owner: jobs that failed,
    spend near the month's cap. "" otherwise (the full counts stay `vesper briefing`'s)."""
    try:
        report = (gather_report or _briefing_report)(since)
    except Exception:  # noqa: BLE001 - the day is said without it
        return ""
    said = []
    if report.jobs_failed:
        said.append(f"{_count(report.jobs_failed, 'job').capitalize()} failed since the last "
                    "briefing.")  # fmt: skip
    if report.used_pct >= 70:
        said.append(f"Model spend is at {report.used_pct:.0f}% of the month's budget.")
    return " ".join(said)
