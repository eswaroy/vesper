"""``gmail.search``, ``gmail.read`` and ``gmail.draft`` (2026-10-09; the owner's Gmail).

**Reading never changes the mailbox.** The sign-in holds ``gmail.readonly``, which cannot add or
remove a label at all, so looking at a message can never mark it read: the scope makes it so, not
care in this code. A search lists at most 25 messages (sender, subject, date, Google's own
snippet); a read shows the newest message the words find, its plain text up to 8,000
characters.

**What comes back is the owner's mail**, shown to them and kept in their trace like any result.
CRITICAL values in it (card numbers, Aadhaar, PAN, SSN) are masked and secrets redacted before
anything is returned, so neither the page nor the trace store holds them. **No mail content goes
to any model**: these are tools, nothing passes their output to a model, and a tool's result is
never indexed for past-conversation recall (``memory/corpus/conversations.py``). A future
"summarise my inbox" would pass the egress gate like any other text first (the brief).

**A draft stays on this machine** (the owner's answer: no ``gmail.compose``): kept in vesper's own
store, never in Gmail's Drafts, sent only by ``gmail.send`` after a gate that always asks.

Every call goes through ``google.Session`` at the HIGH ceiling (a search's words and a written
address may go to the owner's own account; CRITICAL never does).
"""

import base64
import re
from typing import Any
from urllib.parse import quote, urlencode

from vesper.capabilities.errors import CapabilityError, PreconditionError

API = "https://gmail.googleapis.com/gmail/v1/users/me"
HOST = "gmail.googleapis.com"
MAX_RESULTS = 25
BODY_CHARS = 8_000
SNIPPET_CHARS = 200
FETCHES = 5  # message headers fetched at once in a search
_HEADERS = ("From", "To", "Subject", "Date", "Reply-To", "Message-ID", "References")

# Seams for the tests: a session with ``call``, and the drafts store.
session_factory: Any = None
drafts_factory: Any = None


def open_session() -> Any:
    if session_factory is not None:
        return session_factory()
    from vesper.capabilities.tools.google import Session

    return Session()


def open_drafts() -> Any:
    if drafts_factory is not None:
        return drafts_factory()
    from vesper.memory.drafts import DraftStore, store_key

    return DraftStore(key=store_key())


def search_egress(query: str = "", **_: object) -> list[tuple[str, str]]:
    return [(f"the search '{query}' (to find your mail)", HOST)]


def clean(text: str) -> str:
    """Mail as it may be shown and kept: CRITICAL values masked, secrets redacted."""
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    redactor = Redactor()
    text = redactor.redact(text)
    return EgressGate(redactor).classify(text).mask_critical(text)


def _headers(message: dict[str, Any]) -> dict[str, str]:
    headers = (message.get("payload") or {}).get("headers") or []
    return {str(h.get("name", "")).lower(): str(h.get("value", "")) for h in headers}


def link(message: dict[str, Any]) -> str:
    thread = quote(str(message.get("threadId") or message.get("id")), safe="")
    return f"https://mail.google.com/mail/#all/{thread}"


def _short(text: str, width: int) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= width else flat[: width - 3] + "..."


def _ids(session: Any, query: str, limit: int) -> list[str]:
    params = {"maxResults": str(limit)}
    if query:
        params["q"] = query
    answer = session.call("GET", f"{API}/messages?{urlencode(params)}")
    return [str(m["id"]) for m in answer.get("messages") or [] if m.get("id")][:limit]


def metadata(session: Any, message_id: str) -> dict[str, Any]:
    params = "&".join(f"metadataHeaders={h}" for h in _HEADERS)
    url = f"{API}/messages/{quote(message_id, safe='')}?format=metadata&{params}"
    return session.call("GET", url)


