"""Checks that an extraction's summary tells the truth about its own output.

A handler that reports "3 pages, 180 characters" while writing a different file is
the kind of bug nothing else catches: every output exists, opens and matches its
schema. These checks recompute the summary from the output itself.
"""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check


@check("extraction_matches_its_summary")
def extraction_matches_its_summary(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """``characters``, ``page_count`` and ``scanned_pages`` agree with the text file."""
    outputs = context.file_outputs(result)
    if len(outputs) != 1 or not outputs[0].is_file():
        return CheckResult.failed("expected exactly one extracted text file")
    text = Path(outputs[0]).read_text(encoding="utf-8")
    problems = []

    if result.get("characters") != len(text):
        problems.append(f"reports {result.get('characters')} characters, the file has {len(text)}")

    page_count = result.get("page_count")
    pages = text.split("\f")
    if page_count != len(pages):
        problems.append(f"reports {page_count} page(s), the file separates {len(pages)}")
    else:
        blank = [number for number, page in enumerate(pages, start=1) if not page.strip()]
        if sorted(result.get("scanned_pages", [])) != blank:
            problems.append(
                f"reports scanned pages {result.get('scanned_pages')}, the blank pages are {blank}"
            )

    for field in result.get("form_fields", []):
        if not isinstance(page_count, int) or not 1 <= field.get("page", 0) <= page_count:
            problems.append(
                f"field {field.get('name')!r} is on page {field.get('page')}, out of range"
            )

    if problems:
        return CheckResult.failed("; ".join(problems), repairable=False)
    return CheckResult.ok(
        f"{page_count} page(s), {len(text)} characters, {len(result.get('form_fields', []))} "
        "form field(s), all consistent with the text file"
    )
