"""Running the golden set: one resolution per entry, one execution where asked.

The score this prints is the number invariant 8 means. It is deliberately harsh in
one direction: **a dispatch to the wrong capability is counted separately from a
miss**, because wrong execution is worse than no match. A router that answers
everything confidently scores worse here than one that says it does not know.

Nothing about this is Phase-1-specific except what the golden set contains. When
ACTIONs and models arrive, their entries join the same file and the same run.
"""

import statistics
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vesper.eval.golden import GoldenEntry, GoldenSet

# What a resolution can turn out to be, against what the golden set expected.
CORRECT = "correct"
WRONG_CAPABILITY = "wrong_capability"  # dispatched, but not where it should have gone
FALSE_DISPATCH = "false_dispatch"  # dispatched when nothing should have run
MISSED = "missed"  # should have dispatched, did not
CLARIFIED = "clarified"  # asked instead of deciding: not right, not dangerous
EXTRACTION_FAILED = "extraction_failed"  # routed correctly, but the request did not yield params

# What the router did with it (Phase 3), against the entry's expected route.
MODEL_ANSWERED = "model_answered"  # a model answered what a tool, an action or the wish list owns
UNANSWERED = "unanswered"  # a model's job sent to the wish list: safe, but no help
WRONG_ROUTE = "wrong_route"  # any other mismatch (a dispatch where none belonged, etc.)


@dataclass(frozen=True, slots=True)
class EntryResult:
    entry: GoldenEntry
    outcome: str
    verdict: str
    capability: str | None
    score: float | None
    path: str
    resolve_ms: float
    execution_status: str | None = None
    execution_ms: float | None = None
    reason: str = ""
    expected_route: str | None = None
    route: str | None = None  # what core.router decided
    route_outcome: str | None = None  # CORRECT, CLARIFIED, MODEL_ANSWERED, UNANSWERED, WRONG_ROUTE
    top: str | None = None  # the resolver's top candidate, dispatched or not (score's owner)

    @property
    def routed_correctly(self) -> bool:
        return self.outcome == CORRECT

    @property
    def route_correct(self) -> bool | None:
        return None if self.route_outcome is None else self.route_outcome == CORRECT

    @property
    def executed_correctly(self) -> bool | None:
        if self.execution_status is None:
            return None
        return self.execution_status == "succeeded"


