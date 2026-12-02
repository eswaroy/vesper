"""Words that ask vesper to prepare for a meeting (top-tier D3), read by rule.

"Prepare me for tomorrow's Atlas project review", "brief me for the standup", "make an agenda for
tomorrow's budget review", "what should I know before my call with Omar". A meeting is asked
about only when the words name one that is on a calendar: with a possessive, a definite article
or a day or time ("my", "the", "tomorrow's", "at 3pm"), never "how do I prepare for a job
interview" (advice), "prepare a presentation" (a deck) or "write a brief on X" (research).

What the words give, and only that: the day (``day``), and the meeting's own words and time
(``naming``), which the calendar's events are matched against (``matches``). Two that match
are a question, never a pick (``capabilities/tools/meetings.py``).
"""

import re
from dataclasses import dataclass

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_NOUNS = (r"meetings?|reviews?|calls?|syncs?|stand-?ups?|1:1s?|one-on-ones?|interviews?|"
          r"demos?|kick-?offs?|retros?|retrospectives?|check-?ins?|catch-?ups?|sessions?|"
          r"huddles?")  # fmt: skip
# Words that say which meeting: a possessive, the article, a day or a time.
_WHICH = (r"(?:my|our|the|this|next|today'?s|tomorrow'?s|tonight'?s|"
          + "|".join(f"{d}'?s?" for d in WEEKDAYS)
          + r"|\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?))")  # fmt: skip
# A phrase's own characters: anything but a sentence's punctuation, and a colon only in a time.
_TEXT = r"(?:[^:;.?!]|(?<=\d):(?=\d))"
_ASK = re.compile(
    r"\b(?:prepare|prep|get\s+(?:me\s+)?ready|brief\s+me|(?:a|the)\s+brief|briefing|"
    r"(?:an|the)\s+agenda|what\s+should\s+i\s+know|what\s+do\s+i\s+need\s+to\s+know)\b"
    r"(?P<rest>.*)",
    re.IGNORECASE | re.DOTALL,
)
_OBJECT = re.compile(
    rf"^\s*(?:me\s+)?(?:for|on|about|before|ahead\s+of)\s+(?P<object>(?:{_WHICH}\b{_TEXT}*?)?"
    rf"\b(?:{_NOUNS})\b{_TEXT}*)",
    re.IGNORECASE,
)
_CUT = re.compile(r"\s*(?::(?!\d)|;|,|\.|\?|!|\bwith\s+(?:the|my|our|all)\b|\bincluding\b|"
                  r"\band\s+the\b)", re.IGNORECASE)  # fmt: skip
_INDEFINITE = re.compile(rf"^\s*(?:a|an|any|some)\b(?!.*\b{_WHICH}\b)", re.IGNORECASE)
_TIME = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)", re.IGNORECASE)
_WORD = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
_STOP = frozenset({
    "a", "an", "the", "my", "our", "your", "me", "for", "on", "about", "before", "ahead", "of",
    "with", "this", "next", "upcoming", "today", "tomorrow", "tonight", "at", "in", "to", "and",
    "am", "pm", "s", *WEEKDAYS,
})  # fmt: skip
# Words that many meetings share: alone they name no particular one.
GENERIC = frozenset({
    "meeting", "meetings", "review", "reviews", "call", "calls", "sync", "syncs", "standup",
    "stand", "up", "1", "one", "on", "interview", "demo", "kickoff", "kick", "off", "retro",
    "retrospective", "check", "in", "catch", "session", "huddle", "project", "team", "weekly",
    "daily", "monthly", "status", "update", "planning", "plan", "group", "all", "hands",
})  # fmt: skip


@dataclass(frozen=True, slots=True)
class Named:
    words: tuple[str, ...]  # the meeting's own words, as said, lower case, generic ones kept
    at: tuple[int, int] | None  # an hour and minute said, local time

    @property
    def particular(self) -> tuple[str, ...]:
        """The words that name this meeting rather than any meeting."""
        return tuple(word for word in self.words if word not in GENERIC)


def _plain(text: str) -> str:
    """One line, with "a.m."/"p.m." as "am"/"pm" (their dots are not a sentence's end)."""
    return re.sub(r"\b([ap])\.m\.?", r"\1m", " ".join(text.split()), flags=re.IGNORECASE)


def _object(text: str) -> str | None:
    asked = _ASK.search(_plain(text))
    if asked is None:
        return None
    found = _OBJECT.match(asked.group("rest"))
    if found is None:
        return None
    phrase = found.group("object")
    if _INDEFINITE.match(phrase):
        return None  # "for a job interview": advice, not a meeting on the calendar
    return _CUT.split(phrase, maxsplit=1)[0].strip()


def prepare_asked(text: str) -> str | None:
    """The meeting the words ask vesper to prepare for, as said; None when they ask no such
    thing (a parameter source and an ``intent.needs`` source)."""
    phrase = _object(text)
    return phrase or None


def day(text: str) -> str:
    """today, tomorrow, a weekday, or week (the next seven days) when the words say no day."""
    lowered = text.lower()
    if re.search(r"\btomorrow(?:'s)?\b", lowered):
        return "tomorrow"
    if re.search(r"\b(?:today(?:'s)?|tonight(?:'s)?|this\s+(?:morning|afternoon|evening))\b",
                 lowered):  # fmt: skip
        return "today"
    for weekday in WEEKDAYS:
        if re.search(rf"\b{weekday}(?:'s)?\b", lowered):
            return weekday
    return "week"


def naming(text: str) -> Named:
    """The meeting's own words and time, from what the words asked to prepare for."""
    phrase = _object(text) or ""
    at = None
    time_said = _TIME.search(phrase)
    if time_said:
        hour = int(time_said.group(1)) % 12
        if time_said.group(3).lower().startswith("p"):
            hour += 12
        at = (hour, int(time_said.group(2) or 0))
        phrase = phrase[: time_said.start()] + phrase[time_said.end() :]
    words = []
    for word in _WORD.findall(phrase.lower()):
        word = word.split("'")[0]
        if word and word not in _STOP and not word.isdigit() and word not in words:
            words.append(word)
    return Named(tuple(w for w in words if w not in GENERIC or w == "project"), at)


def title_words(title: str) -> set[str]:
    return {word.split("'")[0] for word in _WORD.findall(title.lower())}


def matches(named: Named, title: str) -> bool:
    """An event is the meeting named when its title holds one of the meeting's particular words;
    words every meeting shares (review, project, sync) never decide it alone."""
    return bool(set(named.particular) & title_words(title))
