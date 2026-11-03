"""Narrow W06 request grammars. No lookup, file access, models or recipient inference."""

import re
from typing import Any

_PREFIX = r"^\s*(?:please\s+)?"
_PATTERNS = (
    (
        "contacts.lookup",
        r"(?:find|look\s+up|show)\s+(?:the\s+)?(?:local\s+)?contact\s+"
        r"(?P<query>[^\n]+?)\s*[.!]?\s*$",
    ),
    (
        "contacts.google_search",
        r"search\s+google\s+contacts\s+for\s+"
        r"(?P<query>[^\n]+?)\s*[.!]?\s*$",
    ),
    (
        "mail.attach",
        r'attach\s+"(?P<source_path>[^"\n]+)"\s+to\s+draft\s+#?'
        r"(?P<draft_number>\d+)\s+for\s+(?P<purpose>[^\n]+)$",
    ),
    (
        "mail.detach",
        r"detach\s+attachment\s+(?P<attachment_number>\d+)\s+from\s+draft\s+#?"
        r"(?P<draft_number>\d+)\s*[.!]?\s*$",
    ),
    (
        "mail.reply",
        r"draft\s+(?:a\s+)?reply\s+to\s+(?:gmail\s+)?message\s+"
        r"(?P<message_id>[A-Za-z0-9_-]{1,100})\s+saying\s+(?P<body>.+)$",
    ),
    (
        "mail.stop_reply",
        r"stop\s+tracking\s+replies\s+to\s+draft\s+#?"
        r"(?P<draft_number>\d+)\s*[.!]?\s*$",
    ),
    (
        "mail.track_reply",
        r"track(?:ing)?\s+replies\s+to\s+draft\s+#?"
        r"(?P<draft_number>\d+)\s*[.!]?\s*$",
    ),
    (
        "mail.check_reply",
        r"check\s+replies\s+to\s+draft\s+#?"
        r"(?P<draft_number>\d+)\s*[.!]?\s*$",
    ),
)
PATTERNS = {
    cap: re.compile(_PREFIX + pattern, re.IGNORECASE | re.DOTALL) for cap, pattern in _PATTERNS
}


def parse(request: str) -> tuple[str, dict[str, Any]] | None:
    for capability, pattern in PATTERNS.items():
        matched = pattern.fullmatch(request)
        if matched:
            params: dict[str, Any] = matched.groupdict()
            for name in ("draft_number", "attachment_number"):
                if name in params:
                    params[name] = int(params[name])
            return capability, params
    return None
