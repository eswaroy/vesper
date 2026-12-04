"""Formatting an evaluation. Text for a person, a dict for anything automated.

The failures are printed in full, always. A score with the failing entries hidden
behind a flag is a score nobody acts on.
"""

from vesper.eval.runner import (
    CLARIFIED,
    EXTRACTION_FAILED,
    FALSE_DISPATCH,
    MISSED,
    MODEL_ANSWERED,
    UNANSWERED,
    WRONG_CAPABILITY,
    WRONG_ROUTE,
    EvalReport,
)

_STATUS_LABEL = {EXTRACTION_FAILED: "no parameters"}
_OUTCOME_LABEL = {
    WRONG_CAPABILITY: "wrong capability",
    FALSE_DISPATCH: "false dispatch",
    MISSED: "missed",
    CLARIFIED: "asked instead",
    MODEL_ANSWERED: "model answered",
    UNANSWERED: "not answered",
    WRONG_ROUTE: "wrong route",
}


def format_sealed(report: EvalReport, *, slice_hash: str, gone: int = 0, stale: int = 0) -> str:
    """The held-out slice (eval/holdout.py), in aggregate: never an entry, an id or a request."""
    summary = report.sealed_summary()
    wrong_by = ", ".join(f"{kind} {n}" for kind, n in summary["wrong_by_expected"].items())
    lines = [
        f"held-out slice (sealed: your own requests, labelled by you, never shown; "
        f"{slice_hash[:12]})",
        f"{summary['entries']} entries: {summary['should_dispatch']} should dispatch, "
        f"{summary['should_not']} should not",
        f"  routing accuracy      {_pct(summary['routing_accuracy'])}",
        f"  recall@1              {_pct(summary['recall_at_1'])}",
        f"  false dispatch        {_pct(summary['false_dispatch_rate'])}",
        f"  refusal accuracy      {_pct(summary['refusal_accuracy'])}",
        f"  route accuracy        {_pct(summary['route_accuracy'])}",
        f"  wrong decisions       {summary['wrong']:3}" + (f"   ({wrong_by})" if wrong_by else ""),
        f"  asked instead         {summary['asked_instead']:3}",
        f"  needless questions    {summary['questions']['needless']:3} of "
        f"{summary['questions']['asked']} asked",
    ]
    if gone or stale:
        lines.append(
            f"  not scored            {gone} forgotten or purged since labelled, "
            f"{stale} naming a capability no longer registered"
        )
    return "\n".join(lines)


