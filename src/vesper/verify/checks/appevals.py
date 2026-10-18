"""Checks for the owner's evals (2026-10-17, feature 5 of the engineer features).

Re-derived from vesper's own store, never trusted from the result: the run said is a run vesper
keeps, its counts are the store's, and every case listed as failed failed in that run.
"""

from collections.abc import Mapping
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check


@check("eval_results_hold")
def eval_results_hold(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """evals.results: the run, its counts and its failed cases are the store's."""
    from vesper.memory.appevals import open_if_any, store_key

    if not result.get("eval") or result.get("run") is None:
        return CheckResult.ok("no run to report")  # said so in words, nothing claimed
    store = open_if_any(key=store_key())
    if store is None:
        return CheckResult.failed("vesper's eval store is not there")
    with store:
        run = store.get(int(result["run"]))
        rows = store.results(run.id) if run is not None else []
    if run is None or run.name != result.get("eval") or run.target != result.get("target"):
        return CheckResult.failed("the run said is not a run vesper keeps")
    if run.passed != result.get("passed"):
        return CheckResult.failed("the run's pass count is not the store's")
    failed = {r.case for r in rows if r.scored and not r.passed}
    for row in result.get("failed") or []:
        if str(row).split(":", 1)[0] not in failed:
            return CheckResult.failed(f"a case listed as failed did not fail: {str(row)[:80]}")
    return CheckResult.ok(f"run {run.id}: {run.passed} passed, {len(failed)} failed")
