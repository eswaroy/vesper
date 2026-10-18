"""Checks for handing coding work to an agent (2026-10-16, feature 3 of the engineer features).

Re-derived, never trusted from the result: the run is in vesper's registry as reported, the copy
the agent worked in is vesper's own (in ``agentruns.work_root()``), its patch is in
``data/agents/<trace id>/``, and the files reported are the ones the registry holds.
"""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check


@check("agent_work_recorded")
def agent_work_recorded(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """code.delegate: the hand-over is in the registry, finished, in vesper's own copy, with
    its patch; the files reported are the registry's."""
    from vesper.memory import agentruns

    run_id = result.get("agent_run_id")
    store = agentruns.open_if_any(key=agentruns.store_key())
    if store is None or not isinstance(run_id, int):
        return CheckResult.failed("the hand-over is not in vesper's registry")
    with store:
        run = store.get(run_id)
    if run is None:
        return CheckResult.failed("the hand-over is not in vesper's registry")
    copy = Path(run.copy)
    if not copy.resolve().is_relative_to(agentruns.work_root().resolve()):
        return CheckResult.failed(f"the agent's copy {copy} is not vesper's own")
    if run.state != "done":
        return CheckResult.failed(f"the agent's work ended {run.state}: {run.summary[:200]}")
    if [f.get("path") for f in result.get("files", [])] != [f.get("path") for f in run.files]:
        return CheckResult.failed("the files reported are not the files the registry holds")
    patch = Path(str(result.get("patch") or ""))
    if not patch.is_file() or patch != agentruns.patch_path(run.trace_id):
        return CheckResult.failed("the agent's patch is not where it was said to be")
    return CheckResult.ok(f"{len(run.files)} file(s) changed in vesper's own copy, patch kept")


@check("agent_result_holds")
def agent_result_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """code.agent_result: a hand-over vesper made, in a state a hand-over has."""
    from vesper.memory import agentruns

    if result.get("state") not in agentruns.STATES:
        return CheckResult.failed(f"{result.get('state')!r} is not a hand-over's state")
    store = agentruns.open_if_any(key=agentruns.store_key())
    if store is None:
        return CheckResult.failed("vesper's registry of hand-overs is not there")
    with store:
        run = store.get(int(result.get("run") or 0))
    if run is None or run.task != result.get("task"):
        return CheckResult.failed("the hand-over reported is not one vesper made")
    return CheckResult.ok(f"hand-over {run.id}: {run.state}")
