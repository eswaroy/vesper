"""Independent W06 checks: exact selected addresses, stored file manifests and waiting state."""

from pathlib import Path

from vesper.capabilities.errors import PreconditionError
from vesper.verify.contract import CheckResult, check


@check("contact_results_hold")
def contact_results_hold(result, params, context):
    from vesper.core.eventwords import EMAIL

    rows = result.get("results")
    if not isinstance(rows, list) or result.get("count") != len(rows) or len(rows) > 500:
        return CheckResult.failed("the contact result count is inconsistent")
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str):
            return CheckResult.failed("a contact has no usable name")
        addresses = row.get("addresses")
        if not isinstance(addresses, list) or any(not EMAIL.fullmatch(a) for a in addresses):
            return CheckResult.failed("a contact has an invalid address")
    return CheckResult.ok("explicit contact candidates shown without selecting a recipient")


@check("communication_draft_holds")
def communication_draft_holds(result, params, context):
    from vesper.capabilities.tools import gmail
    from vesper.memory.attachments import read_selected

    number = result.get("draft_id", result.get("draft_number"))
    with gmail.open_drafts() as store:
        draft = store.get(number) if isinstance(number, int) else None
        previous = store.versions(number) if draft else []
    if draft is None or draft.status != "kept":
        return CheckResult.failed("the result does not name a kept draft")
    if "draft_number" in params and number != params["draft_number"]:
        return CheckResult.failed("the wrong draft changed")
    if "message_id" in params:
        if draft.thread.get("source_message") != params["message_id"]:
            return CheckResult.failed("the draft does not reply to the selected message")
        if draft.body != str(params.get("body") or "").strip():
            return CheckResult.failed("the reply words differ from the requested words")
        if not draft.thread.get("in_reply_to") or len(draft.to) != 1:
            return CheckResult.failed("the reply has no exact single recipient/thread")
    else:
        if not previous or result.get("attachments") != len(draft.attachments):
            return CheckResult.failed("the attachment edit is not reversible or its count is wrong")
        before = list(previous[-1].attachments)
        if "source_path" in params:
            if len(draft.attachments) != len(before) + 1:
                return CheckResult.failed("exactly one attachment was not added")
            added = draft.attachments[-1]
            if (
                added.get("path") != str(Path(params["source_path"]).resolve())
                or added.get("purpose") != str(params.get("purpose") or "").strip()
                or list(draft.attachments[:-1]) != before
            ):
                return CheckResult.failed("the attachment selection or purpose differs")
        else:
            index = params.get("attachment_number", 0) - 1
            if not 0 <= index < len(before):
                return CheckResult.failed("the removed attachment number is invalid")
            before.pop(index)
            if list(draft.attachments) != before:
                return CheckResult.failed("a different attachment was removed")
    try:
        for item in draft.attachments:
            read_selected(item)
    except (PreconditionError, KeyError, TypeError):
        return CheckResult.failed("a selected attachment is missing, changed or not permitted")
    return CheckResult.ok("the exact draft, selected attachments and thread metadata are kept")


@check("communication_wait_holds")
def communication_wait_holds(result, params, context):
    from vesper.capabilities.tools import gmail

    with gmail.open_drafts() as store:
        waiting = store.waiting(params["draft_number"])
    if waiting is None or result.get("draft_number") != params["draft_number"]:
        return CheckResult.failed("there is no matching explicit waiting record")
    if "reply_ids" in result:
        ids = result["reply_ids"]
        if waiting["state"] != "waiting" or not isinstance(ids, list):
            return CheckResult.failed("the draft is not explicitly tracked")
        state = "reply_found" if ids else "waiting"
        if result.get("state") != state or result.get("thread_id") != waiting["thread_id"]:
            return CheckResult.failed("the reply evidence names a different thread/state")
    elif waiting["state"] != (
        "stopped"
        if params.get("stop") or (context and context.spec.id == "mail.stop_reply")
        else "waiting"
    ):
        return CheckResult.failed("reply tracking is not in the requested state")
    return CheckResult.ok("only the explicitly selected sent draft is tracked on demand")
