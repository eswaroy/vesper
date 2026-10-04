"""Hybrid retrieval over the corpus (plan section 18, "Retrieval"; retrieval-corpus section 5).

    query
      |-- BM25 over FTS5 (the words, stopwords dropped, any of them)  --.
      |                                                                  |--> reciprocal rank fusion
      '-- dense over sqlite-vec (the query embedded once)              --'        |
                                                                          top `candidates` (20)
                                                                                  |
                                                  optional cross-encoder reranker (deliverable 5)
                                                                                  |
                                                                               top k (5)

**Both, always.** BM25 finds exact names, error strings, identifiers and numbers, the
vocabulary of a personal corpus; dense finds the same idea in other words. **Reciprocal rank
fusion** (Cormack et al., 2009: score = sum of 1 / (60 + rank)) needs no score normalisation and
no tuning, which is why it is the method here; ``RRF_K = 60`` is the paper's constant, not a
value fitted to anything.

**Not on the always-run path** (invariant 5): retrieval runs only after the router has chosen a
model answer that needs it, or for an explicit search. Its cost is a stage of its own, measured
(``Retrieval.timings``): FTS5 and the vector scan in milliseconds, the query's embedding about
15 ms with bge-small, a reranker in seconds (deliverable 5 measures it before it is trusted).

The query is embedded with the **same model the corpus was built with**, or retrieval refuses:
vectors from two models do not compare. Nothing here reads a file: hits come from the index.
"""

import json
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from sqlite_vec import serialize_float32

from vesper.memory.corpus.store import CorpusError, CorpusStore

RRF_K = 60  # Cormack, Clarke and Buettcher (2009); not tuned
CANDIDATES = 20  # fused candidates kept for the reranker (plan: top 20 -> top 5)
DEPTH = 50  # how deep each list is read before fusion
_WORD = re.compile(r"[\w$][\w.$-]*", re.UNICODE)
# Words that carry no topic: dropped from the BM25 query only (the embedding sees them all).
_STOPWORD_TEXT = """
    a about above after again all also am an and any are as at be because been before being
    below between both but by can could did do does doing done down during each few for from
    further had has have having he her here hers him his how i if in into is it its itself just
    me more most my myself no nor not now of off on once only or other our ours out over own
    same she should so some such than that the their theirs them then there these they this
    those through to too under until up very was we were what when where which while who whom
    why will with would you your yours yourself let lets tell show find get me please vesper
    decide decided decision
"""
STOPWORDS = frozenset(_STOPWORD_TEXT.split())


class Reranker(Protocol):
    """Scores (query, passage) pairs: higher is more relevant (deliverable 5)."""

    model_name: str

    def score(self, query: str, passages: Sequence[str]) -> list[float]: ...


@dataclass(frozen=True, slots=True)
class Hit:
    """One retrieved chunk, with everything a citation and the assembler need (columns only)."""

    chunk_id: str
    source_path: str
    title: str
    text: str
    locator: dict[str, Any]
    sensitivity: str
    local_only: bool
    score: float  # the fused score (or the reranker's, when one ran)
    bm25_rank: int | None
    dense_rank: int | None
    dense_distance: float | None
    rerank_score: float | None = None

    def citation(self) -> str:
        """``file > heading`` with the locator's page or line: what an answer cites."""
        where = []
        for key in ("page", "line", "slide", "cell", "rows"):
            if key in self.locator:
                where.append(f"{key} {self.locator[key]}")
        return self.title + (f" ({', '.join(where)})" if where else "")


@dataclass(slots=True)
class Retrieval:
    query: str
    hits: list[Hit]
    timings: dict[str, float] = field(default_factory=dict)  # milliseconds per stage
    bm25_found: int = 0
    dense_found: int = 0
    reranked: bool = False

    def as_trace_detail(self) -> dict[str, Any]:
        """For a trace row: chunk ids, ranks, scores and times; never the chunks' text."""
        return {
            "hits": [
                {
                    "chunk": hit.chunk_id,
                    "score": round(hit.score, 5),
                    "bm25_rank": hit.bm25_rank,
                    "dense_rank": hit.dense_rank,
                    "rerank": None if hit.rerank_score is None else round(hit.rerank_score, 4),
                    "sensitivity": hit.sensitivity,
                    "local_only": hit.local_only,
                }
                for hit in self.hits
            ],
            "bm25_found": self.bm25_found,
            "dense_found": self.dense_found,
            "reranked": self.reranked,
            "ms": {k: round(v, 2) for k, v in self.timings.items()},
        }


def bm25_query(text: str) -> str | None:
    """An FTS5 MATCH expression: each topic word quoted (so nothing in it is FTS5 syntax),
    any of them may match. None when the question has no topic word left."""
    words: list[str] = []
    for raw in _WORD.findall(text.lower()):
        word = raw.strip(".-")
        if word and word not in STOPWORDS and word not in words:
            words.append(word)
    if not words:
        return None
    return " OR ".join('"' + word.replace('"', "") + '"' for word in words)


