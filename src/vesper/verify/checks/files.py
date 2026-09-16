"""Checks over the files a capability produced.

Every check here derives *which* files to look at from the spec's schemas — the
output properties typed ``file``, and the input properties marked ``must_exist``.
Hardcoding a field name like "artifact" would make a check silently pass on any
capability that named its output something else, which is the worst kind of
vacuous check: one that looks like coverage.
"""

import hashlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check

_HASH_CHUNK = 1 << 20


@check("file_exists")
def file_exists(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """Every file the output schema promises is on disk."""
    declared = _declared_file_fields(context)
    if not declared:
        return CheckResult.failed(
            "file_exists is in the verifier list but the output schema declares no "
            "'type: file' field — one of the two is wrong"
        )
    missing_fields = [name for name in declared if not isinstance(result.get(name), str | Path)]
    if missing_fields:
        return CheckResult.failed(
            f"the handler returned no path for {', '.join(missing_fields)}",
            repairable=False,
        )
    missing = [str(path) for path in context.file_outputs(result) if not path.is_file()]
    if missing:
        return CheckResult.failed(
            f"the handler reported writing {', '.join(missing)} but no such file exists",
            repairable=True,
        )
    return CheckResult.ok(f"{len(declared)} declared output file(s) exist")


@check("output_non_empty")
def output_non_empty(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """No output file is zero bytes.

    A converter that exits 0 and writes an empty file is the common failure mode
    for headless office suites, and it is invisible without this check.
    """
    outputs = context.file_outputs(result)
    if not outputs:
        return CheckResult.failed("no output files to measure", repairable=False)
    empty = [str(path) for path in outputs if path.is_file() and path.stat().st_size == 0]
    if empty:
        return CheckResult.failed(f"{', '.join(empty)} is empty (0 bytes)", repairable=True)
    total = sum(path.stat().st_size for path in outputs if path.is_file())
    return CheckResult.ok(f"{len(outputs)} output file(s), {total} bytes total")


@check("output_newer_than_source")
def output_newer_than_source(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """The output was written during this run, not left over from a previous one.

    Without it, a tool that fails quietly and leaves last week's file in place
    passes every other check.
    """
    outputs = [path for path in context.file_outputs(result) if path.is_file()]
    sources = [path for path in context.input_paths(params) if path.is_file()]
    if not outputs:
        return CheckResult.failed("no output files to compare", repairable=False)
    if not sources:
        return CheckResult.ok("no source file to compare against; skipped by design")

    newest_source = max(path.stat().st_mtime for path in sources)
    stale = [
        f"{path} ({path.stat().st_mtime:.0f})"
        for path in outputs
        if path.stat().st_mtime < newest_source
    ]
    if stale:
        return CheckResult.failed(
            f"{', '.join(stale)} is older than the source ({newest_source:.0f}); "
            "the capability probably did not write it this run",
            repairable=True,
        )
    return CheckResult.ok("every output is at least as new as its source")


@check("output_differs_from_source")
def output_differs_from_source(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """No output is a byte-for-byte copy of an input.

    Catches a conversion that silently degraded into a copy — the file exists, is
    non-empty and is new, and is still completely wrong.
    """
    outputs = [path for path in context.file_outputs(result) if path.is_file()]
    sources = [path for path in context.input_paths(params) if path.is_file()]
    if not outputs or not sources:
        return CheckResult.ok("nothing to compare; skipped by design")

    # Size first: two files of different lengths cannot be identical, and hashing
    # dominates this check (measured 5.5 ms for 3.2 MB, versus 0.03 ms for sizes).
    sizes: dict[int, list[Path]] = {}
    for path in sources:
        sizes.setdefault(path.stat().st_size, []).append(path)
    suspects = [
        (path, sizes[path.stat().st_size]) for path in outputs if path.stat().st_size in sizes
    ]
    if not suspects:
        return CheckResult.ok(f"every output differs from its source ({len(outputs)} by size)")

    for path, candidates in suspects:
        digest = _digest(path)
        for candidate in candidates:
            if _digest(candidate) == digest:
                return CheckResult.failed(
                    f"{path} is byte-identical to the source {candidate}; the capability "
                    "copied its input instead of transforming it",
                    repairable=False,
                )
    return CheckResult.ok(f"every output differs from its source ({len(suspects)} by content)")


def _declared_file_fields(context: CheckContext) -> list[str]:
    properties = context.spec.output_schema.get("properties", {})
    return [name for name, prop in properties.items() if prop.get("type") == "file"]


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_HASH_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()
