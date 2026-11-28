"""The intent index: capability selection as a retrieval problem.

Every capability's ``description`` and ``examples`` become vectors; so do its
``anti_examples``. Matching a request is then one matmul over a few hundred rows
(plan section 15, stage 2), which is why adding a capability means adding a file
and never editing the router.

**Scoring.** A capability's positive score is the *maximum* similarity over its
texts, not the mean: one phrasing that matches well is the signal, and averaging
it against four that do not is how a well-written example gets buried.
``anti_examples`` subtract only when the request looks *more* like what the
capability is not for than like what it is — an anti-example aimed at a
neighbouring capability should not drag down a request this one clearly owns.

``ANTI_WEIGHT`` is **uncalibrated**. The bootstrap measurement (2026-09-15) found
bge-small alone picks the right starter capability only 52% of the time, so this
weight and the resolver's thresholds are both set by measurement on the golden
set in step 4 — not by taste.

**Embedding is cached on disk by content hash.** Measured 2026-09-16 over the
twelve starter capabilities: building the index costs **319 ms cold and 1 ms warm**,
and the cost grows with the catalogue. Without the cache that is paid at every
startup, against a p95 the whole project lives or dies by.

``rank()`` is **p50 0.06 ms over 12 capabilities and p50 2.4 ms over 200** (1034
intent rows), inside the 10 ms budget for stage 6. It takes a vector rather than
text because triage has already embedded the request in stage 3; re-embedding
here would cost 6.4 ms of the budget for nothing.
"""

import hashlib
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from vesper.capabilities.spec import CapabilitySpec

# How hard an anti-example pushes a capability down once it is winning. One means
# "a request that looks more like the anti-examples cannot be dispatched here".
ANTI_WEIGHT = 1.0

# capability-authoring draws the line here: two capabilities closer than this on
# intent text will fight for the same requests.
OVERLAP_THRESHOLD = 0.85


class Embedder(Protocol):
    """Same protocol the trace store uses. Vectors are L2-normalised."""

    model_name: str
    dim: int

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


@dataclass(frozen=True, slots=True)
class Match:
    """One capability's score for one request, with enough detail to explain it."""

    spec: CapabilitySpec
    score: float  # positive minus the anti penalty; what the resolver ranks on
    positive: float  # best similarity to a description or example
    anti: float  # best similarity to an anti-example, 0.0 when there are none
    matched_text: str  # which text scored ``positive`` — for `trace --explain`

    @property
    def penalised(self) -> bool:
        return self.score < self.positive


