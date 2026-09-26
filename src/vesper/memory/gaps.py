"""The wish list: what vesper was asked to do and could not (plan Revision 4).

Every request already lands in the trace store with its outcome, its closest capability and
that capability's score. A request that ended ``no_capability`` or ``unavailable`` is a
capability someone wanted and vesper did not have, so this module reads those rows and
groups them; it writes nothing and adds no column. Typed at the prompt or (from Phase 4)
spoken, a request takes the same path and lands in the same place, tagged by ``entry_point``.

This is the raw material of Flywheel A. Phase 7's gap detector clusters the same rows,
ranks them by frequency times cost and triages each to tool, action or model; this is its
first, plainest form, so the owner can see what to build next from day one.

Three kinds of thing are told apart, because they are fixed differently:

- **do** — an instruction vesper has no capability for: a tool or an action to build.
- **ask** — a question or a request for text: a model's job. From Phase 3 the router sends
  these to a model, so they end ``answered`` and leave the list; the ones still here were
  asked before that, or with no key to answer them.
- **blocked** — a capability fits but cannot run here now (offline, sensitivity, a key).

And two signals say what kind of fix it is: a *near miss* (the closest capability scored
close to the floor) usually wants that capability improved, not a new one, and the
*suggested class* (rules over what the words would change; no model) says whether to write
a TOOL, an ACTION or a plain model answer.
"""

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

DEFAULT_SIMILARITY = 0.82  # cosine above which two requests are "the same wish"
NEAR_MISS = 0.70  # a closest capability this near the floor (0.76) is a near miss
TEXT_PREVIEW = 100

DO, ASK, BLOCKED = "do", "ask", "blocked"
KIND_TITLES = {
    DO: "Things you asked for that vesper cannot do yet",
    ASK: "Questions and writing requests: a model's job, but none answered (no key, or older)",
    BLOCKED: "Capabilities that exist but could not run",
}


@dataclass(frozen=True, slots=True)
class WishRequest:
    trace_id: str
    ts: float
    text: str
    entry_point: str
    kind: str  # do | ask | blocked
    closest: str | None  # the capability the resolver scored highest, dispatched or not
    score: float | None
    reason: str | None  # why a blocked request could not run


@dataclass(slots=True)
class Wish:
    """Requests that mean the same thing."""

    kind: str
    requests: list[WishRequest] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.requests)

    @property
    def latest(self) -> WishRequest:
        return max(self.requests, key=lambda r: r.ts)

    @property
    def first_ts(self) -> float:
        return min(r.ts for r in self.requests)

    @property
    def entry_points(self) -> list[str]:
        return sorted({r.entry_point for r in self.requests})

    @property
    def closest(self) -> tuple[str | None, float | None]:
        """The capability most often closest, and the best score it reached."""
        named = [r for r in self.requests if r.closest]
        if not named:
            return None, None
        top = Counter(r.closest for r in named).most_common(1)[0][0]
        best = max((r.score or 0.0) for r in named if r.closest == top)
        return top, best

    @property
    def near_miss(self) -> bool:
        name, score = self.closest
        return self.kind == DO and name is not None and (score or 0.0) >= NEAR_MISS

    @property
    def suggested(self) -> str:
        return suggest(self.latest.text, self.kind)


@dataclass(frozen=True, slots=True)
class Struggle:
    """An existing capability that stumbled: worth improving before building anything new."""

    capability: str
    executed: int
    failed: int
    needs_input: int
    undone: int
    confused_with: tuple[tuple[str, int], ...]  # (other capability, times asked to choose)

    @property
    def trouble(self) -> int:
        return self.failed + self.needs_input + self.undone + sum(n for _, n in self.confused_with)


def classify_request(row: dict[str, Any]) -> WishRequest:
    """One trace row as a wish, with its kind read from the request's own grammar."""
    from vesper.safety.side_effects import Mood, classify

    text = str(row["raw_text"]).strip()
    if row.get("outcome") == "unavailable":
        kind = BLOCKED
    else:
        moods = classify(text).moods
        # Unclear grammar reads as an instruction, as everywhere else: a request whose
        # clauses were all discarded as pasted code (a formula, say) is still a request.
        kind = ASK if moods and Mood.INSTRUCTION not in moods else DO
    return WishRequest(
        trace_id=row["id"],
        ts=float(row["ts"]),
        text=text,
        entry_point=str(row["entry_point"]),
        kind=kind,
        closest=row.get("matched_capability"),
        score=row.get("match_score"),
        reason=row.get("outcome_reason"),
    )


