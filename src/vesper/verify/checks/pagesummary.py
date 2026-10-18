"""The check for summarising the page open in the browser (2026-10-18, the owner's decision 6(b)):
``model.summarize_page``.

Re-derived, never trusted: what the model was given of the page is cut again from the page the
step received, and every sentence and point kept is grounded in it by the same rule the answer
was read with (``capabilities/models/pagesummary.grounded``): no number the page does not hold, no
capitalised name it does not.
"""

from collections.abc import Mapping
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check


@check("page_summary_holds")
def page_summary_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """model.summarize_page: something is said, within its limits, and all of it is the page's."""
    from vesper.capabilities.models import pagesummary

    said = str(result.get("said") or "").strip()
    points = [str(p) for p in result.get("points") or []]
    if not said:
        return CheckResult.failed("nothing was said about the page", repairable=True)
    if len(points) > pagesummary.MAX_POINTS:
        return CheckResult.failed(f"{len(points)} points, more than {pagesummary.MAX_POINTS}")
    part = pagesummary.part_of(params)
    if result.get("chars_read") != len(part):
        return CheckResult.failed("the summary says it read more or less of the page than it did")
    source = f"{params.get('title') or ''}\n{part}"
    summary = said.split(" (This covers ")[0]  # the note on how much was read is vesper's own
    for line in [summary, *points]:
        if not pagesummary.grounded(line, source):
            return CheckResult.failed("a line holds a name or a number the page does not",
                                      repairable=True)  # fmt: skip
    return CheckResult.ok(f"{len(points)} point(s), every name and number in the page")
