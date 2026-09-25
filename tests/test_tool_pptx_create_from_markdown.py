"""pptx.create_from_markdown: a deck whose slides match the markdown given.

The verifier is the part worth testing hardest: a valid .pptx says nothing about a converter
that dropped a section, so the check reads the markdown independently and compares.
"""

import zipfile
from pathlib import Path

import pytest

from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools.presentations import (
    create_from_markdown,
    plan_slides,
    read_deck,
)
from vesper.core.executor import ExecutionStatus, Executor
from vesper.verify.checks.presentations import pptx_matches_its_markdown
from vesper.verify.contract import CheckContext

SLIDES = """---
title: Quarterly review
---

# Results

Revenue grew in every region.

- North up 8 percent
- South up 3 percent

# Next steps

Hire two engineers.
"""

SECTIONS = """# Part one

## Setup

Install the tool.

## Usage

Run it twice.

# Part two

## Wrap up

Done.
"""


@pytest.fixture(scope="module")
def spec():
    return Registry.load().get("pptx.create_from_markdown")


@pytest.fixture
def executor(tmp_path):
    return Executor(runs_root=tmp_path / "runs")


@pytest.fixture
def in_scratch(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return tmp_path


# ------------------------------------------------------------------ through the executor
def test_a_deck_is_written_verified_and_reported(executor, spec):
    run = executor.execute(spec, {"markdown": SLIDES, "file_name": "review.pptx"})
    assert run.status is ExecutionStatus.SUCCEEDED, run.reason
    assert run.result["slides"] == 3
    assert run.result["titles"] == ["Quarterly review", "Results", "Next steps"]
    assert Path(run.result["artifact"]).name == "review.pptx"
    assert zipfile.is_zipfile(run.result["artifact"])


def test_the_default_name_is_used_when_none_is_given(executor, spec):
    run = executor.execute(spec, {"markdown": "# Title\n\nbody"})
    assert run.succeeded and Path(run.result["artifact"]).name == "slides.pptx"


def test_empty_markdown_is_refused_rather_than_writing_a_blank_deck():
    with pytest.raises(PreconditionError, match="no markdown"):
        create_from_markdown("  \n\n")


@pytest.mark.parametrize("name", ["deck.ppt", "sub/deck.pptx", "../deck.pptx", "deck", "deck.docx"])
def test_a_file_name_that_is_not_a_plain_pptx_name_is_refused(name):
    with pytest.raises(PreconditionError):
        create_from_markdown("# Title", name)


# ------------------------------------------------------------------ what becomes a slide
def test_the_slide_level_is_the_highest_heading_with_content_under_it():
    assert plan_slides(SLIDES).level == 1
    assert plan_slides(SECTIONS).level == 2  # level 1 only introduces sections


def test_headings_above_the_slide_level_become_title_only_section_slides(in_scratch):
    plan = plan_slides(SECTIONS)
    assert plan.titles == ("Part one", "Setup", "Usage", "Part two", "Wrap up")
    result = create_from_markdown(SECTIONS, "sections.pptx")
    assert result["titles"] == list(plan.titles)


def test_a_title_block_makes_a_title_slide_first():
    assert plan_slides(SLIDES).titles[0] == "Quarterly review"


def test_a_setext_heading_is_a_heading_and_a_hash_inside_code_is_not():
    markdown = "Real one\n========\n\ntext\n\n```python\n# a comment, not a slide\n```\n"
    assert plan_slides(markdown).titles == ("Real one",)


def test_markup_in_a_heading_is_not_part_of_its_title(in_scratch):
    markdown = "# A **bold** and `coded` title\n\nbody\n"
    assert plan_slides(markdown).titles == ("A bold and coded title",)
    assert create_from_markdown(markdown, "bold.pptx")["titles"] == ["A bold and coded title"]


def test_a_horizontal_rule_makes_an_untitled_slide(in_scratch):
    result = create_from_markdown("# One\n\nfirst\n\n---\n\nunder a rule\n", "rule.pptx")
    assert result["slides"] == 2 and result["titles"] == ["One"]
    untitled = read_deck("rule.pptx")[1]
    assert untitled.title == "" and untitled.text == "under a rule"


def test_a_table_is_read_back_as_slide_text(in_scratch):
    markdown = "# Terms\n\n| Term | Meaning |\n|---|---|\n| Learning rate | Step size |\n"
    create_from_markdown(markdown, "table.pptx")
    assert "Learning rate" in read_deck("table.pptx")[0].text


def test_speaker_notes_are_not_expected_on_the_slide(in_scratch, spec):
    markdown = "# Talk\n\nvisible words\n\n::: notes\nremember to smile\n:::\n"
    assert "remember" not in plan_slides(markdown).words
    path = in_scratch / create_from_markdown(markdown, "notes.pptx")["artifact"]
    assert run_check(spec, path, markdown).passed


# ------------------------------------------------------------------ the structure check
def run_check(spec, path, markdown):
    return pptx_matches_its_markdown(
        {"artifact": str(path)}, {"markdown": markdown}, CheckContext(spec=spec)
    )


@pytest.fixture
def written(in_scratch):
    return in_scratch / create_from_markdown(SLIDES, "review.pptx")["artifact"]


def test_a_deck_that_matches_its_markdown_passes(spec, written):
    result = run_check(spec, written, SLIDES)
    assert result.passed and "3 slide(s), 3 titled" in result.reason


def test_a_deck_missing_a_section_fails_and_is_not_worth_retrying(spec, written):
    result = run_check(spec, written, SLIDES + "\n# Risks\n\nSupply delays.\n")
    assert not result.passed and "Risks" in result.reason and not result.repairable


def test_a_deck_with_an_extra_slide_fails(spec, written):
    result = run_check(spec, written, "# Results\n\nRevenue grew in every region.\n")
    assert not result.passed and "Next steps" in result.reason


def test_a_deck_that_lost_the_words_fails_even_when_the_titles_match(spec, in_scratch):
    markdown = "# Plan\n\n" + " ".join(f"uniqueword{i}" for i in range(20)) + "\n"
    path = (
        in_scratch
        / create_from_markdown("# Plan\n\nsomething else entirely\n", "thin.pptx")["artifact"]
    )
    result = run_check(spec, path, markdown)
    assert not result.passed and "of the markdown's words" in result.reason


def test_a_file_that_is_not_a_presentation_fails_without_crashing(spec, in_scratch):
    (in_scratch / "fake.pptx").write_bytes(b"not a zip at all")
    result = run_check(spec, in_scratch / "fake.pptx", SLIDES)
    assert not result.passed and "not a readable presentation" in result.reason


def test_a_request_without_markdown_fails_rather_than_passing_vacuously(spec, written):
    result = pptx_matches_its_markdown({"artifact": str(written)}, {}, CheckContext(spec=spec))
    assert not result.passed and "no markdown" in result.reason


def test_the_check_reads_the_slides_in_presentation_order(written):
    assert [slide.title for slide in read_deck(written)] == [
        "Quarterly review",
        "Results",
        "Next steps",
    ]
