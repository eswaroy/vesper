"""The inbox in words (W13). Rules only: "keep this idea: ...", "what did I capture?".

"My inbox" alone stays Gmail's: this is about what the owner handed in, so the words must say an
idea, a capture or a note for later. Keeping one is the same store as the phone's capture box, and
it runs nothing. Words that ask to do a thing now are not a capture.
"""

import re

_ASKING = r"^\s*(?:please\s+|can\s+you\s+|could\s+you\s+)*"
_CAPTURE = re.compile(
    _ASKING + r"(?:(?:keep|save|note|capture|jot\s+down|write\s+down)\s+(?:this\s+|an?\s+|my\s+)?"
    r"(?:idea|thought|note\s+for\s+later)\s*:\s*|(?:idea|note\s+for\s+later)\s*:\s*"
    r"|capture\s*:\s*)(?P<words>\S.*)$",
    re.IGNORECASE | re.DOTALL,
)
_CAPTURE_IN = re.compile(
    _ASKING + r"(?:add|put)\s+(?P<words>\S.*?)\s+(?:to|in|into)\s+my\s+"
    r"(?:idea\s+inbox|ideas|captures?|capture\s+inbox)\s*[.!]?\s*$",
    re.IGNORECASE | re.DOTALL,
)
_LIST = re.compile(
    _ASKING + r"(?:(?:show|list|read|open)\s+(?:me\s+)?(?:my\s+|the\s+)?(?:saved\s+|kept\s+)?"
    r"(?:ideas|captures|capture\s+inbox|idea\s+inbox|notes\s+for\s+later)"
    r"|what(?:'s|\s+is)\s+in\s+my\s+(?:capture|idea)\s+inbox"
    r"|what\s+(?:ideas\s+)?(?:did|have)\s+i\s+(?:capture|captured|kept|keep|save|saved)"
    r"(?:\s+(?:on|from)\s+my\s+phone)?"
    r"|what\s+ideas\s+do\s+i\s+have\s+(?:saved|kept))\s*[?.!]?\s*$",
    re.IGNORECASE,
)


def capture(text: str) -> str | None:
    """The words to keep, or None when these words do not ask to keep something."""
    found = _CAPTURE.match(text) or _CAPTURE_IN.match(text)
    if found is None:
        return None
    words = found["words"].strip().rstrip(".!").strip()
    return words or None


def asked(text: str) -> str | None:
    found = _LIST.match(text)
    return found.group(0).strip() if found else None
