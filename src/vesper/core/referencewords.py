"""Reading a request to look something up in the trusted sources, by rules (2026-10-24,
``core/sources.py``; documents/trusted-sources.md). No model, no disk: the resolver asks this
within its budget (``intent.needs``).

``reference.lookup`` takes a request only when the words ask for a reference by name:

- **a trusted source named** with something to find in it: "what does wikipedia say about X",
  "look up X on wikipedia", "search pubchem for X", "X according to the world bank", "the
  stanford encyclopedia's entry on X", "check nist for X";
- **a dictionary asked for a word**: "define the word X", "what does the word X mean", "the
  meaning of the word X", "look up X in the dictionary";
- **the sources as such**: "look up X in an encyclopedia", "check trusted sources for X".

A plain question ("who wrote the critique of pure reason") is not a lookup: it goes to the model
route, where ``core/factual.py`` answers it from the same sources with citations. Anything said
to happen in the browser ("in chrome", "open wikipedia") is the browser's (``browserwords``),
and anything about the owner's own things never names a public source.
"""

import re
from dataclasses import dataclass

from vesper.core.sources import NAMES


@dataclass(frozen=True, slots=True)
class Lookup:
    query: str  # what to look up, the source's name and the asking words taken out
    source: str  # a wired source's id, or "" for the sources the words' fields choose


_SOURCE = "(?P<source>" + "|".join(f"(?:{pattern})" for pattern in NAMES.values()) + ")"
_POSSESSIVE = r"(?:'s|’s)?"
_FIND = r"(?:look\s+up|search(?:\s+for)?|find|check|get|read)"
_REFERENCE = (
    r"(?P<generic>(?:an?\s+|the\s+)?(?:encyclopa?edias?|reference(?:\s+(?:books?|sources?|works?))?"
    r"|trusted\s+sources?|reliable\s+sources?|authoritative\s+sources?))"
)
_POLITE = r"^\s*(?:(?:hey\s+)?vesper[,\s]+)?(?:please\s+)?(?:(?:can|could|would|will)\s+you\s+)?"
_PATTERNS = (
    # what does wikipedia say about X / what do trusted sources say about X
    re.compile(_POLITE + r"what\s+(?:does|do)\s+(?:the\s+)?(?:" + _SOURCE + "|" + _REFERENCE
               + r")\s+(?:say|tell\s+(?:me|us))\s+(?:about|on|of|regarding)\s+(?P<query>.+)$",
               re.IGNORECASE),
    # look up X on/in/from wikipedia
    re.compile(_POLITE + _FIND + r"\s+(?P<query>.+?)\s+(?:on|in|from|at|using|with)\s+(?:the\s+)?"
               r"(?:" + _SOURCE + "|" + _REFERENCE + r")" + _POSSESSIVE
               + r"(?:\s+(?:entry|article|page|database|website|site))?\s*[?.!]*$",
               re.IGNORECASE),
    # search wikipedia for X / check the world bank for X
    re.compile(_POLITE + _FIND + r"\s+(?:the\s+)?(?:" + _SOURCE + "|" + _REFERENCE + r")"
               r"\s+(?:for|on|about)\s+(?P<query>.+)$", re.IGNORECASE),
    # X according to wikipedia / according to the world bank, X
    re.compile(_POLITE + r"(?P<query>.+?),?\s+according\s+to\s+(?:the\s+)?" + _SOURCE
               + r"\s*[?.!]*$", re.IGNORECASE),
    re.compile(_POLITE + r"according\s+to\s+(?:the\s+)?" + _SOURCE + r",?\s+(?P<query>.+)$",
               re.IGNORECASE),
    # the wikipedia article on X / wikipedia's entry about X
    re.compile(_POLITE + r"(?:(?:show|give|read|get)\s+(?:me\s+)?)?(?:the\s+)?" + _SOURCE
               + _POSSESSIVE + r"\s+(?:entry|article|page|summary)\s+(?:on|about|for|of)\s+"
               r"(?P<query>.+)$", re.IGNORECASE),
)  # fmt: skip
# A dictionary asked for one word or a short phrase.
_WORD_PATTERNS = (
    re.compile(_POLITE + r"(?:define|give\s+me\s+the\s+definition\s+of)\s+the\s+(?:word|term)\s+"
               r"(?P<query>.+)$", re.IGNORECASE),
    re.compile(_POLITE + r"what\s+does\s+the\s+(?:word|term)\s+(?P<query>.+?)\s+mean\s*[?.!]*$",
               re.IGNORECASE),
    re.compile(_POLITE + r"(?:what\s+is\s+|tell\s+me\s+)?the\s+(?:meaning|definition)\s+of\s+the"
               r"\s+(?:word|term)\s+(?P<query>.+)$", re.IGNORECASE),
)  # fmt: skip
# Said to happen in a browser or to open a site: the browser's, never a lookup.
_BROWSER = re.compile(
    r"\b(?:open|go\s+to|visit|browse|navigate\s+to|bring\s+up|pull\s+up|in\s+(?:my|the|a)\s+"
    r"(?:web\s+)?browser|in\s+(?:chrome|edge|firefox|brave|opera)|new\s+tab|download\w*)\b",
    re.IGNORECASE,
)
# The owner's own things are never looked up in a public source.
_OWN = re.compile(
    r"\b(?:my|our)\s+(?:own\s+)?(?:files?|documents?|notes?|emails?|mail|inbox|calendar|meetings?"
    r"|reminders?|tasks?|projects?|repos?|code|drafts?|conversations?|chats?|history)\b",
    re.IGNORECASE,
)


def _source_id(named: str | None) -> str:
    if not named:
        return ""
    for source, pattern in NAMES.items():
        if re.fullmatch(pattern, named.strip(), re.IGNORECASE):
            return source
    return ""


def _tidy(words: str) -> str:
    words = re.sub(r"\s+(?:please|for\s+me)\s*[?.!]*$", "", words.strip(), flags=re.IGNORECASE)
    return words.strip(" .,;:!?\"'“”‘’").strip()


def asked(text: str) -> Lookup | None:
    """What a request asks to look up in the trusted sources, or None when it asks no such
    thing (a plain question is not a lookup: the model route grounds it)."""
    words = " ".join(str(text or "").split())
    if not words or "\n" in str(text) or _BROWSER.search(words) or _OWN.search(words):
        return None
    for pattern in _WORD_PATTERNS:
        found = pattern.match(words)
        if found:
            query = _tidy(found.group("query"))
            if 0 < len(query.split()) <= 3:
                return Lookup(query, "wiktionary")
            return None
    for pattern in _PATTERNS:
        found = pattern.match(words)
        if found is None:
            continue
        query = _tidy(found.group("query"))
        if not query:
            return None
        groups = found.groupdict()
        source = _source_id(groups.get("source"))
        generic = (groups.get("generic") or "").lower()
        if not source and "dictionar" in generic:
            source = "wiktionary"
        return Lookup(query, source)
    return None


__all__ = ["Lookup", "asked"]
