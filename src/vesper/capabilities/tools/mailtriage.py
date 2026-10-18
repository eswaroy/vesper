"""``gmail.unread`` (the inbox's newest unread mail, ready for ``model.triage_mail``) and
``reminders.from_mail`` (the last triage's action items kept as reminders) (2026-10-17, feature 9
of documents/engineer-features.md).

**Newsletters are told by their headers**, never by a model: ``List-Unsubscribe``, ``List-Id`` or
``Precedence: bulk``/``list``, which mailing software sets and a person writing to the owner does
not. **Nothing in the mailbox changes**: the sign-in holds ``gmail.readonly``, so reading marks
nothing read. What is fetched is the owner's mail: CRITICAL values masked and secrets redacted
(``gmail.clean``) before the model or the trace sees it, and cut to what fits the local model's
context in one call: the newest ``MAX_MESSAGES``, ``MAIL_CHARS`` of a mail, ``NEWSLETTER_CHARS`` of
a newsletter (an ask is near a mail's start; a newsletter's gist is in its opening).

**Reminders from mail are made only when asked, after the gate** (``confirmation: CONFIRM``): the
words are the model's reading of the owner's mail, not the owner's own, so they are shown and
asked about first, the reminders' rule ("never inferred") kept. Each reminder's day is read from
the deadline as written by the reminders' own rules; one that cannot be read is left without a
day, never guessed.
"""

import json
import re
import time
from typing import Any
from urllib.parse import quote

from vesper.capabilities.errors import PreconditionError

MAX_MESSAGES = 8  # one call to the local model, inside its 4,096-token context
MAIL_CHARS = 700
NEWSLETTER_CHARS = 1_000
QUERY = "is:unread in:inbox"
TRIAGE_HOURS = 24  # the last triage is used for this long
_BULK = re.compile(r"^(?:bulk|list|junk)$", re.IGNORECASE)

store_factory: Any = None  # seam for the tests: the trace store
reminders_factory: Any = None  # seam for the tests: a ReminderStore


def newsletter(headers: dict[str, str]) -> bool:
    """Mailing software marks a newsletter; a person writing to the owner does not."""
    return bool(
        headers.get("list-unsubscribe")
        or headers.get("list-id")
        or _BULK.match(headers.get("precedence", "").strip())
    )


def unread(max_messages: int = MAX_MESSAGES) -> dict[str, Any]:
    """gmail.unread's handler: the newest unread messages in the inbox, ready to be read."""
    from concurrent.futures import ThreadPoolExecutor

    from vesper.capabilities.tools import gmail

    limit = max(1, min(int(max_messages), MAX_MESSAGES))
    session = gmail.open_session()
    ids = gmail._ids(session, QUERY, limit + 1)  # one more: is there more than was read?
    more = len(ids) > limit
    ids = ids[:limit]

    def fetch(message_id: str) -> dict[str, Any]:
        return session.call("GET", f"{gmail.API}/messages/{quote(message_id, safe='')}"
                                   "?format=full")  # fmt: skip

    with ThreadPoolExecutor(max_workers=gmail.FETCHES) as pool:
        fetched = list(pool.map(fetch, ids))
    messages = []
    for number, message in enumerate(fetched, start=1):
        head = gmail._headers(message)
        kind = "newsletter" if newsletter(head) else "mail"
        text = " ".join(gmail._text_of(message.get("payload") or {}).split())
        text = text[: NEWSLETTER_CHARS if kind == "newsletter" else MAIL_CHARS]
        messages.append({
            "n": number, "id": str(message.get("id") or ""), "kind": kind,
            "from": gmail.clean(head.get("from", "")),
            "subject": gmail.clean(head.get("subject", "")) or "(no subject)",
            "date": head.get("date", ""), "text": gmail.clean(text), "link": gmail.link(message),
        })  # fmt: skip
    if not messages:
        raise PreconditionError("there is no unread mail in your inbox")
    return {"messages": messages, "count": len(messages), "more": more}


def unread_egress(**_: object) -> list[tuple[str, str]]:
    from vesper.capabilities.tools.gmail import HOST

    return [("the search 'is:unread in:inbox' (to read your newest unread mail)", HOST)]


# ------------------------------------------------------------------ reminders.from_mail
def _trace_store() -> Any:
    if store_factory is not None:
        return store_factory()
    from vesper.capabilities.tools.awareness import trace_store

    return trace_store()


def _reminders() -> Any:
    if reminders_factory is not None:
        return reminders_factory()
    from vesper.memory.reminders import ReminderStore, store_key

    return ReminderStore(key=store_key())


def last_triage() -> list[dict[str, Any]]:
    """The action items of the last inbox triage, within ``TRIAGE_HOURS``."""
    with _trace_store() as store:
        row = store.latest_result("gmail.triage", since=time.time() - TRIAGE_HOURS * 3600)
    if row is None or not row.get("output_text"):
        raise PreconditionError(
            'sort your inbox first ("sort my email"): its action items are what this keeps'
        )
    try:
        items = json.loads(row["output_text"]).get("items")
    except (ValueError, AttributeError):
        items = None
    if not isinstance(items, list):
        raise PreconditionError("the last inbox triage holds no action items to keep")
    return [item for item in items if isinstance(item, dict) and item.get("action")]


def from_mail(asked: str = "", items: str = "all") -> dict[str, Any]:
    """reminders.from_mail's handler: the last triage's action items, or those numbered, kept as
    reminders with the day each deadline says (by the reminders' rules), once each."""
    from vesper.memory.reminders import read_due
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate, Sensitivity, exceeds

    found = last_triage()
    if not found:
        raise PreconditionError("the last inbox triage found nothing asked of you")
    wanted = {int(n) for n in re.findall(r"\d+", items or "")} if items != "all" else set()
    chosen = [item for item in found if not wanted or int(item.get("item") or 0) in wanted]
    missing = sorted(wanted - {int(item.get("item") or 0) for item in found})
    if missing:
        raise PreconditionError(
            f"the last triage has no action item {', '.join(map(str, missing))}: it has "
            f"{len(found)}"
        )
    gate = EgressGate(Redactor())
    made, kept = [], []
    store = _reminders()
    try:
        for item in chosen:
            words = " ".join(str(item["action"]).split())[:300]
            level = gate.classify(words).level
            if exceeds(level, Sensitivity.HIGH):
                continue  # the reminders store refuses CRITICAL
            if store.find_open(words) is not None:
                kept.append(words)
                continue
            due = read_due(str(item.get("due") or "")).due if item.get("due") else None
            number = store.add(words, due, sensitivity=str(level))
            reminder = store.get(number)
            made.append(reminder.as_item() if reminder else {"id": number, "text": words})
    finally:
        store.close()
    said = f"Kept {len(made)} reminder{'s' if len(made) != 1 else ''} from your mail"
    said += "." if not kept else f"; {len(kept)} already kept, left as they are."
    if made:
        said += " vesper reminders delete N takes one back."
    return {"said": said, "reminders": made, "reminder_ids": [r["id"] for r in made],
            "already": len(kept)}  # fmt: skip
