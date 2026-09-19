"""Checks for web.fetch_clean: the kept text is text, and the summary is its own.

The page cannot be fetched again to compare (it may have changed, and a check must not
send anything off the machine), so these checks hold the output to what the handler
claims about it: one readable text file whose counts and title match, with no markup
left in it, from an address that was a web address.
"""

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from vesper.verify.contract import CheckContext, CheckResult, check

# Markup that survives only if cleaning failed: a page's own prose rarely writes these.
_MARKUP = re.compile(r"<\s*/?\s*(?:script|style|div|span|iframe|html|body|head|nav)\b", re.I)


@check("clean_page_matches_its_summary")
def clean_page_matches_its_summary(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """One text file with main text, no page markup, and the counts and title it reports."""
    outputs = context.file_outputs(result)
    if len(outputs) != 1 or not outputs[0].is_file():
        return CheckResult.failed("expected exactly one page text file")
    try:
        text = Path(outputs[0]).read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return CheckResult.failed("the page text file is not UTF-8 text", repairable=False)

    problems = []
    if not text.strip():
        problems.append("the page text file is empty")
    if result.get("characters") != len(text):
        problems.append(f"reports {result.get('characters')} characters, the file has {len(text)}")
    if result.get("words") != len(text.split()):
        problems.append(f"reports {result.get('words')} words, the file has {len(text.split())}")
    title = result.get("title") or ""
    if title and not text.startswith(f"# {title}\n"):
        problems.append("the file does not open with the title the result reports")
    markup = _MARKUP.search(text)
    if markup:
        problems.append(f"page markup survived cleaning ({markup.group().strip()!r})")
    for key in ("url", "final_url"):
        if urlsplit(str(result.get(key) or "")).scheme not in ("http", "https"):
            problems.append(f"{key} is not a web address")

    if problems:
        return CheckResult.failed("; ".join(problems), repairable=False)
    return CheckResult.ok(
        f"{len(text.split())} words of page text, no markup left, counts and title consistent"
    )
