"""Finding the right past turn: dates and the newest value (P6).

The retriever finds turns by words and meaning. Two things it cannot do alone, added here by rule:

- **dates**: "last Tuesday", "in March", "two days ago", "on June 3" become a time window; only
  turns inside it can be the answer. The reminders' own readers look forward, not back, so the
  reading is written here, with the same month and weekday names.
- **the newest value**: when a present-tense question has several turns that say almost the same
  thing ("my batch size is now 32", "my batch size is now 16"), the newest comes first, so "what
  batch size am I using" is the latest statement.

No model, no store of its own. ``now`` is always passed in, so a test or an eval states the day.
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september",
          "october", "november", "december")  # fmt: skip
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_WORD_NUMBER = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
                "seven": 7, "eight": 8, "nine": 9, "ten": 10}  # fmt: skip
_AGO = re.compile(r"\b(\d{1,3}|a|an|one|two|three|four|five|six|seven|eight|nine|ten)\s+"
                  r"(day|days|week|weeks)\s+ago\b", re.IGNORECASE)  # fmt: skip
_LAST_WEEKDAY = re.compile(r"\blast\s+(" + "|".join(WEEKDAYS) + r")\b", re.IGNORECASE)
_ON_MONTH = re.compile(r"\bon\s+(" + "|".join(MONTHS) + r")\s+(\d{1,2})\b", re.IGNORECASE)
_DAY_MONTH = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?(" + "|".join(MONTHS) + r")\b", re.IGNORECASE
)
_IN_MONTH = re.compile(r"\bin\s+(" + "|".join(MONTHS) + r")\b", re.IGNORECASE)
_YESTERDAY = re.compile(r"\byesterday\b", re.IGNORECASE)
_LAST_WEEK = re.compile(r"\blast\s+week\b", re.IGNORECASE)
_PAST_TENSE = re.compile(
    r"\b(?:did|was|were|had|used\s+to|back\s+then|earlier|before|ago|yesterday)\b", re.IGNORECASE
)
_CURRENT = re.compile(r"^(?:just\s+to\s+check,?\s+|can\s+you\s+recall,?\s+|remind\s+me,?\s+)?"
                      r"(?:what|which|who|when|where|how)\b", re.IGNORECASE)  # fmt: skip
CLOSE_DISTANCE = 0.04  # turns within this cosine distance of the best say "the same thing"


def _day_range(day: date) -> tuple[float, float]:
    start = datetime(day.year, day.month, day.day)
    return start.timestamp(), (start + timedelta(days=1)).timestamp()


def window(text: str, now: datetime) -> tuple[float, float] | None:
    """The time a question's date words name, or None when they name none. Rules only."""
    words = text.lower()
    today = now.date()
    found = _AGO.search(words)
    if found:
        amount = _WORD_NUMBER.get(found.group(1))
        count = int(found.group(1)) if amount is None else amount
        days = count * (7 if found.group(2).startswith("week") else 1)
        return _day_range(today - timedelta(days=days))
    if _YESTERDAY.search(words):
        return _day_range(today - timedelta(days=1))
    found = _LAST_WEEKDAY.search(words)
    if found:
        wanted = WEEKDAYS.index(found.group(1))
        back = (today.weekday() - wanted) % 7 or 7
        return _day_range(today - timedelta(days=back))
    found = _ON_MONTH.search(words) or _DAY_MONTH.search(words)
    if found:
        groups = found.groups()
        month = groups[0] if groups[0] in MONTHS else groups[1]
        day = int(groups[1]) if groups[0] in MONTHS else int(groups[0])
        return _named_day(today, MONTHS.index(month) + 1, day)
    if _LAST_WEEK.search(words):
        last = today - timedelta(days=today.weekday() + 7)
        end = last + timedelta(days=7)
        return (
            datetime(last.year, last.month, last.day).timestamp(),
            datetime(end.year, end.month, end.day).timestamp(),
        )
    found = _IN_MONTH.search(words)
    if found:
        month = MONTHS.index(found.group(1)) + 1
        year = today.year if month <= today.month else today.year - 1
        start = datetime(year, month, 1)
        end = datetime(year + (month == 12), month % 12 + 1, 1)
        return start.timestamp(), end.timestamp()
    return None


def _named_day(today: date, month: int, day: int) -> tuple[float, float] | None:
    year = today.year if (month, day) <= (today.month, today.day) else today.year - 1
    try:
        return _day_range(date(year, month, day))
    except ValueError:
        return None


def asks_for_the_current_value(text: str) -> bool:
    return bool(_CURRENT.match(text.strip())) and not _PAST_TENSE.search(text)


@dataclass(frozen=True, slots=True)
class Found:
    """What a recall search kept: the hits, and the window if a date was asked about."""

    hits: list[Any]
    window: tuple[float, float] | None
    reordered: bool
    retrieval: Any = None  # the search it came from


def search(retriever: Any, text: str, now: datetime, ts_of: Callable[[str], float | None], *,
           vector: Sequence[float] | None = None, k: int = 5) -> Found:  # fmt: skip
    """The retriever's hits, within a date window when one is asked; newest first among ties."""
    span = window(text, now)
    wanted = max(k * 8, 40) if span else k * 3
    retrieval = retriever.search(text, k=wanted, vector=vector)
    hits = list(retrieval.hits)
    if span is not None:
        hits = [
            h for h in hits if (ts := ts_of(h.source_path)) is not None and span[0] <= ts < span[1]
        ]
    reordered = False
    kept = hits[:k]
    if span is None and asks_for_the_current_value(text) and len(kept) > 1:
        kept, reordered = _newest_first(kept, ts_of)
    return Found(kept, span, reordered, retrieval)


def _newest_first(hits: list[Any], ts_of: Callable[[str], float | None]) -> tuple[list[Any], bool]:
    distances = [h.dense_distance for h in hits if h.dense_distance is not None]
    if not distances:
        return hits, False
    bar = min(distances) + CLOSE_DISTANCE
    tied = [h for h in hits if h.dense_distance is not None and h.dense_distance <= bar]
    others = [h for h in hits if h not in tied]
    ordered = sorted(tied, key=lambda h: ts_of(h.source_path) or 0.0, reverse=True)
    return ordered + others, ordered != tied
