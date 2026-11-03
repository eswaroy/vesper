"""``gmail.send`` — an email from the owner's Gmail (2026-10-09; google-integration-decision.md).

Treated exactly like ``social.post_bluesky``'s send (the brief): **IRREVERSIBLE and
ALWAYS_CONFIRM**. Nothing pre-approves it: not ``--yes``, not a trigger, not a spoken yes. A sent
email cannot be unsent, so nothing is journalled and ``vesper undo`` never offers to.

The words are the person's own, read by rules (``core/mailwords.py``): recipients as written
email addresses, a subject from "about ...", a body after "saying", a colon or in quotes; or a
draft kept on this machine ("send draft 3"). **The plan** (read-only) checks them at the HIGH
ceiling (a CRITICAL value is refused, never sent), reads the owner's own address from Gmail for
the From line, and the gate shows exactly what goes and to whom. **Apply** sends that message
once (``messages.send``, the ``gmail.send`` scope) and reads it back from Sent.
"""

import base64
import hashlib
import json
from dataclasses import dataclass, field
from email.message import EmailMessage
from pathlib import Path
from typing import Any
from urllib.parse import quote

from vesper.capabilities.actions.filesystem import PlanError
from vesper.capabilities.errors import CapabilityError, PreconditionError
from vesper.capabilities.tools import gmail
from vesper.core.mailwords import SELF

SERVICE = "Gmail"
PREVIEW = 160


def body_digest(text: str) -> str:
    return hashlib.sha256(text.replace("\r\n", "\n").rstrip("\n").encode()).hexdigest()


def _confirmed_files(session: Any, sent_id: str, part: dict) -> list[dict[str, str]]:
    files = []
    if part.get("filename"):
        body = part.get("body") or {}
        if body.get("attachmentId"):
            url = (
                f"{gmail.API}/messages/{quote(sent_id, safe='')}/attachments/"
                f"{quote(str(body['attachmentId']), safe='')}"
            )
            body = json.loads(session.download(url, max_bytes=8_000_000))
        data = str(body.get("data") or "")
        content = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
        files.append({"name": str(part["filename"]), "sha256": hashlib.sha256(content).hexdigest()})
    for child in part.get("parts") or []:
        files.extend(_confirmed_files(session, sent_id, child))
    return files


@dataclass(frozen=True, slots=True)
class MailChange:
    """What the gate shows: the exact message, and who it goes to."""

    sender: str
    to: tuple[str, ...]
    subject: str
    body: str
    draft: int = 0
    operation: str = "send"
    service: str = SERVICE
    effect: str = "it sends an email from your Gmail"
    undo: str = "it cannot be taken back: once Gmail sends it, it is delivered"
    attachments: tuple[dict[str, Any], ...] = field(default=(), repr=False)
    thread: dict[str, str] = field(default_factory=dict, repr=False)
    draft_fingerprint: str = ""
    source_traces: tuple[str, ...] = ()

    @property
    def notifies(self) -> int:
        """The people it reaches besides the owner: a send to oneself still always asks."""
        return sum(1 for person in self.to if person != self.sender.lower())

    @property
    def target(self) -> Path:  # the gate's lists read ``describe``; this keeps as_dict honest
        return Path(SERVICE)

    def describe(self) -> str:
        subject = f"'{self.subject}'" if self.subject else "(no subject)"
        which = f"draft {self.draft}: " if self.draft else ""
        files = "".join(
            f"\nAttachment: {a['path']} ({a['size']} bytes), SHA-256 {a['sha256']}, "
            f"purpose: {a['purpose']}"
            for a in self.attachments
        )
        thread = f"\nReply in thread: {self.thread['thread_id']}" if self.thread else ""
        return (f"send {which}an email from {self.sender} to {', '.join(self.to)}, {subject}, "
                f'{len(self.body)} characters: "{self.body}"{files}{thread}')  # fmt: skip

    def as_dict(self) -> dict[str, Any]:
        return {"operation": "send", "target": SERVICE, "notifies": self.notifies}


