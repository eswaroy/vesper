"""Checks that a written presentation carries what it was asked to carry.

A valid ``.pptx`` says nothing about a converter that dropped the last three sections, turned
every heading into body text, or wrote one empty slide from a long source. This check reads
the source back out of the parameters, works out which headings should be slide titles, and
compares that with the slides in the file. It does not compare layout or look.
"""

import re
from collections.abc import Mapping
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check

_EMPHASIS = re.compile(r"[*_`]")


@check("pptx_matches_its_markdown")
def pptx_matches_its_markdown(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """The slides' titles are the markdown's headings in order, and its words are on them."""
    from vesper.capabilities.errors import CapabilityError
    from vesper.capabilities.tools.presentations import COVERAGE, plan_slides, read_deck, words_of

    outputs = [path for path in context.file_outputs(result) if path.is_file()]
    if len(outputs) != 1:
        return CheckResult.failed(f"expected exactly one presentation, got {len(outputs)}")
    markdown = params.get("markdown")
    if not isinstance(markdown, str):
        return CheckResult.failed("the request carried no markdown to compare against")

    try:
        deck = read_deck(outputs[0])
        plan = plan_slides(markdown)
    except CapabilityError as error:
        return CheckResult.failed(str(error), repairable=False)
    if not deck:
        return CheckResult.failed("the presentation has no slides", repairable=False)

    written = [_normalise(slide.title) for slide in deck if slide.title]
    expected = [_normalise(title) for title in plan.titles]
    if written != expected:
        return CheckResult.failed(
            f"the markdown makes slides titled {expected}, the presentation has {written}",
            repairable=False,
        )

    on_slides = words_of(" ".join(slide.text for slide in deck))
    missing = sorted(plan.words - on_slides)
    covered = 1 - len(missing) / len(plan.words) if plan.words else 1.0
    if covered < COVERAGE:
        return CheckResult.failed(
            f"only {covered:.0%} of the markdown's words are on the slides; "
            f"missing include {', '.join(missing[:8])}",
            repairable=False,
        )
    return CheckResult.ok(
        f"{len(deck)} slide(s), {len(written)} titled as the markdown says, "
        f"{covered:.0%} of its words present"
    )


def _normalise(text: str) -> str:
    """Compare meaning, not markup."""
    return " ".join(_EMPHASIS.sub("", text).split())
