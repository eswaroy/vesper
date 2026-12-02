"""Checks for calendar.agenda: every event listed is re-read from the calendar files themselves.

The handler parsed the files; this check parses them again over the same window and requires
each listed event (its start and title) to be there, and none of them twice. An event that is
not in any file would be vesper inventing an appointment, the one thing a calendar must never do.
"""

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check


@check("agenda_matches_calendar")
def agenda_matches_calendar(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    from vesper.capabilities.tools import calendar

    events = result.get("events")
    if not isinstance(events, list):
        return CheckResult.failed("the result lists no events")
    starts = [datetime.fromisoformat(str(e.get("start"))) for e in events if e.get("start")]
    if not events:
        return CheckResult.ok("nothing on the calendar in that window")
    begin = min(starts)
    end = max(starts) + timedelta(minutes=1)
    found: set[tuple[str, str, str]] = set()
    for path in calendar.registered():
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        for event in calendar.parse(text, path.name, begin, end):
            found.add(
                (event.start.isoformat(timespec="minutes"), event.title or "(no title)", path.name)
            )
    listed = [(str(e.get("start")), str(e.get("title")), str(e.get("calendar"))) for e in events]
    missing = [title for start, title, cal in listed if (start, title, cal) not in found]
    if missing:
        return CheckResult.failed(f"{len(missing)} listed event(s) are in no calendar file")
    if len(set(listed)) != len(listed):
        return CheckResult.failed("an event is listed twice")
    return CheckResult.ok(f"{len(listed)} event(s), each re-read from its calendar file")


@check("meeting_brief_holds")
def meeting_brief_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """meeting.prepare (D3): every line of the brief names its source, and each source is read
    again: a decision cited is in the project's log and still current, a reminder cited is still
    open, the mail cited is the one shown, and the meeting is the one event the brief shows."""
    from vesper.capabilities.tools import meetings, reminders
    from vesper.memory import projects as project_memory

    citations = meetings.cited(result)
    if not citations or any(kind == "" for kind, _ in citations):
        return CheckResult.failed("a line of the brief names no source")
    meetings_cited = [kind for kind, _ in citations].count("calendar")
    if meetings_cited != 1 or len(result.get("events") or []) != 1:
        return CheckResult.failed("the brief is not about exactly one meeting")
    decisions = {str(d["id"]) for d in result.get("decisions") or []}
    cited_decisions = {i for kind, i in citations if kind == "decision"}
    if cited_decisions != decisions:
        return CheckResult.failed("the decisions cited are not the decisions shown")
    if cited_decisions:
        with project_memory.ProjectStore(project_memory.default_path()) as store:
            found = store.find(str(result.get("project") or ""))
            logged = store.decisions(found.id) if found is not None else []
        standing, _ = meetings.current_decisions(logged)
        if not cited_decisions <= {str(d.id) for d in standing}:
            return CheckResult.failed("a decision cited is not current in the project's log")
    cited_open = {i for kind, i in citations if kind == "reminder"}
    if cited_open:
        store = reminders._store_if_any()
        open_now = set()
        if store is not None:
            with store:
                open_now = {str(r.id) for r in store.all("open")}
        if not cited_open <= open_now:
            return CheckResult.failed("a reminder cited is not open")
    mail = result.get("mail")
    cited_mail = [i for kind, i in citations if kind == "mail"]
    if cited_mail != ([str(mail["id"])] if mail else []):
        return CheckResult.failed("the mail cited is not the mail shown")
    return CheckResult.ok(f"{len(citations)} line(s), each read again from its source")
