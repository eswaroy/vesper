"""Free time and focus time in the owner's Google Calendar, read by rules (2026-10-17, feature 9 of
documents/engineer-features.md).

Never a model and never a guess (the calendar's own rule, ``core/eventwords``):

- **Free time is asked for** with "free", "availability" or "open slots" and the owner's time:
  "when am I free tomorrow", "free slots on friday", "do I have a free hour this afternoon",
  "what's my availability next week", "am I free at 3pm tomorrow". "Free" alone is ordinary
  English ("is it free", "free up space", "a free tier") and never counts.
- **Focus time is blocked** with block, protect, reserve, hold, schedule, book or set aside and
  the words focus time, focus block, deep work or no meetings: "block 2 hours of focus time
  tomorrow morning", "protect an hour for deep work on friday".
- **The days** are the reminders' rules (today, tomorrow, a weekday, a date: no numeric date, no
  "next friday"), or "this week", "next week", "this weekend", "the next N days". None named:
  the rest of today, or tomorrow once today's working hours are over.
- **The hours**: a part of the day (morning 9-12, afternoon 12-17, evening 17-21), "between 2pm
  and 5pm", else the working day, 9:00 to 18:00 (said in every answer).
- **The length**: "an hour", "30 minutes", "2 hours", "90 minutes", "half an hour", "an hour
  and a half". Free time looks for 30 minutes when none is said, focus time blocks an hour.
"""

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from vesper.memory.reminders import WEEKDAYS, read_due

WORK_HOURS = (9 * 60, 18 * 60)  # minutes after midnight: the working day when none is said
PARTS = {"morning": (9 * 60, 12 * 60), "afternoon": (12 * 60, 17 * 60),
         "evening": (17 * 60, 21 * 60)}  # fmt: skip
FREE_MINUTES = 30
FOCUS_MINUTES = 60
MAX_DAYS = 14
MAX_MINUTES = 8 * 60

_ASK = r"^\s*(?:please\s+)?(?:(?:can|could|would|will)\s+you\s+)?(?:please\s+)?(?:vesper[,\s]+)?"
_FREE = re.compile(
    r"\b(?:when\s+am\s+i\s+free|am\s+i\s+free|are\s+there\s+(?:any\s+)?free|do\s+i\s+have\s+(?:any\s+)?"
    r"(?:free|open)|free\s+(?:slots?|time|hours?|windows?|blocks?|periods?|spots?)|"
    r"(?:a|an|one|two|three|\d+)\s+free\s+(?:hours?|minutes?|slots?)|open\s+(?:slots?|time|"
    r"windows?)|(?:my\s+)?availability|when\s+(?:can|could)\s+i\s+(?:fit|squeeze|schedule|book)|"
    r"where\s+(?:can|could)\s+i\s+fit|do\s+i\s+have\s+(?:the\s+)?time\s+(?:for|to)|"
    r"find\s+(?:me\s+)?(?:a\s+)?(?:free|open|gap|time\s+(?:for|to))|"
    # E5 (2026-12-09): "what time is tomorrow free", a day named between "is" and "free"
    r"what\s+times?\s+is\s+(?:it\s+)?(?:today|tomorrow|tonight|\w+day|(?:this|next)\s+\w+)\s+free)\b",
    re.IGNORECASE,
)
# What "free" is not about here: money, space, a product, a service, a file.
_NOT_FREE = re.compile(
    r"\b(?:free\s+(?:up|of\s+charge|trial|tier|version|plan|shipping|space|disk|memory|ram)|"
    r"for\s+free|tax[\s-]free|sugar[\s-]free|gluten[\s-]free|hands[\s-]free|free\s+software|"
    r"(?:in|with|during|on|for)\s+(?:my|your|our|his|her|their|one's)\s+free\s+time|"
    r"free[\s-]time\s+(?:activit\w*|hobb\w*|ideas?|things)|"
    r"disk|storage|gpu|vram|ram|memory|space|bandwidth|kaggle|colab|quota|parking|table|"
    r"room\s+(?:is|at))\b",
    re.IGNORECASE,
)
# Time the owner means: a day, a part of the day, a length, or the word calendar.
_TIME_WORDS = re.compile(
    r"\b(?:today|tonight|tomorrow|morning|afternoon|evening|week|weekend|days?|hours?|minutes?|"
    r"mins?|calendar|schedule|" + "|".join(WEEKDAYS) + r"|(?:\d{1,2}(?::\d{2})?\s*(?:a\.?m|p\.?m)))"
    r"\b",
    re.IGNORECASE,
)
_FOCUS = re.compile(
    _ASK + r"(?:block(?:\s+(?:out|off))?|protect|reserve|hold|schedule|book|set\s+aside|carve\s+out"
    r"|put)\b(?P<rest>.*\b(?:focus(?:\s+(?:time|block|session|hours?))?|deep\s+work|"
    r"heads?[\s-]down\s+time|no[\s-]meetings?\s+time)\b.*)$",
    re.IGNORECASE | re.DOTALL,
)
_DEEP = re.compile(r"\bdeep\s+work\b", re.IGNORECASE)

