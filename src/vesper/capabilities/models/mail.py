"""``model.compose_email`` and ``model.revise_email``: an email written, or changed, by a model.

Steps of ``mail.compose`` and ``mail.revise`` only (``step_only``), the owner's request of
2026-10-10: "if I say to generate an email (on some context) it should generate it ... if I say
some changes to it, it should make those using local models or API models". Why a model (plan
section 35): writing prose to a brief is generation; no rule, tool or head writes it. The
result is kept as a draft on this machine and nothing is sent: ``gmail.send`` sends a draft
only after the gate, which shows the exact email and always asks.

**What the model sees**: the person's own words about the email (or the draft and the change
asked for), with any email address replaced by "the recipient": the model needs no address, and
an address alone would make the words personal (HIGH) and keep them off the hosted models. A
personal brief still goes only to the model on this machine: the egress gate refuses it to every
hosted rung before anything is sent (``core/providers.stream_chat``).

**Never the person's own facts invented**: a name, a date, a figure or a detail only the person
knows is a ``[to fill in: ...]`` mark, counted and shown, like ``doc.compose``.
"""

import re
from collections.abc import Mapping
from typing import Any

from vesper.capabilities.models.markdown import unfence

PROMPT_VERSION = "email-2"  # email-2 (2026-10-10): names every kind of detail never to invent
PLACEHOLDER = re.compile(r"\[to fill in:[^\]]*\]", re.IGNORECASE)
_SUBJECT_LINE = re.compile(r"^\s*subject\s*:\s*(?P<subject>.*)$", re.IGNORECASE)
# "[Your Name]", "[Landlord Name]": a model's own mark for what only the person knows, written
# the agreed way so it is counted and shown (found live 2026-10-10, from the local model).
_OTHER_MARK = re.compile(r"\[(?!to fill in:)(?P<what>[A-Za-z][A-Za-z ,'’/-]{1,40})\]", re.I)

_FORMAT = """Reply with the email only, in exactly this form:
Subject: <one line>

<the body: plain text, short paragraphs, a greeting and a sign-off>

Rules:
- Plain text only: no Markdown, no code fence, nothing before "Subject:" and nothing after the
  sign-off.
- Write as the person, in the first person, in their voice; clear, natural and as short as the
  purpose allows.
- You cannot see their mail, calendar, files or life. Never invent anything they did not say:
  no name (theirs or anyone's), day, date, time, number, place or reason. Write "[to fill in:
  what is needed]" in its place. Sign off with "[to fill in: your name]" unless they gave their
  name.
- Never write an email address."""

_COMPOSE = f"""You write one email for a person, from what they say it should be.

{_FORMAT}"""

_REVISE = f"""You change one email exactly as the person asks, and keep everything they did not
ask to change.

{_FORMAT}"""


def without_addresses(text: str) -> str:
    """The words with every email address (written, or said aloud) as "the recipient"."""
    from vesper.core.eventwords import EMAIL
    from vesper.core.mailwords import written

    return EMAIL.sub("the recipient", written(text))


def parse_email(text: str) -> dict[str, Any]:
    """A model's email as subject and body; ``ValueError`` (repairable) when it is not one."""
    lines = unfence(text).strip().splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines:
        raise ValueError("no email came back")
    first = _SUBJECT_LINE.match(lines[0])
    if first is None:
        raise ValueError('the first line must be "Subject: ..."')
    subject = _marks(" ".join(first.group("subject").split()).strip(" ."))
    body = _marks("\n".join(lines[1:]).strip())
    if not subject:
        raise ValueError("the subject is empty")
    if not body:
        raise ValueError("the email has no body after the subject line")
    return {
        "subject": subject,
        "body": body,
        "placeholders": len(PLACEHOLDER.findall(subject + "\n" + body)),
    }


def _marks(text: str) -> str:
    return _OTHER_MARK.sub(lambda m: f"[to fill in: {m.group('what').strip().lower()}]", text)


