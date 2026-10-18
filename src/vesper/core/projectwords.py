"""Projects' words, by rule (2026-10-17, feature 7 of documents/engineer-features.md).

- **Switching**: "switch to the atlas project", "work on project atlas", "set my current project to
  atlas", "start a project called atlas in D:\\code\\atlas" (the folder is read by the path rule).
  The whole request must be the switch: "I'm working on the atlas project and need help with X"
  switches nothing.
- **Logging a decision**, only when asked in so many words: "log a decision: we use bge-small",
  "record a decision for atlas: ...", "decision: keep the floor at 0.76". "We decided to take the
  day off" is never logged.
- **The decisions**: "list the project's decisions", "show the decisions for atlas", "project
  decisions about embeddings", "what decisions did we log". "What did I decide about X" stays the
  owner's files' (Phase 5), and "what decisions should I make about my career" is nobody's here.
- **A standup**: "give me a standup", "standup for atlas", "project status", "what did I do on
  this project yesterday". "Stand up straight" and "a standup comedy show" are not.
- **Which project**: "which project am I on", "what is my current project", "list my projects";
  never "my github projects", which are repositories.

Every form says "project", "decision(s)" or "standup": "switch to excel" and "what's the status of
my order" are none of these.
"""

import re

MAX_NAME_CHARS = 40
MAX_NAME_WORDS = 4
_NAME = r"(?P<name>[\w][\w .-]{0,60}?)"
_FOLDER = r"(?:\s+(?:in|at|under)\s+(?:\"[A-Za-z]:[\\/][^\"]+\"|[A-Za-z]:[\\/]\S+))?"
_END = r"\s*[.!?]*\s*$"
_SWITCH = (
    re.compile(
        rf"^\s*(?:switch|change|move)\s+(?:over\s+)?(?:to|into)\s+(?:the\s+|my\s+)?{_NAME}"
        rf"\s+project{_FOLDER}{_END}",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        rf"^\s*(?:switch|change)\s+(?:to\s+)?(?:the\s+|my\s+)?projects?\s+(?:to\s+)?{_NAME}"
        rf"{_FOLDER}{_END}",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        rf"^\s*(?:let'?s\s+|i'?m\s+going\s+to\s+|i\s+will\s+|i'?ll\s+|i'?m\s+(?:now\s+)?)?"
        rf"(?:work|working)\s+on\s+(?:the\s+|my\s+)?{_NAME}\s+project{_FOLDER}{_END}",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        rf"^\s*(?:let'?s\s+)?work\s+on\s+(?:the\s+)?project\s+{_NAME}{_FOLDER}{_END}", re.IGNORECASE
    ),  # fmt: skip
    re.compile(
        rf"^\s*(?:set|make)\s+(?:the\s+|my\s+)?(?:current\s+|active\s+)?project\s+(?:to\s+)?"
        rf"{_NAME}{_FOLDER}{_END}",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        rf"^\s*(?:start|create|make|begin|set\s+up|add)\s+(?:a\s+)?(?:new\s+)?project\s+"
        rf"(?:called|named)\s+{_NAME}{_FOLDER}{_END}",
        re.IGNORECASE,
    ),  # fmt: skip
)
_NOT_NAMES = frozenset({
    "this", "that", "my", "a", "the", "new", "current", "active", "same", "other", "next", "it",
    "another", "your", "our", "different", "last", "previous", "first", "old",
})  # fmt: skip
_DECISION = (
    re.compile(
        r"^\s*(?:please\s+)?(?:log|record|note|save|add|write\s+down|keep)\s+(?:a\s+|the\s+"
        r"|this\s+|one\s+)?(?:new\s+)?decision(?:\s+(?:for|on|in|to)\s+(?:the\s+)?"
        r"(?P<project>[\w][\w .-]{0,40}?)(?:\s+project)?)?\s*(?::|-|,|\s+that\b)\s*"
        r"(?P<text>\S.*?)\s*$",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        r"^\s*decision(?:\s+(?:for|on)\s+(?:the\s+)?(?P<project>[\w][\w .-]{0,40}?)"
        r"(?:\s+project)?)?\s*:\s*(?P<text>\S.*?)\s*$",
        re.IGNORECASE,
    ),  # fmt: skip
)
# Decisions asked for as a list kept: the word "project" or "logged", or a listing verb with the
# decisions "for <a name>". Never "what decisions should I make", a question to think about.
_DECISIONS = (
    re.compile(
        r"\b(?:project|decision)\s+(?:decisions|log)\b|\bdecisions\s+(?:log|list)\b", re.IGNORECASE
    ),  # fmt: skip
    re.compile(
        r"\bdecisions\b.{0,40}?\b(?:logged|recorded|noted|log)\b|\b(?:logged|recorded)\s+"
        r"decisions\b",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        r"\b(?:the|my|our|this)\s+project'?s?\s+decisions\b|\bdecisions\s+(?:for|on|of|in)"
        r"\s+(?:the\s+|my\s+|this\s+)?(?:[\w-]+\s+)?project\b",
        re.IGNORECASE,
    ),  # fmt: skip
    # "show the decisions for atlas": a bare name ending the request ("for the election" is not)
    re.compile(
        r"\b(?:list|show|read|give|tell)\b.{0,20}?\bdecisions\s+(?:for|on)\s+"
        r"(?!(?:the|a|an|my|this|that|our)\b)[\w][\w.-]{0,30}(?:\s+[\w][\w.-]{0,30}){0,2}"
        r"\s*[.!?]*$",
        re.IGNORECASE,
    ),  # fmt: skip
)
_STANDUP = (
    re.compile(
        r"\bstand-?up\b(?!\s+(?:comed\w*|comic\w*|desks?|paddl\w*|shows?|sets?|specials?"
        r"|routines?|acts?|clubs?|nights?))",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        r"\bproject\s+(?:status|update|summary|recap)\b|\b(?:status|update|summary|recap)"
        r"\s+(?:of|on|for)\s+(?:the\s+|my\s+|this\s+)?(?:[\w-]+\s+)?project\b",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        r"\bwhat\s+(?:did|have)\s+i\s+(?:do|done|get\s+done|gotten\s+done|work(?:ed)?\s+"
        r"on|ship(?:ped)?)\s+on\s+(?:the\s+|this\s+|my\s+)?(?:[\w-]+\s+)?project\b",
        re.IGNORECASE,
    ),  # fmt: skip
)
# Which project is active, and which are kept: "which project am I on", "what is my current
# project", "list my projects" (never "my github projects": those are repositories).
_CURRENT = (
    re.compile(
        r"\b(?:which|what)\s+project\s+(?:am\s+i|are\s+we)\s+(?:on|in|working\s+on|doing)\b",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        r"\b(?:what'?s|what\s+is|which\s+is|tell\s+me|say)\s+(?:my|the|our)\s+(?:current|"
        r"active)\s+project\b",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        r"^\s*(?:list|show|what\s+are|which\s+are|tell\s+me)\s+(?:all\s+)?(?:of\s+)?(?:my|"
        r"the|our)\s+(?:vesper\s+)?projects\s*[?.!]*$",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        r"\b(?:what|which)\s+projects\s+(?:do\s+i\s+have|have\s+i\s+(?:got|started)|are\s+"
        r"there)\s*(?:in\s+vesper|so\s+far)?\s*[?.!]*$",
        re.IGNORECASE,
    ),  # fmt: skip
)
_NOT_CURRENT = re.compile(r"\b(?:github|git\s*hub|repos?|repositor(?:y|ies)|kaggle|hugging\s*face)"
                          r"\b", re.IGNORECASE)  # fmt: skip
