"""Commitments in words, read by rules (W07, documents/commitments.md). Never a model.

``parse(request)`` returns the one capability the words ask for and its parameters, or None.
It is the needs source ``commitment_in_request`` and each commitment capability's trigger gate,
so a capability is offered only for the narrow forms below, never for a look-alike:

- **making one**: "<thing> is due <when>[. details]" (the roadmap's "The experiment report is
  due Friday. I need results first, then two hours to write it."), "add a commitment: <thing>
  [due|by <when>][, details]", "deadline: ...", a repeat ("add a recurring commitment: submit
  the timesheet every friday at 5pm", "remind me every monday at 9am to water the plants");
- **details**: an effort ("two hours", "90 minutes"), "high/low priority", a prerequisite ("I
  need results first", "after the results are in", "after commitment 3"), a person it waits on
  ("waiting on Rahul for the data"), a project ("for project atlas"), an earliest start
  ("starting monday");
- **changing one** by its number ("commitment 3 is done", "cancel commitment 3", "skip
  commitment 4", "commitment 3 takes 2 hours", "commitment 3 is waiting on Rahul",
  "commitment 5 depends on commitment 3", "remind me about commitment 3 thursday at 9am");
- **seeing, planning, booking**: "what are my commitments", "what am I waiting on", "plan my
  week", "when should I work on commitment 3", "book the suggested blocks", "book block 2";
- **candidates**: "turn the action items into commitment candidates", "accept candidate 2";
- **snoozing a reminder**: "snooze reminder 3 for 10 minutes", "snooze it until 5pm".

A day the reminders' rules will not read ("next friday", "10/12", "at 5") is kept as
``due_note`` and the handler asks: an ambiguous date stays a question.
"""

import functools
import re
from datetime import datetime
from typing import Any

from vesper.memory.reminders import read_due, without

_ASK = r"^\s*(?:please\s+)?(?:hey\s+)?(?:vesper[,\s]+)?(?:please\s+)?" \
       r"(?:(?:can|could|would|will)\s+you\s+)?(?:please\s+)?"  # fmt: skip
_END = r"\s*[.!]*\s*$"
_NUM = r"#?\s*(?P<n>\d{1,5})"
_THING_STOP = re.compile(
    r"(?:what|which|when|where|who|why|how|is|are|do|does|did|anything|something|everything|"
    r"nothing|it|this|that|there|yourself|myself|ourselves|you|me)\b",
    re.I,
)
# The cheap test first: none of these words, no commitment (every request passes here).
_KEYWORDS = re.compile(r"\b(?:commitments?|deadlines?|deliverables?|due|candidates?|snooze|"
                       r"plan|blocks?|waiting|blocked|every|daily|weekly|monthly|work\s+on|"
                       r"finish|rescheduling|proposals?|suggestions?)\b", re.I)  # fmt: skip
_CALENDAR = re.compile(r"\bcalendar\b", re.I)
_SEP = r"(?:[;,]|\.(?!\d)|\s+and\s+|\s+-\s+)"

# ------------------------------------------------------------------ making one
_DUE_FORM = re.compile(
    _ASK + r"(?P<thing>[^\n?]{2,120}?)\s+(?:is|are)\s+(?:now\s+)?due\s+"
    r"(?P<when>(?:[^.;,\n]|\.(?=\d))+?)(?:" + _SEP + r"\s*(?P<rest>[^?]*?))?" + _END,
    re.I | re.DOTALL,
)
_ADD_FORM = re.compile(
    _ASK + r"(?:add|create|make|set(?:\s+up)?|log|track|record|keep|note)\s+(?:me\s+)?"
    r"(?:a\s+|an\s+|the\s+|my\s+)?(?:new\s+)?(?P<recurring>(?:recurring|repeating|regular)\s+)?"
    r"(?:commitment|deadline|deliverable)\s*(?::|-|\bto\b|\bfor\b|\bthat\b)?\s*(?P<body>[^?]+?)"
    + _END,
    re.I | re.DOTALL,
)
_LABEL_FORM = re.compile(
    r"^\s*(?:new\s+)?(?P<recurring>(?:recurring|repeating)\s+)?(?:commitment|deadline|deliverable)"
    r"\s*:\s*(?P<body>[^?]+?)" + _END,
    re.I | re.DOTALL,
)
# "remind me every monday at 9am to X", "remind me to X every monday", "set a daily reminder to X"
_REMIND_REPEAT = re.compile(
    _ASK + r"(?:remind\s+me\s+(?P<lead>[^\n]{0,60}?)\b(?:to|about|that)\s+(?P<thing>[^?]+?)"
    r"|(?:set|add|create|make)\s+(?:me\s+)?(?:a\s+|an\s+)?(?P<pre>[^\n]{0,40}?)reminder\s+"
    r"(?P<lead2>[^\n]{0,60}?)\b(?:to|about|that|for)\s+(?P<thing2>[^?]+?))" + _END,
    re.I | re.DOTALL,
)

_NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
                 "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12,
                 "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "forty-five": 45,
                 "sixty": 60, "ninety": 90}  # fmt: skip
_EFFORT = re.compile(
    r"(?<!\bin\s)(?<!\bin\s\s)\b(?:(?P<half>half\s+an?\s+hour)|(?P<n>\d+(?:\.\d+)?|an?|one|two|"
    r"three|four|five|six|seven|eight|nine|ten|twelve|fifteen|twenty|thirty|forty(?:-five)?|"
    r"sixty|ninety)\s*(?:-\s*)?(?:more\s+|full\s+|solid\s+)?(?P<unit>hours?|hrs?|h|minutes?|"
    r"mins?)\b(?P<and>\s+and\s+a\s+half)?)",
    re.I,
)
_PRIORITY = (
    (
        "high",
        re.compile(
            r"\b(?:high|top|urgent)(?:\s+|-)priority\b|\bpriority\s*(?::|is)?\s*"
            r"(?:high|urgent)\b|\burgent(?:ly)?\b|\bimportant\b",
            re.I,
        ),
    ),  # fmt: skip
    (
        "low",
        re.compile(
            r"\blow(?:\s+|-)priority\b|\bpriority\s*(?::|is)?\s*low\b|"
            r"\bno\s+rush\b",
            re.I,
        ),
    ),  # fmt: skip
)
_NEEDS = (
    re.compile(r"\b(?:after|once|when)\s+commitment\s+#?(?P<num>\d{1,5})\b", re.I),
    re.compile(
        r"\b(?:i\s+need|it\s+needs|we\s+need|needs|requires|first\s+i\s+need)\s+"
        r"(?P<dep>[^,.;]+?)\s+(?:first|before(?:\s+(?:that|it))?|done\s+first)\b",
        re.I,
    ),
    re.compile(
        r"\b(?:after|once|when)\s+(?P<dep>[^,.;]+?)\s+(?:is|are|has\s+been|have\s+been)\s+"
        r"(?:done|finished|ready|in|back|complete|completed)\b",
        re.I,
    ),
    re.compile(r"\bdepends\s+on\s+(?P<dep>[^,.;]+)", re.I),
)
_WAITING = re.compile(
    r"\b(?:i'?m\s+|i\s+am\s+|we'?re\s+|still\s+)?waiting\s+(?:on|for)\s+(?P<who>[^,.;]+?)"
    r"(?:\s+(?:to|for|about)\s+[^,.;]+)?(?=\s*(?:[,.;]|$))",
    re.I,
)
_PROJECT = re.compile(
    r"\b(?:for|in|on|under)\s+(?:the\s+|my\s+)?project\s+(?P<p>[\w][\w.-]{0,40})"
    r"|\b(?:for|in|on|under)\s+(?:the\s+|my\s+)?(?P<q>[\w][\w.-]{0,40})\s+project\b",
    re.I,
)
_START = re.compile(r"\b(?:starting|not\s+before|no\s+earlier\s+than|beginning)\s+(?P<s>[^,.;]+)",
                    re.I)  # fmt: skip
_DUE_IN_BODY = re.compile(
    r"\b(?:due|by|before)\s+(?P<when>(?:[^.;,\n]|\.(?=\d))+?)(?=\s*(?:" + _SEP + r"|$|\s+every\b"
    r"|\s+(?:takes?|needs?|high|low|for\s+(?:the\s+)?project|after|once|waiting)\b))",
    re.I,
)
_ARTICLE = re.compile(r"^(?:the|my|our|a|an|some)\s+", re.I)


