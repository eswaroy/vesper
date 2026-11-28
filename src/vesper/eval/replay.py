"""The replay harness (plan sections 26 and 32): stored requests against the current code.

``vesper replay <id>`` takes one recorded request and decides it again with the registry,
thresholds and router this checkout holds, then prints the stored decision beside the new one.
``vesper replay --last 30d`` does it for every live request in a window and counts what would
change. It is how a routing change is looked at against real traffic before it ships; the
golden set (``vesper eval``) stays the gate, because it is stable and this window is not.

**Read-only by construction** (evaluation skill): only the deciding stages run (side-effect
rules, resolution, the router). Nothing executes, no model is called, nothing is written, not
even a trace. The request's vector is the one stored with it when it was embedded by the same
model (so the replay sees exactly the input the decision saw); otherwise it is embedded afresh
and the result says so.

The candidate policy is the code being run: change the thresholds, a spec's examples or a
router rule, replay, and read the differences. Without logged exploration a replay says only
what the new policy would have *decided*, never how those decisions would have turned out
(ml-training: that needs propensities and IPS).
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from vesper.memory.sqlite import Connection

# resolution_path -> verdict, for rows written before migration 10 kept the verdict itself
_VERDICT_BY_PATH = {
    "trigger": "dispatch",
    "embedding": "dispatch",
    "rerank": "dispatch",
    "model": "dispatch",
    "clarify": "clarify",
    "planner": "multi_step",
    "unavailable": "unavailable",
    "none": "no_capability",
    "cache": "no_capability",  # a cache hit follows the model route, which follows no match
}


@dataclass(frozen=True, slots=True)
class Decision:
    verdict: str
    route: str | None
    capability: str | None  # the dispatched capability; None when nothing was dispatched
    score: float | None
    # The stored request was then read by a model (core/interpreter.py, 2026-10-03): only the
    # rules' own verdict, kept beside it, is compared (replay calls no model). "unknown" when
    # the row is older than that record and cannot be compared.
    read_by_model: bool = False


@dataclass(frozen=True, slots=True)
class Replayed:
    trace_id: str
    ts: float
    text_length: int
    stored: Decision
    now: Decision
    reason_now: str
    vector_source: str  # "stored" or "embedded"

    @property
    def comparable(self) -> bool:
        return self.stored.verdict != "unknown"

    @property
    def changed(self) -> bool:
        if self.stored.read_by_model:
            return self.comparable and self.stored.verdict != self.now.verdict
        # A cache hit is served only after the router chose a model: the same decision.
        route = "model" if self.stored.route == "cache" else self.stored.route
        return (self.stored.verdict, self.stored.capability) != (
            self.now.verdict,
            self.now.capability,
        ) or (route is not None and route != self.now.route)


def replayable(conn: Connection, since: float) -> list[dict[str, Any]]:
    """Live top-level requests that went through resolution, oldest first.

    Left out: `vesper ask` and `:ask` rows (a model was asked directly, nothing was
    resolved), `vesper undo` (a command), rows with no words, and "do it again" (decided from
    the session's last request, which the resolver never saw), ambient triggers (their
    capability was chosen by the trigger), and `vesper mcp serve` calls (a preset: the other agent
    named the tool; replaying their words had counted 54 changes that were never decisions, G2).
    """
    rows = conn.execute(
        "SELECT id, ts, entry_point, raw_text, route, resolution_path, matched_capability, "
        "match_score, sensitivity, decision_detail FROM traces_live "
        "WHERE parent_id IS NULL AND ts >= ? "
        "AND raw_text IS NOT NULL AND raw_text != '' AND coalesce(executed, '') != 'vesper.undo' "
        "AND NOT (resolution_path = 'none' AND match_score IS NULL) "
        "AND resolution_path IS NOT 'session' AND entry_point NOT LIKE 'trigger:%' "
        "AND entry_point != 'mcp' ORDER BY ts",
        (since,),
    ).fetchall()
    return [dict(row) for row in rows]


def stored_decision(row: dict[str, Any]) -> Decision:
    import json

    detail = row.get("decision_detail")
    if isinstance(detail, str):
        detail = json.loads(detail)
    reading = (detail or {}).get("interpreter")
    if isinstance(reading, dict):
        rules = reading.get("rules_verdict") or "unknown"
        return Decision(rules, None, None, row.get("match_score"), read_by_model=True)
    verdict = (detail or {}).get("verdict") or _VERDICT_BY_PATH.get(
        row.get("resolution_path") or "none", "no_capability"
    )
    capability = row.get("matched_capability") if verdict == "dispatch" else None
    return Decision(verdict, row.get("route"), capability, row.get("match_score"))


def stored_vector(conn: Connection, trace_id: str, model_name: str) -> list[float] | None:
    """The vector stored with the trace, when the same model made it."""
    import struct

    found = conn.execute(
        "SELECT model FROM trace_embeddings WHERE trace_id = ?", (trace_id,)
    ).fetchone()
    if found is None or found[0] != model_name:
        return None
    row = conn.execute("SELECT embedding FROM trace_vec WHERE trace_id = ?", (trace_id,)).fetchone()
    if row is None:
        return None
    blob = row[0]
    return list(struct.unpack(f"{len(blob) // 4}f", blob))


def _answer_in_focus(conn: Connection, row: dict[str, Any]) -> bool:
    """Whether the request was made right after a model's answer in its conversation, as the
    request path decides it now (``memory/conversation_memory``, 2026-10-16; with the memory's
    default settings): read from the rows before it, so replay sees the follow-up rule too."""
    from vesper.memory import conversation_memory as memory

    text, entry_point = row.get("raw_text") or "", row.get("entry_point") or ""
    if entry_point not in memory.FAMILIES or not memory.follows_up(text):
        return False
    found = memory.newest_answer(conn, entry_point, float(row["ts"]), exclude=row["id"])
    return found is not None


def replay(
    rows: Sequence[dict[str, Any]], conn: Connection, *, registry: Any, embedder: Any
) -> list[Replayed]:
    """Decide each stored request again. Runs no capability and calls no model."""
    from vesper.core.enums import Sensitivity
    from vesper.core.resolver import Resolver, Verdict
    from vesper.core.router import decide_route
    from vesper.safety.side_effects import classify

    resolver = Resolver(registry)
    results = []
    for row in rows:
        text = row["raw_text"]
        vector = stored_vector(conn, row["id"], getattr(embedder, "model_name", ""))
        source = "stored"
        if vector is None:
            vector, source = list(embedder.embed([text])[0]), "embedded"
        sensitivity = Sensitivity(row["sensitivity"]) if row.get("sensitivity") else None
        resolution = resolver.resolve(text, vector, sensitivity=sensitivity)
        route = decide_route(
            resolution, classify(text), text, answer_in_focus=_answer_in_focus(conn, row)
        )
        now = Decision(
            str(resolution.verdict),
            str(route.route),
            resolution.capability.id if resolution.verdict is Verdict.DISPATCH else None,
            round(resolution.top.score, 4) if resolution.top else None,
        )
        results.append(
            Replayed(
                row["id"], row["ts"], len(text), stored_decision(row), now,
                resolution.reason, source,
            )
        )  # fmt: skip
    return results


def summary(results: Sequence[Replayed]) -> dict[str, Any]:
    """How many decisions would change, and between which outcomes."""
    moves: Counter[str] = Counter()
    for result in results:
        if result.changed:
            before = result.stored.capability or result.stored.verdict
            after = result.now.capability or result.now.verdict
            moves[f"{before} -> {after}"] += 1
    return {
        "replayed": len(results),
        "changed": sum(1 for result in results if result.changed),
        "embedded_afresh": sum(1 for result in results if result.vector_source == "embedded"),
        "read_by_model": sum(1 for result in results if result.stored.read_by_model),
        "not_comparable": sum(1 for result in results if not result.comparable),
        "moves": dict(moves.most_common()),
    }