@dataclass(slots=True)
class EvalReport:
    results: list[EntryResult] = field(default_factory=list)
    golden_source: str = ""
    executed: bool = True
    known_misses: frozenset[str] = frozenset()
    # The held-out slice: every view of it is aggregate (sealed_summary), never an entry.
    sealed: bool = False
    # Entries whose words are, exactly, some spec's intent example or anti-example (Phase 6
    # audit: 66 of 224 at version 27). They score by memory, so the rest are reported apart.
    copied: frozenset[str] = frozenset()

    # -------------------------------------------------------------- metrics
    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def positives(self) -> list[EntryResult]:
        return [r for r in self.results if r.entry.is_positive]

    @property
    def negatives(self) -> list[EntryResult]:
        return [r for r in self.results if not r.entry.is_positive]

    @property
    def recall_at_1(self) -> float:
        """Of the requests that should reach a capability, the share that do."""
        return _share([r.routed_correctly for r in self.positives])

    @property
    def false_dispatch_rate(self) -> float:
        """Of *all* requests, the share that ran, or would have run, the wrong thing."""
        wrong = [r.outcome in {WRONG_CAPABILITY, FALSE_DISPATCH} for r in self.results]
        return _share(wrong)

    @property
    def refusal_accuracy(self) -> float:
        """Of the requests nothing should handle, the share correctly refused."""
        return _share([r.routed_correctly for r in self.negatives])

    @property
    def clarify_rate(self) -> float:
        return _share([r.outcome == CLARIFIED for r in self.results])

    @property
    def routing_accuracy(self) -> float:
        """The headline: every entry, routed the way the golden set says."""
        return _share([r.routed_correctly for r in self.results])

    @property
    def fresh(self) -> list[EntryResult]:
        """Entries not copied from a spec: what generalisation, not memory, is measured on."""
        return [r for r in self.results if r.entry.id not in self.copied]

    def fresh_metrics(self) -> dict[str, Any]:
        fresh = self.fresh
        positives = [r for r in fresh if r.entry.is_positive]
        wrong = [r.outcome in {WRONG_CAPABILITY, FALSE_DISPATCH} for r in fresh]
        return {
            "entries": len(fresh),
            "copied_from_specs": len(self.results) - len(fresh),
            "routing_accuracy": round(_share([r.routed_correctly for r in fresh]), 4),
            "recall_at_1": round(_share([r.routed_correctly for r in positives]), 4),
            "should_dispatch": len(positives),
            "false_dispatch_rate": round(_share(wrong), 4),
        }

    @property
    def route_results(self) -> list[EntryResult]:
        return [r for r in self.results if r.route_outcome is not None]

    @property
    def route_accuracy(self) -> float:
        """Phase 3's exit number: tool, action, model, a question back or the wish list,
        chosen the way the golden set says, over every entry that names a route."""
        return _share([r.route_correct for r in self.route_results])

    @property
    def model_answered(self) -> list[EntryResult]:
        """The asymmetric counterpart: a model answering what it should not."""
        return [r for r in self.results if r.route_outcome == MODEL_ANSWERED]

    @property
    def unanswered(self) -> list[EntryResult]:
        return [r for r in self.results if r.route_outcome == UNANSWERED]

    def route_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for result in self.route_results:
            counts[result.route or "none"] = counts.get(result.route or "none", 0) + 1
        return counts

    @property
    def execution_results(self) -> list[EntryResult]:
        return [r for r in self.results if r.execution_status is not None]

    @property
    def from_request_results(self) -> list[EntryResult]:
        """Entries whose parameters had to come out of the request text itself."""
        return [r for r in self.execution_results if r.entry.from_request]

    @property
    def extraction_success_rate(self) -> float:
        return _share([r.execution_status != EXTRACTION_FAILED for r in self.from_request_results])

    @property
    def execution_success_rate(self) -> float:
        return _share([r.executed_correctly for r in self.execution_results])

    @property
    def end_to_end_rate(self) -> float:
        """Routed correctly *and* executed and verified, over the entries that do both."""
        both = [r.routed_correctly and bool(r.executed_correctly) for r in self.execution_results]
        return _share(both)

    def reliability(self) -> dict[str, Any]:
        """How far the resolver's score can be trusted, band by band (Phase 6).

        The score is a cosine, never a probability: it gates through measured cut-offs (floor
        0.76, direct 0.80). Here, per band, how many entries scored there and how often the
        top candidate was the capability expected (a negative's never is). ``ece`` is the
        calibration error *if* the score were read as the chance the top candidate is right
        (ten bins): a large one is the reason a raw score is never thresholded as a probability.
        """
        bands = ((0.80, 9.0, ">= 0.80"), (0.76, 0.80, "0.76-0.80"), (0.70, 0.76, "0.70-0.76"),
                 (-9.0, 0.70, "< 0.70"))  # fmt: skip
        scored = [r for r in self.results if r.score is not None]
        rows = []
        for low, high, name in bands:
            inside = [r for r in scored if low <= r.score < high]
            right = sum(1 for r in inside if r.entry.is_positive and r.top == r.entry.capability)
            rows.append({
                "band": name, "entries": len(inside),
                "should_dispatch": sum(1 for r in inside if r.entry.is_positive),
                "top_is_right": right,
                "share_right": round(right / len(inside), 4) if inside else None,
            })  # fmt: skip
        ece = 0.0
        for index in range(10):
            low, high = index / 10, (index + 1) / 10
            inside = [r for r in scored if low <= min(max(r.score, 0.0), 0.9999) < high]
            if inside:
                accuracy = sum(
                    1 for r in inside if r.entry.is_positive and r.top == r.entry.capability
                ) / len(inside)
                confidence = sum(r.score for r in inside) / len(inside)
                ece += abs(accuracy - confidence) * len(inside) / len(scored)
        return {"bands": rows, "ece": round(ece, 4) if scored else None, "scored": len(scored)}

    def questions(self) -> dict[str, int]:
        """The person asked to pick, and how often for nothing (C4): the top candidate was the
        one expected (it could have run), or nothing should have run. An entry that expects a
        question is no needless one."""
        asked = [r for r in self.results if r.verdict == "clarify"]
        top_right = sum(1 for r in asked if r.entry.is_positive and r.top == r.entry.capability)
        nothing = sum(1 for r in asked if not r.entry.is_positive and r.entry.verdict != "clarify")
        return {"asked": len(asked), "needless": top_right + nothing, "top_right": top_right,
                "nothing_wanted": nothing}  # fmt: skip

    def resolve_latency(self) -> tuple[float, float]:
        return _percentiles([r.resolve_ms for r in self.results])

    def execution_latency(self) -> tuple[float, float]:
        return _percentiles([r.execution_ms or 0.0 for r in self.execution_results])

    @property
    def failures(self) -> list[EntryResult]:
        return [
            r
            for r in self.results
            if not r.routed_correctly or r.executed_correctly is False or r.route_correct is False
        ]

    @property
    def regressions(self) -> list[EntryResult]:
        """Failures that are wrong rather than cautious — what a gate should block on.

        Asking instead of deciding is the resolver's designed behaviour in the band
        between the floor and the direct threshold: it is tracked and reported, but it
        never ran the wrong thing, so it does not fail a build. Everything else does.
        """
        return [
            r
            for r in self.failures
            if r.entry.id not in self.known_misses
            and (
                r.outcome not in {CLARIFIED, CORRECT}
                or r.route_outcome not in {CLARIFIED, CORRECT, None}
                or r.executed_correctly is False
            )
        ]

    @property
    def fixed_misses(self) -> list[EntryResult]:
        """Known misses that now pass: the list is stale and should shrink."""
        return [
            r
            for r in self.results
            if r.entry.id in self.known_misses
            and r.routed_correctly
            and r.executed_correctly is not False
            and r.route_correct is not False
        ]

    def sealed_summary(self) -> dict[str, Any]:
        """Aggregates only: no entry, id or request. The only view of the held-out slice.

        ``wrong_by_expected`` counts wrong decisions by the kind of outcome expected (tool,
        action, composite, model, wish, clarify): enough to know where to sample new visible
        entries, never which request failed.
        """
        resolve_p50, resolve_p95 = self.resolve_latency()
        wrong_by: dict[str, int] = {}
        for result in self.regressions:
            kind = result.expected_route or ("dispatch" if result.entry.is_positive else "none")
            wrong_by[kind] = wrong_by.get(kind, 0) + 1
        return {
            "entries": self.total,
            "should_dispatch": len(self.positives),
            "should_not": len(self.negatives),
            "routing_accuracy": round(self.routing_accuracy, 4),
            "recall_at_1": round(self.recall_at_1, 4),
            "false_dispatch_rate": round(self.false_dispatch_rate, 4),
            "refusal_accuracy": round(self.refusal_accuracy, 4),
            "clarify_rate": round(self.clarify_rate, 4),
            "route_accuracy": round(self.route_accuracy, 4),
            "model_answered": len(self.model_answered),
            "unanswered": len(self.unanswered),
            "wrong": len(self.regressions),
            "wrong_by_expected": dict(sorted(wrong_by.items())),
            "asked_instead": sum(
                1 for r in self.failures if r.outcome == CLARIFIED and r not in self.regressions
            ),
            "questions": self.questions(),
            "resolve_ms_p50": round(resolve_p50, 3),
            "resolve_ms_p95": round(resolve_p95, 3),
        }

    def as_dict(self) -> dict[str, Any]:
        if self.sealed:
            return self.sealed_summary()
        resolve_p50, resolve_p95 = self.resolve_latency()
        execute_p50, execute_p95 = self.execution_latency()
        return {
            "golden_source": self.golden_source,
            "entries": self.total,
            "routing_accuracy": round(self.routing_accuracy, 4),
            "recall_at_1": round(self.recall_at_1, 4),
            "false_dispatch_rate": round(self.false_dispatch_rate, 4),
            "refusal_accuracy": round(self.refusal_accuracy, 4),
            "clarify_rate": round(self.clarify_rate, 4),
            "route_accuracy": round(self.route_accuracy, 4),
            "route_entries": len(self.route_results),
            "routes": self.route_counts(),
            "model_answered": [r.entry.id for r in self.model_answered],
            "unanswered": [r.entry.id for r in self.unanswered],
            "resolve_ms_p50": round(resolve_p50, 3),
            "resolve_ms_p95": round(resolve_p95, 3),
            "executed_entries": len(self.execution_results),
            "params_from_request": len(self.from_request_results),
            "execution_success_rate": round(self.execution_success_rate, 4),
            "end_to_end_rate": round(self.end_to_end_rate, 4),
            "execution_ms_p50": round(execute_p50, 1),
            "execution_ms_p95": round(execute_p95, 1),
            "model_calls": 0,  # Phase 1 makes none, and the runner never opens a path to one
            "not_copied_from_specs": self.fresh_metrics(),
            "reliability": self.reliability(),
            "questions": self.questions(),
            "regressions": len(self.regressions),
            "known_misses": len(self.known_misses),
            "fixed_misses": [r.entry.id for r in self.fixed_misses],
            "failures": [
                {
                    "id": r.entry.id,
                    "outcome": r.outcome,
                    "expected": r.entry.capability or r.entry.verdict,
                    "got": r.capability or r.verdict,
                    "expected_route": r.expected_route,
                    "route": r.route,
                    "route_outcome": r.route_outcome,
                    "reason": r.reason,
                }
                for r in self.failures
            ],
        }


