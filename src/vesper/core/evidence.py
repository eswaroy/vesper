"""Evidence, by rules (W10, documents/research-briefs.md): whether a passage supports a claim,
when two records are one paper, and how old a source is. No model judges any of it.

**Support.** A citation identifier that names a passage is not proof that the passage says what
the sentence says. ``supports(claim, passage)`` holds only when every number the claim states is
in the passage (as written or as the same value: "12%" and "12 percent", "1.5x" and "1.5×") and
most of the claim's content words are the passage's (``SUPPORT_SHARE``, stems compared, at
least ``MIN_SHARED`` of them). It is lexical, so it is strict: a claim rephrased far from its
source is refused and the sentence is dropped, never kept on trust. It cannot tell a negation
apart ("X does not improve Y" against "X improves Y"); a claim adding "not" or "no" that its
passage lacks is refused for that reason (``_NEGATION``).

**One paper.** Records are the same work when they share an arXiv id (any version), a DOI
(arXiv's own DOI 10.48550/arXiv.<id> is its id), or a normalised title.

**Age.** A source's date is its own (publication, then update); the day it was read is kept
apart (``retrieved``). A source older than the window the words ask for is stale: listed, never
used as current evidence. A source with no date is never current.
"""

import re
from datetime import UTC, date, datetime

SUPPORT_SHARE = 0.6  # of the claim's content words, found in the passage
MIN_SHARED = 2
_TOKEN = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*|\d+(?:[.,]\d+)*")
_NUMBER = re.compile(r"(?<![\w.])[-+]?\d+(?:[.,]\d+)*(?:\s*(?:%|percent|per\s*cent|x|×))?", re.I)
_CITE = re.compile(r"\[(?:\d{1,3}|[CD]\d{1,3})(?:\s*,\s*(?:\d{1,3}|[CD]\d{1,3}))*\]")
_NEGATION = re.compile(
    r"\b(?:not|no|never|neither|nor|fails?\s+to|without|cannot|can't|"
    r"doesn't|don't|didn't|isn't|aren't|wasn't|weren't)\b",
    re.I,
)
STOPWORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "of",
        "for",
        "in",
        "on",
        "and",
        "or",
        "to",
        "with",
        "via",
        "by",
        "from",
        "at",
        "as",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "its",
        "their",
        "this",
        "that",
        "these",
        "those",
        "it",
        "they",
        "we",
        "our",
        "which",
        "who",
        "whom",
        "than",
        "then",
        "also",
        "into",
        "about",
        "using",
        "based",
        "can",
        "could",
        "may",
        "might",
        "will",
        "would",
        "has",
        "have",
        "had",
        "such",
        "more",
        "most",
        "less",
        "both",
        "each",
        "other",
        "some",
        "any",
        "all",
        "paper",
        "papers",
        "work",
        "study",
        "studies",
        "authors",
        "author",
        "show",
        "shows",
        "shown",
        "report",
        "reports",
        "reported",
        "find",
        "finds",
        "found",
        "propose",
        "proposes",
        "proposed",
        "present",
        "presents",
        "presented",
        "use",
        "uses",
        "used",
        "while",
        "when",
        "where",
        "how",
        "what",
        "do",
        "does",
        "did",
        "over",
        "up",
        "out",
        "so",
        "only",
        "very",
        "per",
    }
)


def stem(word: str) -> str:
    """Enough of a stem to compare a claim with its source: plural and common endings off."""
    word = word.lower()
    if len(word) > 5 and word.endswith("ies"):
        word = word[:-3] + "y"
    elif len(word) > 6 and word.endswith("ing"):
        word = word[:-3]
    elif len(word) > 5 and word.endswith("ed"):
        word = word[:-2]
    elif len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        word = word[:-1]
    return word[:-1] if len(word) > 4 and word.endswith("e") else word


# Typography a model writes and a source may not (measured live, 2026-11-05: gpt-oss-120b wrote
# "Self‑speculative" with a non-breaking hyphen and "0.55 ×" with a narrow no-break space):
# compared as the plain characters, or a held claim reads as unheld.
_PLAIN = str.maketrans(
    {
        "\u2010": "-",
        "\u2011": "-",
        "\u2012": "-",
        "\u2013": "-",
        "\u2014": " ",
        "\u00a0": " ",
        "\u202f": " ",
        "\u2009": " ",
        "\u2019": "'",
        "\u2018": "'",
        "\u201c": '"',
        "\u201d": '"',
    }
)


def plain(text: str) -> str:
    """``text`` with its typographic hyphens, spaces and quotes as plain ones, and emphasis marks
    (``**``, ``__``) taken out."""
    return re.sub(r"\*\*|__", "", text.translate(_PLAIN))