def suggest(text: str, kind: str) -> str:
    """What sort of thing would satisfy the wish. Rules only: a suggestion, not a decision."""
    from vesper.core.enums import SideEffectLevel
    from vesper.safety.side_effects import classify, rank

    if kind == ASK:
        return "MODEL: a plain answer (the router sends these to a model from Phase 3)"
    if kind == BLOCKED:
        return "no new capability: something stops an existing one running here"
    level = classify(text).level
    if rank(level) >= rank(SideEffectLevel.FILESYSTEM_WRITE):
        return "ACTION: it changes files or applications, so it plans, asks and is undoable"
    if level is SideEffectLevel.NETWORK:
        return "TOOL: it fetches something, so it must declare what leaves the machine"
    return "TOOL: it reads or computes, so it needs no confirmation"


def cluster(
    requests: Sequence[WishRequest],
    embed: Callable[[Sequence[str]], Sequence[Sequence[float]]],
    similarity: float = DEFAULT_SIMILARITY,
) -> list[Wish]:
    """Group requests of one kind that mean the same thing, most-asked first.

    Greedy and order-independent enough for a list a person reads: each request joins the
    nearest group whose centre it matches at ``similarity``, else starts a new one. Exact
    repeats always land together. Blocked requests are grouped by the capability that could
    not run instead, because that is what the person would fix.
    """
    import numpy as np

    wishes: list[Wish] = []
    blocked: dict[str, Wish] = {}
    centres: list[Any] = []  # parallel to `wishes` for non-blocked kinds
    pool = [r for r in requests if r.kind != BLOCKED]
    vectors = np.asarray(embed([r.text for r in pool]), dtype=float) if pool else np.empty((0, 0))
    norms = np.linalg.norm(vectors, axis=1, keepdims=True) if pool else vectors
    vectors = vectors / np.clip(norms, 1e-12, None) if pool else vectors

    for request in requests:
        if request.kind == BLOCKED:
            key = request.closest or "(unknown)"
            blocked.setdefault(key, Wish(BLOCKED)).requests.append(request)
    index = 0
    for request in requests:
        if request.kind == BLOCKED:
            continue
        vector = vectors[index]
        index += 1
        best, best_score = None, similarity
        for position, centre in enumerate(centres):
            if wishes[position].kind != request.kind:
                continue
            score = float(vector @ centre)
            if score >= best_score:
                best, best_score = position, score
        if best is None:
            wishes.append(Wish(request.kind, [request]))
            centres.append(vector.copy())
        else:
            wishes[best].requests.append(request)
            total = centres[best] * (wishes[best].count - 1) + vector
            centres[best] = total / max(float(np.linalg.norm(total)), 1e-12)

    everything = wishes + list(blocked.values())
    everything.sort(key=lambda w: (-w.count, -w.latest.ts))
    return everything


def struggles(rows: Sequence[dict[str, Any]], *, minimum: int = 1) -> list[Struggle]:
    """Existing capabilities that failed, needed more from the person, were undone or were
    confused with another one, worst first. ``rows`` are ``TraceStore.capability_outcomes``."""
    by_capability: dict[str, dict[str, Any]] = {}
    for row in rows:
        entry = by_capability.setdefault(
            row["capability"],
            {"executed": 0, "failed": 0, "needs_input": 0, "undone": 0, "confused": Counter()},
        )
        outcome, count = row["outcome"], int(row["n"])
        if outcome == "executed":
            entry["executed"] += count
            entry["undone"] += int(row.get("undone") or 0)
        elif outcome in {"failed", "needs_input"}:
            entry[outcome] += count
        elif outcome == "ambiguous" and row.get("runner_up"):
            entry["confused"][row["runner_up"]] += count
    found = [
        Struggle(
            capability,
            data["executed"],
            data["failed"],
            data["needs_input"],
            data["undone"],
            tuple(data["confused"].most_common()),
        )
        for capability, data in by_capability.items()
    ]
    found = [s for s in found if s.trouble >= minimum]
    return sorted(found, key=lambda s: (-s.trouble, s.capability))


def preview(text: str, width: int = TEXT_PREVIEW) -> str:
    one_line = " ".join(text.split())
    return one_line if len(one_line) <= width else one_line[: width - 3] + "..."