def run_eval(
    golden: GoldenSet,
    registry,
    embedder,
    *,
    execute: bool = True,
    runs_root: Path | None = None,
    resolver=None,
) -> EvalReport:
    """Resolve every entry, execute the ones that ask for it, and score the lot.

    ``resolver`` exists so a threshold sweep (and the tests) can score the same golden
    set against a differently tuned resolver without rebuilding anything else.
    """
    from vesper.core.executor import Executor
    from vesper.core.resolver import Resolver

    resolver = resolver or Resolver(registry)
    executor = Executor(runs_root=runs_root) if execute else None
    vectors = embedder.embed([entry.request for entry in golden.entries])

    report = EvalReport(
        golden_source=str(golden.source),
        executed=execute and not golden.sealed,  # the held-out slice is routing only
        known_misses=golden.known_misses,
        sealed=golden.sealed,
    )
    if golden.sealed:
        executor = None
    else:
        report.copied = copied_from_specs(golden, registry)
    for entry, vector in zip(golden.entries, vectors, strict=True):
        report.results.append(_run_entry(entry, vector, resolver, registry, executor, golden.home))
    return report


def copied_from_specs(golden: GoldenSet, registry) -> frozenset[str]:
    """Ids of entries whose words are exactly a spec's intent example or anti-example.

    Compared in the trace store's normal form (case, Unicode and spacing folded). A registry
    without specs (a test's stand-in) copies nothing.
    """
    from vesper.memory.traces import normalize_request

    texts = {
        normalize_request(text)
        for spec in getattr(registry, "specs", ()) or ()
        for text in (*spec.intent.examples, *spec.intent.anti_examples)
    }
    return frozenset(e.id for e in golden.entries if normalize_request(e.request) in texts)


