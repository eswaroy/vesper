"""Markdown a model wrote, made safe for pandoc: one fence removed, headings and lists spaced.

Shared by the MODEL handlers whose Markdown becomes a Word document (``teaching``,
``documents``): pandoc reads a heading or a list with no blank line before it as part of the
paragraph above, and models often write them that way (found by ``docx_matches_its_markdown``
on notes.compose's first end-to-end test).
"""

import re

_FENCE = re.compile(r"^\s*```(?:markdown|md)?\s*\n(.*?)\n```\s*$", re.DOTALL)
_ITEM = ("- ", "* ")


def unfence(text: str) -> str:
    """The answer without one code fence around the whole of it (and only that)."""
    body = text.strip()
    fenced = _FENCE.fullmatch(body)
    return fenced.group(1).strip() if fenced else body


def spaced(markdown: str) -> str:
    """A blank line around each heading and before a list that follows prose."""
    out: list[str] = []
    for line in markdown.splitlines():
        is_heading = line.startswith("#")
        is_item = line.lstrip().startswith(_ITEM)
        previous = out[-1] if out else ""
        after_heading = previous.startswith("#")
        prose_before = previous.strip() and not previous.lstrip().startswith(_ITEM)
        if (
            out
            and line.strip()
            and previous.strip()
            and (is_heading or after_heading or (is_item and prose_before))
        ):
            out.append("")
        out.append(line)
    return "\n".join(out)
