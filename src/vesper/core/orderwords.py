"""Standing orders, in the owner's words (2026-11-22, the second of the seven OpenClaw-inspired
features; documents/openclaw-features.md). Rules only, no model.

"every weekday at 8am, is CI passing on eswaroy/vesper", "every morning at 7 what's on my
calendar today", "every monday at 9am show my open pull requests on eswaroy/vesper", "every 3
hours what's new in my research topics": the schedule first, then a request said as the owner
would ask vesper now. **The schedule must come first**: at the end it is ambiguous ("what time
does the gym open every day", "is it healthy to run every morning at 6" ask about the habit, not
for a check on a schedule; found by the golden set, 2026-11-22), so that form is never an order.
The request is run as it is, unattended, so the gate allows only what asks nobody
(``orders.approvable``); the reader only finds the two parts. A time it cannot read for sure
("every weekday at 8": morning or evening?) is a question, never a guess. "remind me to ..."
stays with the repeating reminders (W07).
"""

import re
from typing import Any

DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_DAY = r"(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)s?"
_PART = {"morning": (8, 0), "afternoon": (14, 0), "evening": (18, 0), "night": (21, 0)}
_TIME = (r"(?P<h>\d{1,2})(?:[:.](?P<m>\d{2}))?\s*(?P<ap>a\.?m\.?|p\.?m\.?|am|pm)?"
         r"|(?P<noon>noon|midday|midnight)")  # fmt: skip
_EVERY = (
    r"(?:every|each)\s+(?:"
    r"(?P<minutes>\d{1,2})\s+min(?:ute)?s?"
    r"|(?P<half>half\s+(?:an\s+)?hour)"
    r"|(?P<hours>\d{1,2}|two|three|four|six|twelve)\s+hours?"
    r"|(?P<hour>hour)"
    r"|(?P<weekday>weekday|work\s*day|working\s+day)"
    rf"|(?P<named>{_DAY}(?:\s*(?:,|and)\s*{_DAY})*)"
    r"|(?P<part>morning|afternoon|evening|night)"
    r"|(?P<day>day)"
    r")"
)
_AT = rf"(?:\s+(?:at|by)\s+(?:{_TIME})|\s+in\s+the\s+(?P<inpart>morning|afternoon|evening))?"
_SCHEDULE = re.compile(rf"\b{_EVERY}{_AT}", re.IGNORECASE)
_WORD_HOURS = {"two": 2, "three": 3, "four": 4, "six": 6, "twelve": 12}
_LEAD = re.compile(
    r"^\s*(?:,|:|;|-|then|and)?\s*(?:please\s+)?(?:tell\s+me|let\s+me\s+know|show\s+me|give\s+me)"
    r"(?:\s+(?:whether|if))?\s*[:,]?\s*",
    re.IGNORECASE,
)
_SEPARATORS = re.compile(r"^\s*[,:;\-]\s*|\s*[,:;\-]\s*$")
# D5 (master plan B5): a check that keeps quiet unless what it found changed. Said at the end:
# "..., and tell me only when it changes", "; only tell me if something changed", "and let me
# know only if there's something new".
_ONLY_CHANGES = re.compile(
    r"\s*(?:[,;:\-]\s*)?(?:and\s+)?(?:only\s+)?(?:tell\s+me|let\s+me\s+know|notify\s+me|ping\s+me)"
    r"\s+(?:only\s+)?(?:when|if|once)\s+(?:"
    r"(?:it|that|this|something|anything|the\s+result|the\s+answer)\s+"
    r"(?:changes|changed|has\s+changed|is\s+different|'s\s+different|is\s+new)"
    r"|it's\s+different"
    r"|there(?:'s|\s+is)\s+(?:something|anything)\s+(?:new|different)"
    r")\s*[.!]*\s*$",
    re.IGNORECASE,
)
MINUTES_FLOOR = 15  # B5: never more often than every 15 minutes
# What a request to vesper opens with: a question, or a command. "I go to the gym every day" is
# neither: a sentence about the owner, never an order.
_ASKS = re.compile(
    r"^\s*(?:what(?:'s|s)?|which|who|when|where|how|why|is|are|am|was|were|do|does|did|has|have|"
    r"can|could|will|any|show|list|give|tell|check|read|summari[sz]e|find|search|look|get|"
    r"brief|what'?s)\b",
    re.IGNORECASE,
)
_REMINDER = re.compile(r"^\s*(?:remind\s+me|set\s+a\s+reminder|reminder)\b", re.IGNORECASE)
_LIST = re.compile(
    r"^\s*(?:what|which|show|list)\s+(?:me\s+)?(?:are\s+)?(?:my\s+|the\s+)?standing\s+orders?\b"
    r"|^\s*(?:my\s+)?standing\s+orders?\s*[?.!]*\s*$",
    re.IGNORECASE,
)
_STOP = re.compile(
    r"^\s*(?:stop|cancel|end|pause|drop)\s+(?:my\s+|the\s+)?standing\s+order\s+"
    r"(?:number\s+)?#?(?P<n>\d{1,4})\s*[.!]*\s*$",
    re.IGNORECASE,
)


