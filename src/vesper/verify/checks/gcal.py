"""Checks for ``gcal.*`` (2026-10-09): Google's own answer, read back, against the plan the person
confirmed; and the journal row that lets ``vesper undo`` take it back, when it can be.

A check sends nothing off the machine: the handler read the event back from Google as part of
making the change (``confirmed``), and these compare that answer with what was planned.
"""

from collections.abc import Mapping
from datetime import date, datetime
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check


def _instant(value: Any) -> datetime | date | None:
    if not isinstance(value, Mapping):
        return None
    try:
        if value.get("dateTime"):
            return datetime.fromisoformat(str(value["dateTime"])).astimezone()
        if value.get("date"):
            return date.fromisoformat(str(value["date"]))
    except ValueError:
        return None
    return None


def _change(result: Mapping[str, Any]) -> Mapping[str, Any] | None:
    changed = result.get("changed")
    if isinstance(changed, list) and len(changed) == 1 and isinstance(changed[0], Mapping):
        return changed[0]
    return None


@check("gcal_change_as_confirmed")
def gcal_change_as_confirmed(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """What Google holds now is what the person was shown: the same name and time, the same
    number of people invited, or, for a cancel, cancelled."""
    change = _change(result)
    if change is None:
        return CheckResult.failed("the result does not hold exactly one calendar change")
    planned, confirmed = change.get("planned") or {}, change.get("confirmed") or {}
    operation = change.get("operation")
    problems = []
    if operation == "cancel":
        if confirmed.get("status") != "cancelled":
            problems.append(f"Google says the event is {confirmed.get('status')!r}, not cancelled")
    else:
        if operation == "create" and confirmed.get("summary") != planned.get("summary"):
            problems.append("Google holds another name than the one confirmed")
        for side in ("start", "end"):
            if _instant(confirmed.get(side)) != _instant(planned.get(side)):
                problems.append(f"Google holds another {side} than the one confirmed")
        invited = confirmed.get("attendees")
        if operation == "create" and len(invited or []) != planned.get("notifies", 0):
            problems.append(f"Google lists {len(invited or [])} invited, not "
                            f"{planned.get('notifies', 0)}")  # fmt: skip
    if problems:
        return CheckResult.failed("; ".join(problems), repairable=False)
    return CheckResult.ok(f"{operation}: Google's own answer matches what was confirmed")


@check("gcal_change_journalled")
def gcal_change_journalled(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """The change has its journal row, done; reversible exactly when nobody else was told."""
    journal, change = result.get("journal"), _change(result)
    if not isinstance(journal, Mapping) or change is None:
        return CheckResult.failed("the result names no journal row for the change")
    if journal.get("status") != "done":
        return CheckResult.failed(f"the journal row is {journal.get('status')!r}, not done")
    told = int((change.get("planned") or {}).get("notifies") or 0)
    if bool(journal.get("reversible")) == bool(told):
        return CheckResult.failed(
            "the journal says it can be undone although others were told"
            if told
            else "the journal says it cannot be undone although nobody else was told",
            repairable=False,
        )
    return CheckResult.ok(
        f"journalled as row {journal.get('id')}; "
        + ("never undone: others were told" if told else "vesper undo can take it back")
    )


@check("free_slots_hold")
def free_slots_hold(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """gcal.free_slots (2026-10-17): every slot said lies inside the window asked, is at least as
    long as asked, and overlaps none of the busy events the calendar returned; a moment said free
    has no busy event over it. Re-derived from the result's own times, nothing sent."""
    from datetime import timedelta

    from vesper.core import slotwords

    def instant(text: Any) -> datetime | None:
        try:
            return datetime.fromisoformat(str(text))
        except ValueError:
            return None

    busy = [(instant(b.get("start")), instant(b.get("end"))) for b in result.get("busy") or []]
    if any(start is None or end is None for start, end in busy):
        return CheckResult.failed("a busy event's times cannot be read")
    if result.get("at"):
        if result.get("free") and busy:
            return CheckResult.failed("the moment is said free with a busy event over it")
        return CheckResult.ok("one moment, as the calendar holds it")
    try:
        days, first, last = slotwords.parse(str(result.get("window") or ""))
    except ValueError as error:
        return CheckResult.failed(str(error))
    need = timedelta(minutes=int(result.get("minutes") or 0))
    spans = result.get("spans") or []
    if len(spans) != len(result.get("slots") or []):
        return CheckResult.failed("the slots said and their times do not match")
    for span in spans:
        start, end = instant(span.get("start")), instant(span.get("end"))
        if start is None or end is None or end - start < need:
            return CheckResult.failed(f"a slot is shorter than {need} or unreadable")
        if start.date() not in days or start.date() != end.date():
            return CheckResult.failed(f"the slot at {start} is outside the days asked")
        low = start.replace(hour=0, minute=0) + timedelta(minutes=first)
        high = start.replace(hour=0, minute=0) + timedelta(minutes=last)
        if start < low or end > high:
            return CheckResult.failed(f"the slot at {start:%H:%M} is outside the hours asked")
        if any(s < end and start < e for s, e in busy):  # type: ignore[operator]
            return CheckResult.failed(f"the slot at {start:%H:%M} overlaps a busy event")
    return CheckResult.ok(f"{len(spans)} slot(s) inside the window, clear of {len(busy)} busy")
