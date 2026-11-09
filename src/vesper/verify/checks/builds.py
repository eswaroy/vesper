"""Checks for the build loop (P10): the store is read back, never the handler's word for it."""

from collections.abc import Mapping
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check


@check("build_is_on_record")
def build_is_on_record(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """The build this says it worked on exists, at the stage it reports."""
    from vesper.memory import agentruns, builds

    if result.get("skipped"):
        return CheckResult.ok("nothing was started, and the result says why")
    number = result.get("build_id")
    if not isinstance(number, int):
        return CheckResult.failed("the result names no build")
    with builds.BuildStore(key=agentruns.store_key()) as store:
        row = store.build(number)
    if row is None:
        return CheckResult.failed(f"build {number} is not on record")
    if row["stage"] != result.get("stage"):
        return CheckResult.failed(f"build {number} is at {row['stage']}, not {result.get('stage')}")
    return CheckResult.ok(f"build {number} is on record at {row['stage']}")