def _clock(found: re.Match[str], part: str | None) -> tuple[int, int] | str | None:
    """(hour, minute), or a question when the time could be morning or evening, or None."""
    if found.group("noon"):
        return (0, 0) if found.group("noon").lower() == "midnight" else (12, 0)
    if found.group("h") is None:
        return _PART.get((part or "").lower())
    hour, minute = int(found.group("h")), int(found.group("m") or 0)
    if minute > 59 or hour > 23:
        return "that time is not on a clock"
    ap = (found.group("ap") or "").replace(".", "").lower()
    if ap:
        if not 1 <= hour <= 12:
            return "that time is not on a clock"
        hour = hour % 12 + (12 if ap == "pm" else 0)
        return hour, minute
    if hour >= 13 or hour == 0 or found.group("m") and hour >= 13:
        return hour, minute  # 24-hour time: 17:30
    if part in ("evening", "night") or (part == "afternoon" and hour < 12):
        return (hour + 12 if hour < 12 else hour), minute
    if part == "morning":
        return hour, minute
    return f"{hour} in the morning or in the evening? Say {hour}am or {hour}pm"


def _schedule(found: re.Match[str]) -> dict[str, Any] | str:
    """The schedule a match names, or a question."""
    if found.group("minutes") or found.group("half"):
        minutes = 30 if found.group("half") else int(found.group("minutes"))
        if minutes < MINUTES_FLOOR:
            return f"every {MINUTES_FLOOR} minutes at the most often: say every 15 minutes or more"
        if minutes >= 60 or 60 % minutes and minutes % 15:
            return "minutes that fit an hour: every 15, 20, 30 or 45 minutes, or every hour"
        return {"kind": "minutes", "every": minutes, "said": f"every {minutes} minutes"}
    if found.group("hours") or found.group("hour"):
        raw = found.group("hours") or "1"
        hours = _WORD_HOURS.get(raw.lower()) or int(raw)
        if not 1 <= hours <= 24:
            return "every 1 to 24 hours"
        said = "every hour" if hours == 1 else f"every {hours} hours"
        return {"kind": "hours", "every": hours, "said": said}
    part = found.group("part") or found.group("inpart")
    when = _clock(found, part)
    if isinstance(when, str):
        return when
    if when is None:
        return "say when: a time (8am, 18:30) or a part of the day (every morning)"
    at = f"{when[0]:02d}:{when[1]:02d}"
    if found.group("weekday"):
        return {"kind": "days", "days": [0, 1, 2, 3, 4], "at": at, "said": f"every weekday at {at}"}
    if found.group("named"):
        names = re.findall(_DAY, found.group("named"), re.IGNORECASE)
        days = sorted({DAYS.index(n.lower().rstrip("s")) for n in names})
        said = ", ".join(DAYS[d].title() for d in days)
        return {"kind": "days", "days": days, "at": at, "said": f"every {said} at {at}"}
    return {"kind": "days", "days": list(range(7)), "at": at, "said": f"every day at {at}"}


def propose_asked(text: str) -> dict[str, Any] | None:
    """{"schedule", "request"} for a standing order, {"question"} when its time is unclear, or
    None when the words are not one."""
    words = " ".join(str(text or "").split())
    if _LIST.match(words) or _STOP.match(words):
        return None
    found = _SCHEDULE.search(words)
    if found is None:
        return None
    before, after = words[: found.start()], words[found.end() :]
    if before.strip(" ,.;:!?"):
        return None  # the schedule first, or it is part of what is asked (see above)
    request = after.strip()
    quiet = _ONLY_CHANGES.search(request)
    if quiet is not None:
        request = request[: quiet.start()]
    request = _SEPARATORS.sub("", request.strip())
    led = _LEAD.match(request) is not None  # "tell me whether ...": asked by its lead
    request = _LEAD.sub("", request).strip(" ,;:")
    if len(request.split()) < 2 or _REMINDER.match(request):
        return None
    if not led and not _ASKS.match(request):
        return None
    schedule = _schedule(found)
    if isinstance(schedule, str):
        return {"question": schedule, "request": request}
    if quiet is not None:
        schedule = {
            **schedule,
            "tell": "changes",
            "said": f"{schedule['said']}, only when it changes",
        }
    return {"schedule": schedule, "request": request}


def list_asked(text: str) -> bool:
    return bool(_LIST.match(" ".join(str(text or "").split())))


def stop_asked(text: str) -> int | None:
    found = _STOP.match(" ".join(str(text or "").split()))
    return int(found.group("n")) if found else None
