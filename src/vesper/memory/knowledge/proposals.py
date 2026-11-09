"""What the library could not answer, as what to add next (P12). Rules, counts only."""

import re
from collections import Counter
from collections.abc import Iterable

_WORD = re.compile(r"[a-z][a-z-]{3,}")
_COMMON = frozenset(
    {
        "about",
        "book",
        "books",
        "could",
        "does",
        "explain",
        "from",
        "have",
        "into",
        "library",
        "many",
        "mean",
        "means",
        "more",
        "most",
        "much",
        "over",
        "paper",
        "papers",
        "private",
        "question",
        "said",
        "says",
        "should",
        "some",
        "tell",
        "than",
        "that",
        "their",
        "them",
        "then",
        "there",
        "they",
        "this",
        "under",
        "what",
        "when",
        "where",
        "which",
        "will",
        "with",
        "work",
        "works",
        "would",
        "your",
    }
)
MIN_ASKED = 2
SHOWN = 5


def subjects(reasons: Iterable[str]) -> list[tuple[str, int]]:
    """The words the unanswered questions share, each counted once a question."""
    counted: Counter[str] = Counter()
    for reason in reasons:
        counted.update(set(_WORD.findall(reason.lower())) - _COMMON)
    return [(word, n) for word, n in counted.most_common(SHOWN) if n >= MIN_ASKED]


def said(reasons: Iterable[str]) -> str:
    found = subjects(reasons)
    if not found:
        return ""
    listed = ", ".join(f"{word} ({n})" for word, n in found)
    return f"Asked and not found: {listed}. A book or paper on these would help."