@dataclass(slots=True)
class MailPlan:
    changes: list[MailChange] = field(default_factory=list)

    @property
    def message(self) -> MailChange:
        return self.changes[0]

    def as_trace_detail(self) -> dict[str, Any]:
        """For ``plan_json``: how many, how long, which draft; never the words or addresses."""
        message = self.message
        return {"mail": {
            "to": len(message.to), "characters": len(message.body), "draft": message.draft or None,
            "sha256": hashlib.sha256(message.body.encode()).hexdigest(),
            "attachments": len(message.attachments), "reply": bool(message.thread),
        }}  # fmt: skip


def send_egress(to: list[str] | None = None, draft: str = "", **_: object) -> list[tuple[str, str]]:
    who = ", ".join("your own address" if p == SELF else p for p in to or []) or (
        "the people on the draft"
    )
    return [(f"the email for {who} (its subject and words)", gmail.HOST)]


def _kept_draft(which: str) -> Any:
    """ "#N" is that draft; "" is the one written or changed most recently (2026-10-10: "the
    draft" after mail.compose). The gate shows the whole email, and which draft, before it goes."""
    with gmail.open_drafts() as store:
        if which.startswith("#") and which[1:].isdigit():
            found = store.get(int(which[1:]))
            if found is None:
                raise PlanError(f"there is no draft {which[1:]}: `vesper drafts` lists them")
            if found.status != "kept":
                raise PlanError(f"draft {found.id} was sent already")
            if store.pending_send(found.id):
                raise PlanError("this draft's send already started; check Sent mail")
            return found
        found = store.latest()
    if found is None:
        raise PlanError("no draft is kept: say who to and what it says, or draft one first")
    return found


def plan_send(
    draft: str = "", to: list[str] | None = None, subject: str = "", body: str = ""
) -> MailPlan:
    """The one message to send, exactly. Reads the owner's address; sends nothing.

    No words given means a kept draft: "send draft 3", "send the draft", and "send it to
    bob@example.com" (the draft in focus, to the people named now, else its own)."""
    number = 0
    attachments: tuple[dict, ...] = ()
    thread: dict[str, str] = {}
    fingerprint = ""
    sources = []
    if not body:
        kept = _kept_draft(draft or "")
        to = list(to or []) or list(kept.to)
        subject, body, number = kept.subject, kept.body, kept.id
        attachments, thread = kept.attachments, kept.thread
        from vesper.memory.drafts import draft_digest

        fingerprint = draft_digest(kept)
        sources = [kept.source_trace_id] if kept.source_trace_id else []
        if not to:
            raise PlanError(
                f"draft {kept.id} is to nobody yet: say who, like 'send it to name@example.com'"
            )
    try:
        from vesper.memory.contacts import bind_recipients

        to, contact_sources = bind_recipients(to or [])
        sources.extend(contact_sources)
        people, subject, body = gmail.check_message(to or [], subject, body)
    except PreconditionError as refusal:
        raise PlanError(str(refusal)) from None
    profile = gmail.open_session().call("GET", f"{gmail.API}/profile")
    sender = str(profile.get("emailAddress") or "").lower()
    if not sender:
        raise PlanError("Gmail did not say which address you send from")
    # "me": the owner's own address as Gmail says it now (core/mailwords.SELF); the gate shows it.
    people = list(dict.fromkeys(sender if person == SELF else person for person in people))
    from vesper.memory.attachments import read_selected

    for item in attachments:
        read_selected(item)
    return MailPlan(
        [
            MailChange(
                sender,
                tuple(people),
                subject,
                body,
                number,
                attachments=attachments,
                thread=thread,
                draft_fingerprint=fingerprint,
                source_traces=tuple(dict.fromkeys(sources)),
            )
        ]
    )


