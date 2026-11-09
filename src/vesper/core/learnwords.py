"""Reading a learning request, by rules (W16, documents/learning.md). No model, no disk.

``parse(text)`` is ``(capability id, values)`` or None, for exactly one of:

- ``learn.goal``: "I want to learn linear algebra", "start learning python at intermediate
  level, 3 hours a week", "set a learning goal: telugu, 30 minutes a day";
- ``learn.practice``: "quiz me on X", "give me 3 python exercises", "next question",
  "practice telugu";
- ``learn.answer``: "answer: 3/4", "answer 12: ...", "my answer is ...", code after
  "answer:" and a blank line; "check attempt 7 again" re-checks one left unchecked;
- ``learn.progress`` / ``learn.history``: "how am I doing in python", "show my learning
  history";
- ``learn.correct``: "attempt 5 was right because ...", "mark attempt 9 as wrong";
- ``learn.adjust``: "accept learning change 2", "decline learning change 4";
- ``learn.plan`` / ``learn.schedule``: "make a study plan for python", "schedule my python
  practice every monday and thursday at 7pm";
- ``learn.explain``: "explain X from my learning materials", "teach me X for my Y study";
- ``learn.add_library``: "use my library for my linear algebra learning" (P12);
- ``learn.add_material`` / ``learn.add_paper``: "use <folder> for my X learning", "add arXiv
  1706.03762 to my transformers learning".

Each form needs its own words: "machine learning", "the learning rate", "practice makes
perfect", "the answer is no" and an answer to an email are nobody's here. A topic must be one
the words say is studied: a subject vesper knows by name, or the word learning/study/practice.
"""

import re
from typing import Any

_LEVEL = r"(?P<level>beginner|intermediate|advanced)"
# The level said: "at/as (a) X (level)" or "X level" first; a bare X only after a comma or at the
# end ("python, intermediate"), so a level word inside the topic stays the topic's.
_LEVEL_FORMS = (
    re.compile(rf"(?:,\s*|\s+)(?:at|as)\s+(?:an?\s+)?{_LEVEL}(?:\s+level)?\b(?:\s*,)?", re.I),
    re.compile(rf"(?:,\s*|\s+){_LEVEL}\s+level\b(?:\s*,)?", re.I),
    re.compile(
        rf"(?:,\s*|\s+(?=(?:beginner|intermediate|advanced)\s*$)){_LEVEL}\b(?:\s*,)?", re.I
    ),  # fmt: skip
)
_TIME = re.compile(
    r"(?:,\s*|\s+)(?:for\s+)?(?P<n>\d+(?:\.\d+)?|an?|one|two|three|four|five|six)\s*"
    r"(?P<unit>hours?|hrs?|h|minutes?|mins?)\s+(?:a|per|each|every)\s+(?P<per>week|day)\b"
    r"(?:\s*,)?",
    re.I,
)
_CHECK_IN = re.compile(
    r"(?:,\s*|\s+)check\s+in\s+every\s+(?:(?P<n>\d{1,2}|two|three|four|six)\s+)?weeks?\b"
    r"(?:\s*,)?",
    re.I,
)
_WORD_NUMBER = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
                "another": 1, "some": 3}  # fmt: skip
DEFAULT_MINUTES = 120

_GOAL = re.compile(
    r"^(?:i(?:\s+(?:really\s+)?(?:want|would\s+like|wish|plan|mean)|['’]d\s+like)\s+to\s+"
    r"(?:learn|study|get\s+better\s+at)|(?:start|begin)\s+(?:learning|studying)|"
    r"(?:set|add|make)\s+(?:up\s+)?(?:a\s+|me\s+a\s+)?(?:new\s+)?learning\s+goal\s*(?:for|:)?|"
    r"new\s+learning\s+goal\s*:?|help\s+me\s+learn)\s+(?P<rest>.+?)\s*[.!]?$",
    re.I,
)
_NOT_A_TOPIC = re.compile(r"^(?:more\s+about|about\s+(?:this|that|it)|this|that|it|these|those"
                          r"|what|why|from|nothing)\b", re.I)  # fmt: skip