def _minutes(match: re.Match[str]) -> int:
    if match.group("half"):
        return 30
    raw = match.group("n").lower()
    count = float(raw) if raw[0].isdigit() else float(_NUMBER_WORDS[raw])
    unit = match.group("unit").lower()
    total = count * 60 if unit.startswith("h") else count
    if match.group("and"):
        total += 30 if unit.startswith("h") else 0
    return int(round(total))


def effort_of(text: str) -> int | None:
    """Every effort the words state, added up ("two hours to write it and an hour to review"),
    or None."""
    found = [_minutes(m) for m in _EFFORT.finditer(text)]
    return sum(found) if found else None


def _priority(text: str) -> str | None:
    said = {name for name, pattern in _PRIORITY if pattern.search(text)}
    if len(said) > 1:
        return "both"
    return said.pop() if said else None


def _clean(words: str) -> str:
    words = " ".join(words.split()).strip(" ,.;:-")
    return _ARTICLE.sub("", words).strip()


def details(rest: str) -> dict[str, Any]:
    """Effort, priority, prerequisites, a person waited on, a project and an earliest start,
    from the words after the thing and its due time."""
    found: dict[str, Any] = {}
    needs: list[str] = []
    for pattern in _NEEDS:
        for match in pattern.finditer(rest):
            groups = match.groupdict()
            if groups.get("num"):
                needs.append(f"#{int(groups['num'])}")
            elif groups.get("dep") and _clean(groups["dep"]):
                needs.append(_clean(groups["dep"]))
    if needs:
        found["needs"] = list(dict.fromkeys(needs))
    waiting = _WAITING.search(rest)
    if waiting:
        who = _clean(waiting.group("who"))
        commitment = re.fullmatch(r"commitment\s+#?(\d{1,5})", who, re.I)
        if commitment:
            found.setdefault("needs", []).append(f"#{int(commitment.group(1))}")
        elif who:
            found["waiting"] = who
    without_needs = rest
    for pattern in _NEEDS:
        without_needs = pattern.sub(" ", without_needs)
    effort = effort_of(without_needs)
    if effort:
        found["effort"] = effort
    priority = _priority(rest)
    if priority:
        found["priority"] = priority
    project = _PROJECT.search(rest)
    if project:
        found["project"] = project.group("p") or project.group("q")
    start = _START.search(rest)
    if start:
        found["start_words"] = start.group("s").strip()
    return found


def _due(words: str, now: datetime) -> tuple[str, str]:
    """The due time as an ISO value, or "" and why it was not read."""
    reading = read_due(words, now)
    if reading.due is None:
        return "", "; ".join(reading.notes) or f'"{words.strip()}" is not a day vesper reads'
    leftover = without(words, reading.spans)
    if leftover and not re.fullmatch(r"(?:on|by|at|the|this|end\s+of(?:\s+the)?|eod)\s*", leftover,
                                     re.I):  # fmt: skip
        return "", f'"{words.strip()}" was not read whole ({leftover!r} is left): say a day'
    return reading.due.iso(), "; ".join(n for n in reading.notes if "passed" in n)


