"""The two-stage answer cache (plan section 20): exact, then semantic, with staleness rules.

**What it caches: model answers, and nothing else.** It is consulted only after the router has
chosen ``model`` for a request (``core/router.py``), so a cached answer can never stand in for
a tool or an action; tool outputs are deterministic and cheap to recompute, and caching them
is left for when a measurement asks for it.

**It adds no table.** Every answer vesper gave is already a trace row with its words' hash, its
vector and its full ``output_text``, so the cache is a query over ``traces`` (answered model
rows) plus a partial index (migration 8). Consequence, and the reason for the design: ``vesper
forget``, ``vesper purge`` and retention remove a cache entry exactly when they remove the
answer, with nothing extra to teach them, and nothing derived can outlive its source.

Two tiers, in order (stage 2's budget is 5 ms):

1. **Exact**: the same normalised, redacted words (``text_hash``), most recent eligible answer.
2. **Semantic**: the nearest answered request by vector, at cosine similarity >= ``SIMILARITY``
   (0.95, the plan's starting point). Only for a request with **no pasted material** (a traceback
   or a block of code can differ in the one line that matters while the framing matches) and
   whose **salient tokens** match the cached request's exactly: numbers, quoted text, and code-
   or path-like words. "what is 17 x 23" and "what is 17 x 24" embed almost identically and must
   never share an answer.

An answer is **eligible** when it came from a model on this machine's live traffic
(``route = model``, ``outcome = answered``, not imported, not a shadow), its sensitivity is
NORMAL, it is younger than ``MAX_AGE_S``, and nothing said it was wrong: not rated bad, not
re-asked, and not the source of a cache hit that was then rated bad or re-asked (a **false
hit**). A request is **never served from cache** when its words are time-sensitive
(``volatile``): a price, the weather, the news, "latest", "today", this year. Serving a stale
answer is much worse than missing a hit, which is why the false-hit rate is reported beside the
hit rate (``vesper cache``) and why every rule here errs towards asking the model again.

A hit is its own trace row: ``route = cache``, ``resolution_path = cache``, ``executed =
cache``, the served answer's ``output_hash`` and ``plan_json.cache = {tier, source,
similarity, age_s}`` - **never a copy of the text**, so forgetting the source leaves the
words nowhere else. Re-asking the same words right after a hit bypasses the cache (the person
just said the answer did not do), and marks the hit ``re_asked``: a false hit.
"""

import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

SIMILARITY = 0.95  # plan section 20: start at 0.95, tune on traces
MAX_AGE_S = 30 * 24 * 3600
SEMANTIC_NEIGHBOURS = 25  # vectors fetched before eligibility filtering
MAX_SEMANTIC_CHARS = 300  # longer requests carry detail an embedding blurs

# Words that make an answer depend on when it is asked. Over-inclusive on purpose.
_VOLATILE = re.compile(
    r"\b(?:today|tonight|tomorrow|yesterday|now|right now|currently|current|latest|newest|"
    r"recent|recently|this (?:week|month|year|morning|evening)|next|"
    r"last (?:week|month|year|night)|news|headlines?|weather|forecast|temperature|price|prices|"
    r"cost of|exchange rate|stock|shares?|score|scores|results?|election|trending|"
    r"release date|released|upcoming|live|still|anymore|nowadays|these days|up to date|"
    r"version of|who is the (?:ceo|president|prime minister|leader|head))\b",
    re.IGNORECASE,
)
_YEAR = re.compile(r"\b(?:19|20)\d\d\b")
_SALIENT = re.compile(
    r"\d+(?:[.,:/-]\d+)*"  # numbers, dates, versions, ratios
    r"|\"[^\"]*\"|'[^']*'|`[^`]*`"  # quoted text
    r"|\b\w*[_./\\]\w[\w_./\\]*"  # code- or path-like words
)
_PASTED = re.compile(r"```|Traceback \(most recent call last\)|^\s{4,}\S", re.MULTILINE)


def volatile(text: str) -> str | None:
    """Why the answer to ``text`` could change with time; None when it should not."""
    match = _VOLATILE.search(text)
    if match:
        return f"time-sensitive words ({match.group(0).lower()!r})"
    if _YEAR.search(text):
        return "it names a year"
    return None