def content(text: str) -> set[str]:
    """A text's content words, stemmed; numbers are compared apart (``numbers``)."""
    words = _TOKEN.findall(_CITE.sub(" ", plain(text).lower()))
    return {stem(w) for w in words if not w[0].isdigit() and w not in STOPWORDS and len(w) > 1}


def numbers(text: str) -> set[str]:
    """The numbers a text states, each as a value: "1,200" and "1200" are one, "12%" and "12
    percent" are one, a multiplier keeps its "x"."""
    found = set()
    for match in _NUMBER.finditer(_CITE.sub(" ", plain(text))):
        raw = match.group(0).lower().replace(" ", "")
        suffix = "%" if "%" in raw or "percent" in raw else "x" if raw.endswith(("x", "×")) else ""
        digits = re.sub(r"[^\d.,+-]", "", raw).replace(",", "")
        try:
            value = float(digits)
        except ValueError:
            continue
        found.add(f"{value:g}{suffix}")
    return found


def _negations(text: str) -> set[str]:
    """The negations a text uses, contractions read as "not" ("doesn't" is "not")."""
    found = set()
    for match in _NEGATION.finditer(text):
        word = match.group(0).lower()
        found.add("not" if word.endswith(("n't", "not")) else re.sub(r"s?\s+to$", "", word))
    return found


def supports(claim: str, passage: str) -> tuple[bool, str]:
    """Whether ``passage`` supports ``claim`` by the rules above, and why not."""
    stated = numbers(claim)
    held = numbers(passage)
    missing = sorted(
        n for n in stated if n not in held and n.rstrip("%x") not in {h.rstrip("%x") for h in held}
    )
    if missing:
        return False, f"the passage does not state {', '.join(missing)}"
    unsaid = _negations(claim) - _negations(passage)
    if unsaid:
        return False, f"the claim says {sorted(unsaid)[0]!r} and the passage does not"
    words = content(claim)
    if not words:
        return False, "the claim has no words to check"
    shared = words & content(passage)
    share = len(shared) / len(words)
    if len(shared) < min(MIN_SHARED, len(words)) or share < SUPPORT_SHARE:
        return False, f"only {len(shared)} of its {len(words)} words are the passage's"
    return True, ""


# ------------------------------------------------------------------ one paper
def title_key(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", title.casefold())


def arxiv_base(identifier: str) -> str:
    """An arXiv id without its version and address: 2401.01234v3 -> 2401.01234."""
    found = re.search(r"(\d{4}\.\d{4,5}|[a-z\-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?", identifier or "")
    return found.group(1) if found else ""


def doi_key(doi: str) -> str:
    text = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", (doi or "").strip(), flags=re.I).lower()
    found = re.match(r"10\.48550/arxiv\.(.+)$", text)
    return f"arxiv:{arxiv_base(found.group(1))}" if found else text


def keys(record: dict) -> set[str]:
    """Every identity a record has: its arXiv id, its DOI, its title."""
    found = set()
    if record.get("arxiv_id"):
        found.add(f"arxiv:{arxiv_base(str(record['arxiv_id']))}")
    if record.get("doi"):
        found.add(doi_key(str(record["doi"])))
    if record.get("title"):
        found.add("title:" + title_key(str(record["title"])))
    return {k for k in found if k and not k.endswith(":")}


# ------------------------------------------------------------------ age
def parse_date(text: str) -> date | None:
    """A source's date from the forms the sources write (2024-03-05, 2024-03, 2024, ISO times,
    PDF metadata like D:20240305); None when there is none."""
    text = (text or "").strip()
    for pattern, form in (
        (r"^(\d{4}-\d{2}-\d{2})", "%Y-%m-%d"),
        (r"^D:(\d{8})", "%Y%m%d"),
        (r"^(\d{4}-\d{2})$", "%Y-%m"),
        (r"^(\d{4})$", "%Y"),
    ):
        found = re.match(pattern, text)
        if found:
            try:
                return datetime.strptime(found.group(1), form).date()
            except ValueError:
                return None
    for form in ("%a, %d %b %Y", "%d %b %Y"):  # an RSS-style date, as some search results give
        try:
            return datetime.strptime(" ".join(text.split()[:4]).rstrip(","), form).date()
        except ValueError:
            continue
    return None


def age_days(when: str, today: date | None = None) -> int | None:
    found = parse_date(when)
    if found is None:
        return None
    return ((today or datetime.now(UTC).date()) - found).days


def current(when: str, window_days: int, today: date | None = None) -> bool:
    """Dated, not in the future by more than a day, and inside the window."""
    age = age_days(when, today)
    return age is not None and -1 <= age <= window_days
