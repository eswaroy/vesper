"""The browser's tabs, in the owner's words (2026-11-21; documents/browser-extension.md). Rules
only, and only when the word "tab" is said: "close my duplicate tabs", "group my tabs by site",
"close all the youtube tabs", "tidy my tabs"; "save my tabs as atlas research"; "open my atlas
research tabs". Nothing here reads a tab; the actions plan from the browser's own list.
"""

import re

_TABS = r"(?:browser\s+)?tabs?"
_MINE = r"(?:my\s+|the\s+|all\s+(?:of\s+)?(?:my\s+|the\s+)?|every\s+|these\s+|those\s+|open\s+)*"

_DUPLICATES = re.compile(
    rf"^\s*(?:close|remove|get\s+rid\s+of|clean\s+up|clear(?:\s+out)?|kill)\s+{_MINE}"
    rf"(?:duplicate|duplicated|repeated|same)\s+{_TABS}\s*[.!]*\s*$",
    re.IGNORECASE,
)
_GROUP = re.compile(
    rf"^\s*(?:group|sort|organi[sz]e|arrange)\s+{_MINE}{_TABS}(?:\s+(?:by|into)\s+(?:site|website|"
    r"domain|groups?))?\s*[.!]*\s*$",
    re.IGNORECASE,
)
_TIDY = re.compile(rf"^\s*(?:tidy(?:\s+up)?|clean\s+up|declutter)\s+{_MINE}{_TABS}\s*[.!]*\s*$",
                   re.IGNORECASE)  # fmt: skip
# A site's tabs are said in the plural ("close the youtube tabs"), or one at a time after "every":
# "close the excel tab" may be a sheet's tab in Excel, so it is never read as a site.
_CLOSE_SITE = re.compile(
    rf"^\s*close\s+{_MINE}(?P<site>[a-z0-9][\w.-]{{1,60}}?)\s+(?:browser\s+)?tabs\s*[.!]*\s*$"
    r"|^\s*close\s+every\s+(?P<site3>[a-z0-9][\w.-]{1,60}?)\s+(?:browser\s+)?tab\s*[.!]*\s*$"
    rf"|^\s*close\s+{_MINE}(?:browser\s+)?tabs\s+(?:from|of|on|for)\s+"
    r"(?P<site2>[a-z0-9][\w.-]{1,60})\s*[.!]*\s*$",
    re.IGNORECASE,
)
_NOT_A_SITE = frozenset({
    "duplicate", "duplicated", "other", "old", "extra", "open", "these", "those", "all", "every",
    "my", "the", "browser", "unused", "inactive",
})  # fmt: skip
# Words that never name a saved set: "the last closed tab" is the browser's own Ctrl+Shift+T.
_NOT_A_SET = frozenset({
    "closed", "last", "new", "other", "duplicate", "this", "that", "a", "an", "previous", "recent",
    "recently", "these", "those", "all", "every",
})  # fmt: skip
_SAVE = re.compile(
    rf"^\s*(?:save|keep|bookmark|store)\s+{_MINE}{_TABS}\s+(?:as|under|called|named)\s+"
    r"(?:a\s+(?:set|session|group)\s+(?:called|named)\s+)?[\"']?(?P<name>[^\"'\n]{1,60}?)[\"']?"
    r"\s*[.!]*\s*$",
    re.IGNORECASE,
)
_OPEN = re.compile(
    r"^\s*(?:re-?open|restore|bring\s+back|open(?:\s+up)?|load)\s+(?:my\s+|the\s+)?(?:saved\s+)?"
    rf"[\"']?(?P<name>[^\"'\n]{{1,60}}?)[\"']?\s+(?:{_TABS}|tab\s+(?:set|session|group))\s*[.!]*\s*$"
    r"|^\s*(?:re-?open|restore|load)\s+(?:my\s+|the\s+)?(?:saved\s+)?"
    r"(?:tab\s+(?:set|session|group)|tabs?|session)"
    r"\s+(?:called|named)?\s*[\"']?(?P<name2>[^\"'\n]{1,60}?)[\"']?\s*[.!]*\s*$",
    re.IGNORECASE,
)


def tidy_asked(text: str) -> dict[str, str] | None:
    """What to do to the tabs: {"op": "duplicates"|"group"|"tidy"|"close_site", "site": ...}."""
    words = " ".join(text.split())
    if _DUPLICATES.match(words):
        return {"op": "duplicates"}
    if _TIDY.match(words):
        return {"op": "tidy"}
    if _GROUP.match(words):
        return {"op": "group"}
    found = _CLOSE_SITE.match(words)
    if found:
        site = found.group("site") or found.group("site2") or found.group("site3") or ""
        site = site.strip(" .").lower()
        if site and site not in _NOT_A_SITE:
            return {"op": "close_site", "site": site}
    return None


def save_asked(text: str) -> str | None:
    """The name to keep the open tabs under, or None."""
    found = _SAVE.match(" ".join(text.split()))
    name = (found.group("name") or "").strip() if found else ""
    return name or None


def open_asked(text: str) -> str | None:
    """The name of a saved set of tabs to open again, or None. Never a single page or a site:
    "open my github tabs" names a saved set only when one is saved under that name (the handler
    says so otherwise); "open github" stays browser.open_url's."""
    words = " ".join(text.split())
    found = _OPEN.match(words)
    if not found:
        return None
    name = (found.group("name") or found.group("name2") or "").strip()
    if not name or set(name.lower().split()) & _NOT_A_SET:
        return None  # "reopen the last closed tab", "open a new tab": not a saved set
    return name