_NUMBER = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
_LENGTH = re.compile(
    r"\b(?:(?P<half>half\s+an?\s+hour)|(?P<n>\d+(?:\.\d+)?|a|an|one|two|three|four|five|six)\s*"
    r"(?:-\s*)?(?:(?:free|open|spare|clear|full|uninterrupted)\s+)?"
    r"(?P<unit>hours?|hrs?|h|minutes?|mins?|m)\b(?P<and>\s+and\s+a\s+half)?)",
    re.IGNORECASE,
)
_BETWEEN = re.compile(
    r"\b(?:between|from)\s+(?P<a>\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?)?)\s+(?:and|to|-)\s+"
    r"(?P<b>\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?)?)(?![\w.])",
    re.IGNORECASE,
)
_PART = re.compile(r"\b(?:this\s+)?(morning|afternoon|evening)\b", re.IGNORECASE)
_RANGE_DAYS = re.compile(
    r"\b(?P<which>this|next)\s+week(?:end)?\b|\bthe\s+(?:next|coming)\s+(?P<n>\d{1,2}|two|three|"
    r"four|five|six|seven)\s+days\b|\b(?P<weekend>this\s+weekend|the\s+weekend)\b",
    re.IGNORECASE,
)
_CLOCK = re.compile(r"(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)?", re.IGNORECASE)


_STRONG = re.compile(r"\b(?:when\s+am\s+i\s+free|my\s+availability|when\s+(?:can|could)\s+i\s+"
                     r"(?:fit|squeeze))\b", re.IGNORECASE)  # fmt: skip
_OF = re.compile(r"\bavailability\s+(?:of|for\s+(?:the|a|an))\b", re.IGNORECASE)  # a product's


def free_asked(text: str) -> str | None:
    """The words that ask when the owner is free, or None."""
    if _NOT_FREE.search(text) or _FOCUS.search(text) or _OF.search(text):
        return None
    found = _FREE.search(text)
    if found is None or not (_STRONG.search(text) or _TIME_WORDS.search(text)):
        return None
    return " ".join(found.group(0).lower().split())


def focus_asked(text: str) -> str | None:
    """The words that block focus time, or None."""
    found = _FOCUS.search(text)
    return " ".join(found.group(0).split()) if found else None


def focus_title(text: str) -> str:
    return "Deep work" if _DEEP.search(text) else "Focus time"


def minutes(text: str, default: int) -> int:
    """The length the words say, in minutes; ``default`` when none. Capped at 8 hours."""
    found = _LENGTH.search(text)
    if found is None:
        return default
    if found.group("half"):
        return 30
    number = found.group("n").lower()
    value = float(_NUMBER.get(number, 0) or number)
    unit = found.group("unit").lower()
    total = value * 60 if unit.startswith("h") else value
    if found.group("and"):
        total += 30 if unit.startswith("h") else 0
    return max(5, min(MAX_MINUTES, int(round(total))))


@dataclass(frozen=True, slots=True)
class Window:
    """The days and the hours the owner means, read from the words."""

    days: tuple[date, ...]
    start: int  # minutes after midnight
    end: int
    said: str  # "tomorrow, Sat 18 Oct, 9:00-18:00"
    notes: tuple[str, ...] = field(default_factory=tuple)

    def as_param(self) -> str:
        """``2026-10-18..2026-10-19@09:00-18:00``: the parameter's text, read back by ``parse``."""
        first, last = self.days[0], self.days[-1]
        span = first.isoformat() if first == last else f"{first.isoformat()}..{last.isoformat()}"
        return f"{span}@{_hm(self.start)}-{_hm(self.end)}"


def _hm(total: int) -> str:
    return f"{total // 60:02d}:{total % 60:02d}"


