"""meeting.prepare: a brief for a meeting on the owner's calendar, composed by rule (top-tier D3).

The F1 workflow (W00's trials: 0 of 20 complete) gathered every piece by hand and then asked for
a brief nothing could compose without a model. Here the brief is the pieces themselves, each a
fact read from a named source and cited to it, so nothing in it can be invented:

- **the meeting**, from the registered ``.ics`` files and Google Calendar when it is connected,
  at its local time; a cancelled or declined event is never one (both readers leave them out).
  It is the one event in the day the words name whose title holds the meeting's own words, or
  that starts at the time said. Two that fit are a question, never a pick; none is said.
- **the project's decisions** (a project the words or the title name, else the active one),
  current ones only: a later decision that says "instead of ..." retires the one it replaces.
- **the open issues**: open reminders naming the project or the meeting's own words first, then
  the owner's other open reminders ("also open"): nothing open is left out by a guess at
  relevance, up to ``MAX_ISSUES``.
- **the mail**: the newest message matching the meeting's own words (subject and body), read in
  full; the others matching are counted, never read.

No model reads any of it and nothing leaves but the calendar and mail reads the owner's own
Google account already answers (``prepare_egress``). The result is HIGH: it holds the owner's
mail and decisions, shown to them here.
"""

import re
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from vesper.capabilities.errors import PreconditionError

session_factory: Any = None  # tests and trials: the Google Calendar session stand-in
MAX_DECISIONS = 8
MAX_ISSUES = 8
_INSTEAD = re.compile(r"\b(?:instead\s+of|rather\s+than|replac(?:es|ing)|no\s+longer)\s+(.+)$",
                      re.IGNORECASE)  # fmt: skip


def prepare_egress(asked: str = "", **_: object) -> list[tuple[str, str]]:
    """What leaves: the day's window to the owner's Google Calendar, and the meeting's words as a
    search of the owner's own Gmail; both only when Google is connected."""
    return [("the day's calendar window", "www.googleapis.com"),
            ("the meeting's own words, as a search", "gmail.googleapis.com")]  # fmt: skip


# ------------------------------------------------------------------ the meeting
def _google_events(day: str) -> tuple[list[dict[str, Any]], str]:
    """The day's events on the owner's Google Calendar, or why they were not read."""
    from vesper.capabilities.tools import calendar
    from vesper.core.morning import calendar_between
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    try:
        if session_factory is not None:
            session = session_factory()
        else:
            from vesper.capabilities.tools.google import Session

            session = Session()
        first, last = calendar.window(day, calendar._clock())
        found = calendar_between(session, first, last, EgressGate(Redactor()))
    except Exception as error:  # noqa: BLE001 - not signed in, offline: the files still count
        return [], f"Google Calendar was not read ({type(error).__name__})"
    events = [
        {"title": e.title or "a private event", "start": e.start.isoformat(timespec="minutes"),
         "calendar": "Google Calendar", "private": e.title is None}
        for e in found if e.start is not None
    ]  # fmt: skip
    return events, ""


def _file_events(day: str) -> tuple[list[dict[str, Any]], str]:
    from vesper.capabilities.tools import calendar

    try:
        return list(calendar.agenda(day)["events"]), ""
    except PreconditionError as error:
        return [], str(error)


def _choose(asked: str, events: list[dict[str, Any]]) -> dict[str, Any]:
    from vesper.core import meetingwords as mw

    named = mw.naming(asked)
    fits = [e for e in events if not e.get("private") and mw.matches(named, str(e["title"]))]
    if named.at is not None:
        timed = [e for e in events if e["start"][11:16] == f"{named.at[0]:02d}:{named.at[1]:02d}"]
        fits = [e for e in fits if e in timed] if fits else timed
    seen: dict[tuple[str, str], dict[str, Any]] = {}
    for event in fits:  # the same event on two calendars is one meeting
        seen.setdefault((str(event["title"]).casefold(), event["start"]), event)
    fits = list(seen.values())
    if not fits:
        said = " ".join(named.words) or "the meeting"
        raise PreconditionError(f"no event matching '{said}' is on your calendar then; "
                                "say its name as it appears there")  # fmt: skip
    if len(fits) > 1:
        listed = "; ".join(f"{e['title']} at {e['start'].replace('T', ' ')}" for e in fits[:4])
        raise PreconditionError(f"more than one meeting fits: {listed}. Say which, by its time")
    return fits[0]


# ------------------------------------------------------------------ the project and its decisions
def _content(text: str) -> set[str]:
    from vesper.core import meetingwords as mw

    return {w for w in mw.title_words(text) if len(w) > 2 and w not in mw.GENERIC}


