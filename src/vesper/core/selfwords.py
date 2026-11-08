"""The words that ask vesper about itself (P1, documents/knowledge-memory-implementation.md).

One grammar: ``parse`` returns a ``Question`` or None. Rules only, microseconds, on words the
resolver has already declined to dispatch.

The hard line is between a question about ability and a request that happens to open with "can
you": "can you read my email" asks; "can you read the mail from sam" and "can you convert
report.pdf to word" ask for the work to be done. ``_specific`` reads the second kind by its marks
(a file, a time, an address, a colon, "and", "about", "saying", "now", "for <something>").
"""

import re
from dataclasses import dataclass

_END = r"[\s?.!]*$"


@dataclass(frozen=True, slots=True)
class Question:
    kind: str  # off, needs, cannot, new, can, how
    subject: str = ""


_OFF = re.compile(
    r"^(?:what(?:'s|\s+is|\s+are)?\s+(?:currently\s+)?(?:(?:switched|turned)\s+off|off|not\s+"
    r"(?:switched|turned)\s+on|disabled)(?:\s+right\s+now)?"
    r"|which\s+features\s+are\s+(?:turned|switched)\s+off"
    r"|what\s+(?:have\s+you\s+got|do\s+you\s+have)\s+(?:disabled|switched\s+off|turned\s+off)"
    r"|is\s+anything\s+(?:turned|switched)\s+off)" + _END,
    re.IGNORECASE,
)
_NEEDS = re.compile(
    r"^(?:what\s+do\s+you\s+need\s+from\s+me|what\s+should\s+i\s+set\s+up"
    r"|what\s+are\s+you\s+missing|what\s+still\s+needs\s+setting\s+up"
    r"|is\s+there\s+anything\s+you\s+need\s+me\s+to\s+do)" + _END,
    re.IGNORECASE,
)
_CANNOT = re.compile(
    r"^(?:tell\s+me\s+)?(?:what\s+(?:can(?:no|['’])t|can\s+not)\s+you\s+do(?:\s+yet)?"
    r"|what\s+(?:can(?:no|['’])t|can\s+not|are\s+you\s+unable\s+to)\s*(?:you\s+)?do(?:\s+yet)?"
    r"|what\s+you\s+can(?:no|['’])t\s+do|what\s+are\s+your\s+limits)" + _END,
    re.IGNORECASE,
)
_NEW = re.compile(
    r"^(?:what(?:'s|\s+is)\s+new|what\s+can\s+you\s+do\s+now\s+that\s+you\s+couldn['’]t\s+before"
    r"|anything\s+new(?:\s+in\s+vesper)?|what(?:'s|\s+is)\s+new\s+(?:in|with)\s+vesper)" + _END,
    re.IGNORECASE,
)
_CAN = re.compile(
    r"^(?:(?:can|could|will|would)\s+(?P<who>you|i)|are\s+you\s+able\s+to|do\s+you\s+know\s+how"
    r"\s+to)\s+(?P<x>.+?)" + _END,
    re.IGNORECASE,
)
_HOW = re.compile(
    r"^how\s+(?:do|can|would|should)\s+i\s+(?P<x>.+?)" + _END,
    re.IGNORECASE,
)
# What makes a "can you" a request for the work, not a question about the ability.
_SPECIFIC = re.compile(
    r"(?:\.[a-z0-9]{2,5}\b"
    r"|@|https?:|www\."
    r"|[:\"“”']"
    r"|\b\d{1,2}(?::\d{2})?\s*(?:am|pm)\b"
    r"|\b(?:and|about|saying|now|tomorrow|today|tonight|this)\b"
    r"|\bfor\s+(?!me\b|you\b|yourself\b)\w+"
    r"|\b(?:at|to)\s+\d)",
    re.IGNORECASE,
)


def _specific(subject: str) -> bool:
    return bool(_SPECIFIC.search(subject))


def parse(text: str) -> Question | None:
    words = text.strip()
    if not words or "\n" in words or len(words) > 160:
        return None
    for pattern, kind in ((_OFF, "off"), (_NEEDS, "needs"), (_CANNOT, "cannot"), (_NEW, "new")):
        if pattern.match(words):
            return Question(kind)
    found = _CAN.match(words)
    if found:
        subject = found.group("x")
        if (found.group("who") or "").lower() != "i" and _specific(subject):
            return None
        return Question("can", subject)
    found = _HOW.match(words)
    if found:
        return Question("how", found.group("x"))
    return None
