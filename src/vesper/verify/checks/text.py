"""Checks over diffs and merges.

The summary a merge returns is what a caller acts on: "0 conflicts" means the file
is ready to use, and nobody opens it. So the count is recomputed from the file, and
the conflict blocks are checked for the shape a human and every merge tool expect —
an unterminated block silently swallows the rest of the file.
"""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check


@check("diff_or_merge_matches_its_summary")
def diff_or_merge_matches_its_summary(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """Conflict blocks are well formed and counted honestly; diff counts are real."""
    from vesper.capabilities.tools.text import (
        CONFLICT_BASE,
        CONFLICT_END,
        CONFLICT_SPLIT,
        CONFLICT_START,
    )

    outputs = context.file_outputs(result)
    if len(outputs) != 1 or not outputs[0].is_file():
        return CheckResult.failed("expected exactly one diff or merge file")
    lines = Path(outputs[0]).read_text(encoding="utf-8").splitlines()

    starts = [line for line in lines if line.startswith(CONFLICT_START)]
    if len(starts) != result.get("conflicts"):
        return CheckResult.failed(
            f"reports {result.get('conflicts')} conflict(s), the file has {len(starts)} "
            "conflict marker(s)",
            repairable=False,
        )

    expected = [CONFLICT_START, CONFLICT_BASE, CONFLICT_SPLIT, CONFLICT_END]
    seen = [line for line in lines if line.startswith(tuple(expected))]
    for position in range(0, len(seen), 4):
        block = seen[position : position + 4]
        if [line.split(" ")[0] for line in block] != expected:
            return CheckResult.failed(
                f"a conflict block is malformed: {[line[:12] for line in block]}", repairable=False
            )

    if result.get("mode") == "diff":
        body = lines[2:]
        added = sum(1 for line in body if line.startswith("+"))
        removed = sum(1 for line in body if line.startswith("-"))
        if (added, removed) != (result.get("added_lines"), result.get("removed_lines")):
            return CheckResult.failed(
                f"reports +{result.get('added_lines')}/-{result.get('removed_lines')}, "
                f"the diff has +{added}/-{removed}",
                repairable=False,
            )
        if result.get("identical") and body:
            return CheckResult.failed("calls the files identical but wrote a non-empty diff")
        return CheckResult.ok(f"a unified diff of +{added}/-{removed} lines, as reported")
    return CheckResult.ok(f"{len(starts)} well-formed conflict block(s), as reported")