class Retriever:
    """BM25 + dense + RRF over one corpus store, with an optional reranker."""

    def __init__(
        self,
        store: CorpusStore,
        embedder: Any,
        *,
        reranker: Reranker | None = None,
        query_prefix: str = "",
    ) -> None:
        model, dim = store.embedding_model()
        if model is not None and (model != embedder.model_name or dim != embedder.dim):
            raise CorpusError(
                f"the corpus was embedded with {model} ({dim}); a query embedded with "
                f"{embedder.model_name} ({embedder.dim}) would not compare"
            )
        self.store = store
        self.embedder = embedder
        self.reranker = reranker
        self.query_prefix = query_prefix  # an embedder's own query instruction, if it has one

    def search(
        self,
        query: str,
        *,
        k: int = 5,
        candidates: int = CANDIDATES,
        vector: Sequence[float] | None = None,
        use_bm25: bool = True,
        use_dense: bool = True,
    ) -> Retrieval:
        """The top ``k`` chunks for ``query``. ``vector`` reuses an embedding already made of
        the same words by the same model (the request's own, from stage 6)."""
        result = Retrieval(query, [])
        ranks: dict[int, dict[str, Any]] = {}
        if use_bm25:
            started = time.perf_counter()
            for rank, chunk_no in enumerate(self._bm25(query), start=1):
                ranks.setdefault(chunk_no, {})["bm25"] = rank
                result.bm25_found += 1
            result.timings["bm25"] = (time.perf_counter() - started) * 1000
        if use_dense:
            started = time.perf_counter()
            if vector is None:
                vector = self.embedder.embed([self.query_prefix + query])[0]
            result.timings["embed"] = (time.perf_counter() - started) * 1000
            started = time.perf_counter()
            for rank, (chunk_no, distance) in enumerate(self._dense(vector), start=1):
                entry = ranks.setdefault(chunk_no, {})
                entry["dense"], entry["distance"] = rank, distance
                result.dense_found += 1
            result.timings["dense"] = (time.perf_counter() - started) * 1000
        started = time.perf_counter()
        fused = sorted(
            ranks.items(),
            key=lambda item: (
                -sum(1.0 / (RRF_K + r) for key, r in item[1].items() if key in ("bm25", "dense"))
            ),  # fmt: skip
        )[: max(candidates, k)]
        hits = self._hits(fused)
        result.timings["fuse"] = (time.perf_counter() - started) * 1000
        if self.reranker is not None and hits:
            started = time.perf_counter()
            scores = self.reranker.score(query, [f"{h.title}\n{h.text}" for h in hits])
            hits = sorted(
                (_with_rerank(hit, score) for hit, score in zip(hits, scores, strict=True)),
                key=lambda hit: -(hit.rerank_score or 0.0),
            )
            result.timings["rerank"] = (time.perf_counter() - started) * 1000
            result.reranked = True
        result.hits = hits[:k]
        return result

    # ------------------------------------------------------------------ the two lists
    def _bm25(self, query: str) -> list[int]:
        expression = bm25_query(query)
        if expression is None:
            return []
        rows = self.store.conn.execute(
            # Title words count double: a heading names what its section is about.
            "SELECT rowid FROM corpus_fts WHERE corpus_fts MATCH ? "
            "ORDER BY bm25(corpus_fts, 2.0, 1.0) LIMIT ?",
            (expression, DEPTH),
        ).fetchall()
        return [row[0] for row in rows]

    def _dense(self, vector: Sequence[float]) -> list[tuple[int, float]]:
        rows = self.store.conn.execute(
            "SELECT rowid, distance FROM corpus_vec WHERE embedding MATCH ? AND k = ? "
            "ORDER BY distance",
            (serialize_float32(list(vector)), DEPTH),
        ).fetchall()
        return [(row[0], row[1]) for row in rows]

    def _hits(self, fused: list[tuple[int, dict[str, Any]]]) -> list[Hit]:
        if not fused:
            return []
        numbers = [chunk_no for chunk_no, _ in fused]
        marks = ", ".join("?" for _ in numbers)  # placeholders only; values are bound
        rows = {
            row["chunk_no"]: row
            for row in self.store.conn.execute(
                f"SELECT * FROM corpus_chunks WHERE chunk_no IN ({marks})",  # noqa: S608
                numbers,
            )
        }
        hits = []
        for chunk_no, entry in fused:
            row = rows.get(chunk_no)
            if row is None:
                continue  # deleted between the two queries: never a hit without its chunk
            hits.append(
                Hit(
                    chunk_id=row["id"],
                    source_path=row["source_path"],
                    title=row["title"],
                    text=row["text"],
                    locator=json.loads(row["locator"]) if row["locator"] else {},
                    sensitivity=row["sensitivity"],
                    local_only=bool(row["local_only"]),
                    score=sum(
                        1.0 / (RRF_K + r) for key, r in entry.items() if key in ("bm25", "dense")
                    ),  # fmt: skip
                    bm25_rank=entry.get("bm25"),
                    dense_rank=entry.get("dense"),
                    dense_distance=entry.get("distance"),
                )
            )
        return hits


def _with_rerank(hit: Hit, score: float) -> Hit:
    from dataclasses import replace

    return replace(hit, rerank_score=float(score), score=float(score))