def _create(thing: str, when: str, rest: str, now: datetime, *, recurring: bool = False,
            remind: bool = False) -> tuple[str, dict[str, Any]] | None:  # fmt: skip
    from vesper.core import recurrence

    text = " ".join(thing.split()).strip(" ,.;:-")
    if not text or _THING_STOP.match(text) or _CALENDAR.search(thing + rest):
        return None
    if re.search(r"\b(?:reminder|reminders|task|tasks|to-?do)\s*$", text, re.I):
        return None  # "the dentist reminder is due ...": the reminders' own words
    params: dict[str, Any] = {"text": text, "due": "", "due_note": "", "effort": 0,
                              "priority": "normal", "needs": [], "waiting": "", "project": "",
                              "start": "", "repeat": "", "remind": remind}  # fmt: skip
    head = f"{text} {when}".strip()
    whole = f"{head} {rest}".strip()
    span = recurrence.rule_span(whole, vague=recurring)
    if recurring or span is not None:
        clock = recurrence.TIME.search(whole)
        params["repeat"] = whole[span[0] : span[1]] if span else "(not said)"
        if clock is not None and span is not None:
            params["repeat"] += " " + clock.group(0).strip()
        cuts = [s for s in (recurrence.rule_span(head, vague=False), _clock_in(head)) if s]
        if cuts:  # the repeat was said inside the thing: "water the plants every monday"
            params["text"] = without(head, cuts) or params["text"]
        if when:
            params["due_note"] = "a repeat has no single due day: say the repeat alone"
    elif when:
        params["due"], params["due_note"] = _due(when, now)
    extra = details(rest)
    if extra.get("priority") == "both":
        params["due_note"] = params["due_note"] or "both a high and a low priority are said"
        extra.pop("priority")
    params.update({k: v for k, v in extra.items() if k != "start_words"})
    if "start_words" in extra:
        reading = read_due(extra["start_words"], now)
        if reading.due is None:
            params["due_note"] = params["due_note"] or (
                f'the start "{extra["start_words"]}" was not read: say a day')  # fmt: skip
        else:
            params["start"] = reading.due.iso()
    return "commitments.create", params


def _clock_in(text: str) -> tuple[int, int] | None:
    """Where a repeat's time is said inside the thing ("call mom at 9am")."""
    from vesper.core.recurrence import TIME

    match = TIME.search(text)
    return match.span() if match else None


def _split_body(body: str) -> tuple[str, str, str]:
    """ "<thing> due <when>, details": the thing, its due words, the rest."""
    due = _DUE_IN_BODY.search(body)
    cut = re.search(_SEP + r"|\s+(?:takes?|needs?|after|once|"
                    r"waiting|for\s+(?:the\s+)?project)\b", body, re.I)  # fmt: skip
    from vesper.core.recurrence import rule_span

    repeat = rule_span(body, vague=False)
    starts = [m.start() for m in (due, cut) if m is not None] + ([repeat[0]] if repeat else [])
    ends = min(starts) if starts else len(body)
    thing = body[:ends]
    when = due.group("when") if due else ""
    rest = body[ends:]
    if due:
        rest = rest.replace(due.group(0), " ", 1)
    return thing, when, rest