def salient(text: str) -> frozenset[str]:
    """The tokens two requests must share exactly to share an answer."""
    return frozenset(token.lower() for token in _SALIENT.findall(text))


def semantic_allowed(text: str) -> str | None:
    """Why the semantic tier must not be used for ``text``; None when it may."""
    if len(text) > MAX_SEMANTIC_CHARS:
        return "too long to match by meaning"
    if _PASTED.search(text):
        return "it holds pasted code or output"
    return None


@dataclass(frozen=True, slots=True)
class CacheHit:
    tier: str  # "exact" | "semantic"
    source_id: str  # the trace whose answer is served
    text: str
    executed: str | None  # the model that gave the answer originally
    similarity: float
    age_s: float

    def as_plan(self) -> dict[str, Any]:
        return {
            "cache": {
                "tier": self.tier,
                "source": self.source_id,
                "similarity": round(self.similarity, 4),
                "age_s": round(self.age_s),
                "answered_by": self.executed,
            }
        }


@dataclass(frozen=True, slots=True)
class CacheLookup:
    hit: CacheHit | None
    reason: str  # why it missed, or which tier hit
    duration_ms: float
    load_ms: float | None = None  # set when this lookup built the semantic index

    def as_trace_detail(self) -> dict[str, Any]:
        return {
            "hit": self.hit.tier if self.hit else None,
            "reason": self.reason,
            "ms": round(self.duration_ms, 3),
        }


# Rows the cache may serve, and the flags that disqualify them. The WHERE clause of the exact
# lookup matches the partial index idx_traces_answers (migration 8) exactly.
_ELIGIBLE = (
    "route = 'model' AND outcome = 'answered' AND parent_id IS NULL AND is_bootstrap = 0 "
    "AND is_shadow = 0"
)
_TRUSTED = (
    "sensitivity = 'NORMAL' AND output_text IS NOT NULL AND ts >= ? "
    "AND coalesce(explicit_feedback, 0) >= 0 "
    "AND coalesce(json_extract(implicit_signals, '$.re_asked'), 0) = 0 "
    "AND coalesce(json_extract(implicit_signals, '$.cancelled'), 0) = 0 "
    "AND id NOT IN (SELECT json_extract(plan_json, '$.cache.source') FROM traces "
    "WHERE route = 'cache' AND ts >= 0 AND (coalesce(explicit_feedback, 0) < 0 "
    "OR coalesce(json_extract(implicit_signals, '$.re_asked'), 0) = 1) "
    # A NULL in a NOT IN list makes the test NULL for every row: the cache would silently
    # serve nothing. Every hit row names its source today; this keeps it true (audit 2026-09-27).
    "AND json_extract(plan_json, '$.cache.source') IS NOT NULL) "
    # Never an answer built from the owner's own material (Phase 5 review, 2026-10-04): from
    # their files (plan_json.corpus), their past conversations (plan_json.past) or a fact they
    # asked to keep (decision_detail.facts.surfaced). Such an answer goes stale with the files
    # and must not outlive a fact forgotten later; the in-session rule alone did not stop the
    # next session from serving it.
    "AND json_extract(plan_json, '$.corpus') IS NULL "
    "AND json_extract(plan_json, '$.knowledge') IS NULL "
    "AND json_extract(plan_json, '$.past') IS NULL "
    # Nor one from the trusted sources (2026-10-24, core/factual.py): it is answered from what
    # they say when asked, and a fact a source corrects must not outlive the correction.
    "AND json_extract(plan_json, '$.reference') IS NULL "
    # an answer that carried a picture for the page (core/canvas.py, 2026-11-22): its words
    # alone are not what was shown, so it is never served elsewhere
    "AND json_extract(plan_json, '$.canvas') IS NULL "
    "AND coalesce(json_array_length(json_extract(decision_detail, '$.facts.surfaced')), 0) = 0 "
    # Nor one from a model the person picked on the web page (2026-10-07): it is that model's
    # answer, and served again it would stand in for the ladder's.
    "AND json_extract(decision_detail, '$.model_choice') IS NULL "
    # Nor one given with the conversation so far (2026-10-16, memory/conversation_memory.py):
    # "why?" or "and in Python?" means something else in every conversation.
    "AND json_extract(plan_json, '$.conversation') IS NULL "
    # Nor a reply a rule wrote (2026-10-11): no model answered it (`executed` is empty), and
    # "what can you do" now carries counts read when it was asked, so served again it is stale.
    "AND executed IS NOT NULL"
)


