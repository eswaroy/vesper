"""The words that ask for the humanizer (P8): rules only, one capability each."""

import re
from typing import Any

_NOUN = r"(?:file|document|draft|paper|essay|report|docstrings?|comments?|text)"
_FILE = rf"(?:\S+\.(?:txt|md|markdown|rst|tex|py)\b|(?:this|that|it|(?:my|the)\s+{_NOUN})\b)"
_LINT = re.compile(
    rf"^(?:please\s+)?(?:check|scan|lint|look\s+(?:through|at|over))\s+.*?{_FILE}.*?"
    r"\bfor\s+(?:ai\s+(?:tells|writing|patterns|signs)|signs\s+of\s+ai|tells)\b",
    re.IGNORECASE,
)
_APPLY = re.compile(
    rf"^(?:please\s+)?(?:humani[sz]e\s+{_FILE}|make\s+{_FILE}.*?\bsound\s+(?:like\s+me|more\s+human|human))",
    re.IGNORECASE,
)


def parse(text: str) -> tuple[str, dict[str, Any]] | None:
    words = text.strip()
    if not words or "\n" in words or len(words) > 400:
        return None
    if _LINT.match(words):
        return ("humanize.lint", {"asked": "lint"})
    if _APPLY.match(words):
        return ("humanize.apply", {"asked": "apply"})
    return None


def capability(text: str) -> str | None:
    found = parse(text)
    return found[0] if found else None