class IntentIndex:
    """Vectors for every capability's intent text, and the matmul over them."""

    def __init__(
        self, specs: Sequence[CapabilitySpec], vectors: dict[str, list[float]], model_name: str
    ) -> None:
        import numpy as np

        self._np = np
        self.specs = tuple(specs)
        self.model_name = model_name

        # Rows are grouped by capability, so one slice per capability gives both the
        # per-capability maximum and the text that produced it.
        positives: list[list[float]] = []
        antis: list[list[float]] = []
        self._texts: list[str] = []
        self._positive_slices: list[slice] = []
        self._anti_slices: list[slice] = []

        for spec in self.specs:
            start = len(positives)
            for text in spec.intent.positive_texts:
                positives.append(vectors[text])
                self._texts.append(text)
            self._positive_slices.append(slice(start, len(positives)))

            start = len(antis)
            antis.extend(vectors[text] for text in spec.intent.anti_examples)
            self._anti_slices.append(slice(start, len(antis)))

        dim = len(next(iter(vectors.values()))) if vectors else 0
        self._positive = np.array(positives, dtype=np.float32).reshape(len(positives), dim)
        self._anti = np.array(antis, dtype=np.float32).reshape(len(antis), dim)
        # G2 (2026-11-28): each capability's rows are packed one after another, so a per-
        # capability maximum is one reduceat over them (the loop it replaces cost ~1 ms a rank).
        self._positive_starts = np.array([r.start for r in self._positive_slices], dtype=np.intp)
        self._packed = all(r.stop > r.start for r in self._positive_slices)
        with_anti = [i for i, r in enumerate(self._anti_slices) if r.stop > r.start]
        self._anti_owners = np.array(with_anti, dtype=np.intp)
        self._anti_starts = np.array([self._anti_slices[i].start for i in with_anti], dtype=np.intp)

    def __len__(self) -> int:
        return len(self.specs)

    @classmethod
    def build(
        cls,
        specs: Sequence[CapabilitySpec],
        embedder: Embedder,
        cache: "VectorCache | None" = None,
    ) -> "IntentIndex":
        texts = sorted({text for spec in specs for text in _intent_texts(spec)})
        vectors = cache.get(embedder.model_name, texts) if cache else {}
        missing = [text for text in texts if text not in vectors]
        if missing:
            fresh = dict(zip(missing, embedder.embed(missing), strict=True))
            if cache is not None:
                cache.put(embedder.model_name, fresh)
            vectors |= fresh
        return cls(specs, vectors, embedder.model_name)

    def rank(
        self, vector: Sequence[float], *, limit: int = 5, among: Iterable[str] | None = None
    ) -> tuple[Match, ...]:
        """Rank capabilities against an already-embedded request.

        Takes a vector, not text: the request is embedded once in triage (stage 3)
        and that vector is reused here, so stage 6 stays inside its 10 ms budget.
        """
        if not self.specs:
            return ()
        query = self._np.asarray(vector, dtype=self._np.float32)
        positive_similarities = self._positive @ query
        anti_similarities = self._anti @ query if len(self._anti) else None

        allowed = None if among is None else set(among)
        if self._packed:
            return self._rank_packed(positive_similarities, anti_similarities, limit, allowed)
        matches: list[Match] = []
        for position, spec in enumerate(self.specs):
            if allowed is not None and spec.id not in allowed:
                continue
            rows = self._positive_slices[position]
            window = positive_similarities[rows]
            best = int(window.argmax())
            positive = float(window[best])

            anti_rows = self._anti_slices[position]
            anti = (
                float(anti_similarities[anti_rows].max())
                if anti_similarities is not None and anti_rows.stop > anti_rows.start
                else 0.0
            )
            penalty = ANTI_WEIGHT * max(0.0, anti - positive)
            matches.append(
                Match(
                    spec=spec,
                    score=positive - penalty,
                    positive=positive,
                    anti=anti,
                    matched_text=self._texts[rows.start + best],
                )
            )

        matches.sort(key=lambda match: (-match.score, match.spec.id))
        return tuple(matches[:limit])

    def _rank_packed(self, positive_similarities: Any, anti_similarities: Any, limit: int,
                     allowed: set[str] | None) -> tuple[Match, ...]:  # fmt: skip
        """The same ranking as the loop above, its maxima taken in two reduceats: the same
        float32 values, the first best example on a tie (argmax), the same order."""
        np = self._np
        best_positive = np.maximum.reduceat(positive_similarities, self._positive_starts)
        best_anti = np.zeros(len(self.specs), dtype=np.float32)
        has_anti = np.zeros(len(self.specs), dtype=bool)
        if anti_similarities is not None and len(self._anti_owners):
            best_anti[self._anti_owners] = np.maximum.reduceat(anti_similarities,
                                                               self._anti_starts)  # fmt: skip
            has_anti[self._anti_owners] = True
        scored = []
        for position, spec in enumerate(self.specs):
            if allowed is not None and spec.id not in allowed:
                continue
            positive = float(best_positive[position])
            anti = float(best_anti[position]) if has_anti[position] else 0.0
            penalty = ANTI_WEIGHT * max(0.0, anti - positive)
            scored.append((positive - penalty, spec.id, position, positive, anti))
        scored.sort(key=lambda item: (-item[0], item[1]))
        matches = []
        for score, _, position, positive, anti in scored[:limit]:
            rows = self._positive_slices[position]
            best = int(positive_similarities[rows].argmax())
            matches.append(
                Match(spec=self.specs[position], score=score, positive=positive, anti=anti,
                      matched_text=self._texts[rows.start + best])
            )  # fmt: skip
        return tuple(matches)

    def overlaps(self, threshold: float = OVERLAP_THRESHOLD) -> list[str]:
        """Capability pairs whose intent text is so close they will fight.

        Merge them, or sharpen both descriptions and cross-add anti_examples.
        """
        if not len(self._positive):
            return []
        similarities = self._positive @ self._positive.T
        worst: dict[tuple[int, int], tuple[float, int, int]] = {}

        for left in range(len(self.specs)):
            for right in range(left + 1, len(self.specs)):
                block = similarities[self._positive_slices[left], self._positive_slices[right]]
                if not block.size:
                    continue
                flat = int(block.argmax())
                score = float(block.flat[flat])
                if score > threshold:
                    row, column = divmod(flat, block.shape[1])
                    worst[left, right] = (
                        score,
                        self._positive_slices[left].start + row,
                        self._positive_slices[right].start + column,
                    )

        return [
            f"{self.specs[left].id} and {self.specs[right].id} overlap at cosine {score:.2f} "
            f"({self._texts[row]!r} vs {self._texts[column]!r}); they will fight for the "
            "same requests — merge them or cross-add anti_examples"
            for (left, right), (score, row, column) in sorted(worst.items())
        ]


