"""Checks for ``reminders.*`` (2026-10-09): every claim is re-read from the store, never taken
from the handler's own word (the facts memory's rule, ``verify/checks/memory.py``)."""

from collections.abc import Mapping
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check


def open_reminders() -> Any:
    """The store the capabilities wrote (tests replace this)."""
    from vesper.memory.reminders import ReminderStore, store_key

    return ReminderStore(key=store_key())


def _item(result: Mapping[str, Any]) -> Mapping[str, Any] | None:
    items = result.get("reminders")
    if isinstance(items, list) and len(items) == 1 and isinstance(items[0], Mapping):
        return items[0]
    return None


@check("reminder_is_kept")
def reminder_is_kept(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """The reminder the result names is in the store, open, with exactly these words and the
    due time asked for (or none)."""
    item = _item(result)
    wanted = result.get("reminder_id") or result.get("already")
    if item is None or not isinstance(wanted, int):
        return CheckResult.failed("the result names no reminder kept")
    with open_reminders() as store:
        kept = store.get(wanted)
    if kept is None:
        return CheckResult.failed(f"reminder {wanted} is not in the store")
    problems = []
    if (
        kept.text != item.get("text")
        or kept.text.casefold() != " ".join(str(params.get("text", "")).split()).casefold()
    ):
        problems.append("the stored words are not the words asked for")
    if kept.status != "open":
        problems.append(f"it is {kept.status}, not open")
    due = kept.due
    asked = str(params.get("due") or "")
    if (due.iso() if due else "") != asked:
        problems.append(f"its due time is {due.iso() if due else 'none'}, not {asked or 'none'}")
    if problems:
        return CheckResult.failed("; ".join(problems))
    return CheckResult.ok(f"reminder {wanted} is kept, word for word, due {asked or 'whenever'}")


@check("reminder_closed_as_asked")
def reminder_closed_as_asked(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """The reminder the result names now has the status the result claims, done or cancelled,
    and a time it was closed."""
    item = _item(result)
    wanted, status = result.get("reminder"), result.get("status")
    if item is None or not isinstance(wanted, int) or status not in ("done", "cancelled"):
        return CheckResult.failed("the result names no reminder closed")
    with open_reminders() as store:
        stored = store.get(wanted)
    if stored is None:
        return CheckResult.failed(f"reminder {wanted} is not in the store")
    if stored.status != status or stored.closed_at is None:
        return CheckResult.failed(f"reminder {wanted} is {stored.status}, not {status}")
    if stored.text != item.get("text"):
        return CheckResult.failed("the result's words are not the stored reminder's")
    return CheckResult.ok(f"reminder {wanted} is {status}")


@check("reminders_listing_holds")
def reminders_listing_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """Every reminder listed is in the store with the words and status shown, the count is the
    list's length, and nothing closed is listed as open (or the reverse)."""
    items = result.get("reminders")
    if not isinstance(items, list):
        return CheckResult.failed("reminders is not a list")
    if result.get("count") != len(items):
        return CheckResult.failed(f"reports {result.get('count')} reminders, lists {len(items)}")
    if not items:
        return CheckResult.ok("nothing to list")
    which = str(result.get("which") or params.get("which") or "open")
    problems = []
    with open_reminders() as store:
        for item in items:
            stored = store.get(item.get("id")) if isinstance(item.get("id"), int) else None
            if stored is None:
                problems.append(f"reminder {item.get('id')} is not in the store")
                continue
            if stored.text != item.get("text") or stored.status != item.get("status"):
                problems.append(f"reminder {stored.id} is not shown as stored")
            if which in ("open", "today", "overdue") and stored.status != "open":
                problems.append(f"reminder {stored.id} is {stored.status}, listed as {which}")
            if which == "done" and stored.status != "done":
                problems.append(f"reminder {stored.id} is {stored.status}, listed as done")
    if problems:
        return CheckResult.failed("; ".join(problems[:5]))
    return CheckResult.ok(f"{len(items)} reminder(s), each as stored")
