"""Saying what you meant, without starting again (W12, documents/voice-languages.md section 3).

"Make that tomorrow at nine", "no, friday", "not report.docx, notes.docx", "no, the other tab".
Rules only: ``read`` says whether the words are a correction and of what; ``apply`` fits it to the
words of one request; ``after_done`` turns it into the request that changes what already ran.
``core/conversation`` decides which request it belongs to, and **a correction it cannot tie to one
thing changes nothing**. The corrected words go back through the gate as a new request: a
correction confirms nothing and asks for no less.

Each time part comes from what was said, the rest from the request: "make that friday" keeps the
hour, "make that 5pm" keeps the day, and "at nine" takes its am or pm from the time it replaces;
a request with no time to go by is a question, never a guess.
"""

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from vesper.core.spokenwords import normalise
from vesper.memory import reminders
from vesper.memory.reminders import Reading, read_due

_NO = r"(?:no|nope|nah|sorry|oops|actually|wrong|wait|hmm|uh|um|well)"
_LEAD = re.compile(
    rf"^(?P<no>(?:{_NO}\b[\s,.:;!-]*)*)"
    r"(?P<verb>i\s+meant?\b|i\s+said\b|make\s+(?:that|it)\b|change\s+(?:that|it)\s+to\b"
    r"|set\s+(?:that|it)\s+(?:to|for)\b|move\s+(?:that|it)\s+to\b|(?:that|it)\s+should\s+be\b)?"
    r"[\s,:]*(?P<rest>.*)$",
    re.IGNORECASE | re.DOTALL,
)
_OTHER = re.compile(r"^(?:the\s+)?(?:other|different)\s+(?P<noun>\w+)$", re.IGNORECASE)
_NOT = re.compile(
    r"^(?:not|instead\s+of)\s+(?P<old>[^,]+?)\s*(?:,\s*(?:but\s+|use\s+)?|\s+but\s+|\s+use\s+)"
    r"(?P<new>.+)$",
    re.IGNORECASE,
)
_TRAILING = re.compile(r"[\s,.!?]*(?:\b(?:instead|please|then|thanks)\b[\s,.!?]*)*$", re.IGNORECASE)
_FILLER = frozenset(("at", "on", "for", "the", "by", "to", "it", "that", "around", "about"))
_BARE_HOUR = re.compile(
    r"(?:\bat\s+)?\b(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\b(?!\s*(?:[ap]\.?\s?m\b|[:.]\d))",
    re.IGNORECASE,
)
_FILE = re.compile(r"(?<![\w.-])[\w-]{1,60}\.[A-Za-z][A-Za-z0-9]{1,5}(?![\w-])")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+\w")
_TIMED = re.compile(
    r"\b(?:remind|reminder|meeting|event|calendar|appointment|schedule|book|due|deadline|snooze"
    r"|commitment|call|lunch|dinner)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class Correction:
    kind: str  # time | value | other
    new: str  # the new time or value; for "other", what it is ("tab")
    old: str = ""  # "not A, B": exactly what it replaces


def _is_time(words: str, now: datetime) -> bool:
    """All of ``words`` state a time: what is left once the time rules read it is only filler."""
    if not words:
        return False
    if _whole_bare_hour(words):
        return True
    found = read_due(words, now)
    spans = [*found.spans, *_unset_spans(words)]
    if not spans:
        return False
    left = list(words)
    for start, end in spans:
        left[start:end] = " " * (end - start)
    left_words = re.findall(r"[a-z0-9:]+", "".join(left).lower())
    return all(word in _FILLER for word in left_words) and (bool(found.due) or bool(found.notes))


def _unset_spans(words: str) -> list[tuple[int, int]]:
    """Times the rules name without setting ("at 9", "next monday"): still a time said."""
    return [m.span() for m in re.finditer(
        r"\bat\s+\d{1,2}(?::\d{2})?\b|\bnext\s+\w+day\b", words, re.IGNORECASE)]  # fmt: skip


def _whole_bare_hour(words: str) -> bool:
    match = _BARE_HOUR.fullmatch(words.strip())
    return match is not None and 1 <= int(match["hour"]) <= 24


def read(text: str, now: datetime | None = None) -> Correction | None:
    """The correction these words make; None for anything else. A plain "no" is an answer, not a
    correction, and "make it shorter" is a follow-up: a value here is a file name or an address."""
    now = now or reminders._clock()  # noqa: SLF001 - one clock for every time rule
    said = normalise(" ".join(text.split()))
    match = _LEAD.match(said)
    if match is None:
        return None
    rest = _TRAILING.sub("", match["rest"]).strip()
    if not rest:
        return None
    other = _OTHER.match(rest)
    if other is not None:
        return Correction("other", other["noun"].lower())
    if not (match["no"] or match["verb"]) and not _NOT.match(rest):
        return None
    negated = _NOT.match(rest)
    if negated is not None:
        new = negated["new"].strip()
        if _is_time(new, now):
            return Correction("time", new)
        return Correction("value", new, negated["old"].strip())
    if _is_time(rest, now):
        return Correction("time", rest)
    if _FILE.fullmatch(rest) or _EMAIL.fullmatch(rest):
        return Correction("value", rest)
    return None


@dataclass(frozen=True, slots=True)
class Applied:
    words: str | None  # the corrected request; None when it does not fit
    why: str = ""  # why not, in words to say


def _day_words(words: str) -> str:
    """The day ``words`` name, as they name it."""
    for pattern in (reminders._RELATIVE_DAY, reminders._WEEKDAY, reminders._DAY_MONTH,  # noqa: SLF001
                    reminders._MONTH_DAY, reminders._ISO_DATE):  # noqa: SLF001  # fmt: skip
        found = pattern.search(words)
        if found is not None:
            return found.group(0).strip()
    return ""


def _clock_words(at: datetime) -> str:
    hour = at.hour % 12 or 12
    minutes = f":{at.minute:02d}" if at.minute else ""
    return f"at {hour}{minutes}{'am' if at.hour < 12 else 'pm'}"


def _replacement(old: Reading, words: str, new: str, now: datetime) -> tuple[str, str]:
    """The whole time phrase to put in, and why not when there is none."""
    new = new.strip()
    bare = _BARE_HOUR.search(new)
    if (
        bare is not None
        and read_due(new, now).due is None
        or (
            bare is not None and not read_due(new, now).due.has_time  # type: ignore[union-attr]
        )
    ):
        if old.due is None or not old.due.has_time:
            return "", "say morning or evening, or am or pm"
        suffix = "am" if old.due.at.hour < 12 else "pm"
        said = f"{bare['hour']}{':' + bare['minute'] if bare['minute'] else ''}{suffix}"
        new = f"{new[: bare.start()]}at {said}{new[bare.end() :]}"
    found = read_due(new, now)
    if found.due is None:
        return "", found.notes[0] if found.notes else "I could not read that time"
    said_day = _day_words(new)
    if found.due.has_time and said_day:
        return new, ""
    if found.due.has_time:  # only an hour: on the day the request already says
        kept = _day_words(words)
        return (
            f"{kept} {new if new.lower().startswith('at ') else 'at ' + new}" if kept else new
        ), ""
    # only a day: at the hour the request already says
    if old.due is not None and old.due.has_time:
        return f"{new} {_clock_words(old.due.at)}", ""
    return new, ""


def _with_time(words: str, phrase: str, old: Reading) -> str:
    """``words`` with the time in ``old.spans`` taken out and ``phrase`` put where it stood."""
    merged: list[list[int]] = []
    for start, end in sorted(old.spans):
        if merged and start <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    out, cursor = [], 0
    for number, (start, end) in enumerate(merged):
        out.append(words[cursor:start])
        if number == 0:
            out.append(phrase)
        cursor = end
    out.append(words[cursor:])
    return " ".join("".join(out).split())


def apply(words: str, correction: Correction, now: datetime | None = None) -> Applied:
    """``words`` as corrected, or why that does not fit them: never a guess."""
    now = now or reminders._clock()  # noqa: SLF001
    if correction.kind == "time":
        return _apply_time(words, correction.new, now)
    if correction.kind == "other":
        if correction.new == "tab" and re.search(r"\btab\b", words, re.IGNORECASE):
            return Applied("switch to the other tab")
        return Applied(None, f"say which {correction.new} you mean")
    return _apply_value(words, correction)


def _apply_time(words: str, new: str, now: datetime) -> Applied:
    old = read_due(words, now)
    if not old.spans and not _TIMED.search(words):
        return Applied(None, "that request has no time to change")
    phrase, why = _replacement(old, words, new, now)
    if not phrase:
        return Applied(None, why)
    corrected = _with_time(words, phrase, old) if old.spans else f"{words.rstrip(' .')} {phrase}"
    # Read back, as the rules will read it: a phrase that does not land where it was put is refused.
    landed, meant = read_due(corrected, now).due, read_due(phrase, now).due
    if landed is None or meant is None or landed.iso() != meant.iso():
        return Applied(None, "I could not fit that time into the request")
    return Applied(corrected)


def _apply_value(words: str, correction: Correction) -> Applied:
    new = correction.new.strip()
    if correction.old:
        found = list(
            re.finditer(rf"(?<!\w){re.escape(correction.old)}(?!\w)", words, re.IGNORECASE)
        )
        if len(found) != 1:
            return Applied(None, f"I could not find one '{correction.old}' in that request")
        match = found[0]
        return Applied(f"{words[: match.start()]}{new}{words[match.end() :]}")
    pattern = _EMAIL if _EMAIL.fullmatch(new) else _FILE
    found = list(pattern.finditer(words))
    if pattern is _FILE:
        same = [
            m for m in found if m[0].rsplit(".", 1)[-1].lower() == new.rsplit(".", 1)[-1].lower()
        ]
        found = same or found
    if len(found) != 1:
        return Applied(None, "say which one it replaces: not this, that")
    match = found[0]
    return Applied(f"{words[: match.start()]}{new}{words[match.end() :]}")


def after_done(step: str, outcome: Any, correction: Correction,
               now: datetime | None = None) -> Applied:  # fmt: skip
    """The request that changes what ``step`` already did, through its own gate; or why there is
    none. Only what has a way to be changed: anything else is already done, and said so."""
    now = now or reminders._clock()  # noqa: SLF001
    execution = getattr(outcome, "execution", None)
    capability = getattr(execution, "capability_id", "") or ""
    result = getattr(execution, "result", None)
    result = result if isinstance(result, dict) else {}
    if correction.kind == "other":
        if capability == "browser.act" and correction.new == "tab":
            return Applied("switch to the other tab")
        return Applied(None, "that is already done")
    if correction.kind != "time":
        return Applied(None, "that is already done")
    old = read_due(step, now)
    phrase, why = _replacement(old, step, correction.new, now)
    if not phrase:
        return Applied(None, why)
    if capability == "reminders.create" and result.get("reminder_id"):
        return Applied(f"snooze reminder {result['reminder_id']} until {phrase}")
    if capability == "commitments.create" and result.get("commitment_id"):
        return Applied(f"move commitment {result['commitment_id']} to {phrase}")
    if capability == "gcal.create_event":
        from vesper.core.eventwords import new_event

        event = new_event(step, now)
        if event is not None and event.title:
            return Applied(f"move {event.title} to {phrase}")
    return Applied(None, "that is already done")
