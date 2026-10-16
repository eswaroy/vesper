"""Checks for the Kaggle capabilities (2026-10-16, feature 1 of the engineer features).

What can be re-derived is: a started run is in vesper's own registry exactly as reported, with
its page on kaggle.com; a status names a run vesper started and says only Kaggle's own states;
a quota's hours add up. A run's progress itself is Kaggle's, read again on the next look.
"""

from collections.abc import Mapping
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check

STATES = {"queued", "running", "complete", "error", "cancel_requested", "cancel_acknowledged",
          "new_script", "started"}  # fmt: skip


@check("kaggle_run_started")
def kaggle_run_started(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """kaggle.run: one run started, its page on kaggle.com, and the registry holds it as
    reported (read back from the registry, never trusted from the result)."""
    from vesper.memory import kaggleruns

    started = result.get("started")
    if not isinstance(started, list) or len(started) != 1:
        return CheckResult.failed(f"expected one run to start, {started!r} was reported")
    run = started[0]
    url = str(run.get("url") or "")
    if not url.startswith("https://www.kaggle.com/"):
        return CheckResult.failed(f"the run's page {url!r} is not on kaggle.com")
    run_id = run.get("run_id")
    store = kaggleruns.open_if_any(key=kaggleruns.store_key())
    if store is None or not isinstance(run_id, int):
        return CheckResult.failed("the run is not in vesper's run registry")
    with store:
        kept = store.get(run_id)
    if kept is None or kept.ref != run.get("ref") or kept.url != url:
        return CheckResult.failed("the registry does not hold the run as it was reported")
    return CheckResult.ok(f"{kept.ref} started on Kaggle and is watched")


@check("kaggle_status_holds")
def kaggle_status_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """kaggle.status: a run vesper started, a state Kaggle has, and a sentence that says it."""
    from vesper.memory import kaggleruns

    if str(result.get("status")) not in STATES:
        return CheckResult.failed(f"{result.get('status')!r} is not a state a Kaggle run has")
    store = kaggleruns.open_if_any(key=kaggleruns.store_key())
    if store is None:
        return CheckResult.failed("vesper's run registry is not there")
    with store:
        known = {run.ref for run in store.all()}
    if result.get("ref") not in known:
        return CheckResult.failed("the run reported is not one vesper started")
    if not str(result.get("said") or "").startswith("Your Kaggle run"):
        return CheckResult.failed("the answer does not say which run it is about")
    return CheckResult.ok(f"{result.get('ref')}: {result.get('status')}")


@check("kaggle_quota_holds")
def kaggle_quota_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """kaggle.quota: hours that add up (left = allowed - used, never below zero)."""
    used, allowed = result.get("used_hours"), result.get("allowed_hours")
    left = result.get("left_hours")
    if not isinstance(used, int | float) or used < 0:
        return CheckResult.failed(f"the hours used ({used!r}) are not a number of hours")
    if allowed is None:
        return CheckResult.ok(f"{used} GPU hours used; Kaggle sent no weekly allowance")
    if not isinstance(allowed, int | float) or not isinstance(left, int | float):
        return CheckResult.failed("the allowance or the hours left are not numbers")
    if abs(max(0.0, allowed - used) - left) > 0.02:
        return CheckResult.failed(f"{left} left does not equal {allowed} allowed less {used} used")
    return CheckResult.ok(f"{left} of {allowed} GPU hours left")