# A question about standups is not a request for one: "what is a standup meeting", "how do I run
# a good standup", "tips for a standup".
_STANDUP_QUESTION = re.compile(
    r"^\s*(?:what\s+(?:is|are)\s+(?:a\s+|the\s+)?stand-?ups?\b|what'?s\s+a\s+stand-?up\b|how\s+"
    r"(?:do|does|can|should|to|long)\b|why\b|tips?\b|should\s+(?:i|we)\b|is\s+(?:a\s+|the\s+)?"
    r"stand-?up\b|when\s+(?:is|should)\b)", re.IGNORECASE)  # fmt: skip
# A project named for a question is read word by word: up to three words before "project" ("the
# web app project"), after it ("project atlas decisions"), or after "decisions/standup for"
# ("standup for the web app"), stopping at an article, a preposition or a word of the question.
_WORD = re.compile(r"[\w][\w.'-]*")
_REF_AFTER = frozenset({"decisions", "decision", "standup", "stand-up"})
_REF_STOP = _NOT_NAMES | frozenset({
    "for", "on", "in", "of", "about", "regarding", "concerning", "since", "from", "to", "with",
    "at", "by", "and", "or", "but", "an", "is", "was", "are", "did", "do", "so", "far", "please",
    "status", "update", "updates", "summary", "recap", "decisions", "decision", "log", "standup",
    "stand-up", "project", "projects", "yesterday", "today", "tonight", "tomorrow", "now",
    "week", "i", "we", "me", "us", "what", "give", "show", "list", "files", "folder",
})  # fmt: skip
# "about/regarding/concerning X", with a trailing "for <name>" left to the project
_ABOUT = re.compile(r"\b(?:about|regarding|concerning)\s+(?P<about>[\w].{0,60}?)(?:\s+for\s+"
                    r"(?:the\s+|my\s+)?[\w][\w .-]{0,40}?)?\s*[.!?]*$", re.IGNORECASE)  # fmt: skip


