"""Checks for trigger control in words (2026-10-10): ``triggers.*``.

Each reads the trigger store back (``triggers/store.py``) and compares it with what the result
says, never trusting the handler's own word: the kill-switch file for pause and resume, the
stored state for enable, disable, promote and demote, and the specs and their rows for the
listing.
"""

from collections.abc import Mapping
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check


def _store() -> Any:
    from vesper.triggers.store import TriggerStore

    return TriggerStore()


@check("trigger_state_as_planned")
def trigger_state_as_planned(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """The trigger store, read back, is in the state the result says it was left in."""
    action, trigger, after = result.get("action"), result.get("trigger"), result.get("after")
    if not isinstance(after, Mapping) or action not in (
        "pause", "resume", "enable", "disable", "promote", "demote"
    ):  # fmt: skip
        return CheckResult.failed(f"the result does not say what changed: {dict(result)!r}")
    store = _store()
    if action in ("pause", "resume"):
        paused = store.paused()
        if paused != bool(after.get("paused")):
            return CheckResult.failed(f"the triggers are {'' if paused else 'not '}paused, but "
                                      f"the result says {action}")  # fmt: skip
        return CheckResult.ok(f"the kill switch is {'on' if paused else 'off'}, as reported")
    if not isinstance(trigger, str) or not trigger:
        return CheckResult.failed("the result names no trigger")
    from vesper.triggers.spec import load_triggers

    specs, _ = load_triggers()
    spec = next((s for s in specs if s.id == trigger), None)
    if spec is None:
        return CheckResult.failed(f"{trigger} is not a trigger here")
    state = store.state(trigger)
    if action in ("enable", "disable"):
        enabled = spec.enabled if state.enabled is None else bool(state.enabled)
        if enabled != bool(after.get("enabled")):
            return CheckResult.failed(f"{trigger} is {'enabled' if enabled else 'disabled'}, but "
                                      f"the result says {action}")  # fmt: skip
        if after.get("folder") and state.path != after["folder"]:
            return CheckResult.failed(f"{trigger} watches {state.path}, not {after['folder']}")
        return CheckResult.ok(f"{trigger} is {'enabled' if enabled else 'disabled'}, as reported")
    level = str(state.autonomy or spec.autonomy)
    if level != str(after.get("autonomy")):
        return CheckResult.failed(f"{trigger} is at {level}, not {after.get('autonomy')}")
    return CheckResult.ok(f"{trigger} is at {level}, as reported")


@check("trigger_listing_holds")
def trigger_listing_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """Every trigger is listed once, and the counts and the kill switch are the store's own."""
    from vesper.triggers.listing import rows
    from vesper.triggers.spec import load_triggers

    listed = result.get("triggers")
    if not isinstance(listed, list):
        return CheckResult.failed("triggers is not a list")
    specs, _ = load_triggers()
    store = _store()
    stored = rows(specs, store)
    if result.get("count") != len(stored) or len(listed) != len(stored):
        return CheckResult.failed(f"lists {len(listed)} of {len(stored)} triggers")
    enabled = sum(1 for row in stored if row["state"] == "enabled")
    if result.get("enabled") != enabled:
        return CheckResult.failed(f"says {result.get('enabled')} enabled; the store has {enabled}")
    if bool(result.get("paused")) != store.paused():
        return CheckResult.failed("the kill switch is not reported as the store holds it")
    missing = [row["id"] for row in stored if not any(str(s).startswith(row["id"] + ":")
                                                     for s in listed)]  # fmt: skip
    if missing:
        return CheckResult.failed(f"not listed: {', '.join(missing)}")
    return CheckResult.ok(f"{len(stored)} triggers listed, {enabled} enabled, as stored")
