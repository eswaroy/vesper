"""Rule-based parameter extraction: what it fills in, and what it refuses to guess.

The refusals are the point. A wrong path is a wrong file read or written, so every
case where the request does not clearly say something has to come back as a question
rather than a plausible default.
"""

import shutil
from pathlib import Path

import pytest

from vesper.capabilities.registry import Registry
from vesper.core.parameters import extract

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def registry():
    return Registry.load()


@pytest.fixture
def work(tmp_path):
    """A directory with the files a request might name."""
    shutil.copy(FIXTURES / "three_page.pdf", tmp_path / "report.pdf")
    shutil.copy(FIXTURES / "notes.md", tmp_path / "notes.md")
    shutil.copy(FIXTURES / "report.docx", tmp_path / "draft.docx")
    (tmp_path / "old.txt").write_text("a\n", encoding="utf-8")
    (tmp_path / "new.txt").write_text("b\n", encoding="utf-8")
    return tmp_path


def run(registry, capability, text, work):
    return extract(registry.get(capability), text, cwd=work)


# ------------------------------------------------------------------ the exit criterion
def test_the_phase_1_exit_request(registry, work):
    """`vesper "convert report.pdf to word"` — a relative path and an everyday word."""
    result = run(registry, "doc.convert", "convert report.pdf to word", work)
    assert result.complete
    assert result.params == {
        "source_path": str(work / "report.pdf"),
        "target_format": "docx",
    }
    assert Path(result.params["source_path"]).is_absolute()  # the executor requires it


@pytest.mark.parametrize(
    ("text", "target"),
    [
        ("turn draft.docx into a pdf", "pdf"),
        ("convert notes.md to html", "html"),
        ("save report.pdf as a word document", "docx"),
        ("convert draft.docx to plain text", "txt"),
        ("I need notes.md as an odt document", "odt"),
    ],
)
def test_everyday_words_for_formats(registry, work, text, target):
    assert run(registry, "doc.convert", text, work).params["target_format"] == target


def test_the_source_files_own_extension_is_not_mistaken_for_the_destination(registry, work):
    """ "convert report.pdf to word" names pdf only as the source; counting it would ask."""
    result = run(registry, "doc.convert", "convert report.pdf to word", work)
    assert result.params["target_format"] == "docx" and result.complete


# ------------------------------------------------------------------ what it will not guess
def test_a_file_that_is_not_there_is_a_question_not_a_guess(registry, work):
    result = run(registry, "doc.convert", "convert missing.pdf to word", work)
    assert not result.complete and result.missing == ("source_path",)
    assert "missing.pdf is not in" in result.problems[0]
    assert "source_path" not in result.params


def test_a_request_with_no_destination_asks(registry, work):
    result = run(registry, "doc.convert", "convert report.pdf", work)
    assert result.missing == ("target_format",)
    assert result.params["source_path"] == str(work / "report.pdf")


@pytest.mark.parametrize(
    "text", ["convert report.pdf to word or pdf", "convert report.pdf into pdf and docx"]
)
def test_two_destinations_ask_rather_than_pick_the_first(registry, work, text):
    result = run(registry, "doc.convert", text, work)
    assert result.missing == ("target_format",)
    assert "more than one format" in result.problems[0]


def test_free_text_that_no_rule_can_reach_is_reported(registry, work):
    """docx.create_from_markdown needs prose: Phase 1 has no model, so it must ask."""
    result = run(registry, "docx.create_from_markdown", "make a word document of this", work)
    assert result.missing == ("markdown",)


# ------------------------------------------------------------------ the spec's sources
def test_request_text_source_passes_the_whole_request(registry, work):
    text = "ModuleNotFoundError: No module named 'pandas'"
    result = run(registry, "env.diagnose_error", text, work)
    assert result.params["error_text"] == text
    assert result.params["project_path"] == str(work)  # working_directory


def test_working_directory_source_needs_no_path_in_the_request(registry, work):
    result = run(registry, "code.context_bundle", "bundle this project for a chat", work)
    assert result.complete and result.params["root_path"] == str(work)


def test_two_file_parameters_take_the_paths_in_the_order_written(registry, work):
    result = run(registry, "text.diff_and_merge", "diff old.txt against new.txt", work)
    assert result.params["left_path"] == str(work / "old.txt")
    assert result.params["right_path"] == str(work / "new.txt")
    assert "base_path" not in result.params  # optional, and the spec has a default


def test_an_optional_parameter_with_a_default_is_left_to_the_spec(registry, work):
    result = run(registry, "pdf.extract_text", "extract the text from report.pdf", work)
    assert result.complete and set(result.params) == {"source_path"}


def test_quoted_paths_with_spaces_are_understood(registry, work):
    spaced = work / "my report.pdf"
    shutil.copy(work / "report.pdf", spaced)
    result = run(registry, "doc.convert", 'convert "my report.pdf" to word', work)
    assert result.params["source_path"] == str(spaced)


def test_an_absolute_path_is_used_as_given(registry, work):
    result = run(registry, "pdf.extract_text", f"extract the text from {work / 'report.pdf'}", work)
    assert result.params["source_path"] == str(work / "report.pdf")


def test_notes_say_where_each_value_came_from(registry, work):
    result = run(registry, "doc.convert", "convert report.pdf to word", work)
    assert any("from word" in note for note in result.notes)
    assert any("report.pdf" in note for note in result.notes)


def test_every_spec_can_be_asked_without_raising(registry, work):
    """The extractor must never throw at a person: it reports instead."""
    for spec in registry.specs:
        result = extract(spec, "do the thing with report.pdf", cwd=work)
        assert isinstance(result.params, dict)
        assert result.complete or result.problems  # a miss always explains itself