# ------------------------------------------------------------------ gmail.search
def search(query: str = "", max_results: int = 10) -> dict[str, Any]:
    """The newest messages matching ``query`` (Gmail's own search), at most ``max_results``."""
    if not 1 <= int(max_results) <= MAX_RESULTS:
        raise PreconditionError(f"ask for 1 to {MAX_RESULTS} messages")
    from concurrent.futures import ThreadPoolExecutor

    session = open_session()
    ids = _ids(session, query, int(max_results))  # also makes the access token, once
    # Each message's headers are one call: five at a time on the same session, not one after
    # another (measured live, 2026-10-09: ten in series took 4.8 s).
    with ThreadPoolExecutor(max_workers=FETCHES) as pool:
        messages = list(pool.map(lambda message_id: metadata(session, message_id), ids))
    results = []
    for message_id, message in zip(ids, messages, strict=True):
        head = _headers(message)
        subject = clean(head.get("subject") or "") or "(no subject)"
        results.append({
            "id": message_id,
            "title": subject,
            "url": link(message),
            "detail": clean(f"from {head.get('from', '?')}, {head.get('date', '')}: "
                            f"{_short(message.get('snippet') or '', SNIPPET_CHARS)}"),
            "unread": "UNREAD" in (message.get("labelIds") or []),
        })  # fmt: skip
    return {"query": query, "source": "gmail", "count": len(results), "results": results}


# ------------------------------------------------------------------ gmail.read
def _text_of(part: dict[str, Any]) -> str:
    """The message's plain text: its text/plain part, else its HTML with the tags taken out."""
    plain, html = _find(part, "text/plain"), _find(part, "text/html")
    if plain:
        return plain
    if html:
        return _html_text(html)
    return ""


def _html_text(html: str) -> str:
    """An HTML mail's words (the standard library's parser; no script or style)."""
    from html.parser import HTMLParser

    blocks = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "table", "section"}
    pieces: list[str] = []

    class Words(HTMLParser):
        skipping = 0

        def handle_starttag(self, tag: str, attrs: Any) -> None:
            if tag in ("script", "style"):
                self.skipping += 1
            elif tag in blocks:
                pieces.append("\n")

        def handle_endtag(self, tag: str) -> None:
            if tag in ("script", "style") and self.skipping:
                self.skipping -= 1

        def handle_data(self, data: str) -> None:
            if not self.skipping:
                pieces.append(data)

    Words(convert_charrefs=True).feed(html)
    return "\n".join(" ".join(line.split()) for line in "".join(pieces).splitlines())


def _find(part: dict[str, Any], mime: str) -> str:
    if str(part.get("mimeType", "")).lower() == mime and (part.get("body") or {}).get("data"):
        data = part["body"]["data"]
        return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")
    for child in part.get("parts") or []:
        found = _find(child, mime)
        if found:
            return found
    return ""


def _attachments(part: dict[str, Any]) -> list[str]:
    names = [str(part["filename"])] if part.get("filename") else []
    for child in part.get("parts") or []:
        names.extend(_attachments(child))
    return names


def read(query: str = "") -> dict[str, Any]:
    """The newest message ``query`` finds, shown in full (as plain text, CRITICAL masked)."""
    session = open_session()
    ids = _ids(session, query, 5)
    if not ids:
        raise PreconditionError(f"no message in your Gmail matches '{query or 'anything'}'")
    message = session.call("GET", f"{API}/messages/{quote(ids[0], safe='')}?format=full")
    head = _headers(message)
    text = re.sub(r"\n{3,}", "\n\n", _text_of(message.get("payload") or {})).strip()
    cut = len(text) > BODY_CHARS
    body = clean(text[:BODY_CHARS]) + ("\n\n(the message continues in Gmail)" if cut else "")
    others = len(ids) - 1
    return {
        "id": str(message.get("id") or ids[0]),
        "from": clean(head.get("from", "")),
        "to": clean(head.get("to", "")),
        "subject": clean(head.get("subject", "")) or "(no subject)",
        "date": head.get("date", ""),
        "body": body or "(no text in this message)",
        "attachments": [clean(name) for name in _attachments(message.get("payload") or {})],
        "link": link(message),
        "note": (
            f"the newest of {others + 1} messages matching '{query}'; say more to read another"
            if others
            else ""
        ),  # fmt: skip
        # How many matched (up to the 5 asked for): whether the one read can be the one meant
        # is the goal's to say (W01, mail_read_is_the_one_meant), from a number, not the note.
        "matched": len(ids),
    }


