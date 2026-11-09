"""The words that drive the build loop (P10): rules only, one capability each, always "build N".

A build is named in so many words. "build me a website" is not a request to spend, "the build is
failing" is CI's, and "build status" alone stays with GitHub.
"""

import re
from typing import Any

_LEAD = r"^(?:please\s+)?(?:(?:can|could|would|will)\s+you\s+)?(?:please\s+)?"
_N = r"(?:number\s+|no\.?\s*|#)?(\d{1,6})"
_MAKERS = r"claude\s+code|the\s+free\s+models?|free\s+models?|a\s+free\s+model|the\s+[\w-]+\s+agent"
_FOLDER = r"[A-Za-z]:[\\/][^\n]*"
_TEMPLATES = r"library|package|ai\s+agent|agent|ml\s+experiment|experiment|research\s+report|report"
_TEMPLATE_IDS = {
    "library": "library", "package": "library", "ai agent": "agent", "agent": "agent",
    "ml experiment": "ml_experiment", "experiment": "ml_experiment",
    "research report": "research_report", "report": "research_report",
}  # fmt: skip
_APPLY = re.compile(
    _LEAD + rf"apply\s+build\s+{_N}\s+to\s+(?P<folder>{_FOLDER})\s*$", re.IGNORECASE
)
_START = re.compile(
    _LEAD + r"(?:start|begin|kick\s+off)\s+(?:a\s+new\s+|a\s+|another\s+)?build\s+"
    r"(?:of|for|to|that)\s+(?P<goal>.{8,400}?)"
    rf"(?:\s+from\s+the\s+(?P<template>{_TEMPLATES})\s+template)?"
    r"(?P<library>\s*,?\s+citing\s+my\s+library)?"
    rf"(?:\s+(?:using|with)\s+(?P<maker>{_MAKERS}))?"
    rf"(?:\s+(?:in|on|from)\s+(?P<folder>{_FOLDER}))?"
    rf"(?:\s+(?:using|with)\s+(?P<after>{_MAKERS}))?\s*\.?$",
    re.IGNORECASE,
)
_APPROVE = re.compile(
    _LEAD
    + rf"(?:approve|accept)\s+(?:the\s+(?P<what>plan|design)\s+(?:of|for)\s+)?build\s+{_N}\s*\.?$",
    re.IGNORECASE,
)
_STATUS = re.compile(
    _LEAD + rf"(?:(?:what(?:'s|\s+is)\s+the\s+)?status\s+of\s+build\s+{_N}"
    rf"|how(?:'s|\s+is)\s+build\s+{_N}\s+(?:going|doing|coming\s+along)"
    r"|(?:what(?:'s|\s+is)\s+the\s+)?status\s+of\s+my\s+builds"
    r"|how\s+are\s+my\s+builds\s+(?:going|doing)"
    r"|(?:list|show)(?:\s+me)?\s+my\s+builds)\s*\??\.?$",
    re.IGNORECASE,
)
_SHOW = re.compile(_LEAD + rf"(?:show|open)(?:\s+me)?\s+build\s+{_N}\s*\.?$", re.IGNORECASE)
_STOP = re.compile(_LEAD + rf"(?:stop|cancel|halt)\s+build\s+{_N}\s*\.?$", re.IGNORECASE)
_ANSWER = re.compile(
    _LEAD + rf"(?:answer|reply\s+to|tell)\s+build\s+{_N}\s*(?:[:,]|\s+that\b|\s)\s*"
    r"(?P<text>\S.{0,500})$",
    re.IGNORECASE,
)


def _maker(found: str | None) -> str:
    words = (found or "").lower().split()
    if words[-1:] == ["agent"]:  # a registered Agent Client Protocol agent, by the name given it
        return f"acp:{words[1]}"
    return "hosted" if "free" in words else "claude"


def parse(text: str) -> tuple[str, dict[str, Any]] | None:
    words = text.strip()
    if not words or "\n" in words or len(words) > 600:
        return None
    if match := _START.match(words):
        maker = _maker(match["maker"] or match["after"])
        return (
            "build.start",
            {
                "goal": " ".join(match["goal"].split()),
                "maker": maker,
                "folder": (match["folder"] or "").strip(),
                "asked": "start",
                "library": bool(match["library"]),
                "template": _TEMPLATE_IDS.get(
                    " ".join((match["template"] or "").lower().split()), ""
                ),
            },
        )
    if match := _APPLY.match(words):
        return ("build.apply", {"build": int(match[1]), "folder": match["folder"].strip(),
                                "asked": "apply"})  # fmt: skip
    if match := _APPROVE.match(words):
        return ("build.approve", {"build": int(match[2]), "what": (match["what"] or "").lower(),
                                  "asked": "approve"})  # fmt: skip
    if match := _STATUS.match(words):
        number = next((g for g in match.groups() if g), None)
        return ("build.status", {"build": int(number) if number else 0, "asked": "status"})
    if match := _SHOW.match(words):
        return ("build.show", {"build": int(match[1]), "asked": "show"})
    if match := _STOP.match(words):
        return ("build.stop", {"build": int(match[1]), "asked": "stop"})
    if match := _ANSWER.match(words):
        return ("build.answer", {"build": int(match[1]), "text": match["text"].strip(),
                                 "asked": "answer"})  # fmt: skip
    return None


def capability(text: str) -> str | None:
    found = parse(text)
    return found[0] if found else None