# What a studied subject is called (the topic of a practice or progress request must be one,
# or the words must say learning, study or practice).
_SUBJECT = re.compile(
    r"\b(?:math(?:s|ematics)?|linear\s+algebra|algebra|matri(?:x|ces)|vectors?|calculus|"
    r"derivatives?|probability|statistics|stats|eigen\w*|python|coding|code|programming|dsa|"
    r"data\s+structures?|algorithms?|leetcode|telugu|tamil|hindi|kannada|spanish|french|"
    r"german|japanese|vocabulary|machine\s+learning|ml|deep\s+learning|llms?|nlp|"
    r"transformers?|attention|neural\s+networks?|fine-?tuning|reinforcement\s+learning|"
    r"optimi[sz]ation|concepts?|learning|study|studies|practice|course)\b",
    re.I,
)

_PRACTICE = (
    re.compile(r"^(?:quiz|test|drill)\s+me(?:\s+(?:again|now))?(?:\s+(?:on|in|about|with)\s+"
               r"(?P<topic>.+?))?(?:\s+(?:again|now))?\s*[.!?]?$", re.I),
    re.compile(r"^(?:give\s+me|i\s+(?:want|need)|send\s+me|ask\s+me|set\s+me|can\s+i\s+(?:have|"
               r"get))\s+(?:(?P<n>\d{1,2}|one|two|three|four|five|another|an?|some)\s+)?"
               r"(?:more\s+)?(?:(?P<pre>[\w+#.\- ]{2,40}?)\s+)?(?P<kind>practice\s+(?:questions?|"
               r"problems?)|quiz(?:zes)?|quiz\s+questions?|exercises?|drills?|questions?|"
               r"problems?)(?:\s+(?:on|in|about|for|from|to\s+practi[cs]e)\s+(?P<topic>.+?))?"
               r"\s*[.!?]?$", re.I),
    re.compile(r"^(?:the\s+)?(?:next|another|one\s+more)\s+(?:practice\s+)?(?:question|exercise|"
               r"problem)\s*[.!?]?$", re.I),
    re.compile(r"^(?:let'?s\s+)?practi[cs]e\s+(?:my\s+|some\s+)?(?P<topic>.+?)(?:\s+(?:now|"
               r"today|again))?\s*[.!?]?$", re.I),
)  # fmt: skip

_ANSWER = re.compile(
    r"^(?:answer|my\s+answer)(?:\s+(?:to|for)\s+(?:question|exercise|item|problem)\s+"
    r"(?P<id>\d{1,7}))?(?:\s+(?P<id2>\d{1,7}))?\s*(?:\s+is\b|:|=|-)\s*(?P<given>.+)$",
    re.I | re.S,
)
_RECHECK = re.compile(r"^(?:check|mark|recheck)\s+attempt\s+(?P<a>\d{1,7})\s+again\s*[.!]?$",
                      re.I)  # fmt: skip

_ABOUT = r"(?:\s+(?:in|on|with|at|for)\s+(?P<topic>.+?))?\s*[.!?]?$"
_PROGRESS = (
    re.compile(r"^(?:how\s+am\s+i\s+doing|how\s+is\s+my\s+progress|how\s+far\s+have\s+i\s+got|"
               r"what(?:'s|\s+is)\s+my\s+progress|show\s+(?:me\s+)?my\s+progress)\s+"
               r"(?:in|on|with|at|for)\s+(?P<topic>.+?)\s*[.!?]?$", re.I),
    re.compile(r"^(?:show\s+(?:me\s+)?|what(?:'s|\s+is)\s+|how\s+is\s+)?my\s+(?:learning|study|"
               rf"practice)\s+progress{_ABOUT}", re.I),
)  # fmt: skip
_HISTORY = re.compile(
    r"^(?:show|list|what\s+(?:is|are))\s+(?:me\s+)?my\s+(?:learning|practice|study|quiz)\s+"
    rf"(?:history|attempts|answers){_ABOUT}",
    re.I,
)
_CORRECT = re.compile(
    r"^(?:mark\s+)?attempt\s+(?P<a>\d{1,7})\s+(?:was|is|as)\s+(?:actually\s+)?(?P<v>right|"
    r"correct|wrong|incorrect|partly\s+right|partially\s+right|half\s+right)"
    r"(?:\s*(?:because|since|:|,|-)\s*(?P<why>.+?))?\s*[.!]?$",
    re.I,
)
_ADJUST = re.compile(r"^(?P<d>accept|approve|decline|reject)\s+(?:the\s+)?learning\s+change\s+"
                     r"(?:number\s+)?(?P<n>\d{1,7})\s*[.!]?$", re.I)  # fmt: skip
