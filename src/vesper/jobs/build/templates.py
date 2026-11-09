"""Repeatable kinds of build (P11), as data: one YAML per kind in ``templates/``.

A template adds instructions for the planner and a list of concerns the plan must cover. Rules
check that it did. A template never adds a step that spends, and never skips an approval.
"""

from pathlib import Path
from typing import Any

import yaml

FOLDER = Path(__file__).parent / "templates"


def available() -> dict[str, dict[str, Any]]:
    found = {}
    for path in sorted(FOLDER.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        found[data["id"]] = data
    return found


def goal_with(goal: str, template: str) -> str:
    """The goal as the planner reads it; the owner's words stay first."""
    if not template:
        return goal
    return f"{goal}\n\nKind of project: {available()[template]['instructions'].strip()}"


def uncovered(plan: dict[str, Any], template: str) -> list[str]:
    """The concerns of the template that no requirement mentions."""
    if not template:
        return []
    text = " ".join(str(row.get("text", "")) for row in plan.get("requirements", [])).lower()
    return [
        f"the plan does not cover {concern['name']}, which a {template} build needs"
        for concern in available()[template]["must_cover"]
        if not any(word in text for word in concern["any_of"])
    ]