class VectorCache:
    """Intent vectors on disk, keyed by model and text content.

    Keyed by a hash of the text itself, so an edited example is a cache miss by
    construction — there is no staleness to invalidate.
    """

    _CHUNK = 400  # stay well under SQLite's bound-variable limit

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Plain sqlite3: this stores raw float32 blobs and needs no extension.
        self._conn = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS intent_vectors ("
            "  model TEXT NOT NULL, text_hash TEXT NOT NULL, dim INTEGER NOT NULL,"
            "  vector BLOB NOT NULL, PRIMARY KEY (model, text_hash)) WITHOUT ROWID"
        )

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "VectorCache":
        return self

    def __exit__(self, *exception: object) -> None:
        self.close()

    def get(self, model: str, texts: Sequence[str]) -> dict[str, list[float]]:
        import numpy as np

        by_hash = {_text_hash(text): text for text in texts}
        hashes = list(by_hash)
        found: dict[str, list[float]] = {}
        for start in range(0, len(hashes), self._CHUNK):
            chunk = hashes[start : start + self._CHUNK]
            marks = ", ".join("?" for _ in chunk)
            rows = self._conn.execute(
                "SELECT text_hash, dim, vector FROM intent_vectors "  # noqa: S608  marks are '?'
                f"WHERE model = ? AND text_hash IN ({marks})",
                (model, *chunk),
            ).fetchall()
            for text_hash, dim, blob in rows:
                vector = np.frombuffer(blob, dtype=np.float32)
                if len(vector) == dim:  # a truncated row is treated as a miss
                    found[by_hash[text_hash]] = vector.tolist()
        return found

    def put(self, model: str, vectors: dict[str, list[float]]) -> None:
        import numpy as np

        self._conn.executemany(
            "INSERT OR REPLACE INTO intent_vectors (model, text_hash, dim, vector) "
            "VALUES (?, ?, ?, ?)",
            [
                (
                    model,
                    _text_hash(text),
                    len(vector),
                    np.asarray(vector, dtype=np.float32).tobytes(),
                )
                for text, vector in vectors.items()
            ],
        )


def conflicting_triggers(specs: Sequence[CapabilitySpec]) -> list[str]:
    """Triggers of one capability that fire on another capability's examples.

    A trigger skips the threshold logic entirely, so one that fires on a request
    another capability owns dispatches the wrong thing with full confidence — the
    most damaging failure in the system.

    A trigger with a reader (``when``, 2026-10-25) is read with no application installed
    (``apps.curated_only``): whether the registry loads never depends on the machine.
    """
    from vesper.capabilities.actions.apps import curated_only

    with curated_only():
        return [
            f"{spec.id}: trigger {trigger.regex!r} also fires on {other.id}'s example "
            f"{hits[0]!r}; a trigger skips every threshold, so make it narrower or delete it"
            for spec in specs
            for trigger in spec.intent.triggers
            for other in specs
            if other.id != spec.id
            and (
                hits := [
                    text
                    for text in other.intent.examples
                    if trigger.matches(text) and not _standing_order(other, text)
                ]
            )
        ]


def _standing_order(spec: CapabilitySpec, text: str) -> bool:
    """An example of orders.propose that is a standing order: the resolver gives such words to
    orders.propose alone, whatever another trigger says (core/resolver._standing_order)."""
    from vesper.core import orderwords
    from vesper.core.resolver import ORDER_CAPABILITY

    return spec.id == ORDER_CAPABILITY and orderwords.propose_asked(text) is not None


def _intent_texts(spec: CapabilitySpec) -> tuple[str, ...]:
    return (*spec.intent.positive_texts, *spec.intent.anti_examples)


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