# ------------------------------------------------------------------ changing one
_CHANGES: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (operation, re.compile(_ASK + pattern + _END, re.I | re.DOTALL))
    for operation, pattern in (
        (
            "done",
            r"(?:mark\s+)?commitment\s+" + _NUM + r"\s+(?:as\s+)?(?:is\s+)?(?:now\s+)?"
            r"(?:done|complete|completed|finished)",
        ),
        ("done", r"(?:i\s+)?(?:finished|completed|did|delivered)\s+commitment\s+" + _NUM),
        ("done", r"(?:complete|finish|close)\s+commitment\s+" + _NUM),
        (
            "done",
            r"(?:the\s+)?(?P<words>[^\n]{2,80}?)\s+commitment\s+is\s+(?:now\s+)?"
            r"(?:done|complete|completed|finished)",
        ),
        ("cancel", r"(?:cancel|drop|scrap|abandon)\s+commitment\s+" + _NUM),
        ("cancel", r"commitment\s+" + _NUM + r"\s+is\s+(?:cancel(?:l)?ed|off|dropped)"),
        ("cancel", r"(?:cancel|drop)\s+the\s+(?P<words>[^\n]{2,80}?)\s+commitment"),
        ("skip", r"skip\s+(?:the\s+next\s+|this\s+)?(?:occurrence\s+of\s+)?commitment\s+" + _NUM),
        (
            "stop",
            r"stop\s+(?:the\s+)?(?:recurring\s+|repeating\s+)?commitment\s+"
            + _NUM
            + r"(?:\s+(?:from\s+)?repeating)?",
        ),
        (
            "watch",
            r"link\s+commitment\s+" + _NUM + r"\s+to\s+(?:the\s+)?replies\s+(?:to|on)\s+"
            r"draft\s+#?(?P<draft>\d{1,5})",
        ),
        (
            "not_waiting",
            r"commitment\s+" + _NUM + r"\s+is\s+(?:no\s+longer\s+waiting(?:\s+on\s+"
            r"anyone)?|not\s+waiting(?:\s+anymore)?|unblocked)",
        ),
        (
            "not_waiting",
            r"(?P<who>[^\n]{2,40}?)\s+(?:came\s+back|replied|got\s+back(?:\s+to\s+me)?|"
            r"delivered)\s+(?:on|about|for)\s+commitment\s+" + _NUM,
        ),
        (
            "waiting",
            r"commitment\s+" + _NUM + r"\s+is\s+waiting\s+(?:on|for)\s+"
            r"(?P<who>(?!commitment\b)[^\n]{2,80}?)",
        ),
        (
            "needs",
            r"commitment\s+" + _NUM + r"\s+(?:depends\s+on|needs|waits\s+(?:on|for)|comes\s+"
            r"after)\s+commitment\s+#?(?P<m>\d{1,5})(?:\s+first)?",
        ),
        (
            "unneeds",
            r"commitment\s+" + _NUM + r"\s+(?:no\s+longer\s+depends\s+on|doesn'?t\s+need|"
            r"does\s+not\s+need)\s+commitment\s+#?(?P<m>\d{1,5})",
        ),
        (
            "priority",
            r"(?:make\s+|set\s+|mark\s+)?commitment\s+" + _NUM + r"\s+(?:as\s+|to\s+)?"
            r"(?:is\s+)?(?P<p>high|low|normal)(?:\s+|-)priority",
        ),
        (
            "effort",
            r"commitment\s+" + _NUM + r"\s+(?:takes|will\s+take|needs|is)\s+(?:about\s+|"
            r"around\s+)?(?P<e>(?!commitment\b)[^\n]{3,40}?)(?:\s+of\s+work)?",
        ),
        ("due", r"commitment\s+" + _NUM + r"\s+is\s+(?:now\s+)?due\s+(?P<when>[^\n]{2,60}?)"),
        (
            "due",
            r"(?:move|change|push|set)\s+commitment\s+" + _NUM + r"(?:'s)?\s+(?:deadline\s+|"
            r"due\s+date\s+)?to\s+(?P<when>[^\n]{2,60}?)",
        ),
        (
            "remind",
            r"remind\s+me\s+(?:about|of)\s+commitment\s+" + _NUM + r"\s+(?P<when>[^\n]{2,60}?)",
        ),
    )
)


def _change(request: str, now: datetime) -> tuple[str, dict[str, Any]] | None:
    for operation, pattern in _CHANGES:
        match = pattern.match(request)
        if match is None:
            continue
        groups = match.groupdict()
        which = f"#{int(groups['n'])}" if groups.get("n") else _clean(groups.get("words") or "")
        if not which or _THING_STOP.fullmatch(which):
            continue
        params: dict[str, Any] = {"which": which, "operation": operation, "value": ""}
        if operation in ("needs", "unneeds"):
            params["value"] = f"#{int(groups['m'])}"
        elif operation == "watch":
            params["value"] = f"#{int(groups['draft'])}"
        elif operation == "priority":
            params["value"] = groups["p"].lower()
        elif operation == "effort":
            minutes = effort_of(groups["e"])
            if minutes is None:
                continue  # "commitment 3 is blocked": not an effort
            params["value"] = str(minutes)
        elif operation in ("due", "remind"):
            iso, note = _due(groups["when"], now)
            params["value"], params["note"] = iso, note
        elif operation in ("waiting", "not_waiting"):
            params["value"] = _clean(groups.get("who") or "")
        return "commitments.update", params
    return None


