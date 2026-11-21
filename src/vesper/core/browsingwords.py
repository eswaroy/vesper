"""Finding a page the owner read, in their words (2026-11-21; documents/browser-extension.md). Rules
only: "the article I read about LoRA last week", "what was that blog post I saw on vector
databases", "pages I visited about kv cache yesterday", "what did I read online about rust".
A reading word (read, saw, visited, looked at, came across, opened) and a web word (article,
page, post, blog, thread, site, tutorial, docs, story, news, or "online", "in my browser") must
both be said: "the paper I read" stays the library's, "what did I ask you" past conversations'.
"""

import re

_WEB = (r"(?:articles?|pages?|web\s*pages?|posts?|blog(?:\s+posts?)?|threads?|websites?|sites?|"
        r"tutorials?|docs?|documentation|stor(?:y|ies)|news(?:\s+stor(?:y|ies))?|write-?ups?|"
        r"guides?|explainers?)")  # fmt: skip
_READ = r"(?:read|saw|seen|visited|looked\s+at|came\s+across|opened|was\s+reading|browsed|found)"
_CUE = re.compile(
    rf"\b(?:that|the|an?|some|those|these)\s+(?:\w+\s+){{0,2}}{_WEB}\s+(?:that\s+)?i\s+(?:had\s+|have\s+)?{_READ}\b"
    rf"|\b{_WEB}\s+(?:that\s+)?i\s+(?:had\s+|have\s+)?{_READ}\b"
    rf"|\bwhat\s+(?:did|have)\s+i\s+(?:read|see|visit|look\s+at|browse)\s+(?:online|on\s+the\s+web|"
    r"in\s+(?:my\s+)?browser)\b"
    rf"|\b(?:something|anything)\s+i\s+{_READ}\s+(?:online|on\s+the\s+web|in\s+(?:my\s+)?browser)\b",
    re.IGNORECASE,
)
_TOPIC = re.compile(r"\b(?:about|on|regarding|re|covering|explaining|that\s+explained)\s+(.+)$",
                    re.IGNORECASE)  # fmt: skip
_DATES = re.compile(
    r"\b(?:yesterday|today|tonight|this\s+(?:morning|afternoon|evening|week|month)|"
    r"last\s+(?:night|week|month|monday|tuesday|wednesday|thursday|friday|saturday|sunday)|"
    r"(?:a\s+few|\d+|one|two|three|four|five|six|seven|couple\s+of)\s+(?:days?|weeks?)\s+ago|"
    r"(?:on\s+)?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)|recently|earlier)\b.*$",
    re.IGNORECASE,
)
_STOP = frozenset((
    "a", "an", "the", "of", "to", "in", "on", "for", "and", "or", "with", "my", "me", "i", "it",
    "this", "that", "was", "is", "are", "be", "by", "at", "from", "into", "some", "any", "what",
    "which", "online", "web", "browser",
))  # fmt: skip


def asked(text: str) -> dict | None:
    """{"topic": words, "words": [terms]} when the words ask for a page read before, else None.
    The topic may be empty ("what did I read online yesterday": the newest pages that day)."""
    words = " ".join(text.split()).rstrip(" ?.!")
    if not _CUE.search(words):
        return None
    topic = ""
    found = _TOPIC.search(words)
    if found:
        topic = _DATES.sub("", found.group(1)).strip(" ,.?")
    terms = [w for w in re.findall(r"[a-z0-9][a-z0-9+#.-]*", topic.lower()) if w not in _STOP]
    return {"topic": topic, "words": terms[:8]}
