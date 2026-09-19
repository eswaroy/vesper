"""Checks for fs.search: every reported match is re-derived from the disk.

A search result is a list of claims — "this file is named like the term", "line 25 of
that file contains it". Each one is checked against the file itself, never trusted:
a result that names a missing file, or quotes a line the file does not have, fails.
"""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check

_MAX_BYTES = 20 * 1024 * 1024  # the same ceiling the search itself applies


@check("search_results_hold")
def search_results_hold(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """Every name match is a file named like the term; every line match is that line."""
    term = str(result.get("query") or "").casefold()
    names = result.get("name_matches")
    lines = result.get("content_matches")
    if not term or not isinstance(names, list) or not isinstance(lines, list):
        return CheckResult.failed("the result does not say what was searched and what matched")

    wrong: list[str] = []
    for name in names:
        path = Path(str(name))
        if not path.is_file():
            wrong.append(f"{path} is not a file")
        elif term not in path.name.casefold():
            wrong.append(f"{path.name} does not contain the term")
    for match in lines:
        problem = _line_holds(match, term)
        if problem:
            wrong.append(problem)
    if wrong:
        return CheckResult.failed(
            f"{len(wrong)} reported match(es) do not hold: " + "; ".join(wrong[:3])
        )
    return CheckResult.ok(
        f"{len(names)} name match(es) and {len(lines)} line match(es) re-checked on disk"
    )


def _line_holds(match: Mapping[str, Any], term: str) -> str | None:
    path = Path(str(match.get("path")))
    number = match.get("line")
    if not path.is_file() or not isinstance(number, int) or number < 1:
        return f"{path}: not a file, or no line number"
    if path.stat().st_size > _MAX_BYTES:
        return f"{path} is larger than the search would read"
    with path.open("rb") as handle:
        for position, raw in enumerate(handle, start=1):
            if position == number:
                line = raw.decode("utf-8", "replace")
                return None if term in line.casefold() else f"{path}:{number} lacks the term"
    return f"{path} has no line {number}"