def format_report(report: EvalReport) -> str:
    if report.sealed:
        raise ValueError("a sealed slice is reported only by format_sealed, in aggregate")
    resolve_p50, resolve_p95 = report.resolve_latency()
    lines = [
        f"golden set: {report.golden_source}",
        f"{report.total} entries: {len(report.positives)} should dispatch, "
        f"{len(report.negatives)} should not",
        "",
        f"  routing accuracy      {_pct(report.routing_accuracy)}   "
        f"({_count(report.results, lambda r: r.routed_correctly)}/{report.total})",
        f"  recall@1              {_pct(report.recall_at_1)}   "
        f"({_count(report.positives, lambda r: r.routed_correctly)}/{len(report.positives)})",
        f"  false dispatch        {_pct(report.false_dispatch_rate)}   "
        "(wrong execution is worse than no match)",
        f"  refusal accuracy      {_pct(report.refusal_accuracy)}   "
        f"({_count(report.negatives, lambda r: r.routed_correctly)}/{len(report.negatives)})",
        f"  asked to clarify      {_pct(report.clarify_rate)}",
    ]
    if report.copied:
        fresh = report.fresh_metrics()
        lines += [
            f"  not copied from a spec: routing {_pct(fresh['routing_accuracy']).strip()}, "
            f"recall@1 {_pct(fresh['recall_at_1']).strip()} of {fresh['should_dispatch']}, "
            f"false dispatch {_pct(fresh['false_dispatch_rate']).strip()} "
            f"({fresh['entries']} entries; {fresh['copied_from_specs']} are word for word a "
            "spec's own example or anti-example)",
        ]
    if report.route_results:
        routes = ", ".join(f"{name} {n}" for name, n in sorted(report.route_counts().items()))
        lines += [
            "",
            f"  route accuracy        {_pct(report.route_accuracy)}   "
            f"({_count(report.route_results, lambda r: bool(r.route_correct))}"
            f"/{len(report.route_results)})   tool, action, model, clarify or the wish list",
            f"  routes chosen         {routes}",
            f"  model answered wrongly {len(report.model_answered):3}   "
            "(a model answering a tool's, an action's or the wish list's request)",
            f"  model's job unanswered {len(report.unanswered):3}   (sent to the wish list)",
        ]
    lines += [
        f"  resolve latency       p50 {resolve_p50:.2f} ms   p95 {resolve_p95:.2f} ms",
    ]
    questions = report.questions()
    lines.append(
        f"  needless questions    {questions['needless']} of {questions['asked']} asked "
        f"(the top was the one expected {questions['top_right']}, nothing should have run "
        f"{questions['nothing_wanted']})"
    )
    reliability = report.reliability()
    if reliability["scored"]:
        bands = "; ".join(
            f"{b['band']} {b['top_is_right']}/{b['entries']}" for b in reliability["bands"]
        )
        lines += [
            f"  score reliability     top candidate right, by band: {bands}",
            f"                        ECE {reliability['ece']:.3f} if the score were a "
            "probability (it is a cosine: cut-offs are measured, never read as one)",
        ]

    if report.execution_results:
        execute_p50, execute_p95 = report.execution_latency()
        succeeded = _count(report.execution_results, lambda r: bool(r.executed_correctly))
        lines += [
            "",
            f"  executed              {len(report.execution_results)} entries, "
            f"{succeeded} verified",
            f"  end to end            {_pct(report.end_to_end_rate)}",
            f"  parameters from text  {_pct(report.extraction_success_rate)}   "
            f"({len(report.from_request_results)} entries typed as a person would)",
            f"  execution latency     p50 {execute_p50:.0f} ms   p95 {execute_p95:.0f} ms",
        ]
    lines += ["", "  model calls           0"]

    if report.failures:
        known = sum(1 for r in report.failures if r.entry.id in report.known_misses)
        asked = len(report.failures) - len(report.regressions) - known
        lines += [
            "",
            f"failures ({len(report.failures)}): {len(report.regressions)} wrong, "
            f"{asked} asked instead of deciding, {known} known and recorded",
        ]
        for result in report.failures:
            expected = result.entry.capability or result.entry.verdict
            got = result.capability or result.verdict
            label = _OUTCOME_LABEL.get(result.outcome, result.outcome)
            if result.routed_correctly and result.route_correct is False:
                label = _OUTCOME_LABEL.get(result.route_outcome, result.route_outcome)
                expected, got = f"route {result.expected_route}", f"route {result.route}"
            if result.entry.id in report.known_misses:
                label = f"{label} (known)"
            if result.executed_correctly is False:
                label = _STATUS_LABEL.get(
                    result.execution_status, f"execution {result.execution_status}"
                )
            lines.append(f"  {result.entry.id:10} {label:18} expected {expected}, got {got}")
            lines.append(f"             {_first_line(result.reason)}")
            lines.append(f"             request: {_clip(result.entry.request, 88)}")
    else:
        lines += ["", "no failures"]
    if report.fixed_misses:
        fixed = ", ".join(result.entry.id for result in report.fixed_misses)
        lines += ["", f"known misses that now pass: {fixed} - remove them from known_misses"]
    return "\n".join(lines)


def _pct(value: float) -> str:
    return f"{value * 100:5.1f}%"


def _count(results, predicate) -> int:
    return sum(1 for result in results if predicate(result))


def _first_line(reason: str) -> str:
    return _clip(reason.strip().splitlines()[0] if reason.strip() else "-", 88)


def _clip(text: str, width: int) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= width else flat[: width - 3] + "..."
