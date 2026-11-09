"""The words that talk to the knowledge library (P2). One grammar, as ``core/learnwords`` is.

``parse`` returns ``(capability id, parameters)`` or None. The library is named in so many words
("my knowledge base", "my library", "your knowledge base"): "add this to my project" is not a
request for it, and neither is a Python library. Rules only, microseconds. A word reader for
the path lives in ``core/parameters`` (``existing_path_in_request``), as everywhere else.
"""

import re
from typing import Any

_LIBRARY = r"(?:(?:my|your|the)\s+(?:knowledge\s+base|knowledge\s+library|library|kb))"
_ARXIV = re.compile(
    r"(?:arxiv[:\s]*)?\b(\d{4}\.\d{4,5}(?:v\d+)?)\b|arxiv\.org/(?:abs|pdf)/([\w.]+)", re.I
)
_URL = re.compile(r"https?://\S+", re.I)
_ADD = re.compile(
    rf"^(?:please\s+)?(?:include|add|put|take|index)\s+(?P<what>.+?)\s+(?:in|into|to)\s+{_LIBRARY}"
    r"(?P<all>\s+all\s+of\s+it)?\s*[.!?]?$",
    re.IGNORECASE,
)
_ADD_ALL = re.compile(r"\ball\s+of\b|\beverything\b|\bthe\s+whole\b", re.I)
_STATUS = re.compile(
    rf"^(?:what(?:'s|\s+is)\s+being\s+added\s+to\s+{_LIBRARY}|how\s+far\s+is\s+{_LIBRARY}"
    rf"|(?:{_LIBRARY}|knowledge\s+base)\s+status|status\s+of\s+{_LIBRARY}|is\s+{_LIBRARY}\s+ready)"
    r"\s*[?.!]?$",
    re.IGNORECASE,
)
_LIST = re.compile(
    rf"^(?:what(?:'s|\s+is)\s+in\s+{_LIBRARY}|list\s+{_LIBRARY}|show\s+(?:me\s+)?{_LIBRARY}"
    rf"|what\s+(?:books|papers|sources)\s+are\s+in\s+{_LIBRARY}|what\s+does\s+{_LIBRARY}\s+cover)"
    r"\s*[?.!]?$",
    re.IGNORECASE,
)
_REMOVE = re.compile(
    rf"^(?:please\s+)?(?:remove|delete|take)\s+(?P<what>.+?)\s+(?:from|out\s+of)\s+{_LIBRARY}\s*[.!?]?$",
    re.IGNORECASE,
)
_NUMBER = re.compile(r"^(?:source\s+)?(?:number\s+)?#?(\d{1,6})$", re.I)
_SEARCH = (
    re.compile(
        rf"^what\s+(?:does\s+{_LIBRARY}|do\s+my\s+books)\s+say\s+(?:about|on)\s+(?P<q>.+?)\s*[?.!]?$",
        re.IGNORECASE,
    ),
    re.compile(rf"^(?:search|check)\s+{_LIBRARY}\s+(?:for|about)\s+(?P<q>.+?)\s*[?.!]?$", re.I),
    re.compile(rf"^(?:look\s+up|find)\s+(?P<q>.+?)\s+in\s+{_LIBRARY}\s*[?.!]?$", re.I),
)


def _paper(what: str) -> str | None:
    found = _ARXIV.search(what)
    if found:
        return found.group(1) or found.group(2)
    url = _URL.search(what)
    return url.group(0).rstrip(").,") if url else None


def parse(text: str) -> tuple[str, dict[str, Any]] | None:
    words = text.strip()
    if not words or "\n" in words or len(words) > 2000:
        return None
    if _LIST.match(words):
        return ("knowledge.list", {"asked": "list"})
    if _STATUS.match(words):
        return ("knowledge.status", {"asked": "status"})
    for pattern in _SEARCH:
        found = pattern.match(words)
        if found:
            return ("knowledge.search", {"query": found.group("q").strip()})
    found = _REMOVE.match(words)
    if found:
        what = found.group("what").strip().strip("'\"")
        number = _NUMBER.match(what)
        return ("knowledge.remove", {"source": number.group(1) if number else what})
    found = _ADD.match(words)
    if found:
        what = found.group("what").strip()
        paper = _paper(what)
        if paper is not None:
            return ("knowledge.add_paper", {"paper": paper})
        return ("knowledge.add", {"asked": what, "all": bool(_ADD_ALL.search(words))})
    return None


def capability(text: str) -> str | None:
    found = parse(text)
    return found[0] if found else None