class SendAction:
    """The ACTION handler: calling it plans; ``apply`` sends exactly that message, once."""

    def __call__(self, **params: Any) -> MailPlan:
        return self.plan(**params)

    def plan(self, draft: str = "", to: list[str] | None = None, subject: str = "",
             body: str = "") -> MailPlan:  # fmt: skip
        return plan_send(draft, to, subject, body)

    def apply(self, plan: MailPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        """Send. Nothing is journalled: an email is not a file, and vesper cannot unsend it."""
        message = plan.message
        gmail.check_message(list(message.to), message.subject, message.body)  # again, as sent
        mime = EmailMessage()
        mime["From"], mime["To"] = message.sender, ", ".join(message.to)
        mime["Subject"] = message.subject
        from vesper.memory.attachments import read_selected

        if message.thread:
            mime["In-Reply-To"] = message.thread["in_reply_to"]
            mime["References"] = message.thread["references"]
        mime.set_content(message.body)
        for item in message.attachments:
            content = read_selected(item)
            mime.add_attachment(
                content, maintype="application", subtype="octet-stream", filename=item["name"]
            )
        raw = base64.urlsafe_b64encode(mime.as_bytes()).decode("ascii")
        session = gmail.open_session()
        current_sender = session.call("GET", f"{gmail.API}/profile").get("emailAddress", "")
        if str(current_sender).lower() != message.sender.lower():
            raise PreconditionError("the sending account changed after review; review it again")
        digest = hashlib.sha256(
            json.dumps(
                [
                    message.sender,
                    message.to,
                    message.subject,
                    message.body,
                    message.attachments,
                    message.thread,
                ],
                sort_keys=True,
            ).encode()
        ).hexdigest()
        with gmail.open_drafts() as store:
            store.claim_send(trace_id, message.draft, digest, expected=message.draft_fingerprint)
        outgoing = {"raw": raw}
        if message.thread:
            outgoing["threadId"] = message.thread["thread_id"]
        try:
            sent = session.call("POST", f"{gmail.API}/messages/send", outgoing)
        except Exception:  # noqa: BLE001 - uncertain service result must never authorize a retry
            raise CapabilityError(
                "the send result is uncertain; check your Sent mail. "
                "Nothing is retried automatically"
            ) from None
        sent_id = str(sent.get("id") or "")
        if not sent_id:
            raise CapabilityError("Gmail did not say it sent the message; check your Sent mail")
        with gmail.open_drafts() as store:
            store.finish_send(trace_id, sent_id)
            if message.draft:
                store.mark_sent(message.draft, sent_id)
        confirmed: dict[str, Any] = {}
        try:  # the message exists now: a failed read-back is reported, never raised
            back = session.call(
                "GET", f"{gmail.API}/messages/{quote(sent_id, safe='')}?format=full"
            )
            head = {str(h.get("name", "")).lower(): str(h.get("value", ""))
                    for h in (back.get("payload") or {}).get("headers") or []}  # fmt: skip
            confirmed = {"to": head.get("to", ""), "subject": head.get("subject", ""),
                         "labels": list(back.get("labelIds") or [])}  # fmt: skip
            confirmed.update(
                {
                    "message": str(back.get("id") or ""),
                    "thread": str(back.get("threadId") or ""),
                    "cc": head.get("cc", ""),
                    "bcc": head.get("bcc", ""),
                    "body_sha256": body_digest(gmail._text_of(back.get("payload") or {})),  # noqa: SLF001 - same MIME reader as incoming Gmail
                    "attachments": _confirmed_files(session, sent_id, back.get("payload") or {}),
                }
            )
        except Exception as error:  # noqa: BLE001 - report the type, never private service prose
            confirmed = {"error": type(error).__name__}
        subject = f"'{message.subject}'" if message.subject else "(no subject)"
        result = {
            "_sensitivity": "HIGH",
            "done": (
                f"Sent to {', '.join(message.to)}: {subject}, {len(message.body)} "
                "characters. It cannot be taken back."
            ),  # fmt: skip
            "link": gmail.link({"threadId": sent.get("threadId"), "id": sent_id}),
            "communication_sources": list(message.source_traces),
            "sent": [
                {
                    "to": list(message.to),
                    "subject": message.subject,
                    "message": sent_id,
                    "draft": message.draft or None,
                    "attachments": [
                        {"name": a["name"], "sha256": a["sha256"]} for a in message.attachments
                    ],
                    "thread": message.thread.get("thread_id", ""),
                    "body_sha256": body_digest(message.body),
                    "confirmed": confirmed,
                }
            ],  # fmt: skip
        }
        from vesper.verify.checks.gmail import mail_sent_as_confirmed

        if not mail_sent_as_confirmed(result, {}, None).passed:
            result["done"] = (
                "Gmail acknowledged the send, but its contents could not be fully verified. "
                "Check Sent mail; nothing will be retried automatically."
            )
        return result


send_email = SendAction()
