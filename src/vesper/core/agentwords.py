"""Reading a request to hand coding work to a coding agent, by rules (2026-10-16, feature 3 of the
engineer features). No model, no disk: the resolver asks these within its budget.

- ``task``: the work, in the person's own words, when they name the agent: "have claude code fix
  issue 12 in D:\\code\\vesper" -> "fix issue 12"; "ask claude to add type hints to utils.py",
  "delegate the readme rewrite to claude code", "get the coding agent to write tests for the
  parser". The folder the work is in is read by the usual path rule (a folder written out), never
  guessed, and is not part of the task.
- ``result_asked``: "what did claude code change?", "show me the agent's changes", "is the coding
  agent done?".
- ``apply_asked``: "apply claude's changes", "use the agent's changes in my repo", "take the
  coding agent's work".

The agent is named or it is not this: "fix issue 12" alone is the person's own work.
"""

import re

_ASKING = r"^\s*(?:please\s+)?(?:(?:can|could|would|will)\s+you\s+)?(?:please\s+)?"
_AGENT = (
    r"(?:claude(?:\s+code)?|the\s+(?:coding\s+)?agent|a\s+(?:coding\s+)?agent|"
    r"(?:the\s+|a\s+)?coding\s+agent|codex)"
)
# A folder at the end ("in D:\code\vesper", "on C:/work/app") is the repository, not the task.
_IN_FOLDER = (
    r"(?:\s+(?:in|on|for|inside|within)\s+(?:the\s+)?(?:repo(?:sitory)?\s+|folder\s+|project\s+)?"
    r"(?:\"[A-Za-z]:[\\/][^\"]+\"|[A-Za-z]:[\\/]\S+))?"
)
_TASKS = (
    # "have claude code fix issue 12 in D:\code\vesper", "ask claude to add type hints ..."
    re.compile(
        _ASKING + r"(?:have|ask|get|let|tell|make)\s+" + _AGENT + r"\s+(?:to\s+)?"
        r"(?P<task>.+?)" + _IN_FOLDER + r"\s*[.!]?\s*$",
        re.IGNORECASE,
    ),  # fmt: skip
    # "delegate the readme rewrite to claude code (in D:\x)", "hand off X to the coding agent"
    re.compile(
        _ASKING
        + r"(?:delegate|hand(?:\s+off)?|give|pass|send)\s+(?P<task>.+?)\s+to\s+"
        + _AGENT
        + _IN_FOLDER
        + r"\s*[.!]?\s*$",
        re.IGNORECASE,
    ),  # fmt: skip
    # "use claude code to fix the parser in D:\x" (2026-10-17: it had reached nothing)
    re.compile(
        _ASKING + r"use\s+" + _AGENT + r"\s+to\s+(?P<task>.+?)" + _IN_FOLDER + r"\s*[.!]?\s*$",
        re.IGNORECASE,
    ),  # fmt: skip
)
_RESULT = re.compile(
    _ASKING + r"(?:what\s+(?:did|has)\s+" + _AGENT + r"\s+(?:change|changed|do|done|write|written)"
    r"|(?:show|give)\s+me\s+(?:the\s+)?(?:" + _AGENT + r"(?:'s)?|claude(?:\s+code)?'s)\s+"
    r"(?:changes|work|diff|result)"
    r"|is\s+" + _AGENT + r"\s+(?:done|finished)(?:\s+yet)?"
    r"|how(?:'s|\s+is)\s+" + _AGENT + r"\s+(?:doing|getting\s+on)"
    r")\b[^?]*\??\s*$",
    re.IGNORECASE,
)
_APPLY = re.compile(
    _ASKING
    + r"(?:apply|use|take|keep|accept|merge)\s+(?:the\s+)?(?:"
    + _AGENT
    + r"(?:'s)?|claude(?:\s+code)?'s)\s+(?:changes|work|diff|edits|result)"
    r"(?:\s+(?:to|in|into)\s+(?:my\s+)?(?:repo(?:sitory)?|project|code|folder))?\s*[.!]?\s*$",
    re.IGNORECASE,
)
MAX_TASK = 2000
# "Claude" alone may mean the model, not the coding agent: then the words must be about code.
_BARE_CLAUDE = re.compile(r"(?i)\bclaude\b(?!\s+code)")
_NAMED_AGENT = re.compile(r"(?i)\b(?:claude\s+code|coding\s+agent|codex|the\s+agent|an?\s+agent)\b")
_CODING = re.compile(
    r"(?i)\b(?:fix|bugs?|issues?|tests?|refactor\w*|implement\w*|functions?|class(?:es)?|"
    r"modules?|repo(?:sitory)?|code(?:base)?|type\s+hints?|lint\w*|compile\w*|build|"
    r"pull\s+request|pr|commit|migrat\w*|endpoint|api|cli|script|docstrings?|readme)\b"
    r"|\.(?:py|js|ts|tsx|jsx|rs|go|java|cs|cpp|c|h|rb|php|kt|swift|ipynb|toml|yaml|yml|md)\b"
    r"|[A-Za-z]:[\\/]"
)


def task(text: str) -> str | None:
    """The work to hand over, in the person's own words, or None when no agent is asked."""
    for pattern in _TASKS:
        found = pattern.match(text)
        if found is None:
            continue
        if (_BARE_CLAUDE.search(text) and not _NAMED_AGENT.search(text)
                and not _CODING.search(text)):  # fmt: skip
            return None  # "have claude summarize this paper": the model, not a coding agent
        words = " ".join(found.group("task").split()).strip(" .,;:")
        words = re.sub(r"(?i)^(?:please\s+)", "", words)
        words = re.sub(r"(?i)\s+(?:please|for\s+me)$", "", words).strip(" .,;:")
        if len(words) >= 3:
            return words[:MAX_TASK]
    return None


def result_asked(text: str) -> str | None:
    found = _RESULT.match(text)
    return found.group(0).strip() if found else None


def apply_asked(text: str) -> str | None:
    found = _APPLY.match(text)
    return found.group(0).strip() if found else None