# ------------------------------------------------------------------ seeing, planning, booking
_LIST = re.compile(
    _ASK
    + r"(?:(?:what|which|show|list|tell\s+me|give\s+me)\b[^\n?]{0,40}?\b(?:my|i)\b[^\n?]{0,30}?"
    r"\b(?P<what>commitment\s+candidates?|commitments?|deadlines?|deliverables?)\b[^\n?]{0,40}"
    r"|(?:show|list)\s+(?:the\s+|my\s+)?(?P<what2>commitments|commitment\s+candidates|"
    r"deadlines)(?:\s+(?:for\s+)?(?:this\s+week|today))?"
    r"|what\s+am\s+i\s+(?P<waiting>waiting)\s+(?:on|for)"
    r"|what(?:'s|\s+is|\s+are)\s+(?P<blocked>blocked)(?:\s+(?:in\s+)?my\s+(?:work|commitments))?)"
    r"\s*[?.!]*\s*$",
    re.I | re.DOTALL,
)
_PLAN = re.compile(
    _ASK + r"(?:(?P<scope>plan|schedule|organi[sz]e)\s+my\s+(?P<span>day|week|work|time|"
    r"commitments|deadlines)(?:\s+(?:for\s+)?(?:today|tomorrow|this\s+week|next\s+week))?"
    r"|(?:when\s+(?:should|can|could)\s+i\s+work\s+on|suggest\s+(?:work\s+)?(?:blocks|time)\s+"
    r"for|plan\s+time\s+for)\s+(?:commitment\s+" + _NUM + r"|my\s+commitments|(?:the\s+)?"
    r"(?P<words>[^\n?]{2,80}?))"
    r"|can\s+i\s+(?:still\s+)?(?:finish|make|meet|get\s+done|deliver)\s+(?:commitment\s+#?"
    r"(?P<n2>\d{1,5})|(?:the\s+)?(?P<w2>[^\n?]{2,80}?))\s+(?:in\s+time|on\s+time|by\s+its\s+"
    r"deadline|before\s+it'?s\s+due)"
    r"|what\s+should\s+i\s+work\s+on(?:\s+(?:today|now|next|this\s+week))?"
    r"|(?:check|reschedule)\s+my\s+(?:work\s+)?blocks"
    r"|(?:are\s+there\s+(?:any\s+)?)?conflicts?\s+(?:with|in)\s+my\s+(?:work\s+)?blocks)"
    r"\s*[?.!]*\s*$",
    re.I | re.DOTALL,
)
_BOOK = re.compile(
    _ASK + r"(?:book|schedule|put|add)\s+(?P<all>all\s+)?(?:of\s+)?(?:the\s+|those\s+|these\s+)?"
    r"(?:suggested\s+|proposed\s+|planned\s+)?(?:work\s+)?(?:blocks?|slots?|proposals?|moves?)"
    r"(?P<nums>\s*#?\d{1,3}(?:\s*(?:,|and|&)\s*#?\d{1,3})*)?(?:\s+(?:in|on|into|to)\s+my\s+"
    r"calendar)?\s*[.!]*\s*$"
    r"|" + _ASK + r"(?:apply|accept)\s+(?:the\s+)?(?:plan|proposals?|suggestions?|rescheduling)"
    r"(?P<nums2>\s*#?\d{1,3}(?:\s*(?:,|and|&)\s*#?\d{1,3})*)?\s*[.!]*\s*$",
    re.I,
)
_CAPTURE = re.compile(
    _ASK + r"(?:(?:turn|make|save|keep|add|capture|record)\s+(?:the\s+|those\s+|my\s+)?"
    r"(?:action\s+items|promises|asks)\s+(?:from\s+(?:my\s+)?(?:mail|email|inbox|the\s+triage)\s+)?"
    r"(?:into|as)\s+(?:commitment\s+)?candidates"
    r"|(?:capture|find|extract)\s+(?:the\s+|my\s+)?(?:commitments|promises)\s+(?:in|from)\s+"
    r"(?:my\s+)?(?:mail|email|inbox))\s*[.!]*\s*$",
    re.I,
)
_DECIDE = re.compile(
    _ASK + r"(?P<verb>accept|reject|decline|dismiss)\s+(?:commitment\s+)?candidate\s+#?"
    r"(?P<n>\d{1,5})\s*[.!]*\s*$",
    re.I,
)
_SNOOZE = re.compile(
    _ASK + r"snooze\s+(?:reminder\s+#?(?P<n>\d{1,5})|the\s+(?P<words>[^\n]{2,60}?)\s+reminder|"
    r"(?:that|this|the|my)\s+reminder|it)\s+(?:for\s+(?P<span>[^\n]{2,30}?)|until\s+(?P<until>"
    r"[^\n]{2,40}?)|(?P<bare>(?:\d+|an?|one|two|five|ten|fifteen|twenty|thirty)\s+(?:minutes?|"
    r"mins?|hours?)))\s*[.!]*\s*$",
    re.I,
)


