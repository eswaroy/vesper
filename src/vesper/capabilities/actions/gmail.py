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
from dataclasses import dataclass, field
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from vesper.capabilities.actions.filesystem import PlanError
from vesper.capabilities.errors import CapabilityError, PreconditionError
from vesper.capabilities.tools import gmail
from vesper.core.mailwords import SELF

SERVICE = "Gmail"
PREVIEW = 160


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

    @property
    def notifies(self) -> int:
        """The people it reaches besides the owner: a send to oneself still always asks."""
        return sum(1 for person in self.to if person != self.sender.lower())

    @property
    def target(self) -> Path:  # the gate's lists read ``describe``; this keeps as_dict honest
        return Path(SERVICE)

    def describe(self) -> str:
        subject = f"'{self.subject}'" if self.subject else "(no subject)"
        flat = " ".join(self.body.split())
        preview = flat if len(flat) <= PREVIEW else flat[: PREVIEW - 3] + "..."
        which = f"draft {self.draft}: " if self.draft else ""
        return (f"send {which}an email from {self.sender} to {', '.join(self.to)}, {subject}, "
                f'{len(self.body)} characters: "{preview}"')  # fmt: skip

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
    if not body:
        kept = _kept_draft(draft or "")
        to = list(to or []) or list(kept.to)
        subject, body, number = kept.subject, kept.body, kept.id
        if not to:
            raise PlanError(
                f"draft {kept.id} is to nobody yet: say who, like 'send it to name@example.com'"
            )
    try:
        people, subject, body = gmail.check_message(to or [], subject, body)
    except PreconditionError as refusal:
        raise PlanError(str(refusal)) from None
    profile = gmail.open_session().call("GET", f"{gmail.API}/profile")
    sender = str(profile.get("emailAddress") or "").lower()
    if not sender:
        raise PlanError("Gmail did not say which address you send from")
    # "me": the owner's own address as Gmail says it now (core/mailwords.SELF); the gate shows it.
    people = list(dict.fromkeys(sender if person == SELF else person for person in people))
    return MailPlan([MailChange(sender, tuple(people), subject, body, number)])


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
        mime.set_content(message.body)
        raw = base64.urlsafe_b64encode(mime.as_bytes()).decode("ascii")
        session = gmail.open_session()
        sent = session.call("POST", f"{gmail.API}/messages/send", {"raw": raw})
        sent_id = str(sent.get("id") or "")
        if not sent_id:
            raise CapabilityError("Gmail did not say it sent the message; check your Sent mail")
        if message.draft:
            with gmail.open_drafts() as store:
                store.mark_sent(message.draft, sent_id)
        confirmed: dict[str, Any] = {}
        try:  # the message exists now: a failed read-back is reported, never raised
            back = gmail.metadata(session, sent_id)
            head = {str(h.get("name", "")).lower(): str(h.get("value", ""))
                    for h in (back.get("payload") or {}).get("headers") or []}  # fmt: skip
            confirmed = {"to": head.get("to", ""), "subject": head.get("subject", ""),
                         "labels": list(back.get("labelIds") or [])}  # fmt: skip
        except Exception as error:  # noqa: BLE001 - reported in the result
            confirmed = {"error": f"{type(error).__name__}: {error}"}
        subject = f"'{message.subject}'" if message.subject else "(no subject)"
        return {
            "done": (
                f"Sent to {', '.join(message.to)}: {subject}, {len(message.body)} "
                "characters. It cannot be taken back."
            ),  # fmt: skip
            "link": gmail.link({"threadId": sent.get("threadId"), "id": sent_id}),
            "sent": [
                {
                    "to": list(message.to),
                    "subject": message.subject,
                    "message": sent_id,
                    "draft": message.draft or None,
                    "confirmed": confirmed,
                }
            ],  # fmt: skip
        }


send_email = SendAction()
