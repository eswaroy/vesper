"""The check for a question answered from a file (2026-11-14): ``file.ask``.

Re-derived, never trusted: the file is read again from the disk (not what the handler kept), the
passages for this question chosen again, and what the answer shows of the file compared with
them: each source line is a passage of the file as it stands, the answer cites only sources
shown, and it says truthfully how much of the file was read.
"""

import re
from collections.abc import Mapping
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check

_MARK = re.compile(r"\[(\d{1,3})\]")


@check("file_answer_holds")
def file_answer_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """file.ask: every passage shown is the file's, and the answer cites only those."""
    from vesper.capabilities.models import fileask

    found = fileask.chosen(str(params["document"]), fileask.asked(params), fresh=True)
    if result.get("document") != found.name:
        return CheckResult.failed("the answer names another file than the one asked about")
    if result.get("note") != found.note:
        return CheckResult.failed("it says it read more or less of the file than it did")
    lines = {fileask.source_line(p): p.number for p in found.passages}
    shown = set()
    for source in result.get("sources") or []:
        if str(source) not in lines:
            return CheckResult.failed("a passage shown is not one the file holds")
        shown.add(lines[str(source)])
    answer = str(result.get("answer") or "")
    cited = {int(n) for n in _MARK.findall(answer)}
    if cited != shown:
        return CheckResult.failed("the answer cites a passage that is not shown beside it")
    if not cited and fileask.NOT_FOUND.lower().rstrip(".") not in answer.lower():
        return CheckResult.failed("the answer cites nothing from the file", repairable=True)
    return CheckResult.ok(f"{len(shown)} passage(s) cited, each read again from the file")
