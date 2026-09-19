"""Checks for paper.fetch: the sections it reports are the sections it wrote.

The paper is not fetched again (a check sends nothing off the machine). The result's
claims are held to its two files instead: the PDF opens and has the pages reported, and
the Markdown holds exactly the reported sections — same titles, same levels, same order,
same word counts — on pages that exist, in page order.
"""

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check

_HEADING = re.compile(r"^(#{2,4}) (.+)$")
_METHODS = {"outline", "layout", "none"}


@check("paper_sections_hold")
def paper_sections_hold(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """The Markdown holds the reported sections; the PDF has the reported pages."""
    outputs = {path.suffix.lower(): path for path in context.file_outputs(result)}
    markdown, pdf = outputs.get(".md"), outputs.get(".pdf")
    if markdown is None or pdf is None or not markdown.is_file() or not pdf.is_file():
        return CheckResult.failed("expected the paper as Markdown and its PDF")

    problems: list[str] = []
    page_count = result.get("page_count")
    opened = _pages_in(pdf)
    if isinstance(opened, str):
        problems.append(opened)
    elif opened != page_count:
        problems.append(f"reports {page_count} page(s), the PDF has {opened}")

    written = _sections_in(Path(markdown).read_text(encoding="utf-8"))
    reported = result.get("sections") or []
    if [(s.get("title"), s.get("level")) for s in reported] != [(t, lv) for t, lv, _ in written]:
        problems.append(
            f"reports {len(reported)} section(s), the Markdown holds {len(written)} different ones"
        )
    else:
        for section, (title, _, words) in zip(reported, written, strict=True):
            if section.get("words") != words:
                problems.append(f"{title!r} reports {section.get('words')} words, has {words}")
    pages = [s.get("page") for s in reported]
    if any(not isinstance(p, int) or not 1 <= p <= (page_count or 0) for p in pages):
        problems.append("a section is on a page the paper does not have")
    elif pages != sorted(pages):
        problems.append("the sections are not in page order")
    if result.get("words") != sum(s.get("words") or 0 for s in reported):
        problems.append("the total word count is not the sum of the sections")
    method = result.get("method")
    if method not in _METHODS:
        problems.append(f"unknown method {method!r}")
    elif method == "none" and [s.get("title") for s in reported] != ["Full text"]:
        problems.append("no headings were found, yet the text is split")

    if problems:
        return CheckResult.failed("; ".join(problems[:5]), repairable=False)
    return CheckResult.ok(
        f"{len(reported)} section(s) by {method}, {result.get('words')} words, {page_count} "
        "page(s), all as written"
    )


def _sections_in(text: str) -> list[tuple[str, int, int]]:
    """(title, level, words) for every section heading, as ``paper.render`` writes them."""
    sections: list[tuple[str, int, int]] = []
    for part in text.split("\n\n"):
        heading = _HEADING.match(part)
        if heading and "\n" not in part:
            sections.append((heading.group(2), len(heading.group(1)) - 1, 0))
        elif sections:
            title, level, words = sections[-1]
            sections[-1] = (title, level, words + len(part.split()))
    return sections


def _pages_in(path: Path) -> int | str:
    import pymupdf

    try:
        with pymupdf.open(path) as document:
            return document.page_count
    except Exception as error:  # noqa: BLE001  PyMuPDF raises its own bare types on bad files
        return f"the PDF does not open: {error}"