def _clock_minutes(written: str, pm_hint: bool | None) -> int | None:
    found = _CLOCK.fullmatch(written.strip())
    if found is None:
        return None
    hour, minute = int(found.group(1)), int(found.group(2) or 0)
    suffix = (found.group(3) or "").lower()
    if minute > 59 or hour > 23:
        return None
    if suffix:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if suffix.startswith("p") else 0)
    elif hour <= 12 and pm_hint:
        hour = hour % 12 + 12
    elif hour < 7 and pm_hint is None:
        return None  # "between 2 and 5" with no am or pm: never guessed
    return hour * 60 + minute


def hours(text: str) -> tuple[int, int, str]:
    """(start, end, how it reads): "between 2pm and 5pm", a part of the day, or the working day."""
    between = _BETWEEN.search(text)
    if between is not None:
        later = (between.group("b") or "").lower()
        pm_hint = True if "p" in later else (False if "a" in later else None)
        first = _clock_minutes(between.group("a"), pm_hint)
        last = _clock_minutes(between.group("b"), None if "m" not in later else pm_hint)
        if first is not None and last is not None and first < last:
            return first, last, f"{_hm(first)}-{_hm(last)}"
    part = _PART.search(text)
    if part is not None:
        start, end = PARTS[part.group(1).lower()]
        return start, end, f"the {part.group(1).lower()}, {_hm(start)}-{_hm(end)}"
    return WORK_HOURS[0], WORK_HOURS[1], f"working hours, {_hm(WORK_HOURS[0])}-{_hm(WORK_HOURS[1])}"


def window(text: str, now: datetime) -> Window:
    """The days and hours the words name (see the module's docstring)."""
    start, end, said_hours = hours(text)
    today = now.date()
    notes: list[str] = []
    ranged = _RANGE_DAYS.search(text)
    days: list[date]
    if ranged is not None and ranged.group("weekend"):
        saturday = today + timedelta(days=(5 - today.weekday()) % 7)
        days, label = [saturday, saturday + timedelta(days=1)], "this weekend"
    elif ranged is not None and ranged.group("which"):
        monday = today - timedelta(days=today.weekday())
        if ranged.group("which").lower() == "next":
            monday += timedelta(days=7)
        weekend = ranged.group(0).lower().endswith("weekend")
        if weekend:
            days = [monday + timedelta(days=5), monday + timedelta(days=6)]
        else:
            days = [monday + timedelta(days=n) for n in range(5)]
        days = [d for d in days if d >= today]
        label = " ".join(ranged.group(0).lower().split())
    elif ranged is not None and ranged.group("n"):
        count = int(_NUMBER.get(ranged.group("n").lower(), 0) or ranged.group("n"))
        days = [today + timedelta(days=n) for n in range(1, min(count, MAX_DAYS) + 1)]
        label = f"the next {len(days)} days"
    else:
        due = read_due(text, now)
        notes.extend(due.notes)
        if due.due is not None:
            days, label = [due.due.at.date()], f"{due.due.at:%a %d %b}"
        else:
            past_work = now.hour * 60 + now.minute >= end
            day = today + timedelta(days=1) if past_work else today
            days, label = [day], ("tomorrow" if past_work else "today") + f", {day:%a %d %b}"
    if not days:
        days, label = [today], f"today, {today:%a %d %b}"
    return Window(tuple(days[:MAX_DAYS]), start, end, f"{label}, {said_hours}", tuple(notes))


def parse(param: str) -> tuple[list[date], int, int]:
    """A window parameter (``Window.as_param``) read back: (days, start, end)."""
    span, _, clock = param.partition("@")
    first_text, _, last_text = span.partition("..")
    first = date.fromisoformat(first_text)
    last = date.fromisoformat(last_text) if last_text else first
    if last < first or (last - first).days >= MAX_DAYS:
        raise ValueError(f"{param!r} is not a window vesper reads")
    days = [first + timedelta(days=n) for n in range((last - first).days + 1)]
    begin_text, _, end_text = clock.partition("-")
    begin = int(begin_text[:2]) * 60 + int(begin_text[3:5])
    end = int(end_text[:2]) * 60 + int(end_text[3:5])
    if not 0 <= begin < end <= 24 * 60:
        raise ValueError(f"{param!r} has no hours vesper reads")
    return days, begin, end


def at_time(text: str, now: datetime) -> datetime | None:
    """A moment the words ask about ("am I free at 3pm tomorrow"), or None."""
    if not re.search(r"\b(?:am|are|is)\s+(?:i|we)\s+free\s+(?:at|on|around|by)\b", text,
                     re.IGNORECASE):  # fmt: skip
        return None
    due = read_due(text, now)
    return due.due.at if due.due is not None and due.due.has_time else None
