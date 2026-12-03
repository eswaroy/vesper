"""Checks for the safe code interpreter (top-tier D2)."""

from collections.abc import Mapping
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check


@check("analysis_code_is_safe")
def analysis_code_is_safe(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """model.write_analysis: the code reads INPUT and passes the interpreter's own scan (only the
    analysis libraries, no exec/eval/__import__). Repairable: the model is told why and tries
    once more. The container would contain anything else; this says so before it runs."""
    from vesper.capabilities.tools.analysis import scan

    code = str(result.get("code") or "")
    problems = scan(code)
    if problems:
        return CheckResult.failed("; ".join(problems), repairable=True)
    if "INPUT" not in code:
        return CheckResult.failed("the code never reads the file: use the variable INPUT",
                                  repairable=True)  # fmt: skip
    return CheckResult.ok(f"{len(code.splitlines())} line(s), only the analysis libraries")


@check("analysis_ran")
def analysis_ran(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """code.run_analysis: the code that ran is the code the gate showed (its hash), and every
    file it names is in vesper's own run folder."""
    import hashlib
    from pathlib import Path

    code = str(params.get("code") or "")
    if hashlib.sha256(code.encode("utf-8")).hexdigest() != result.get("code_sha256"):
        return CheckResult.failed("the code that ran is not the code that was shown")
    folder = Path(str(result.get("folder") or ""))
    files = [Path(f) for f in result.get("files") or []]
    if any(folder not in f.parents or not f.is_file() for f in files):
        return CheckResult.failed("a file it names is not in its run folder")
    return CheckResult.ok(f"the code shown ran; {len(files)} file(s) in its run folder")
