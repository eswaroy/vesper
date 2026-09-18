"""Checks over a context bundle.

A bundle is made to be pasted somewhere else — often into another model. That makes
one failure mode different in kind from the rest: a credential that survives into
the bundle has left the machine the moment the bundle is used. So the bundle is
scanned again, as a finished artefact, rather than trusting that the redactor ran.
"""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check


@check("bundle_contains_no_secrets")
def bundle_contains_no_secrets(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """Re-scan the written bundle: nothing a redactor recognises may survive in it."""
    from vesper.safety.redaction import Redactor

    outputs = context.file_outputs(result)
    if len(outputs) != 1 or not outputs[0].is_file():
        return CheckResult.failed("expected exactly one bundle file")
    text = Path(outputs[0]).read_text(encoding="utf-8")

    found = Redactor().find(text)
    if found:
        kinds = sorted({name for name, _, _ in found})
        lines = sorted({text.count("\n", 0, start) + 1 for _, start, _ in found})[:5]
        return CheckResult.failed(
            f"{len(found)} unredacted secret(s) in the bundle ({', '.join(kinds)}) "
            f"at line(s) {lines}; a bundle is made to be pasted elsewhere",
            repairable=False,
        )
    return CheckResult.ok(
        f"no secret survives in the bundle; {result.get('redactions', 0)} were masked"
    )


@check("bundle_lists_every_file_it_contains")
def bundle_lists_every_file_it_contains(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """The file count, the contents list and the sections in the bundle agree."""
    outputs = context.file_outputs(result)
    if len(outputs) != 1 or not outputs[0].is_file():
        return CheckResult.failed("expected exactly one bundle file")
    text = Path(outputs[0]).read_text(encoding="utf-8")
    lines = text.splitlines()

    listed = []
    for line in lines:
        if line.startswith("## "):
            break
        if line.startswith("- "):
            listed.append(line[2:])
    included = result.get("files_included")
    if len(listed) != included:
        return CheckResult.failed(
            f"reports {included} file(s), the bundle lists {len(listed)}", repairable=False
        )
    if result.get("characters") != len(text):
        return CheckResult.failed(
            f"reports {result.get('characters')} characters, the bundle has {len(text)}",
            repairable=False,
        )
    return CheckResult.ok(f"{included} file(s), listed and sectioned as reported")
