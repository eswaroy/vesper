"""docx.create_from_markdown: a Word file whose structure matches the markdown given."""

from pathlib import Path

import docx
import pytest

from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools.authoring import create_from_markdown, source_headings
from vesper.core.executor import ExecutionStatus, Executor
from vesper.verify.checks.authoring import docx_matches_its_markdown
from vesper.verify.contract import CheckContext

MARKDOWN = """# Study notes

Gradient boosting builds trees one after another.

## Terms

| Term | Meaning |
|---|---|
| Learning rate | Step size |
"""


@pytest.fixture(scope="module")
def spec():
    return Registry.load().get("docx.create_from_markdown")


@pytest.fixture
def executor(tmp_path):
    return Executor(runs_root=tmp_path / "runs")


def test_headings_lists_and_tables_survive(executor, spec):
    run = executor.execute(spec, {"markdown": MARKDOWN, "file_name": "notes.docx"})
    assert run.status is ExecutionStatus.SUCCEEDED, run.reason
    assert run.result["headings"] == 2
    assert run.result["words"] == len(MARKDOWN.split())

    document = docx.Document(run.result["artifact"])
    styles = [p.style.name for p in document.paragraphs if p.style.name.startswith("Heading")]
    assert styles == ["Heading 1", "Heading 2"]
    assert len(document.tables) == 1
    assert document.tables[0].rows[1].cells[0].text == "Learning rate"


def test_the_default_name_is_used_when_none_is_given(executor, spec):
    run = executor.execute(spec, {"markdown": "# Title\n\nbody"})
    assert run.succeeded and Path(run.result["artifact"]).name == "document.docx"


def test_empty_markdown_is_refused_rather_than_writing_a_blank_document():
    with pytest.raises(PreconditionError, match="no markdown"):
        create_from_markdown("   \n\n")


@pytest.mark.parametrize("name", ["notes.doc", "sub/notes.docx", "../notes.docx", "notes"])
def test_a_file_name_that_is_not_a_plain_docx_name_is_refused(name):
    with pytest.raises(PreconditionError):
        create_from_markdown("# Title", name)


# ------------------------------------------------------------------ heading parsing
def test_hashes_inside_a_fenced_code_block_are_not_headings():
    markdown = "# Real\n\n```python\n# a comment\n```\n\n~~~\n## also not\n~~~\n\n## Second\n"
    assert source_headings(markdown) == ["Real", "Second"]


def test_closed_atx_headings_and_deep_levels_are_read():
    assert source_headings("### Deep ###\n####### too deep\n#\n") == ["Deep"]


# ------------------------------------------------------------------ the structure check
def run_check(spec, path, markdown):
    return docx_matches_its_markdown(
        {"artifact": str(path)}, {"markdown": markdown}, CheckContext(spec=spec)
    )


@pytest.fixture
def written(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return tmp_path / create_from_markdown(MARKDOWN, "notes.docx")["artifact"]


def test_a_document_that_matches_its_markdown_passes(spec, written):
    result = run_check(spec, written, MARKDOWN)
    assert result.passed and "2 heading(s) and 1 table(s)" in result.reason


def test_a_document_missing_a_heading_fails(spec, written):
    result = run_check(spec, written, MARKDOWN + "\n## Sources\n")
    assert not result.passed and "Sources" in result.reason and not result.repairable


def test_a_document_missing_a_table_fails(spec, written):
    result = run_check(spec, written, MARKDOWN + "\n| x | y |\n|---|---|\n| 1 | 2 |\n")
    assert not result.passed and "2 table(s), the document has 1" in result.reason


def test_bold_markup_in_a_heading_is_not_a_mismatch(spec, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    markdown = "# A **bold** title\n\nbody\n"
    path = tmp_path / create_from_markdown(markdown, "bold.docx")["artifact"]
    assert run_check(spec, path, markdown).passed


def test_smart_quotes_and_dashes_in_a_heading_are_not_a_mismatch(executor, spec):
    # pandoc writes ' as a curly quote, -- as a dash, ... as an ellipsis: the same heading.
    markdown = (
        "# Our Team's Sales -- the \"Year\" in Review...\n\nbody\n\n## Q3 --- what's next\n\nx\n"
    )
    run = executor.execute(spec, {"markdown": markdown, "file_name": "typography.docx"})
    assert run.status is ExecutionStatus.SUCCEEDED, run.reason


def test_a_request_without_markdown_fails_rather_than_passing_vacuously(spec, written):
    result = docx_matches_its_markdown({"artifact": str(written)}, {}, CheckContext(spec=spec))
    assert not result.passed and "no markdown" in result.reason