def current_decisions(decisions: list[Any]) -> tuple[list[Any], list[tuple[Any, Any]]]:
    """The decisions still standing, and (replaced, by) pairs: a later decision that says
    "instead of X" (or "rather than", "replaces", "no longer") retires an earlier one whose own
    words hold X's."""
    standing = sorted(decisions, key=lambda d: d.decided_at)  # in the order they were made
    retired: list[tuple[Any, Any]] = []
    for later in sorted(decisions, key=lambda d: d.decided_at):
        said = _INSTEAD.search(later.text)
        if said is None:
            continue
        replaced = _content(said.group(1))
        for earlier in list(standing):
            if earlier is later or earlier.decided_at > later.decided_at:
                continue
            if replaced and replaced <= _content(earlier.text):
                standing.remove(earlier)
                retired.append((earlier, later))
    return standing, retired


def _project(asked: str, title: str) -> Any:
    from vesper.memory import projects as project_memory

    with project_memory.ProjectStore(project_memory.default_path()) as store:
        said = _content(asked) | _content(title)
        named = [p for p in store.all() if _content(p.name) & said]
        project = named[0] if len(named) == 1 else store.active()
        if project is None:
            return None, [], []
        decisions = store.decisions(project.id)
    standing, retired = current_decisions(decisions)
    return project, standing, retired


# ------------------------------------------------------------------ open issues and mail
def _open_issues(words: set[str]) -> tuple[list[Any], list[Any]]:
    """Open reminders about this meeting, then the other open ones, together at most
    ``MAX_ISSUES``."""
    from vesper.capabilities.tools import reminders

    store = reminders._store_if_any()
    if store is None:
        return [], []
    with store:
        open_items = store.all("open")
    about = [r for r in open_items if words & _content(r.text)][:MAX_ISSUES]
    others = [r for r in open_items if r not in about][: MAX_ISSUES - len(about)]
    return about, others


def _mail(words: set[str]) -> tuple[dict[str, Any] | None, str]:
    from vesper.capabilities.tools import gmail

    if not words:
        return None, ""
    query = " ".join(sorted(words))
    try:
        return gmail.read(query), ""
    except PreconditionError as error:
        return None, str(error)
    except Exception as error:  # noqa: BLE001 - not signed in, offline: the brief goes on
        return None, f"your mail was not read ({type(error).__name__})"


# ------------------------------------------------------------------ the brief
def prepare(asked: str, day: str = "") -> dict[str, Any]:
    from vesper.core import meetingwords as mw

    day = day or mw.day(asked)
    files, file_note = _file_events(day)
    google, google_note = _google_events(day)
    events = files + google
    if not events:
        why = "; ".join(n for n in (file_note, google_note) if n) or "your calendar is empty then"
        raise PreconditionError(f"no meeting to prepare for: {why}")
    meeting = _choose(asked, events)
    words = set(mw.naming(asked).particular) | _content(str(meeting["title"]))
    project, standing, retired = _project(asked, str(meeting["title"]))
    if project is not None:
        words |= _content(project.name)
    issues, also = _open_issues(words)
    mail, mail_note = _mail(words)
    when = datetime.fromisoformat(meeting["start"])
    lines = [f"{meeting['title']}, {when:%a %d %b at %H:%M} [calendar: {meeting['calendar']}]"]
    decisions = [{"id": d.id, "text": d.text} for d in standing[-MAX_DECISIONS:]]
    lines += [f"Decided: {d['text']} [decision {d['id']}]" for d in decisions]
    open_items = [{"id": r.id, "text": r.text} for r in issues]
    lines += [f"Open: {r['text']} [reminder {r['id']}]" for r in open_items]
    also_open = [{"id": r.id, "text": r.text} for r in also]
    lines += [f"Also open: {r['text']} [reminder {r['id']}]" for r in also_open]
    if mail:
        lines.append(f"Mail from {mail['from']}: {mail['subject']} [mail {mail['id']}]")
    notes = [n for n in (file_note if not files else "", google_note, mail_note) if n]
    said = (f"{meeting['title']} is {when:%a %d %b at %H:%M}. "
            f"{len(decisions)} current decision(s), {len(open_items)} open issue(s)"
            + (", and the newest matching mail" if mail else "") + ".")  # fmt: skip
    return {
        "said": said,
        "brief": lines,
        "events": [meeting],
        "decisions": decisions,
        "replaced": [{"id": old.id, "text": old.text, "by": new.id} for old, new in retired],
        "open": open_items,
        "also_open": also_open,
        "mail": mail or {},
        "project": project.name if project is not None else "",
        "notes": notes,
        "_sensitivity": "HIGH",
    }


def cited(result: Mapping[str, Any]) -> list[tuple[str, str]]:
    """Each brief line's citation, as (kind, id): what the verifier and the trials re-read."""
    found = []
    for line in result.get("brief") or []:
        said = re.search(r"\[(calendar|decision|reminder|mail):? ([^\]]+)\]$", str(line))
        found.append((said.group(1), said.group(2)) if said else ("", ""))
    return found
