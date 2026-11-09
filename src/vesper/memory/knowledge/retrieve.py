"""Finding the passage (P4): four ways of looking, fused by reciprocal rank; rules decide no result.

Word search over the header-weighted index, meaning search on the RAM matrix, maths tokens and term
hits. Reciprocal rank fusion with k = 60, the paper's constant, not fitted here. **Query analysis
only boosts**, so a wrong guess of the question's kind cannot hide a result; a named source or
chapter is the one hard filter, because the words asked for it. Rules only; no model reads a query.

Each part earned its place by ablation on the dev slice (documents/knowledge-spikes.md): word and
meaning search together are the default. Term hits cost rank 1 (87.5% to 82.3%), maths tokens
changed nothing, the type boost cost rank 1, and neither reranker raised rank 1, so all are off;
they stay callable so a larger library can measure them again. If the matrix cannot be held in RAM
the search goes on with words alone, and says so.
"""

import re
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from vesper.memory.knowledge import parsers
from vesper.memory.knowledge.vectors import SHARED, Matrix

RRF_K = 60
CANDIDATES = 60
TYPE_BOOST = 0.012  # off by default: on the dev set it cost rank 1 (87.5% to 81.2%), so not used
PER_SOURCE = 3
_KIND_WORDS: tuple[tuple[str, re.Pattern[str], tuple[str, ...]], ...] = (
    ("definition",
     re.compile(r"^(?:what\s+is|what\s+are|define|meaning\s+of|explain\s+the\s+term)\b", re.I),
     ("definition",)),
    ("derivation",
     re.compile(r"\b(?:derive|derivation|prove|proof|show\s+(?:that|how)|work\s+(?:out|through))\b",
                re.I),
     ("proof", "theorem")),
    ("comparison",
     re.compile(r"\b(?:versus|vs\.?|differ|difference|compare|compared|contrast)\b", re.I), ()),
    ("computed",
     re.compile(r"\b(?:calculate|compute|how\s+(?:many|much|far|fast))\b", re.I), ("example",)),
    ("location", re.compile(r"^(?:where|which\s+(?:section|chapter|part))\b", re.I), ()),
)  # fmt: skip
_FILTER = re.compile(r"\b(?:in|from)\s+(?P<source>[A-Z][\w-]+(?:\s+[A-Z][\w-]+)*)\s*\??$")
_CHAPTER = re.compile(r"\bchapter\s+(?P<n>\d{1,3})\b", re.I)
_DOMAIN = re.compile(r"\bin\s+my\s+(?P<d>[a-z][a-z -]{1,30}?)\s+(?:books?|papers?|notes)\b", re.I)
# The nearest passage's cosine, for bge-small only; fitted on knowledge_dev.yaml (keeps 89 of 96
# answerable, lets 2 of 24 unanswerable through). A rule, not the plan's trained head: 24 negatives
# are too few to calibrate one. Another embedder needs this measured again.
ANSWERABLE_COSINE = 0.74
_STOP = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "do", "does", "for", "from", "how", "in", "is",
    "it", "of", "on", "or", "that", "the", "this", "to", "was", "what", "when", "where", "which",
    "who", "why", "will", "with", "you", "your", "i", "my", "me",
})  # fmt: skip


@dataclass(frozen=True, slots=True)
class Analysis:
    kind: str
    wanted_types: tuple[str, ...]
    symbols: tuple[str, ...]
    source: str | None
    chapter: int | None = None
    domain: str | None = None


@dataclass(frozen=True, slots=True)
class Passage:
    chunk_no: int
    source_id: int
    title: str
    header: str
    text: str
    type: str
    page: int | None
    score: float
    sensitivity: str
    may_leave: bool
    ways: tuple[str, ...]  # which searches found it