def _name(raw: str) -> str | None:
    name = " ".join(raw.split()).strip(" .,;:!?\"'")
    if not name or name.casefold() in _NOT_NAMES:
        return None
    if len(name) > MAX_NAME_CHARS or len(name.split()) > MAX_NAME_WORDS:
        return None
    return name


def switch(text: str) -> str | None:
    """The project to work on now, as named; None when the words do not ask to switch."""
    for pattern in _SWITCH:
        found = pattern.match(text)
        if found is not None:
            return _name(found.group("name"))
    return None


def decision(text: str) -> tuple[str, str | None] | None:
    """(the decision's words, the project named or None) when the words ask to log one."""
    for pattern in _DECISION:
        found = pattern.match(text)
        if found is not None:
            words = " ".join(found.group("text").split())
            project = _name(found.group("project")) if found.group("project") else None
            return (words, project) if words else None
    return None


def decisions_asked(text: str) -> str | None:
    """The words that ask for the decisions kept, or None (logging one is not asking for them)."""
    if decision(text) is not None:
        return None
    for pattern in _DECISIONS:
        found = pattern.search(text)
        if found is not None:
            return found.group(0).strip()
    return None


def current_asked(text: str) -> str | None:
    """The words that ask which project is active, or for the projects kept; never GitHub's."""
    if _NOT_CURRENT.search(text):
        return None
    for pattern in _CURRENT:
        found = pattern.search(text)
        if found is not None:
            return found.group(0).strip()
    return None


def standup_asked(text: str) -> str | None:
    if _STANDUP_QUESTION.match(text):
        return None
    for pattern in _STANDUP:
        found = pattern.search(text)
        if found is not None:
            return found.group(0).strip()
    return None


def _run(tokens: list[str], start: int, step: int) -> str | None:
    """Up to three words from ``start`` going ``step``, stopping at a word of the question."""
    taken: list[str] = []
    at = start
    while 0 <= at < len(tokens) and len(taken) < 3 and tokens[at].casefold() not in _REF_STOP:
        taken.append(tokens[at])
        at += step
    if step < 0:
        taken.reverse()
    return _name(" ".join(taken)) if taken else None


def project_ref(text: str) -> str | None:
    """A project named for a question ("for the atlas project", "project atlas", "standup for the
    web app"); None means the active one. "this/my/current project" is the active one."""
    tokens = _WORD.findall(text)
    lower = [t.casefold() for t in tokens]
    for at, word in enumerate(lower):
        if word == "project":
            found = _run(tokens, at - 1, -1) or _run(tokens, at + 1, 1)
            if found is not None:
                return found
    for at, word in enumerate(lower[:-1]):
        if word in _REF_AFTER and lower[at + 1] in ("for", "on", "of"):
            after = at + 2 + (at + 2 < len(lower) and lower[at + 2] == "the")
            found = _run(tokens, after, 1)
            if found is not None:
                return found
    return None