# ------------------------------------------------------------------ gmail.draft
def check_message(
    to: list[str], subject: str, body: str, *, need_recipients: bool = True
) -> tuple[list[str], str, str]:
    """A message vesper may keep or send: written addresses, a body, no CRITICAL value. A
    draft may wait for its recipients (``need_recipients=False``, mail.compose); a send never."""
    from vesper.capabilities.tools.memory import _gate
    from vesper.core.eventwords import EMAIL
    from vesper.core.mailwords import MAX_RECIPIENTS, SELF
    from vesper.memory.contacts import resolve_recipients
    from vesper.memory.drafts import MAX_BODY, MAX_SUBJECT
    from vesper.safety.sensitivity import Sensitivity, exceeds

    to = resolve_recipients(to or [])
    people = list(dict.fromkeys(str(a).strip().lower() for a in to or []))
    if not people and need_recipients:
        raise PreconditionError("say who it goes to, as an email address")
    if len(people) > MAX_RECIPIENTS:
        raise PreconditionError(f"at most {MAX_RECIPIENTS} people from here")
    bad = [p for p in people if p != SELF and not EMAIL.fullmatch(p)]  # "me": your own address
    if bad:
        raise PreconditionError(f"{', '.join(bad)} is not an email address")
    subject, body = " ".join(str(subject or "").split()), str(body or "").strip()
    if not body:
        raise PreconditionError('say what it says: after "saying", a colon, or in quotes')
    if len(body) > MAX_BODY or len(subject) > MAX_SUBJECT:
        raise PreconditionError(f"a message here is at most {MAX_BODY:,} characters, "
                                f"its subject {MAX_SUBJECT}")  # fmt: skip
    result = _gate().classify("\n".join((subject, body, *people)))
    if exceeds(result.level, Sensitivity.HIGH):
        raise PreconditionError(
            f"this message holds something rated {result.level} ({', '.join(result.kinds)}); "
            "vesper never keeps or sends that. Take it out and ask again"
        )
    return people, subject, body


def _who(person: str) -> str:
    from vesper.core.mailwords import SELF

    return "yourself (your own Gmail address)" if person == SELF else person


def draft(to: list[str] | None = None, subject: str = "", body: str = "", *,
          _request_id: str | None = None) -> dict[str, Any]:  # fmt: skip
    """Keep a draft on this machine, exactly as given. Nothing reaches Google. As a step of
    mail.compose the words are a model's and nobody may be named yet (said when it is sent)."""
    from vesper.memory.contacts import bind_recipients
    from vesper.memory.drafts import MAX_KEPT

    bound, sources = bind_recipients(to or [])
    people, subject, body = check_message(bound, subject, body, need_recipients=False)
    with open_drafts() as store:
        if len(store.all("kept")) >= MAX_KEPT:
            raise PreconditionError(f"{MAX_KEPT} drafts are kept already; send or delete some")
        draft_id = store.add(people, subject, body, source_trace_id=_request_id)
        kept = store.get(draft_id)
    if kept is None:
        raise CapabilityError("the draft was not kept")
    return {"done": shown_draft(kept, kept_now=True), "draft_id": draft_id,
            "draft": kept.as_item(), "communication_sources": sources,
            **({"_sensitivity": "HIGH"} if any(p.startswith("contact:") for p in to or [])
               else {})}  # fmt: skip


draft.accepts_request_id = True


def shown_draft(kept: Any, *, kept_now: bool = False, changed: bool = False) -> str:
    """A kept draft as the person reads it: who, subject, every word, and what to say next."""
    who = ", ".join(map(_who, kept.to)) if kept.to else "nobody yet"
    state = "sent" if kept.status == "sent" else "kept on this machine, not in Gmail"
    lead = ("Changed. " if changed else "") + (
        f"Draft {kept.id} ({state})" if not kept_now else f"Draft {kept.id} kept on this machine "
        "(not in Gmail)"
    )  # fmt: skip
    nxt = (
        f"Say 'send it to name@example.com' (vesper shows it and asks first), 'make it shorter' "
        f"or any change, or `vesper drafts delete {kept.id}` to drop it."
        if not kept.to
        else f"Say 'send it' or 'send draft {kept.id}' (vesper shows it and asks first), any "
        f"change you want, or `vesper drafts delete {kept.id}` to drop it."
    )  # fmt: skip
    if kept.status == "sent":
        nxt = "It has been sent; a change now would not reach anyone."
    subject = kept.subject or "(no subject)"
    files = "".join(
        f"\nAttachment {i}: {a['path']} ({a['size']} bytes), SHA-256 {a['sha256']}, "
        f"purpose: {a['purpose']}"
        for i, a in enumerate(kept.attachments, 1)
    )
    thread = f"\nReply in thread: {kept.thread['thread_id']}" if kept.thread else ""
    return f"{lead}, to {who}.\n\nSubject: {subject}\n\n{kept.body}{files}{thread}\n\n{nxt}"
