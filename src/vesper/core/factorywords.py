"""The capability factory in words, by rule (2026-10-18, feature 10 of the engineer features;
documents/engineer-features.md section 10).

Two readings, both narrow on purpose:

- **asking what the factory holds** (``proposals_asked``, the ``factory_in_request`` needs source
  of ``factory.proposals``): "what tools could you write for me", "show me the proposed tools",
  "what has the factory proposed", "what should you learn next". Never "what tools do you have"
  (that is "what can you do"), never "what tools should I use for X" (advice: a model's), never
  "write a tool that ..." (below);
- **asking vesper to teach itself** (``teach_asked``): "teach yourself to convert csv files",
  "build yourself a tool for X", "add a capability to vesper that ...". Answered by rule
  (``interpreter.factory_reply``) with how the factory works: a tool is written only from what was
  asked in three separate conversations, and only the owner's typed approval adds it. A coding
  question ("write a function that reverses a string") is neither: the owner wants code in the
  chat, and a model answers it as before.
"""

import re

_TOOLS = r"(?:tools?|capabilit(?:y|ies)|skills?)"
_ASKED = re.compile(
    r"\b(?:"
    # what tools could you write / build / make (for me)
    rf"what\s+(?:new\s+|other\s+)?{_TOOLS}\s+(?:could|can|would|should|might)\s+you\s+"
    r"(?:write|build|make|create|add|learn)"
    # the proposed / suggested tools; proposals from the wish list
    rf"|(?:proposed|suggested|generated)\s+(?:new\s+)?{_TOOLS}"
    rf"|{_TOOLS}\s+(?:you(?:'ve|\s+have)?\s+)?(?:proposed|suggested|generated)"
    rf"|{_TOOLS}\s+(?:have|did)\s+you\s+(?:propose|suggest|write|written|build|built|make|made)"
    r"|(?:your|vesper'?s|the)\s+(?:capability\s+)?factory"
    r"|what\s+(?:has|did)\s+the\s+factory"
    # a tool asked to be proposed: what the factory would write ("propose a tool for ...")
    rf"|propose\s+(?:a\s+|an\s+|some\s+)?(?:new\s+)?{_TOOLS}"
    # what should you learn / build next
    rf"|what\s+(?:{_TOOLS}\s+)?should\s+you\s+(?:learn|build|write|add)\s+next"
    r")",
    re.IGNORECASE,
)
_NOT_ASKED = re.compile(
    r"\b(?:what\s+tools?\s+(?:should|do|can|could|would)\s+(?:i|we)\b"
    r"|(?:best|good|which)\s+tools?\s+(?:for|to)\b|factory\s+(?:reset|settings|default|"
    r"workers?|floor|farm|tour)|toy\s+factory|cheesecake\s+factory)",
    re.IGNORECASE,
)
_TEACH = re.compile(
    r"\b(?:"
    r"teach\s+(?:yourself|vesper)\s+(?:how\s+)?to"
    rf"|(?:write|build|make|create|add|give)\s+(?:yourself|vesper)\s+(?:a\s+|an\s+|the\s+)?"
    rf"(?:new\s+)?{_TOOLS}"
    rf"|(?:write|build|make|create|add)\s+(?:a\s+|an\s+)?(?:new\s+)?{_TOOLS}\s+"
    r"(?:for|to)\s+(?:yourself|vesper)"
    rf"|(?:write|build|make|create)\s+(?:a\s+|an\s+)?(?:new\s+)?{_TOOLS}\s+of\s+your\s+own"
    r"|learn\s+(?:how\s+)?to\s+do\s+(?:this|that|it)\s+(?:yourself|on\s+your\s+own)"
    r")",
    re.IGNORECASE,
)


def proposals_asked(text: str) -> str | None:
    """The words that ask what the factory holds, or None."""
    if _NOT_ASKED.search(text):
        return None
    found = _ASKED.search(text)
    return found.group(0) if found else None


def teach_asked(text: str) -> bool:
    """The words ask vesper to give itself a new capability."""
    return bool(_TEACH.search(text))