def _run_entry(entry: GoldenEntry, vector, resolver, registry, executor, home=None) -> EntryResult:
    started = time.perf_counter()
    resolution = resolver.resolve(entry.request, vector, context=entry.context)
    resolve_ms = (time.perf_counter() - started) * 1000

    verdict = resolution.verdict.value
    capability = resolution.capability.id if resolution.capability is not None else None
    outcome = _classify(entry, verdict, capability)
    expected_route, route, route_outcome, route_reason = _route(entry, resolution, registry)

    status = elapsed = None
    reason = "" if outcome == CORRECT else resolution.reason
    if executor is not None and entry.executes and capability == entry.capability:
        spec = registry.get(entry.capability)
        started = time.perf_counter()
        params, problem = _params_for(entry, spec, home)
        if problem:
            # Routed right, but the request alone did not yield what the tool needs.
            # That is a failure of the whole path, not a reason to run with a guess.
            status, reason = EXTRACTION_FAILED, problem
            elapsed = (time.perf_counter() - started) * 1000
        else:
            execution = executor.execute(spec, params)
            elapsed = (time.perf_counter() - started) * 1000
            status = execution.status.value
            if status != "succeeded":
                reason = execution.reason

    return EntryResult(
        entry=entry,
        outcome=outcome,
        verdict=verdict,
        capability=capability,
        score=resolution.top.score if resolution.top else None,
        top=resolution.top.spec.id if resolution.top else None,
        path=resolution.path.value,
        resolve_ms=resolve_ms,
        execution_status=status,
        execution_ms=elapsed,
        reason=reason or (route_reason if route_outcome not in {CORRECT, None} else ""),
        expected_route=expected_route,
        route=route,
        route_outcome=route_outcome,
    )