def _numbers(text: str | None) -> str:
    found = re.findall(r"\d{1,3}", text or "")
    return ",".join(str(int(n)) for n in found) if found else ""


def parse(request: str, now: datetime | None = None) -> tuple[str, dict[str, Any]] | None:
    """The commitment capability the words ask for and its parameters; None for any other.

    Every commitment spec's needs check asks this for one request (eight times): the answer
    is kept for the same words and the same minute, and a copy handed out each time."""
    if not _KEYWORDS.search(request) and not re.search(r"\bremind\b|\bsnooze\b", request, re.I):
        return None
    from vesper.memory import reminders

    now = now or reminders._clock()  # noqa: SLF001 - one clock for every time rule
    found = _parsed(request.strip(), now.replace(second=0, microsecond=0))
    if found is None:
        return None
    capability, params = found
    return capability, {k: (list(v) if isinstance(v, list) else v) for k, v in params.items()}


@functools.lru_cache(maxsize=64)
def _parsed(request: str, now: datetime) -> tuple[str, dict[str, Any]] | None:
    if (match := _SNOOZE.match(request)) is not None:
        groups = match.groupdict()
        which = f"#{int(groups['n'])}" if groups["n"] else _clean(groups["words"] or "")
        span = groups["span"] or groups["bare"]
        reading = read_due(f"in {span}" if span else groups["until"] or "", now)
        return "reminders.snooze", {
            "which": which, "until": reading.due.iso() if reading.due and reading.due.has_time
            else "", "note": "; ".join(reading.notes),
        }  # fmt: skip
    if (match := _DECIDE.match(request)) is not None:
        accept = match.group("verb").lower() == "accept"
        return "commitments.decide", {"number": int(match.group("n")), "accept": accept}
    if _CAPTURE.match(request):
        return "commitments.capture", {"source": "mail"}
    if (match := _BOOK.match(request)) is not None:
        nums = _numbers(match.group("nums") or match.group("nums2"))
        return "commitments.book", {"proposals": nums or "all"}
    if (match := _LIST.match(request)) is not None:
        groups = match.groupdict()
        what = (groups.get("what") or groups.get("what2") or "").lower()
        which = ("waiting" if groups.get("waiting") else "blocked" if groups.get("blocked")
                 else "candidates" if "candidate" in what else "open")  # fmt: skip
        return "commitments.list", {"which": which}
    if (match := _PLAN.match(request)) is not None:
        groups = match.groupdict()
        number = groups.get("n") or groups.get("n2")
        words = groups.get("words") or groups.get("w2") or ""
        if words and _THING_STOP.match(words):
            return None
        span = (groups.get("span") or "").lower()
        scope = "day" if span == "day" else "week"
        return "commitments.plan", {"which": f"#{int(number)}" if number else _clean(words),
                                    "scope": scope}  # fmt: skip
    if (found := _change(request, now)) is not None:
        return found
    if _CALENDAR.search(request):
        return None  # a calendar is gcal.*'s
    if (match := _REMIND_REPEAT.match(request)) is not None:
        from vesper.core import recurrence

        groups = match.groupdict()
        lead = groups.get("lead") or groups.get("lead2") or ""
        pre = f"{groups['pre']}reminder" if groups.get("thing2") else ""  # "a daily reminder"
        thing = groups.get("thing") or groups.get("thing2") or ""
        if recurrence.rule_span(f"{pre} {lead} {thing}", vague=False) is None:
            return None  # a one-off reminder: reminders.create's
        return _create(thing, "", f"{pre} {lead}", now, recurring=True, remind=True)
    if (match := _DUE_FORM.match(request)) is not None:
        return _create(match.group("thing"), match.group("when"), match.group("rest") or "", now)
    for pattern in (_ADD_FORM, _LABEL_FORM):
        match = pattern.match(request)
        if match is not None:
            thing, when, rest = _split_body(match.group("body"))
            return _create(thing, when, rest, now, recurring=bool(match.group("recurring")))
    return None


def capability(request: str) -> str | None:
    found = parse(request)
    return found[0] if found else None