_PLAN = (
    re.compile(r"^(?:make|draw\s+up|give|create|write|suggest)\s+(?:me\s+)?an?\s+(?:study|"
               r"learning|practice)\s+plan\s+(?:for|on|in)\s+(?P<topic>.+?)\s*[.!?]?$", re.I),
    re.compile(r"^plan\s+my\s+(?P<topic>.+?)\s+(?:practice|study|studies|learning)\s*[.!?]?$",
               re.I),
)  # fmt: skip
_SCHEDULE = re.compile(
    r"^(?:schedule|put|book)\s+my\s+(?P<topic>.+?)\s+(?:practice|study|studying|learning)\s+"
    r"(?:sessions?\s+)?(?:for\s+)?(?P<rule>(?:every|each|on|daily)\b.+?)\s*[.!]?$",
    re.I,
)
_EXPLAIN = (
    re.compile(r"^(?:explain|teach\s+me(?:\s+about)?|help\s+me\s+understand)\s+(?P<q>.+?)\s+"
               r"(?:from|using|with|based\s+on)\s+my\s+(?:learning\s+|study\s+)?(?:materials|"
               r"notes|sources|papers|files)(?:\s+(?:for|on|in)\s+(?P<topic>.+?))?\s*[.!?]?$",
               re.I),
    re.compile(r"^(?:explain|teach\s+me(?:\s+about)?|help\s+me\s+understand)\s+(?P<q>.+?)\s+"
               r"for\s+my\s+(?P<topic>.+?)\s+(?:learning|study|studies|course|practice)"
               r"\s*[.!?]?$", re.I),
)  # fmt: skip
_ADD = re.compile(
    r"^(?:add|use|include)\s+(?P<what>.+?)\s+(?:to|for|in)\s+my\s+(?P<topic>.+?)\s+"
    r"(?:learning|study|studies|course)(?:\s+materials)?\s*[.!]?$",
    re.I,
)
_PAPER = re.compile(r"(?:arxiv[:\s]*)?\b\d{4}\.\d{4,5}(?:v\d+)?\b|arxiv\.org/|\.pdf\b|^https?://",
                    re.I)  # fmt: skip
_PATH = re.compile(r"^(?:[a-z]:[\\/]|\\\\|/)", re.I)


def _topic(text: str | None) -> str:
    words = (text or "").strip(" .!?,:;\"'")
    words = re.sub(r"^(?:my|the|some|more)\s+", "", words, flags=re.I)
    words = re.sub(r"(?<!machine)(?<!deep)(?<!reinforcement)\s+(?:learning|studies|study|course|"
                   r"practice|materials|goal)$", "", words,
                   flags=re.I)  # fmt: skip
    return " ".join(words.split())


def _studied(topic: str) -> bool:
    return bool(_SUBJECT.search(topic))


def _count(word: str | None) -> int:
    if not word:
        return 1
    word = word.lower()
    return max(1, min(5, int(word) if word.isdigit() else _WORD_NUMBER.get(word, 1)))


def _goal(rest: str) -> dict[str, Any] | None:
    values: dict[str, Any] = {"level": "beginner", "minutes_week": DEFAULT_MINUTES,
                              "checkpoint_weeks": 2}  # fmt: skip
    level = next((found for form in _LEVEL_FORMS if (found := form.search(rest))), None)
    if level:
        values["level"] = level.group("level").lower()
        rest = rest[: level.start()] + rest[level.end() :]
    time_said = _TIME.search(rest)
    if time_said:
        raw = time_said.group("n").lower()
        amount = float(raw) if raw[0].isdigit() else _WORD_NUMBER.get(raw, 1)
        minutes = amount * (60 if time_said.group("unit").lower().startswith("h") else 1)
        if time_said.group("per").lower() == "day":
            minutes *= 7
        values["minutes_week"] = max(10, min(7 * 24 * 60, round(minutes)))
        rest = rest[: time_said.start()] + rest[time_said.end() :]
    check_in = _CHECK_IN.search(rest)
    if check_in:
        raw = (check_in.group("n") or "1").lower()
        values["checkpoint_weeks"] = int(raw) if raw.isdigit() else _WORD_NUMBER.get(raw, 2)
        rest = rest[: check_in.start()] + rest[check_in.end() :]
    topic = _topic(re.sub(r"^\s*:\s*", "", rest))
    if not topic or len(topic) > 80 or _NOT_A_TOPIC.match(topic):
        return None
    values["topic"] = topic
    return values