@dataclass(slots=True)
class Retrieved:
    query: str
    passages: list[Passage]
    analysis: Analysis
    words_only: bool = False
    notes: list[str] = field(default_factory=list)
    timings: dict[str, float] = field(default_factory=dict)
    best_cosine: float | None = None  # the nearest passage by meaning, for the answerability rule
    answerable: bool | None = None  # None: meaning search did not run, so the rule cannot say


def analyse(query: str) -> Analysis:
    kind, wanted = "general", ()
    for name, pattern, types in _KIND_WORDS:
        if pattern.search(query):
            kind, wanted = name, types
            break
    found = _FILTER.search(query)
    symbols = tuple(parsers.math_tokens("".join(re.findall(r"\$[^$]+\$", query))))
    chapter = _CHAPTER.search(query)
    domain = _DOMAIN.search(query)
    return Analysis(kind, wanted, symbols, found.group("source") if found else None,
                    int(chapter.group("n")) if chapter else None,
                    domain.group("d").strip().lower() if domain else None)  # fmt: skip


def rrf(lists: dict[str, Sequence[int]], k: int = RRF_K) -> dict[int, float]:
    scores: dict[int, float] = {}
    for ranked in lists.values():
        for position, number in enumerate(ranked):
            scores[number] = scores.get(number, 0.0) + 1.0 / (k + position + 1)
    return scores


def _content_terms(query: str) -> list[str]:
    return [t for t in re.findall(r"[a-z][a-z-]+|[a-z]", query.lower()) if t not in _STOP]


