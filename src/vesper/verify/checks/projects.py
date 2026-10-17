"""Checks for the owner's projects (2026-10-17, feature 7 of the engineer features).

Re-derived from vesper's own store, never trusted from the result: the project said to be active
is the active one; a decision said to be logged is there, word for word; every decision listed is
one the project holds; a standup names a project vesper keeps and counts what it lists.
"""

from collections.abc import Mapping
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check


def _store() -> Any:
    from vesper.memory import projects

    return projects.open_if_any(key=projects.store_key())


@check("project_is_active")
def project_is_active(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """project.switch: the project said is the active one, with the folder said."""
    store = _store()
    if store is None:
        return CheckResult.failed("vesper's project store is not there")
    with store:
        active = store.active()
    if active is None or active.name != result.get("project") or active.root != result.get("root"):
        return CheckResult.failed(f"{result.get('project')!r} is not the active project")
    return CheckResult.ok(f"working on {active.name}")


@check("decision_is_logged")
def decision_is_logged(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """project.log_decision: the decision is in the store, word for word, for that project."""
    store = _store()
    if store is None:
        return CheckResult.failed("vesper's project store is not there")
    with store:
        project = store.find(str(result.get("project") or ""))
        held = store.decisions(project.id) if project is not None else []
    if not any(d.id == result.get("decision_id") and d.text == result.get("decision")
               for d in held):  # fmt: skip
        return CheckResult.failed("the decision is not in the store as said")
    return CheckResult.ok(f"logged for {project.name}")


@check("decisions_hold")
def decisions_hold(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """project.decisions: every decision listed is one the project holds."""
    store = _store()
    if store is None:
        return CheckResult.failed("vesper's project store is not there")
    with store:
        project = store.find(str(result.get("project") or ""))
        held = {d.text for d in store.decisions(project.id)} if project is not None else set()
    for row in result.get("decisions") or []:
        text = str(row).split(": ", 1)[-1]
        if text not in held:
            return CheckResult.failed(f"a decision listed is not the project's: {text[:80]}")
    return CheckResult.ok(f"{len(result.get('decisions') or [])} decision(s) of the project")


@check("projects_hold")
def projects_hold(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """project.current: the project said to be active is the active one, and every project
    listed is one vesper keeps (none left out)."""
    store = _store()
    if store is None:
        kept, active = [], None
    else:
        with store:
            kept, active = [p.name for p in store.all()], store.active()
    if (result.get("active") or None) != (active.name if active else None):
        return CheckResult.failed(f"{result.get('active')!r} is not the active project")
    listed = [str(row).split(":", 1)[0].removesuffix(" (active)") for row in
              result.get("projects") or []]  # fmt: skip
    if listed != kept:
        return CheckResult.failed("the projects listed are not the projects vesper keeps")
    return CheckResult.ok(f"{len(kept)} project(s), active: {active.name if active else 'none'}")


@check("standup_holds")
def standup_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """project.standup: a project vesper keeps, and counts that hold what is listed."""
    store = _store()
    if store is None:
        return CheckResult.failed("vesper's project store is not there")
    with store:
        project = store.find(str(result.get("project") or ""))
    if project is None or project.root != result.get("root"):
        return CheckResult.failed(f"{result.get('project')!r} is not a project vesper keeps")
    listed = result.get("commits") or []
    counted = int(result.get("commit_count") or 0)
    if counted < len(listed) or int(result.get("uncommitted") or 0) < 0:
        return CheckResult.failed("the standup's counts do not hold what it lists")
    return CheckResult.ok(f"{project.name}: {result.get('commit_count')} commit(s)")
