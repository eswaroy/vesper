"""A result may raise source sensitivity, never lower the request's existing label."""

from collections.abc import Mapping
from typing import Any

from vesper.core.enums import Sensitivity


def result_level(result: Mapping[str, Any] | None) -> Sensitivity:
    try:
        return Sensitivity((result or {}).get("_sensitivity", "NORMAL"))
    except (ValueError, TypeError):
        return Sensitivity.CRITICAL  # malformed privacy metadata must fail closed


def trace_fields(parent: Any, execution: Any) -> dict[str, Any]:
    from vesper.core.workspace import raise_sensitivity

    fields = execution.as_trace_fields()
    if "sensitivity" in fields:
        level = raise_sensitivity(parent.sensitivity, fields["sensitivity"])
        fields["sensitivity"] = fields["retention_class"] = str(level)
    return fields


def request_level(spec: Any, params: Mapping[str, Any]) -> Sensitivity:
    """A declared private source and explicit contact tokens are private even on refusal."""
    declared = spec.output_schema.get("properties", {}).get("_sensitivity", {}).get("const")
    if declared is not None:
        return result_level({"_sensitivity": declared})
    to = params.get("to")
    if isinstance(to, (list, tuple)) and any(
        isinstance(person, str) and person.startswith("contact:") for person in to
    ):
        return Sensitivity.HIGH
    return Sensitivity.NORMAL
