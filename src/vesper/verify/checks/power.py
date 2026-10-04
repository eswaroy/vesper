"""Checks for ``system.power_status``.

A reading is re-derived from the OS, never trusted from the result alone: the answer says the
same thing Windows says now (the charge may move between two reads, so it is allowed to differ
by the time it takes to read it; plugged-in state must match exactly).
"""

from collections.abc import Mapping
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check


@check("power_status_matches_os")
def power_status_matches_os(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    from vesper.core import power

    now = power.read()
    if now is None:
        return CheckResult.failed("Windows reports no power state, so the answer cannot be checked")
    if bool(result.get("on_battery")) != bool(now.on_battery):
        return CheckResult.failed("the answer disagrees with Windows about battery power now")
    reported = result.get("percent")
    if (reported is None) != (now.percent is None):
        return CheckResult.failed(
            "the answer and Windows disagree on whether a charge level exists"
        )
    if reported is not None and abs(int(reported) - int(now.percent)) > 2:
        return CheckResult.failed(f"the answer says {reported}%, Windows now says {now.percent}%")
    return CheckResult.ok("the answer matches the power state Windows reports")
