"""What the owner has been into lately (P7): a stated formula, computed and never stored as fact.

Each topic's score is the sum over the questions that hold it of ``0.5 ** (age / half-life)``. Only
NORMAL requests count. The answer shows the numbers behind it, so it can be checked.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from vesper.core.evidence import STOPWORDS

HALF_LIFE_DAYS = 60
_DAY = 86400.0
LOOKBACK_DAYS = 180
TOP = 8
_WORD = re.compile(r"[a-z][a-z-]{3,}")
_GENERIC = frozenset({
    "what", "when", "where", "which", "explain", "tell", "show", "give", "make", "need", "want",
    "help", "please", "work", "works", "using", "file", "does", "like", "could", "would", "should",
    "about", "good", "best", "much", "many", "more", "some", "this", "that", "there", "their",
    "them", "have",
})  # fmt: skip
_ASKS = re.compile(
    r"^\s*(?:what\s+(?:am\s+i|have\s+i\s+been)\s+(?:into|interested\s+in|focused\s+on)"
    r"(?:\s+lately)?"
    r"|what\s+are\s+my\s+interests)\s*[?.!]*\s*$",
    re.IGNORECASE,
)


def asks(text: str) -> bool:
    return _ASKS.match(text) is not None


def weight(ts: float, now: float) -> float:
    return 0.5 ** (max(0.0, now - ts) / (HALF_LIFE_DAYS * _DAY))


@dataclass(frozen=True, slots=True)
class Topic:
    name: str
    score: float
    count: int


def topics(asked: Iterable[tuple[str, float]], *, now: float,
           named: Sequence[str] = ()) -> list[Topic]:  # fmt: skip
    """``asked``: (words, time) of each NORMAL question. ``named``: goals, follows and projects."""
    scores: dict[str, float] = {}
    counts: dict[str, int] = {}
    for words, ts in asked:
        for term in {w for w in _WORD.findall(words.lower())} - _GENERIC - set(STOPWORDS):
            scores[term] = scores.get(term, 0.0) + weight(ts, now)
            counts[term] = counts.get(term, 0) + 1
    for name in named:
        key = name.lower()
        scores[key] = scores.get(key, 0.0) + 1.0
        counts[key] = counts.get(key, 0) + 1
    ranked = sorted(scores, key=lambda t: (-scores[t], t))
    return [Topic(t, round(scores[t], 2), counts[t]) for t in ranked[:TOP]]


def answer(found: Sequence[Topic]) -> str:
    if not found:
        return "I don't have enough to go on yet."
    rows = [
        f"  {t.name}: {t.count} time{'s' if t.count != 1 else ''}, weight {t.score}" for t in found
    ]
    lead = ("Lately you have been into these. Each is counted from what you asked and what you "
            f"follow, and halves in weight every {HALF_LIFE_DAYS} days:")  # fmt: skip
    return lead + "\n" + "\n".join(rows)


def read(conn: object, now: float, named: Sequence[str] = ()) -> list[Topic]:
    """From the trace store: the owner's own NORMAL requests of the last few months."""
    from vesper.core.feedback import PERSON

    marks = ",".join("?" * len(PERSON))
    rows = conn.execute(
        f"SELECT raw_text, ts FROM traces WHERE parent_id IS NULL AND is_bootstrap = 0 "  # noqa: S608 - marks only
        f"AND is_shadow = 0 AND sensitivity = 'NORMAL' AND ts >= ? AND entry_point IN ({marks})",
        (now - LOOKBACK_DAYS * _DAY, *PERSON),
    ).fetchall()
    return topics([(row["raw_text"] or "", float(row["ts"])) for row in rows], now=now, named=named)