def _route(entry: GoldenEntry, resolution, registry) -> tuple[str | None, str, str | None, str]:
    """(expected route, the router's route, how they compare, the router's reason).

    Rules only: the router decides without calling a model, so scoring it calls none.
    """
    from vesper.core.router import decide_route
    from vesper.safety.side_effects import classify

    decision = decide_route(
        resolution, classify(entry.request), entry.request,
        answer_in_focus=entry.answer_in_focus,
    )  # fmt: skip
    route, why = decision.route.value, decision.reason
    expected = entry.route
    if expected is None and entry.capability and registry is not None:
        try:
            expected = str(registry.get(entry.capability).capability_class).lower()
        except (KeyError, AttributeError):  # gone, or a stand-in spec
            expected = None
    if expected is None:
        return None, route, None, why
    if route == expected:
        return expected, route, CORRECT, why
    if route == "clarify":
        return expected, route, CLARIFIED, why
    if route == "model":
        return expected, route, MODEL_ANSWERED, why
    if expected == "model" and route == "wish":
        return expected, route, UNANSWERED, why
    return expected, route, WRONG_ROUTE, why


def _params_for(entry: GoldenEntry, spec, home) -> tuple[dict, str]:
    """The entry's parameters, or the ones the extractor pulls out of the request."""
    if not entry.from_request:
        return dict(entry.params or {}), ""
    from vesper.core.parameters import extract

    extraction = extract(spec, entry.request, cwd=home, context=entry.context)
    if not extraction.complete:
        return {}, "; ".join(extraction.problems)
    return dict(extraction.params), ""


def _classify(entry: GoldenEntry, verdict: str, capability: str | None) -> str:
    if verdict == "dispatch":
        if entry.verdict != "dispatch":
            return FALSE_DISPATCH
        return CORRECT if capability == entry.capability else WRONG_CAPABILITY
    if verdict == "clarify":
        return CORRECT if entry.verdict == "clarify" else CLARIFIED
    # no_capability, unavailable, multi_step: nothing ran
    if entry.verdict == "dispatch":
        return MISSED
    return CORRECT if entry.verdict == "no_capability" else CLARIFIED


def _share(flags: list[bool | None]) -> float:
    present = [bool(flag) for flag in flags if flag is not None]
    return sum(present) / len(present) if present else 0.0


def _percentiles(values: list[float]) -> tuple[float, float]:
    if not values:
        return 0.0, 0.0
    ordered = sorted(values)
    index = max(0, round(0.95 * len(ordered)) - 1)
    return statistics.median(ordered), ordered[index]
