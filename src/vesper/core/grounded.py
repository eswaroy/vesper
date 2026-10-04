"""Answering from the owner's own files (Phase 5's exit: "what did I decide about X").

When the router has chosen a model answer (``core/router.py``), and a corpus exists, the
question's own vector (stage 6's, so no second embedding) searches the corpus (hybrid BM25 +
dense, ``memory/corpus/retrieve.py``). **The necessity gate** (``needed``) decides from that
evidence whether the files have something to say; if so the excerpts are added to the question
(``memory/corpus/context.py``: additive, ``local_only`` by column) and one **verified** model
call answers: nothing is shown until every citation names an excerpt that was given (one repair,
then one rung up, the cascade's rules). An answer that says the files do not hold it falls back
to the ordinary model answer, so a general question the gate let through is still answered.

**Where it is answered.** The top excerpt decides: when it may not leave this machine
(``local_only``, or rated above NORMAL when indexed), only the local model is asked, with every
excerpt; otherwise the ordinary ladder is asked with the excerpts that may leave, and the answer
says how many were kept back. Without a local model a question whose best excerpt is local-only
is answered without its files rather than sending them (said, and traced).

**Not on the always-run path** (invariant 5): it runs only on the model route, after routing;
retrieval is ~12 ms with the request's vector, the answer a model call. The gate itself is rules
over stored numbers (no model).
"""

import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vesper.core.enums import Tier
from vesper.memory.corpus.context import (
    NOT_FOUND,
    Assembled,
    assemble,
    citation_problems,
    may_leave,
)

# The necessity gate (deliverable 7), measured on corpus slice v1 (Phase 5 handover, 4.7): the
# files are asked when the closest chunk is at most MAX_DENSE_DISTANCE away (cosine, the
# corpus's own embedder), or at most CUE_DENSE_DISTANCE when the words point at the person's own
# work ("did I", "we decided", "my notes"). On the slice: 23 of 31 questions the files answer
# pass, 3 of 51 general questions do (they fall back when the files hold nothing). Fitted on the
# slice, with no held-out set yet (Phase 6): change only with a new measurement, and re-measure
# on live rows (decision_detail.corpus keeps every distance). "BM25 and vectors agree on the top
# chunk" was measured and dropped: it held for 49 of the 51 general questions.
MAX_DENSE_DISTANCE = 0.25
CUE_DENSE_DISTANCE = 0.35
OWN_WORK = re.compile(
    r"\b(?:did|have|had)\s+(?:i|we)\b"
    r"|\b(?:i|we)\s+(?:decided|chose|picked|settled|agreed|wrote|noted|said|planned)\b"
    r"|\b(?:my|our)\s+(?:own\s+)?(?:project|projects|notes|files?|documents?|docs|decisions?"
    r"|repo|repository|code|plans?|writing|drafts?|papers?)\b",
    re.IGNORECASE,
)
MAX_TOKENS = 700
K = 5


@dataclass(frozen=True, slots=True)
class Grounding:
    """What the corpus said about a question, and whether the gate let it through."""

    retrieval: Any  # memory.corpus.retrieve.Retrieval
    use: bool
    reason: str

    def as_trace_detail(self) -> dict[str, Any]:
        return {"use": self.use, "reason": self.reason} | self.retrieval.as_trace_detail()


@dataclass(slots=True)
class GroundedAnswer:
    """A verified answer from the files, or why there is none."""

    status: str  # answered | not_found | failed | blocked
    text: str = ""
    sources: tuple[Any, ...] = ()  # the excerpts given, [1] first
    assembled: Assembled | None = None
    call: Any = None  # core.model_runtime.ModelCall
    duration_ms: float = 0.0
    local: bool = False  # answered on this machine with every excerpt
    notes: tuple[str, ...] = field(default_factory=tuple)

    def as_trace_detail(self) -> dict[str, Any]:
        detail: dict[str, Any] = {"status": self.status, "local": self.local}
        if self.assembled is not None:
            detail |= self.assembled.as_trace_detail()
        return detail


def needed(retrieval: Any) -> tuple[bool, str]:
    """The necessity gate: rules over the question's words and the retrieval's own numbers."""
    if not retrieval.hits:
        return False, "the corpus has nothing for these words"
    best = min((h.dense_distance for h in retrieval.hits if h.dense_distance is not None),
               default=None)  # fmt: skip
    if best is None:
        return False, "no chunk is near in meaning"
    if best <= MAX_DENSE_DISTANCE:
        return True, f"a chunk {best:.3f} from the question (needs <= {MAX_DENSE_DISTANCE})"
    if OWN_WORK.search(retrieval.query) and best <= CUE_DENSE_DISTANCE:
        return True, (
            f"the question is about your own work and a chunk is {best:.3f} from it "
            f"(needs <= {CUE_DENSE_DISTANCE})"
        )
    return False, f"nothing close enough (closest {best:.3f}; needs <= {MAX_DENSE_DISTANCE})"


