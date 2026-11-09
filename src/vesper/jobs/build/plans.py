"""What makes a plan and a design fit to approve (P10). Rules only: a model drafts, these judge."""

import ast
import re
from collections.abc import Iterable
from typing import Any

_PLACEHOLDER = re.compile(r"\b(?:TODO|TBD|FIXME|lorem ipsum|placeholder|to be decided)\b", re.I)
_PATH = re.compile(r"^[\w./*-]+$")
_CONTROL = frozenset({"conftest.py", "pytest.ini"})
STUB = """def __getattr__(name):
    if name.startswith("__"):
        raise AttributeError(name)

    def stub(*args, **kwargs):
        return None

    return stub
"""


def _texts(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _texts(item)
    elif isinstance(value, list):
        for item in value:
            yield from _texts(item)


def _has_placeholder(value: Any) -> bool:
    return any(_PLACEHOLDER.search(text) for text in _texts(value))


def plan_problems(plan: dict[str, Any]) -> list[str]:
    """Every objective has a requirement; every requirement a machine check or is marked manual."""
    problems = []
    objectives = {o.get("id") for o in plan.get("objectives", [])}
    requirements = plan.get("requirements", [])
    if not objectives:
        problems.append("the plan has no objectives")
    if not requirements:
        problems.append("the plan has no requirements")
    covered = {r.get("objective") for r in requirements}
    problems += [f"objective {o} has no requirement" for o in sorted(objectives - covered, key=str)]
    for row in requirements:
        if row.get("objective") not in objectives:
            problems.append(f"requirement {row.get('id')} names no objective of the plan")
        if not row.get("tests") and not row.get("manual"):
            problems.append(f"requirement {row.get('id')} has no check and is not marked manual")
    ids = [r.get("id") for r in requirements]
    if len(set(ids)) != len(ids):
        problems.append("two requirements share an id")
    if _has_placeholder(plan):
        problems.append("the plan still has a placeholder")
    return problems


def test_names(code: str) -> set[str]:
    """The test functions a file defines, read without running it."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return set()
    return {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
    }


def order(units: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
    """The units with each after what it depends on; None when the graph has a cycle."""
    by_id = {unit["id"]: unit for unit in units}
    done: list[dict[str, Any]] = []
    placed: set[str] = set()
    remaining = list(units)
    while remaining:
        ready = [u for u in remaining if set(u.get("depends", ())) <= placed]
        if not ready:
            return None
        for unit in ready:
            done.append(by_id[unit["id"]])
            placed.add(unit["id"])
        remaining = [u for u in remaining if u["id"] not in placed]
    return done


def design_problems(design: dict[str, Any], plan: dict[str, Any],
                    tests: dict[str, str]) -> list[str]:  # fmt: skip
    """Every requirement maps to a unit and its tests exist; the graph is sound."""
    problems = []
    units = design.get("units", [])
    if not units:
        return ["the design has no work units"]
    ids = {u.get("id") for u in units}
    for unit in units:
        problems += [f"unit {unit.get('id')} depends on unknown {d}"
                     for d in unit.get("depends", ()) if d not in ids]  # fmt: skip
        if not unit.get("paths"):
            problems.append(f"unit {unit.get('id')} names no files it may change")
        for path in unit.get("paths", ()):
            if ".." in path or path.startswith(("/", "\\")) or not _PATH.match(path):
                problems.append(f"unit {unit.get('id')} has an unsafe path {path!r}")
            elif path.rsplit("/", 1)[-1] in _CONTROL:
                problems.append(f"unit {unit.get('id')} may not own {path}: it controls the tests")
    if not any("depends on unknown" in p for p in problems) and order(units) is None:
        problems.append("the work units form a cycle")
    assigned = {r for unit in units for r in unit.get("requirements", ())}
    written = test_names(tests.get("hidden", ""))
    for row in plan.get("requirements", []):
        if row.get("manual"):
            continue
        if row["id"] not in assigned:
            problems.append(f"requirement {row['id']} belongs to no unit")
        missing = [t for t in row.get("tests", ()) if t not in written]
        if missing:
            problems.append(f"requirement {row['id']} has no test named {', '.join(missing)}")
    if _has_placeholder(design):
        problems.append("the design still has a placeholder")
    return problems


def tests_without_a_check(code: str) -> list[str]:
    """Tests that assert nothing and expect no exception: they cannot fail, so they are vacuous."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return []
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
            real = any(
                isinstance(child, ast.Assert) and not isinstance(child.test, ast.Constant)
                for child in ast.walk(node)
            )
            raises = any(
                isinstance(child, ast.Attribute) and child.attr == "raises"
                for child in ast.walk(node)
            )
            if not real and not raises:
                found.append(node.name)
    return found


def skeleton(design: dict[str, Any]) -> dict[str, str]:
    """The empty project the tests must fail on: every planned module, answering None."""
    files: dict[str, str] = {}
    for unit in design.get("units", []):
        for path in unit.get("paths", ()):
            if path.endswith(".py") and "*" not in path:
                files[path] = STUB
                parents = path.split("/")[:-1]
                for depth in range(1, len(parents) + 1):
                    files["/".join(parents[:depth]) + "/__init__.py"] = STUB
    return files


def what_tests_assert(code: str) -> list[str]:
    """A plain summary for the owner's approval: each test and its assertions as written."""
    lines = code.splitlines()
    summary = []
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return ["the tests do not parse"]
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
            asserted = [
                lines[child.lineno - 1].strip().removeprefix("assert ")
                for child in ast.walk(node)
                if isinstance(child, ast.Assert)
            ]
            summary.append(f"{node.name}: {'; '.join(asserted) or 'checks that it raises'}")
    return summary


def _bullets(rows: Iterable[str]) -> str:
    return "\n".join(f"- {row}" for row in rows) or "- none"


def render_plan(goal: str, plan: dict[str, Any], budget: dict[str, float]) -> str:
    requirements = "\n".join(
        f"- **{r['id']}** ({r['objective']}): {r['text']}"
        f"{' (checked by hand)' if r.get('manual') else ''}"
        for r in plan["requirements"]
    )
    return (
        f"# Plan\n\n{goal}\n\n## Objectives\n\n"
        + _bullets(f"**{o['id']}**: {o['text']}" for o in plan["objectives"])
        + f"\n\n## Requirements\n\n{requirements}\n\n## Non-goals\n\n"
        + _bullets(plan.get("non_goals", ()))
        + "\n\n## Risks\n\n" + _bullets(plan.get("risks", ()))
        + "\n\n## Assumptions\n\n" + _bullets(plan.get("assumptions", ()))
        + "\n\n## Open questions\n\n" + _bullets(plan.get("questions", ()))
        + f"\n\n## Budget\n\n{budget['attempts']:g} agent runs, {budget['wall_s'] / 3600:g} hours, "
        f"about ${budget['money_usd']:g}.\n"
    )  # fmt: skip


def render_design(design: dict[str, Any], tests: dict[str, str]) -> str:
    units = "\n".join(
        f"- **{u['id']}** {u.get('title', '')}: {', '.join(u['paths'])} "
        f"(for {', '.join(u.get('requirements', ())) or 'nothing listed'})"
        for u in design["units"]
    )
    return (
        f"# Design\n\n{design.get('summary', '')}\n\n## Decisions\n\n"
        + _bullets(design.get("decisions", ()))
        + "\n\n## Interfaces\n\n" + _bullets(design.get("interfaces", ()))
        + f"\n\n## Work units\n\n{units}\n\n## Test strategy\n\n{design.get('test_strategy', '')}"
        + "\n\n## What the acceptance tests assert\n\n"
        + _bullets(what_tests_assert(tests.get("hidden", ""))) + "\n"
    )  # fmt: skip
