"""Checks for mode.switch and mode.current (2026-11-22, core/modes.py): the setting read back,
never the handler's own word for it."""

from collections.abc import Mapping
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check


@check("mode_is_set")
def mode_is_set(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """mode.switch: the current mode reads back as the one asked for."""
    from vesper.core import modes

    wanted = result.get("set")
    now = modes.current() or "off"
    if wanted != now:
        return CheckResult.failed(f"asked for {wanted}, the setting says {now}")
    return CheckResult.ok(f"the current mode reads back as {now}")


@check("mode_reported")
def mode_reported(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """mode.current: the mode said is the one in force."""
    from vesper.core import modes

    if result.get("mode", "") != (modes.current() or "") or not result.get("said"):
        return CheckResult.failed("the mode said is not the one in force")
    return CheckResult.ok("the mode said is the one in force")