class AnswerCache:
    """Looks up earlier model answers in the trace store (the store's own thread only)."""

    def __init__(
        self,
        store: Any,
        *,
        similarity: float = SIMILARITY,
        max_age_s: float = MAX_AGE_S,
        clock: Any = time.time,
    ) -> None:
        self.store = store
        self.similarity = similarity
        self.max_age_s = max_age_s
        self._clock = clock
        # The semantic tier's index: eligible answers' vectors, in memory. Built on the first
        # semantic lookup (a sqlite-vec KNN would scan every trace vector, imported history
        # included: ~30 ms at 5,000), kept for the session, extended by ``remember``. It only
        # nominates candidates: each one's row is re-checked in the store before it is served,
        # so an answer forgotten or rated bad meanwhile is never served.
        self._ids: list[str] | None = None
        self._matrix: Any = None
        self.load_ms: float | None = None

    def remember(self, trace_id: str, vector: Sequence[float]) -> None:
        """Add an answer given in this session to the semantic index (when it is built)."""
        if self._ids is None:
            return  # built later from the store, which will hold this answer by then
        import numpy as np

        row = np.asarray(vector, dtype=np.float32)
        row = row / max(float(np.linalg.norm(row)), 1e-12)
        self._ids.append(trace_id)
        self._matrix = row[None, :] if self._matrix is None else np.vstack([self._matrix, row])

    def _index(self, oldest: float) -> tuple[list[str], Any]:
        if self._ids is None:
            import numpy as np

            started = time.perf_counter()
            conn = self.store._conn()  # noqa: SLF001
            ids = [
                row["id"]
                for row in conn.execute(
                    f"SELECT id FROM traces WHERE {_ELIGIBLE} AND sensitivity = 'NORMAL' "  # noqa: S608 - constant clauses
                    "AND ts >= ?",
                    (oldest,),
                )
            ]
            vectors: dict[str, bytes] = {}
            for start in range(0, len(ids), 500):
                chunk = ids[start : start + 500]
                marks = ",".join("?" for _ in chunk)
                for row in conn.execute(
                    f"SELECT trace_id, embedding FROM trace_vec WHERE trace_id IN ({marks})",  # noqa: S608 - placeholders only
                    chunk,
                ):
                    vectors[row["trace_id"]] = row["embedding"]
            self._ids = [tid for tid in ids if tid in vectors]
            if self._ids:
                matrix = np.frombuffer(
                    b"".join(vectors[tid] for tid in self._ids), dtype=np.float32
                ).reshape(len(self._ids), -1)
                norms = np.linalg.norm(matrix, axis=1, keepdims=True)
                self._matrix = matrix / np.clip(norms, 1e-12, None)
            self.load_ms = (time.perf_counter() - started) * 1000
        return self._ids, self._matrix

    def _nearest(self, vector: Sequence[float], oldest: float) -> dict[str, float]:
        """Eligible answers at ``similarity`` or closer, by cosine, best first."""
        import numpy as np

        ids, matrix = self._index(oldest)
        if not ids or matrix is None:
            return {}
        query = np.asarray(vector, dtype=np.float32)
        query = query / max(float(np.linalg.norm(query)), 1e-12)
        sims = matrix @ query
        order = np.argsort(-sims)[:SEMANTIC_NEIGHBOURS]
        return {ids[i]: float(sims[i]) for i in order if sims[i] >= self.similarity}

    def lookup(
        self,
        text: str,
        text_hash: str,
        vector: Sequence[float] | None,
        *,
        bypass: str = "",
        context: str = "",
        abilities: str = "",
    ) -> CacheLookup:
        started = time.perf_counter()

        was_loaded = self._ids is not None

        def done(hit: CacheHit | None, reason: str) -> CacheLookup:
            loaded = self.load_ms if not was_loaded and self._ids is not None else None
            return CacheLookup(hit, reason, (time.perf_counter() - started) * 1000, loaded)

        if bypass:
            return done(None, bypass)
        why = volatile(text)
        if why is not None:
            return done(None, f"never cached: {why}")
        now = self._clock()
        oldest = now - self.max_age_s
        conn = self.store._conn()  # noqa: SLF001 - the cache is a view of the store
        row = conn.execute(
            f"SELECT id, ts, output_text, executed FROM traces WHERE text_hash = ? "  # noqa: S608 - constant clauses
            f"AND {_ELIGIBLE} AND {_TRUSTED} "
            "AND coalesce(json_extract(decision_detail, '$.facts.context'), '') = ? "
            "AND coalesce(json_extract(decision_detail, '$.abilities'), '') = ? "
            "ORDER BY ts DESC LIMIT 1",
            (text_hash, oldest, context, abilities),
        ).fetchone()
        if row is not None:
            hit = CacheHit(
                "exact", row["id"], row["output_text"], row["executed"], 1.0, now - row["ts"]
            )
            return done(hit, "exact")
        if vector is None:
            return done(None, "miss (no vector for the semantic tier)")
        why = semantic_allowed(text)
        if why is not None:
            return done(None, f"exact miss; semantic tier skipped: {why}")
        close = self._nearest(vector, oldest)
        if not close:
            return done(None, f"miss (nothing at {self.similarity:.2f} or closer)")
        marks = ",".join("?" for _ in close)
        rows = conn.execute(
            f"SELECT id, ts, raw_text, output_text, executed FROM traces WHERE id IN ({marks}) "  # noqa: S608 - placeholders only
            f"AND {_ELIGIBLE} AND {_TRUSTED} "
            "AND coalesce(json_extract(decision_detail, '$.facts.context'), '') = ? "
            "AND coalesce(json_extract(decision_detail, '$.abilities'), '') = ?",
            (*close, oldest, context, abilities),
        ).fetchall()
        wanted = salient(text)
        for candidate in sorted(rows, key=lambda r: -close[r["id"]]):
            if salient(candidate["raw_text"] or "") != wanted:
                continue  # different numbers, quotes or identifiers: a different question
            hit = CacheHit(
                "semantic", candidate["id"], candidate["output_text"], candidate["executed"],
                close[candidate["id"]], now - candidate["ts"],
            )  # fmt: skip
            return done(hit, "semantic")
        return done(None, "miss (close requests differ in numbers, quotes or names)")