def parse(text: str) -> tuple[str, dict[str, Any]] | None:
    said = " ".join(text.split()) if "\n" not in text else text.strip()
    flat = " ".join(said.split())

    found = _ANSWER.match(said)
    if found and found.group("given").strip():
        item = found.group("id") or found.group("id2") or 0
        return "learn.answer", {"given": found.group("given").strip(), "item": int(item),
                                "attempt": 0}  # fmt: skip
    found = _RECHECK.match(flat)
    if found:
        return "learn.answer", {"given": "", "item": 0, "attempt": int(found.group("a"))}
    found = _CORRECT.match(flat)
    if found:
        word = found.group("v").lower()
        verdict = ("incorrect" if word in ("wrong", "incorrect")
                   else "partial" if " " in word else "correct")  # fmt: skip
        return "learn.correct", {"attempt": int(found.group("a")), "verdict": verdict,
                                 "why": (found.group("why") or "").strip()}  # fmt: skip
    found = _ADJUST.match(flat)
    if found:
        return "learn.adjust", {
            "change": int(found.group("n")),
            "accept": found.group("d").lower() in ("accept", "approve"),
        }
    found = _SCHEDULE.match(flat)
    if found and _studied(found.group("topic")):
        return "learn.schedule", {"topic": _topic(found.group("topic")),
                                  "rule": found.group("rule").strip()}  # fmt: skip
    for pattern in _PLAN:
        found = pattern.match(flat)
        if found:
            return "learn.plan", {"topic": _topic(found.group("topic"))}
    for pattern in _EXPLAIN:
        found = pattern.match(flat)
        if found:
            return "learn.explain", {"question": found.group("q").strip(),
                                     "topic": _topic(found.group("topic"))}  # fmt: skip
    found = _ADD.match(flat)
    if found:
        what = found.group("what").strip().strip("\"'")
        topic = _topic(found.group("topic"))
        if what.lower() in ("my library", "the library"):
            return "learn.add_library", {"topic": topic}
        if _PAPER.search(what):
            return "learn.add_paper", {"topic": topic}
        if _PATH.match(what):
            return "learn.add_material", {"topic": topic}
    found = _HISTORY.match(flat)
    if found:
        return "learn.history", {"topic": _topic(found.group("topic"))}
    for pattern in _PROGRESS:
        found = pattern.match(flat)
        if found:
            topic = _topic(found.group("topic"))
            if pattern is _PROGRESS[0] and not _studied(topic):
                return None  # "show my progress on the report" is not learning
            return "learn.progress", {"topic": topic}
    found = _GOAL.match(flat)
    if found:
        values = _goal(found.group("rest"))
        if values is not None:
            return "learn.goal", values
        return None
    return _practice(flat)


def _practice(flat: str) -> tuple[str, dict[str, Any]] | None:
    quiz, ask, next_one, bare = _PRACTICE
    found = quiz.match(flat)
    if found:
        return "learn.practice", {"topic": _topic(found.group("topic")), "count": 1}
    found = ask.match(flat)
    if found:
        kind = found.group("kind").lower()
        topic = _topic(found.group("topic") or found.group("pre") or "")
        plain_questions = kind.startswith(("question", "problem"))
        if plain_questions and not (topic and _studied(topic)):
            return None  # "give me some questions about the trip" is not practice
        if topic.lower() in ("practice", "more", "new"):
            topic = ""
        return "learn.practice", {"topic": topic, "count": _count(found.group("n"))}
    if next_one.match(flat):
        return "learn.practice", {"topic": "", "count": 1}
    found = bare.match(flat)
    if found and _studied(found.group("topic")):
        return "learn.practice", {"topic": _topic(found.group("topic")), "count": 1}
    return None


def capability(text: str) -> str | None:
    found = parse(text)
    return found[0] if found else None
