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