class Corpus:
    """The corpus as the request path sees it: one store connection, the session's embedder.

    Built by the front door (``cli/session``) on the thread that runs requests; ``open``
    returns None when there is no index yet or it was built with another embedder.
    """

    def __init__(self, store: Any, embedder: Any, reranker: Any = None) -> None:
        from vesper.memory.corpus.retrieve import Retriever

        self.store = store
        self.retriever = Retriever(store, embedder, reranker=reranker)

    @classmethod
    def open(cls, embedder: Any, *, path: Path | None = None, key: Any = None) -> "Corpus | None":
        from vesper.memory.corpus.store import CorpusError, CorpusStore, default_path

        path = path or default_path()
        if not path.is_file():
            return None
        try:
            store = CorpusStore(path, key=key)
        except CorpusError:
            return None
        model, _ = store.embedding_model()
        if model is None or model != getattr(embedder, "model_name", None):
            store.close()
            return None  # empty, or built with another embedder: a query would not compare
        return cls(store, embedder)

    def close(self) -> None:
        self.store.close()

    def ground(self, text: str, vector: Sequence[float] | None = None) -> Grounding:
        retrieval = self.retriever.search(text, k=K, vector=vector)
        use, reason = needed(retrieval)
        return Grounding(retrieval, use, reason)


def answer(
    text: str,
    grounding: Grounding,
    *,
    providers: Sequence[Any],
    runtime_for: Callable[[Sequence[Any]], Any],
    preamble: str | None = None,
    spoken: str | None = None,
    instructions: str | None = None,
    excerpts_label: str | None = None,
    not_found: str = NOT_FOUND,
) -> GroundedAnswer:
    """One verified answer from the excerpts. ``runtime_for(ladder)`` builds the model runtime
    (governor, breaker, egress gate) for the rungs chosen here. ``instructions``,
    ``excerpts_label`` and ``not_found`` are the past conversations' own (``core/past.py``);
    left out, the files' prompt is used, unchanged."""
    started = time.perf_counter()
    hits = grounding.retrieval.hits
    local = [p for p in providers if p.tier is Tier.LOCAL]
    off = [p for p in providers if p.tier is not Tier.LOCAL]
    # Only the local model can answer (offline), or the best excerpt may not leave: on this
    # machine, with every excerpt. Otherwise the ladder, with the excerpts that may leave.
    on_machine = bool(local) and (not off or (bool(hits) and not may_leave(hits[0])))
    system = "\n\n".join(part for part in (preamble, spoken) if part) or None
    wording: dict[str, str] = {}
    if instructions is not None:
        wording["instructions"] = instructions
    if excerpts_label is not None:
        wording["excerpts_label"] = excerpts_label
    built = assemble(text, hits, off_machine=not on_machine, system_preamble=system, **wording)
    notes = list(built.notes)
    if not built.used:
        notes.append("no excerpt could be shown to an available model")
        return GroundedAnswer("not_found", assembled=built, notes=tuple(notes),
                              duration_ms=(time.perf_counter() - started) * 1000)  # fmt: skip
    ladder = local if on_machine else [*off, *local]
    used = len(built.used)

    def check(output: str) -> Any:
        from vesper.core.cascade import Check

        cleaned = output.strip()
        problems = citation_problems(cleaned, used, not_found)
        if problems:
            return Check(False, "; ".join(problems), repairable=True)
        return Check(True, "every citation names an excerpt given", value=cleaned)

    call = runtime_for(ladder).complete(built.messages, check, max_tokens=MAX_TOKENS)
    elapsed = (time.perf_counter() - started) * 1000
    result = call.result
    if result is None:
        return GroundedAnswer("failed", assembled=built, call=call, duration_ms=elapsed,
                              notes=(*notes, call.refused or "no model was allowed"))  # fmt: skip
    if not result.succeeded:
        status = "blocked" if result.blocked is not None else "failed"
        return GroundedAnswer(status, assembled=built, call=call, duration_ms=elapsed,
                              local=on_machine, notes=(*notes, result.error or ""))  # fmt: skip
    value = str(result.value)
    if not re.search(r"\[\d{1,3}\]", value):
        return GroundedAnswer(
            "not_found", value, assembled=built, call=call, duration_ms=elapsed,
            local=on_machine, notes=tuple(notes),
        )  # fmt: skip
    cited = sorted({int(n) for n in re.findall(r"\[(\d{1,3})\]", value)})
    sources = tuple(built.used[n - 1] for n in cited)
    return GroundedAnswer("answered", value, sources, built, call, elapsed, on_machine,
                          tuple(notes))  # fmt: skip


def render(found: GroundedAnswer) -> str:
    """The answer and the sources it cited, as the person reads it."""
    lines = [found.text, "", "From your files:"]
    for number, hit in enumerate(found.assembled.used if found.assembled else (), start=1):
        if hit in found.sources:
            lines.append(f"  [{number}] {hit.citation()}")
    lines.extend(f"  ({note})" for note in found.notes if note)
    return "\n".join(lines)


__all__ = ["NOT_FOUND", "Corpus", "GroundedAnswer", "Grounding", "answer", "needed", "render"]
