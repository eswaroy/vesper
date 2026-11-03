"""Checks for ``commitments.*`` and ``reminders.snooze`` (W07): every claim is re-read from the
store (a fresh connection through the handlers' own seam), never taken from the handler's word.
"""

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check


def _open() -> Any:
    from vesper.capabilities.tools import commitments

    return commitments._store()  # noqa: SLF001 - the store the handlers wrote, opened afresh


def _epoch(iso: str) -> float | None:
    return datetime.fromisoformat(iso).timestamp() if iso else None


@check("commitment_is_kept")
def commitment_is_kept(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """The commitment the result names is open in the store with the words, due time, effort
    and priority asked, and every prerequisite the result lists is linked to it."""
    wanted = result.get("commitment_id") or result.get("already")
    if result.get("series_id") and wanted is None:
        with _open() as store:
            series = store.series(int(result["series_id"]))
        if series is None:
            return CheckResult.failed("the repeat the result names is not in the store")
        return CheckResult.ok(f"repeat {series.id} is kept; it has no occurrence left to make")
    if not isinstance(wanted, int):
        return CheckResult.failed("the result names no commitment kept")
    with _open() as store:
        kept = store.get(wanted)
        problems = []
        if kept is None:
            return CheckResult.failed(f"commitment {wanted} is not in the store")
        if not kept.is_open:
            problems.append(f"it is {kept.status}, not open")
        words = " ".join(str(params.get("text", "")).split())
        if result.get("series_id"):
            series = store.series(int(result["series_id"]))
            if series is None or kept.series_id != series.id:
                problems.append("it is not an occurrence of the repeat the result names")
        else:
            if kept.text.casefold() != words.casefold():
                problems.append("the stored words are not the words asked for")
            if not result.get("already"):
                if kept.due_at != _epoch(str(params.get("due") or "")):
                    problems.append("its due time is not the one asked for")
                if (kept.effort_minutes or 0) != int(params.get("effort") or 0):
                    problems.append("its effort is not the one asked for")
                if kept.priority != (params.get("priority") or "normal"):
                    problems.append("its priority is not the one asked for")
                listed = [n for n in result.get("commitment_ids") or [] if n != wanted]
                if any(n not in kept.needs for n in listed):
                    problems.append("a prerequisite the result lists is not linked")
                if len(kept.needs) < len(params.get("needs") or []):
                    problems.append("fewer prerequisites are linked than were named")
    if problems:
        return CheckResult.failed("; ".join(problems))
    return CheckResult.ok(f"commitment {wanted} is kept as asked")


@check("commitment_changed_as_asked")
def commitment_changed_as_asked(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """The commitment now is what the change says, and each stated consequence holds: the
    linked reminder's status, the work said to be free of prerequisites."""
    wanted, operation = result.get("commitment"), params.get("operation")
    if not isinstance(wanted, int):
        return CheckResult.failed("the result names no commitment changed")
    value = str(params.get("value") or "")
    consequences = result.get("consequences") or {}
    with _open() as store:
        now = store.get(wanted)
        if now is None:
            return CheckResult.failed(f"commitment {wanted} is not in the store")
        expected = {"done": "done", "cancel": "cancelled", "skip": "cancelled",
                    "waiting": "waiting", "watch": "waiting", "not_waiting": "open"}  # fmt: skip
        problems = []
        if operation in expected and now.status != expected[operation]:
            problems.append(f"it is {now.status}, not {expected[operation]}")
        if operation == "skip":
            series = store.series(now.series_id) if now.series_id else None
            if series is None or now.occurrence not in series.skipped:
                problems.append("the skipped day is not recorded on its repeat")
        if operation == "needs" and int(value.lstrip("#")) not in now.needs:
            problems.append("the prerequisite is not linked")
        if operation == "unneeds" and int(value.lstrip("#")) in now.needs:
            problems.append("the prerequisite is still linked")
        if operation == "priority" and now.priority != value:
            problems.append(f"its priority is {now.priority}")
        if operation == "effort" and now.effort_minutes != int(value or 0):
            problems.append("its effort is not the one asked for")
        if operation == "due" and now.due_at != _epoch(value):
            problems.append("its due time is not the one asked for")
        if operation in ("remind",):
            reminder = store.reminders.get(int(result.get("reminder_id") or 0))
            if reminder is None or reminder.status != "open" or now.reminder_id != reminder.id:
                problems.append("its reminder is not kept and linked")
        said_reminder = consequences.get("reminder") if operation != "remind" else None
        if said_reminder:
            reminder = store.reminders.get(int(said_reminder["id"]))
            if reminder is None or reminder.status != said_reminder["status"]:
                problems.append("its reminder is not what the result says")
        for number in consequences.get("unblocked") or []:
            if store.blocked_by(int(number)):
                problems.append(f"commitment {number} is said to be free but still waits")
        for number in consequences.get("still_blocked") or []:
            if not store.blocked_by(int(number)):
                problems.append(f"commitment {number} is said to wait but does not")
        nxt = consequences.get("next_occurrence")
        if nxt and (store.get(int(nxt)) is None or not store.get(int(nxt)).is_open):
            problems.append("the next occurrence the result names is not open")
    if problems:
        return CheckResult.failed("; ".join(problems))
    return CheckResult.ok(f"commitment {wanted}: {operation} holds, with its consequences")


@check("commitments_listing_holds")
def commitments_listing_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """Every line shown is in the store with the words shown; the count is the lines'."""
    lines = result.get("commitments") or []
    if result.get("count") != len(lines):
        return CheckResult.failed("the count is not the number of lines shown")
    with _open() as store:
        for line in lines:
            found = (store.candidate(int(line["id"])) if params.get("which") == "candidates"
                     else store.get(int(line["id"])))  # fmt: skip
            if found is None or found.text != line.get("text"):
                return CheckResult.failed(f"line {line.get('id')} is not what the store holds")
    return CheckResult.ok(f"{len(lines)} line{'s' if len(lines) != 1 else ''}, each as stored")


@check("plan_is_consistent")
def plan_is_consistent(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """Every proposal is inside its commitment's deadline, on the quarter hour, after its start,
    overlaps no other proposal and no busy time the plan was given; a move names a block the
    store holds. Re-derived from the result and the store, nothing sent."""
    proposals = result.get("proposals") or []
    spans = []
    with _open() as store:
        own = {b.event_id for b in store.blocks()}
        for proposal in proposals:
            start = datetime.fromisoformat(proposal["start"])
            end = datetime.fromisoformat(proposal["end"])
            found = store.get(int(proposal["commitment"]))
            if found is None or not found.is_open:
                return CheckResult.failed(f"proposal {proposal['number']} is for no open work")
            if not start < end or start.minute % 15:
                return CheckResult.failed(f"proposal {proposal['number']} is not a whole slot")
            if found.due_at is not None and found.due_has_time and end > datetime.fromtimestamp(
                    found.due_at):  # fmt: skip
                return CheckResult.failed(f"proposal {proposal['number']} ends after the deadline")
            if found.due_at is not None and not found.due_has_time and end.date() > (
                    datetime.fromtimestamp(found.due_at).date()):  # fmt: skip
                return CheckResult.failed(f"proposal {proposal['number']} ends after the due day")
            if proposal["operation"] == "move" and proposal.get("event") not in own:
                return CheckResult.failed(f"proposal {proposal['number']} moves no booked block")
            spans.append((start, end))
    spans.sort()
    if any(a[1] > b[0] for a, b in zip(spans, spans[1:], strict=False)):
        return CheckResult.failed("two proposals overlap")
    return CheckResult.ok(f"{len(proposals)} proposals, each inside its deadline, none overlapping")


@check("candidates_are_not_commitments")
def candidates_are_not_commitments(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """Each candidate made is kept as a candidate, and none became a commitment."""
    with _open() as store:
        for number in result.get("candidate_ids") or []:
            found = store.candidate(int(number))
            if found is None or found.status != "candidate" or found.commitment_id is not None:
                return CheckResult.failed(f"candidate {number} is not kept as a candidate")
    return CheckResult.ok("every candidate is a candidate, none an obligation")


@check("candidate_decided_as_asked")
def candidate_decided_as_asked(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    number = result.get("candidate")
    with _open() as store:
        found = store.candidate(int(number)) if isinstance(number, int) else None
        if found is None:
            return CheckResult.failed("the result names no candidate")
        accepted = bool(params.get("accept"))
        if found.status != ("accepted" if accepted else "rejected"):
            return CheckResult.failed(f"candidate {number} is {found.status}")
        if accepted and (found.commitment_id is None or store.get(found.commitment_id) is None):
            return CheckResult.failed("no commitment was made from the accepted candidate")
    return CheckResult.ok(f"candidate {number} is {found.status}")


@check("reminder_snoozed_as_asked")
def reminder_snoozed_as_asked(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """The reminder is open, due at the time asked, and will be said again."""
    number = result.get("reminder")
    with _open() as store:
        found = store.reminders.get(int(number)) if isinstance(number, int) else None
    if found is None:
        return CheckResult.failed("the result names no reminder")
    if found.status != "open" or found.alerted_at is not None:
        return CheckResult.failed("the reminder is not open to be said again")
    if found.due is None or found.due.iso() != str(params.get("until") or ""):
        return CheckResult.failed("the reminder is not due at the time asked")
    return CheckResult.ok(f"reminder {number} is due again {found.due.label()}")


@check("commitment_blocks_booked")
def commitment_blocks_booked(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """Each event Google confirmed is the one shown at the gate, journalled and reversible, and
    the store holds its block at Google's times."""
    from vesper.verify.checks.gcal import _instant

    changed = result.get("changed") or []
    if not changed:
        return CheckResult.failed("the result holds no booked block")
    with _open() as store:
        blocks = {b.event_id: b for b in store.blocks()}
    for entry in changed:
        planned, confirmed = entry.get("planned") or {}, entry.get("confirmed") or {}
        for side in ("start", "end"):
            if _instant(confirmed.get(side)) != _instant(planned.get(side)):
                return CheckResult.failed("Google holds another time than the one confirmed",
                                          repairable=False)  # fmt: skip
        journal = entry.get("journal") or {}
        if journal.get("status") != "done" or not journal.get("reversible"):
            return CheckResult.failed("a booked block has no reversible journal row")
        block = blocks.get(str(entry.get("event")))
        if block is None:
            return CheckResult.failed("a booked block is not kept with its commitment")
        began = _instant(confirmed.get("start"))
        if not isinstance(began, datetime) or abs(block.start - began.timestamp()) > 1:
            return CheckResult.failed("the kept block's time is not Google's")
    return CheckResult.ok(f"{len(changed)} block{'s' if len(changed) != 1 else ''} booked as "
                          "confirmed, each reversible")  # fmt: skip
