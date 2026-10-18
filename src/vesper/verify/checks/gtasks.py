"""Checks for ``tasks.sync_google`` (2026-10-17, feature 9 of the engineer features): every change
planned was made, each change in Google Tasks has its journal row, done, and can be taken back
exactly when it should; the reminders said to be added or marked done here are, read back.

A check sends nothing off the machine: Google's side was read back by the handler as part of
making each change (the journal row keeps what vesper left).
"""

from collections.abc import Mapping
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check

REMOTE = ("create", "complete")
HERE = ("done_here", "import", "unlink")


@check("tasks_synced_as_planned")
def tasks_synced_as_planned(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """Every planned change made once; Google's journalled and reversible as it should be; the
    reminders added or closed here read back as said."""
    from vesper.capabilities.actions import gtasks

    counts = dict(result.get("counts") or {})
    applied = [a for a in result.get("applied") or [] if isinstance(a, Mapping)]
    here = [h for h in result.get("here") or [] if isinstance(h, Mapping)]
    if sum(counts.values()) != result.get("planned"):
        return CheckResult.failed("the changes made and the changes planned do not agree")
    remote = [a for a in applied if a.get("operation") in REMOTE]
    if len(remote) != sum(counts.get(kind, 0) for kind in REMOTE):
        return CheckResult.failed(f"not every planned change in {gtasks.SERVICE} was made")
    if len(here) != sum(counts.get(kind, 0) for kind in HERE):
        return CheckResult.failed("not every planned change to the reminders was made")
    for entry in applied:
        if entry.get("status") != "done" or not entry.get("undo_id"):
            return CheckResult.failed(f"a change in {gtasks.SERVICE} has no finished journal row")
        if bool(entry.get("reversible")) != (entry.get("operation") in REMOTE):
            return CheckResult.failed("a journal row's undo does not fit its change",
                                      repairable=False)  # fmt: skip
    added = [int(h["reminder"]) for h in here if h.get("operation") == "added"]
    if added != list(result.get("reminder_ids") or []):
        return CheckResult.failed("the reminders added and their numbers do not agree")
    store = gtasks._reminders()
    try:
        for entry in here:
            if entry.get("operation") not in ("added", "done"):
                continue
            kept = store.get(int(entry["reminder"]))
            wanted = "open" if entry["operation"] == "added" else "done"
            if kept is None or kept.status != wanted:
                return CheckResult.failed(f"reminder {entry['reminder']} is not {wanted} here")
    finally:
        store.close()
    return CheckResult.ok(f"{len(remote)} change(s) in {gtasks.SERVICE} journalled, "
                          f"{len(here)} here, read back")  # fmt: skip
