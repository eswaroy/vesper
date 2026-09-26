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


# pandoc's smart typography: the source's ' " -- --- ... come out curly, as dashes, as an
# ellipsis. Both sides are mapped to one plain form (found live 2026-09-27: every heading
# with an apostrophe failed, "Our Team's" against "Our Team’s").
_TYPOGRAPHY = str.maketrans(
    {"’": "'", "‘": "'", "‛": "'", "“": '"', "”": '"', "„": '"', "—": "-", "–": "-"}
)


def _normalise(text: str) -> str:
    """Compare meaning, not markup: the source keeps ``**bold**``, the document does not."""
    plain = text.replace("…", "...").translate(_TYPOGRAPHY)
    plain = plain.replace("---", "-").replace("--", "-")
    return " ".join(_EMPHASIS.sub("", plain).split())


MIN_DOCUMENT_SECTIONS, MAX_DOCUMENT_SECTIONS = 2, 10  # the prompt asks for 3-7; room either way
MIN_DOCUMENT_WORDS = 150


@check("document_draft_is_usable")
def document_draft_is_usable(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """A model's document Markdown, before a Word file is written from it (doc.compose).

    A '# ' title, 2 to 10 '## ' sections, at least 150 words, and the topic's own words in it
    (a document about something else is not this document). Every failure is repairable.
    """
    import re

    from vesper.capabilities.models.slides import topic_words

    markdown = result.get("markdown")
    if not isinstance(markdown, str) or not markdown.strip():
        return CheckResult.failed("no document came back", repairable=True)
    if not markdown.lstrip().startswith("# "):
        return CheckResult.failed("it does not start with a '# ' title", repairable=True)
    sections = len(re.findall(r"^## \S", markdown, re.MULTILINE))
    if not MIN_DOCUMENT_SECTIONS <= sections <= MAX_DOCUMENT_SECTIONS:
        return CheckResult.failed(
            f"it has {sections} '## ' section(s); a document needs "
            f"{MIN_DOCUMENT_SECTIONS} to {MAX_DOCUMENT_SECTIONS}",
            repairable=True,
        )
    words = re.findall(r"[a-z0-9]+", markdown.lower())
    if len(words) < MIN_DOCUMENT_WORDS:
        return CheckResult.failed(
            f"it has {len(words)} words; write at least {MIN_DOCUMENT_WORDS}", repairable=True
        )
    wanted = topic_words(str(params.get("topic", "")))
    if wanted and not wanted & set(words):
        return CheckResult.failed(
            f"none of the topic's words ({', '.join(sorted(wanted))}) appear in it",
            repairable=True,
        )
    return CheckResult.ok(f"a title and {sections} sections, {len(words)} words, on the topic")


@check("notes_cite_the_paper")
def notes_cite_the_paper(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """Every claim in the study notes cites a section, and every cited section exists.

    Repairable: the model is told which bullets lack a citation and which titles are wrong.
    It does not prove a claim is in the section it cites (Phase 5's groundedness model).
    """
    from pathlib import Path

    from vesper.capabilities.models.teaching import citation_problems, read_paper

    notes = result.get("markdown")
    if not isinstance(notes, str) or not notes.strip():
        return CheckResult.failed("no notes came back", repairable=True)
    try:
        _, sections = read_paper(Path(str(params["paper"])).read_text(encoding="utf-8"))
    except (KeyError, OSError) as error:
        return CheckResult.failed(f"the paper could not be read: {error}")
    problems = citation_problems(notes, [section.title for section in sections])
    if problems:
        more = f"; and {len(problems) - 8} more" if len(problems) > 8 else ""
        shown = "; ".join(problems[:8]) + more
        return CheckResult.failed(
            f"{shown}. Cite only these sections: " + ", ".join(s.title for s in sections[:40]),
            repairable=True,
        )
    return CheckResult.ok("every claim cites a section the paper has")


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
