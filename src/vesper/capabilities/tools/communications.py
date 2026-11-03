"""W06: explicit file selection, exact-message replies and opt-in on-demand reply tracking."""

import json
import re
from email.utils import getaddresses
from typing import Any
from urllib.parse import quote

from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.tools import gmail

_SERVICE_ID = re.compile(r"[A-Za-z0-9_-]{1,100}")
_MESSAGE_ID = re.compile(r"<[^<>\s\x00-\x1f]{1,250}@[^<>\s\x00-\x1f]{1,250}>")


def service_id(value: str) -> str:
    if not _SERVICE_ID.fullmatch(value):
        raise PreconditionError("name one exact Gmail message or thread ID")
    return value


def egress(**_: object) -> list[tuple[str, str]]:
    return [("the selected message/thread ID (reading mail headers only)", gmail.HOST)]


def draft_sources(draft: Any) -> list[str]:
    return [draft.source_trace_id] if draft.source_trace_id else []


def attach(draft_number: int, source_path: str, purpose: str) -> dict[str, Any]:
    from vesper.memory.attachments import MAX_ATTACHMENTS, MAX_TOTAL, select

    item = select(source_path, purpose)
    with gmail.open_drafts() as store:
        draft = store.get(draft_number)
        if draft is None or draft.status != "kept":
            raise PreconditionError("choose a kept draft number; nothing was attached")
        items = list(draft.attachments)
        if any(a["path"] == item["path"] for a in items):
            raise PreconditionError("that file is already selected; detach it before replacing it")
        items.append(item)
        if len(items) > MAX_ATTACHMENTS or sum(a["size"] for a in items) > MAX_TOTAL:
            raise PreconditionError("use at most five attachments totalling 10 MB")
        try:
            changed = store.revise(draft_number, attachments=items)
        except ValueError as error:
            raise PreconditionError(str(error)) from None
    return {
        "done": gmail.shown_draft(changed, changed=True),
        "draft_number": draft_number,
        "attachments": len(items),
        "_sensitivity": "HIGH",
        "communication_sources": draft_sources(changed),
    }


def detach(draft_number: int, attachment_number: int) -> dict[str, Any]:
    with gmail.open_drafts() as store:
        draft = store.get(draft_number)
        if draft is None or not 1 <= attachment_number <= len(draft.attachments):
            raise PreconditionError("choose an attachment number shown on the draft")
        items = list(draft.attachments)
        items.pop(attachment_number - 1)
        try:
            changed = store.revise(draft_number, attachments=items)
        except ValueError as error:
            raise PreconditionError(str(error)) from None
    return {
        "done": gmail.shown_draft(changed, changed=True),
        "draft_number": draft_number,
        "attachments": len(items),
        "_sensitivity": "HIGH",
        "communication_sources": draft_sources(changed),
    }


def reply(message_id: str, body: str, *, _request_id: str | None = None) -> dict[str, Any]:
    """Only headers of the exact selected message. Never infer reply-all or quote its content."""
    message_id = service_id(message_id)
    selected = gmail.metadata(gmail.open_session(), message_id)
    if str(selected.get("id") or "") != message_id:
        raise PreconditionError("Gmail returned a different message; no reply was drafted")
    seen = [
        str(h.get("name", "")).lower() for h in (selected.get("payload") or {}).get("headers") or []
    ]
    if any(seen.count(name) > 1 for name in ("from", "reply-to", "message-id", "references")):
        raise PreconditionError("the selected message has ambiguous reply headers")
    headers = gmail._headers(selected)  # noqa: SLF001 - the service's shared header parser
    thread_id = service_id(str(selected.get("threadId") or ""))
    recipient_headers = headers.get("reply-to") or headers.get("from") or ""
    people = [p for _, p in getaddresses([recipient_headers])]
    if len(people) != 1:
        raise PreconditionError("the reply address is ambiguous; choose one exact address")
    original = headers.get("message-id", "")
    if not _MESSAGE_ID.fullmatch(original):
        raise PreconditionError("the selected message has no usable Message-ID; no thread guessed")
    references = headers.get("references", "")
    refs = references.split() if references else []
    if len(refs) > 40 or any(not _MESSAGE_ID.fullmatch(r) for r in refs):
        raise PreconditionError("the selected message has invalid References headers")
    refs = list(dict.fromkeys([*refs, original]))
    from vesper.capabilities.tools.memory import _gate
    from vesper.safety.sensitivity import Sensitivity

    if _gate().classify(" ".join(refs)).level is Sensitivity.CRITICAL:
        raise PreconditionError("CRITICAL reply headers cannot be kept or sent")
    subject = headers.get("subject") or ""
    if not re.match(r"(?i)^re:\s", subject):
        subject = "Re: " + subject
    people, subject, body = gmail.check_message(people, subject, body)
    with gmail.open_drafts() as store:
        from vesper.memory.drafts import MAX_KEPT

        if len(store.all("kept")) >= MAX_KEPT:
            raise PreconditionError("too many kept drafts; remove one before drafting a reply")
        number = store.add(
            people,
            subject,
            body,
            source_trace_id=_request_id,
            thread={
                "thread_id": thread_id,
                "in_reply_to": original,
                "references": " ".join(refs),
                "source_message": message_id,
            },
        )
        draft = store.get(number)
    return {
        "done": gmail.shown_draft(draft, kept_now=True),
        "draft_id": number,
        "source_message": message_id,
        "thread_id": thread_id,
        "_sensitivity": "HIGH",
    }