# ------------------------------------------------------------------ grounded in their words
# What a model must never make up (found live 2026-10-10: the local 2B model wrote "Dr. Smith",
# "tomorrow at 10:00 AM", "a family emergency" and signed "Alex Johnson" for "write an email to
# my doctor asking to move my appointment"). Each detail below must be in the person's own words
# (the brief; or the draft and the change), else it is reported and the model is told to put a
# [to fill in: ...] mark in its place. Rules, deterministic: reasons and other prose cannot be
# checked this way, and the prompt asks for those.
_TIME = re.compile(
    r"\b(?P<h>\d{1,2})(?:[:.](?P<m>\d{2}))?\s*(?P<ap>a\.?\s?m\.?|p\.?\s?m\.?)(?![a-z])"
    r"|\b(?P<h24>\d{1,2}):(?P<m24>\d{2})\b",
    re.IGNORECASE,
)
_DAY_WORD = re.compile(
    r"\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|january|february|april|june"
    r"|july|august|september|october|november|december|tomorrow|yesterday|tonight)\b",
    re.IGNORECASE,
)
_NUMBER = re.compile(r"(?<![\w.:])[$₹€£]?\d[\d,]*(?:\.\d+)?%?")
_TITLED = re.compile(r"\b(?:Dr|Mr|Mrs|Ms|Mx|Prof|Professor)\.?\s+(?P<name>[A-Z][a-z'’-]+)")
_GREETING = re.compile(r"^\s*(?:hi|hello|hey|dear)\s+(?P<name>[A-Z][a-z'’-]+)\s*[,!]", re.M)
_CLOSING = re.compile(
    r"^\s*(?:best(?:\s+(?:regards|wishes))?|(?:kind|warm|warmest|many)\s+(?:regards|thanks)"
    r"|regards|sincerely(?:\s+yours)?|yours(?:\s+(?:sincerely|truly|faithfully))?"
    r"|thanks(?:\s+again)?|thank\s+you|cheers|warmly|take\s+care|all\s+the\s+best)\s*[,!.]?\s*$",
    re.IGNORECASE,
)
_NAME_LINE = re.compile(r"^\s*[A-Z][a-z'’-]+(?:\s+[A-Z][a-z'’-]+){0,2}\s*[.,]?\s*$")
_GENERIC = frozenset({
    "all", "everyone", "everybody", "team", "there", "sir", "madam", "friends", "folks",
    "colleagues", "members", "neighbours", "neighbors", "guys", "you",
})  # fmt: skip


def _clock(hour: str, minute: str | None, half: str | None) -> str:
    """A time in one form, so "7pm" in the words matches "7:00 PM" in the email."""
    h = int(hour) % 12 if half else int(hour)
    if half and half.lower().startswith("p"):
        h += 12
    return f"{h:02d}:{int(minute or 0):02d}"


def _times(text: str) -> set[str]:
    return {
        _clock(m["h"], m["m"], m["ap"]) if m["h"] else _clock(m["h24"], m["m24"], None)
        for m in _TIME.finditer(text)
    }


def ungrounded(subject: str, body: str, *own_words: str) -> list[str]:
    """The details an email names that the person's own words do not: times, days, dates,
    numbers, a titled or greeted name, and a name signed under the closing. [to fill in: ...]
    marks are never details. Empty when every detail is theirs."""
    words = " ".join(own_words)
    folded = words.casefold()
    text = PLACEHOLDER.sub(" ", f"{subject}\n{body}")
    found: list[str] = []

    def said(token: str) -> bool:
        return re.search(rf"(?<![\w]){re.escape(token.casefold())}(?![\w])", folded) is not None

    times = _times(words)
    for match in _TIME.finditer(text):
        if _times(match.group(0)) - times:
            found.append(match.group(0).strip().rstrip("."))
    no_times = _TIME.sub(" ", text)
    found += [m.group(0) for m in _DAY_WORD.finditer(no_times) if not said(m.group(0))]
    found += [m.group(0) for m in _NUMBER.finditer(no_times) if not said(m.group(0).strip("$₹€£%"))]
    for pattern in (_TITLED, _GREETING):
        for m in pattern.finditer(text):
            name = m.group("name")
            if name.casefold() not in _GENERIC and not said(name):
                found.append(m.group(0).strip(" ,!"))
    lines = [line for line in text.splitlines() if line.strip()]
    for before, line in zip(lines, lines[1:], strict=False):
        if _CLOSING.match(before) and _NAME_LINE.match(line):
            names = line.strip(" .,").split()
            if not all(n.casefold() in _GENERIC or said(n) for n in names):
                found.append(line.strip(" .,"))
    return list(dict.fromkeys(found))


class ComposeEmail:
    max_tokens = 900

    def messages(self, params: Mapping[str, Any]) -> list[dict[str, str]]:
        # Stable instructions first and the person's words last, for the providers' caches.
        return [
            {"role": "system", "content": _COMPOSE},
            {"role": "user", "content": f"The email: {without_addresses(params['brief'])}"},
        ]

    def parse(self, text: str, params: Mapping[str, Any]) -> dict[str, Any]:
        return parse_email(text)


class ReviseEmail:
    max_tokens = 900

    def messages(self, params: Mapping[str, Any]) -> list[dict[str, str]]:
        current = f"Subject: {params['subject']}\n\n{params['body']}"
        return [
            {"role": "system", "content": _REVISE},
            {
                "role": "user",
                "content": f"The email now:\n{without_addresses(current)}\n\n"
                f"The change: {without_addresses(params['change'])}",
            },
        ]

    def parse(self, text: str, params: Mapping[str, Any]) -> dict[str, Any]:
        return parse_email(text)


compose_email = ComposeEmail()
revise_email = ReviseEmail()


def compose_egress(brief: str = "", **_: object) -> list[tuple[str, str]]:
    """What leaves, and where: the words about the email (no address), to the ladder's hosts."""
    from vesper.core.model_registry import remote_hosts

    return [("your words about the email, without any address, and fixed instructions",
             ", ".join(remote_hosts()))]  # fmt: skip


def revise_egress(**_: object) -> list[tuple[str, str]]:
    from vesper.core.model_registry import remote_hosts

    return [("the draft and the change you asked for, without any address, and fixed "
             "instructions", ", ".join(remote_hosts()))]  # fmt: skip
