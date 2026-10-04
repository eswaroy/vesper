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