reply.accepts_request_id = True


def track_wait(draft_number: int, stop: bool = False, *,
               _request_id: str | None = None) -> dict[str, Any]:  # fmt: skip
    with gmail.open_drafts() as store:
        draft = store.get(draft_number)
        if stop:
            if store.waiting(draft_number) is None:
                raise PreconditionError("not currently tracking this draft")
            store.stop_wait(draft_number)
            return {
                "done": "Reply tracking stopped; no reminder or notification was created.",
                "draft_number": draft_number,
                "state": "stopped",
                "_sensitivity": "HIGH",
            }
        if draft is None or draft.status != "sent" or not draft.message_id:
            raise PreconditionError("choose a draft whose send was acknowledged by Gmail")
        sent = gmail.metadata(gmail.open_session(), service_id(draft.message_id))
        if "SENT" not in (sent.get("labelIds") or []):
            raise PreconditionError("Gmail does not confirm this message as sent")
        thread = service_id(str(sent.get("threadId") or ""))
        after = str(sent.get("internalDate") or "")
        if not after.isdigit() or not 0 < int(after) < 10**16:
            raise PreconditionError("Gmail returned no usable sent time; no waiting state created")
        from vesper.core.eventwords import EMAIL

        people = [a for _, a in getaddresses([gmail._headers(sent).get("to", "")])]  # noqa: SLF001 - shared Gmail parser
        if not people or any(not EMAIL.fullmatch(p) for p in people):
            raise PreconditionError("Gmail returned no usable recipient set")
        store.track(
            draft_number,
            thread,
            draft.message_id,
            [p.lower() for p in people],
            int(after),
            source_trace_id=_request_id,
        )
    return {
        "done": f"Tracking replies to draft {draft_number} on demand. Say 'check replies "
        f"to draft {draft_number}'. No automatic reminders were enabled.",
        "waiting_for_draft": draft_number,
        "draft_number": draft_number,
        "state": "waiting",
        "_sensitivity": "HIGH",
        "communication_sources": draft_sources(draft),
    }


track_wait.accepts_request_id = True


def stop_wait(draft_number: int) -> dict[str, Any]:
    """Stopping a local watch must work even after the owner revokes Google access."""
    return track_wait(draft_number, stop=True)


def check_wait(draft_number: int) -> dict[str, Any]:
    with gmail.open_drafts() as store:
        waiting = store.waiting(draft_number)
    if waiting is None or waiting["state"] != "waiting":
        raise PreconditionError("not currently tracking replies to this draft")
    thread = service_id(waiting["thread_id"])
    result = gmail.open_session().call(
        "GET", f"{gmail.API}/threads/{quote(thread, safe='')}?format=metadata&metadataHeaders=From"
    )
    if result.get("id") != thread:
        raise PreconditionError("Gmail returned a different thread; no reply confirmed")
    expected = set(json.loads(waiting["people_json"]))
    replies = []
    for message in result.get("messages") or []:
        when = str(message.get("internalDate") or "")
        who = {a.lower() for _, a in getaddresses([gmail._headers(message).get("from", "")])}  # noqa: SLF001 - shared Gmail parser
        if (
            message.get("threadId") == thread
            and message.get("id") != waiting["message_id"]
            and "SENT" not in (message.get("labelIds") or [])
            and when.isdigit()
            and int(when) > waiting["after_ms"]
            and len(who) == 1
            and who <= expected
        ):
            replies.append(service_id(str(message.get("id") or "")))
    return {
        "done": f"Found {len(replies)} later replies from the expected recipients in this "
        "thread. This does not establish that their content resolves your request.",
        "draft_number": draft_number,
        "state": "reply_found" if replies else "waiting",
        "reply_ids": replies,
        "thread_id": thread,
        "_sensitivity": "HIGH",
        "communication_sources": [waiting["source_trace_id"]] if waiting["source_trace_id"] else [],
    }