def stats(store: Any, since: float = 0.0) -> dict[str, Any]:
    """Hit rate and the false-hit rate beside it, from live rows (``vesper cache``)."""
    conn = store._conn()  # noqa: SLF001
    model_answers = conn.execute(
        "SELECT count(*) FROM traces_live WHERE parent_id IS NULL AND route = 'model' "
        "AND outcome = 'answered' AND ts >= ?",
        (since,),
    ).fetchone()[0]
    hits = conn.execute(
        "SELECT json_extract(plan_json, '$.cache.tier') AS tier, "
        "(coalesce(explicit_feedback, 0) < 0 "
        " OR coalesce(json_extract(implicit_signals, '$.re_asked'), 0) = 1) AS false_hit "
        "FROM traces_live WHERE parent_id IS NULL AND route = 'cache' AND ts >= ?",
        (since,),
    ).fetchall()
    by_tier: dict[str, dict[str, int]] = {}
    for row in hits:
        entry = by_tier.setdefault(row["tier"] or "unknown", {"hits": 0, "false_hits": 0})
        entry["hits"] += 1
        entry["false_hits"] += int(bool(row["false_hit"]))
    total_hits = sum(t["hits"] for t in by_tier.values())
    false_hits = sum(t["false_hits"] for t in by_tier.values())
    asked = model_answers + total_hits
    return {
        "model_requests": asked,
        "hits": total_hits,
        "hit_rate": round(total_hits / asked, 4) if asked else 0.0,
        "false_hits": false_hits,
        "false_hit_rate": round(false_hits / total_hits, 4) if total_hits else 0.0,
        "by_tier": by_tier,
    }


def stats_empty() -> dict[str, Any]:
    return {
        "model_requests": 0, "hits": 0, "hit_rate": 0.0, "false_hits": 0,
        "false_hit_rate": 0.0, "by_tier": {},
    }  # fmt: skip
