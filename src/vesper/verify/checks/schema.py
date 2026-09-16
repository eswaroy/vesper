"""Does the handler's return value match what its spec promised?

The output schema is the verifier's contract (``capability-authoring`` §3): if the
output cannot be described, the capability cannot be verified. This check is what
makes that statement load-bearing, and it applies to every class — a TOOL's return
dict and a MODEL's structured JSON are checked by the same code.

A shape mismatch is **not repairable**: retrying the same handler with the reason
attached will produce the same wrong shape. Either the handler or the spec is
wrong, and a person has to decide which.
"""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check

_TYPE_CHECKS: dict[str, Any] = {
    "string": lambda value: isinstance(value, str),
    "integer": lambda value: isinstance(value, int) and not isinstance(value, bool),
    "number": lambda value: isinstance(value, int | float) and not isinstance(value, bool),
    "boolean": lambda value: isinstance(value, bool),
    "array": lambda value: isinstance(value, Sequence) and not isinstance(value, str | bytes),
    "object": lambda value: isinstance(value, Mapping),
    "file": lambda value: isinstance(value, str | Path),
}


@check("output_matches_schema")
def output_matches_schema(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """Required fields present, every value the declared type, no undeclared fields."""
    if not isinstance(result, Mapping):
        return CheckResult.failed(
            f"the handler returned {type(result).__name__}, not a mapping of output fields"
        )

    schema = context.spec.output_schema
    properties: Mapping[str, Any] = schema.get("properties", {})
    required = schema.get("required", list(properties))
    problems: list[str] = []

    missing = [name for name in required if name not in result]
    if missing:
        problems.append(f"missing field(s) {', '.join(sorted(missing))}")

    undeclared = [name for name in result if name not in properties]
    if undeclared:
        # The handler knows something the spec does not, so nothing downstream —
        # parameter extraction, the workspace, the next step — can use it.
        problems.append(f"undeclared field(s) {', '.join(sorted(undeclared))}")

    for name, prop in properties.items():
        if name not in result:
            continue
        expected = prop.get("type")
        matches = _TYPE_CHECKS.get(expected)
        if matches is not None and not matches(result[name]):
            problems.append(f"{name} should be {expected}, got {type(result[name]).__name__}")

    if problems:
        return CheckResult.failed(
            "the result does not match the output schema: " + "; ".join(problems),
            repairable=False,
        )
    return CheckResult.ok(f"result matches the output schema ({len(properties)} field(s))")