class Retriever:
    """Over one store; the embedder, matrix and reranker are given, so tests hold them still."""

    def __init__(self, store: Any, embedder: Any = None, *, matrix: Matrix | None = None,
                 reranker: Any = None) -> None:  # fmt: skip
        self.store, self.embedder, self.reranker = store, embedder, reranker
        self.matrix = matrix or SHARED

    def _bm25(self, query: str) -> list[int]:
        return [row["chunk_no"] for row in self.store.search_words(query, CANDIDATES)]

    def _dense(self, query: str, vector: Sequence[float] | None) -> list[int] | None:
        if self.embedder is None:
            return []
        vector = vector if vector is not None else self.embedder.embed([query])[0]
        found = self.matrix.search(self.store, vector, self.embedder.model_name, CANDIDATES)
        if found is None:
            return None
        self._best_cosine = found[0][1] if found else None
        return [number for number, _ in found]

    def _math(self, symbols: Sequence[str]) -> list[int]:
        if not symbols:
            return []
        match = " OR ".join('"' + s + '"' for s in symbols)
        rows = self.store.conn.execute(
            "SELECT chunk_no FROM kb_math_fts WHERE kb_math_fts MATCH ? LIMIT ?",
            (match, CANDIDATES),
        ).fetchall()
        return [int(row[0]) for row in rows]

    def _terms(self, query: str) -> list[int]:
        terms = _content_terms(query)
        grams = {" ".join(terms[i : i + n]) for n in (1, 2, 3) for i in range(len(terms) - n + 1)}
        if not grams:
            return []
        marks = ",".join("?" * len(grams))
        rows = self.store.conn.execute(
            f"SELECT chunk_no FROM kb_terms WHERE term IN ({marks}) "  # noqa: S608 - placeholders
            "ORDER BY CASE kind WHEN 'defined' THEN 0 ELSE 1 END LIMIT ?",
            (*grams, CANDIDATES),
        ).fetchall()
        return [int(row[0]) for row in rows]

    def search(self, query: str, *, k: int = 8, vector: Sequence[float] | None = None,
               ways: Sequence[str] = ("bm25", "dense"),
               boost_types: bool = False, rerank: bool = True) -> Retrieved:  # fmt: skip
        analysis = analyse(query)
        lists: dict[str, Sequence[int]] = {}
        started = time.perf_counter()
        result = Retrieved(query, [], analysis)
        self._best_cosine = None
        if "bm25" in ways:
            lists["bm25"] = self._bm25(query)
        if "dense" in ways and self.embedder is not None:
            dense = self._dense(query, vector)
            if dense is None:
                result.words_only = True
                result.notes.append("meaning search is off: too little memory is free; words only")
            else:
                lists["dense"] = dense
        if "math" in ways:
            lists["math"] = self._math(analysis.symbols)
        if "terms" in ways:
            lists["terms"] = self._terms(query)
        scores = rrf({name: ranked for name, ranked in lists.items() if ranked})
        result.timings["find_ms"] = (time.perf_counter() - started) * 1000
        rows = self._rows(sorted(scores, key=scores.get, reverse=True)[:60])
        passages = []
        for row in rows:
            score = scores[row["chunk_no"]]
            if boost_types and row["type"] in analysis.wanted_types:
                score += TYPE_BOOST
            passages.append(Passage(
                row["chunk_no"], row["source_id"], row["title"], row["header"], row["text"],
                row["type"], row["page_from"], score, row["sensitivity"], bool(row["may_leave"]),
                tuple(name for name, ranked in lists.items() if row["chunk_no"] in ranked),
            ))  # fmt: skip
        passages.sort(key=lambda p: p.score, reverse=True)
        passages = self._narrowed(passages, rows, analysis, result)
        if rerank and self.reranker is not None:
            started = time.perf_counter()
            passages = self.reranker.rerank(query, passages[:30])
            result.timings["rerank_ms"] = (time.perf_counter() - started) * 1000
        named = analysis.source or analysis.chapter is not None or analysis.domain
        result.passages = _capped(passages, k, not named)
        result.best_cosine = self._best_cosine
        if result.best_cosine is not None:
            result.answerable = result.best_cosine >= ANSWERABLE_COSINE
        return result

    def _narrowed(self, passages: list[Passage], rows: Sequence[Any], analysis: Analysis,
                  result: Retrieved) -> list[Passage]:  # fmt: skip
        """The filters the words asked for; one that matches nothing is said, and not applied."""
        domains = {row["chunk_no"]: row["domain"].lower() for row in rows}
        wanted: list[tuple[str, Any]] = []
        if analysis.source:
            source = analysis.source.lower()
            wanted.append((analysis.source, lambda p: source in f"{p.title} {p.header}".lower()))
        if analysis.chapter is not None:
            pattern = re.compile(rf"\bchapter\s+{analysis.chapter}\b", re.I)
            wanted.append((f"chapter {analysis.chapter}", lambda p: pattern.search(p.header)))
        if analysis.domain:
            wanted.append((f"{analysis.domain} sources",
                           lambda p: domains[p.chunk_no] == analysis.domain
                           or analysis.domain in f"{p.title} {p.header}".lower()))  # fmt: skip
        for name, fits in wanted:
            narrowed = [p for p in passages if fits(p)]
            if narrowed:
                passages = narrowed
            else:
                result.notes.append(f"nothing found in {name}; showing the closest anywhere")
        return passages

    def _rows(self, numbers: Sequence[int]) -> list[Any]:
        if not numbers:
            return []
        marks = ",".join("?" * len(numbers))
        return self.store.conn.execute(
            "SELECT c.chunk_no, c.source_id, c.header, c.text, c.type, c.page_from, "  # noqa: S608 - placeholders
            "c.sensitivity, c.may_leave, s.title, s.domain FROM kb_chunks c "
            "JOIN kb_sources s ON s.id = c.source_id "
            f"WHERE c.chunk_no IN ({marks}) AND s.status = 'ready'",
            tuple(numbers),
        ).fetchall()


def _capped(passages: list[Passage], k: int, cap: bool) -> list[Passage]:
    """The best ``k``, at most ``PER_SOURCE`` from one source unless a source was named."""
    kept, seen = [], {}
    for passage in passages:
        if cap and seen.get(passage.source_id, 0) >= PER_SOURCE:
            continue
        seen[passage.source_id] = seen.get(passage.source_id, 0) + 1
        kept.append(passage)
        if len(kept) == k:
            break
    return kept
