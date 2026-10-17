"""The owner's evals in words, by rule (2026-10-17, feature 5 of documents/engineer-features.md).

- **The results**, asked for: "how did my last eval run go", "which cases failed in my evals",
  "show the support-bot eval results", "did my evals pass". The noun is an eval (``evals``,
  ``eval run``; never "evaluation" alone); "evaluate 12 times 7" and "how do I write evals"
  are not asking.
- **Which eval set**: "the support-bot evals", "evals for support-bot"; else the latest run.
- **Running one** is typed (``vesper evals run``): "run my evals" is answered with the command
  (``core/interpreter.evals_reply``), because a run is many calls to a model.
"""

import re

# "eval(s)", the field's word: never "evaluation" alone (a thesis's, a job's)
_NOUN = r"(?:evals?|eval\s+(?:runs?|sets?|suites?))"
_RESULTS = (
    re.compile(
        rf"\bhow\s+(?:did|do|does|are|is|was|were)\s+(?:my|the|our)\s+(?:last\s+|latest\s+|"
        rf"recent\s+)?(?:[\w.-]+\s+)?{_NOUN}(?:\s+runs?)?\s+(?:go|going|look|looking|do|"
        rf"doing|went)\b",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        rf"\b(?:what|which)\s+(?:cases?\s+|tests?\s+)?(?:failed|fails|is\s+failing|are\s+"
        rf"failing|regressed|broke|got\s+worse)\b.{{0,30}}?\b{_NOUN}\b",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        rf"\b{_NOUN}\s+(?:results?|scores?|report|summary)\b|\b(?:results?|scores?)\s+(?:of|"
        rf"for|from)\s+(?:my|the|our)\s+(?:last\s+|latest\s+)?(?:[\w.-]+\s+)?{_NOUN}\b",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        rf"\b(?:did|do|have)\s+(?:my|the|our)\s+(?:last\s+|latest\s+)?(?:[\w.-]+\s+)?{_NOUN}"
        rf"\s+(?:pass|passed|fail|failed|regress\w*|get\s+worse|got\s+worse)\b",
        re.IGNORECASE,
    ),  # fmt: skip
)
# A question about evals in general, or vesper's own golden set, never the owner's runs.
_NOT_RESULTS = re.compile(
    r"\b(?:how\s+(?:do|can|should|to)\s+(?:i|we|you)\s+(?:write|build|design|make|create|run|set"
    r"\s+up)|what\s+(?:is|are)\s+(?:an?\s+)?(?:good\s+)?evals?\b|golden\s+set|vesper'?s\s+(?:own\s+)?"
    r"(?:evals?|golden))", re.IGNORECASE)  # fmt: skip
_STOP = frozenset({
    "my", "the", "our", "your", "last", "latest", "recent", "all", "these", "those", "a", "an",
    "which", "what", "failed", "failing", "did", "do", "have", "how", "show", "me", "of", "for",
    "from", "results", "result", "score", "scores", "eval", "evals", "run", "runs", "is", "are",
    "write", "good", "build", "make", "create", "design", "new", "some", "any",
})  # fmt: skip
_NAMED = (
    re.compile(
        r"\b(?P<name>[A-Za-z0-9][\w.-]{1,63})\s+(?:evals?|eval\s+(?:runs?|results?|sets?))"
        r"\b",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        r"\b(?:evals?|eval\s+(?:runs?|results?))\s+(?:for|of|on)\s+(?:the\s+|"
        r"my\s+)?(?P<name>[A-Za-z0-9][\w.-]{1,63})\b",
        re.IGNORECASE,
    ),  # fmt: skip
)
_RUN = re.compile(
    rf"^\s*(?:run|start|launch|execute|kick\s+off|rerun|re-run)\s+(?:my\s+|the\s+|these\s+|our\s+|"
    rf"all\s+(?:my\s+|the\s+)?)?(?:[\w.-]+\s+)?{_NOUN}\b|^\s*evaluate\s+my\s+(?:[\w.-]+\s+)?(?:app|"
    rf"bot|chatbot|prompt|model|agent|assistant)\b", re.IGNORECASE)  # fmt: skip


def results_asked(text: str) -> str | None:
    """The words that ask how an eval run of the owner's went, or None."""
    if _NOT_RESULTS.search(text):
        return None
    for pattern in _RESULTS:
        found = pattern.search(text)
        if found is not None:
            return found.group(0).strip()
    return None


def eval_name(text: str) -> str | None:
    """The eval set the words name ("the support-bot evals"), or None (the latest run's)."""
    for pattern in _NAMED:
        for found in pattern.finditer(text):
            name = found.group("name")
            if name.casefold() not in _STOP:
                return name
    return None


def run_asked(text: str) -> bool:
    """The words ask to run an eval set (typed at the terminal: ``vesper evals run``)."""
    return _RUN.search(text) is not None
