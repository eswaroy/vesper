"""Checks that a written document actually contains what it was asked to contain.

``document_opens`` proves a Word file is a Word file. It says nothing about a
converter that dropped the last three sections, flattened every heading into body
text, or wrote an empty document from a non-empty source — all of which produce a
perfectly valid ``.docx``. This check reads the source back out of the parameters
and recomputes the structure from the document.
"""

import re
from collections.abc import Mapping
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check

_EMPHASIS = re.compile(r"[*_`]")
_TABLE_RULE = re.compile(r"^\|?\s*:?-{2,}:?\s*(\|\s*:?-+:?\s*)+\|?$")


@check("docx_matches_its_markdown")
def docx_matches_its_markdown(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """The document's headings and tables are the ones in the markdown it was given."""
    import docx  # python-docx

    from vesper.capabilities.tools.authoring import source_headings

    outputs = [path for path in context.file_outputs(result) if path.is_file()]
    if len(outputs) != 1:
        return CheckResult.failed(f"expected exactly one document, got {len(outputs)}")
    markdown = params.get("markdown")
    if not isinstance(markdown, str):
        return CheckResult.failed("the request carried no markdown to compare against")

    document = docx.Document(str(outputs[0]))
    written = [
        _normalise(paragraph.text)
        for paragraph in document.paragraphs
        if paragraph.style.name.startswith("Heading") and paragraph.text.strip()
    ]
    expected = [_normalise(heading) for heading in source_headings(markdown)]
    if written != expected:
        return CheckResult.failed(
            f"the markdown has headings {expected}, the document has {written}",
            repairable=False,
        )

    tables = sum(bool(_TABLE_RULE.match(line.strip())) for line in markdown.splitlines())
    if len(document.tables) != tables:
        return CheckResult.failed(
            f"the markdown has {tables} table(s), the document has {len(document.tables)}",
            repairable=False,
        )
    if not any(paragraph.text.strip() for paragraph in document.paragraphs):
        return CheckResult.failed("the document has no text at all", repairable=False)
    return CheckResult.ok(
        f"{len(expected)} heading(s) and {tables} table(s), matching the markdown given"
    )


def _normalise(text: str) -> str:
    """Compare meaning, not markup: the source keeps ``**bold**``, the document does not."""
    return " ".join(_EMPHASIS.sub("", text).split())


@check("project_docs_are_grounded")
def project_docs_are_grounded(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """Each drafted document has a title, and every file it names is in the outline.

    Repairable: the model is told which paths do not exist and writes the documents again.
    """
    from pathlib import Path

    from vesper.capabilities.models.project_docs import cited_paths, is_known, outline_paths

    files = result.get("files")
    if not isinstance(files, Mapping) or not files:
        return CheckResult.failed("no documents came back", repairable=True)
    try:
        known = outline_paths(Path(str(params["outline"])).read_text(encoding="utf-8"))
    except (KeyError, OSError) as error:
        return CheckResult.failed(f"the outline could not be read: {error}")
    problems = []
    for name, text in files.items():
        if not str(text).lstrip().startswith("# "):
            problems.append(f"{name} does not start with a '# ' title")
        invented = sorted(
            {p for p in cited_paths(str(text)) if not is_known(p, known) and p not in files}
        )
        if invented:
            problems.append(
                f"{name} names files the project does not have: {', '.join(invented[:6])}"
            )
    if problems:
        return CheckResult.failed("; ".join(problems), repairable=True)
    return CheckResult.ok(f"{len(files)} document(s), every file they name is in the project")