def about(text: str) -> str | None:
    """What decisions should be about ("project decisions about embeddings"), or None (all)."""
    found = _ABOUT.search(text)
    if found is None:
        return None
    words = " ".join(found.group("about").split())
    if not words or words.casefold() in _NOT_NAMES or words.lower().endswith("project"):
        return None
    return words


# "What did we decide about the embedder?" (the whole request): answered from the decision log
# by rule when it holds a decision about it (core/orchestrator.py); otherwise the request goes
# on as before, to the owner's files (Phase 5). Never "what did you decide" (vesper's own), a
# pronoun ("about it") or a plan ("what did I decide to eat").
_DECIDED = (
    re.compile(
        r"^\s*what\s+(?:did|have|had)\s+(?:i|we)\s+(?:decide|decided|agree|agreed|settle|"
        r"settled)\s+(?:on|about|regarding|for|with)\s+(?P<topic>.+?)\s*[?.!]*$",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        r"^\s*what\s+(?:was|is|were|are)\s+(?:our|my|the)\s+(?:final\s+)?decisions?\s+(?:on|"
        r"about|regarding|for)\s+(?P<topic>.+?)\s*[?.!]*$",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        r"^\s*(?:did|have)\s+(?:i|we)\s+(?:decide|decided)\s+(?:anything\s+)?(?:on|about)\s+"
        r"(?P<topic>.+?)\s*[?.!]*$",
        re.IGNORECASE,
    ),  # fmt: skip
)
_DECIDED_FOR = re.compile(
    r"^(?P<topic>.+?)\s+(?:for|on|in)\s+(?:(?:the\s+)?(?P<name>[\w][\w .-]{0,40}?)\s+project|"
    r"project\s+(?P<name2>[\w][\w.-]{0,30}))$", re.IGNORECASE)  # fmt: skip
_PRONOUNS = frozenset({
    "it", "that", "this", "them", "those", "these", "so", "anything", "something", "everything",
})  # fmt: skip


def decided_about(text: str) -> tuple[str, str | None] | None:
    """(what the decision is about, the project named or None) when the whole request asks what
    was decided about something; None otherwise."""
    for pattern in _DECIDED:
        found = pattern.match(text)
        if found is None:
            continue
        topic, project = " ".join(found.group("topic").split()), None
        scoped = _DECIDED_FOR.match(topic)
        if scoped is not None:
            topic = scoped.group("topic")
            project = _name(scoped.group("name") or scoped.group("name2") or "")
        topic = topic.strip(" ,;:")
        first = topic.split(" ", 1)[0].casefold() if topic else ""
        if not topic or topic.casefold() in _PRONOUNS or first in ("it", "that", "them"):
            return None
        return topic, project
    return None


# A file search scoped to a project (fs.search 1.1.0): "search my project for TODO", "find
# files named config in the atlas project". The active one for "my/this/the (current) project".
_SCOPE_ACTIVE = re.compile(
    r"\b(?:in|across|within|inside|through|search|searching|grep)\s+(?:the\s+|my\s+|this\s+|our\s+)"
    r"(?:current\s+|active\s+)?project(?=\s*(?:$|[?.!,]|(?:for|and|to|with|about|that|where|"
    r"which)\b))", re.IGNORECASE)  # fmt: skip
_SCOPE_NAMED = (
    re.compile(
        r"\b(?:in|across|within|inside|through|search|searching|grep)\s+(?:the\s+|my\s+)?"
        r"(?P<name>[\w][\w.-]{0,30}(?:\s+[\w][\w.-]{0,30}){0,2}?)\s+project\b",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        r"\b(?:in|across|within|inside|through|search|searching|grep)\s+project\s+"
        r"(?P<name>[\w][\w.-]{0,30})\b",
        re.IGNORECASE,
    ),  # fmt: skip
)


def search_scope(text: str) -> str | None:
    """The project a file search is scoped to: its name, "" for the active one, or None when the
    words scope the search to no project."""
    if _SCOPE_ACTIVE.search(text):
        return ""
    for pattern in _SCOPE_NAMED:
        for found in pattern.finditer(text):
            name = _name(found.group("name"))
            if name is not None and not any(w.casefold() in _REF_STOP for w in name.split()):
                return name
    return None
