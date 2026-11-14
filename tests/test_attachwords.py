"""Naming an attached file in the words (core/attachwords.py): rules only, never a guess."""

import pytest

from vesper.core.attachwords import name_files


@pytest.mark.parametrize(
    ("words", "attached", "named"),
    [
        # a pointer and one file: the name stands where the pointer stood
        ("convert this to word", ["report.pdf"], "convert report.pdf to word"),
        ("convert it to pdf", ["notes.docx"], "convert notes.docx to pdf"),
        ("what is this?", ["diagram.png"], "what is diagram.png?"),
        ("get all the text out of it", ["paper.pdf"], "get all the text out of paper.pdf"),
        ("extract the text from this pdf", ["scan.pdf"], "extract the text from scan.pdf"),
        ("turn this file into a pdf", ["slides.pptx"], "turn slides.pptx into a pdf"),
        ("describe the attached image", ["photo.png"], "describe photo.png"),
        # a kind word names only a file of that kind
        ("read this spreadsheet", ["notes.docx"], "read this spreadsheet notes.docx"),
        ("check the numbers in the report against the spreadsheet", ["report.docx", "sales.xlsx"],
         "check the numbers in report.docx against sales.xlsx"),
        # no pointer: the file is said after the words
        ("convert to word", ["report.pdf"], "convert to word report.pdf"),
        ("what are the totals on this whiteboard?", ["whiteboard.jpg"],
         "what are the totals on this whiteboard? whiteboard.jpg"),
        # several files
        ("compare these two documents", ["a.docx", "b.docx"], "compare a.docx and b.docx"),
        ("what changed between these", ["jan.xlsx", "feb.xlsx"],
         "what changed between jan.xlsx and feb.xlsx"),
        ("merge them", ["a.md", "b.md", "c.md"], "merge a.md, b.md and c.md"),
        ("compare", ["a.docx", "b.docx"], "compare a.docx and b.docx"),
        # a file the words already name is not named twice
        ("convert report.pdf to word", ["report.pdf"], "convert report.pdf to word"),
        ("compare Plan.docx with this", ["plan.docx", "new.docx"],
         "compare Plan.docx with new.docx"),
        # words that are not about the file, and no words at all
        ("thanks", ["photo.png"], "thanks"),
        ("", ["photo.png"], "photo.png"),
        ("   ", ["a.pdf", "b.pdf"], "a.pdf and b.pdf"),
        ("is it true that llamas spit", [], "is it true that llamas spit"),
    ],
)  # fmt: skip
def test_an_attached_file_is_named_where_the_words_point(words, attached, named):
    assert name_files(words, attached) == named


def test_that_as_a_conjunction_is_never_a_pointer():
    # "it" before an adjective is not the file, and "that" introduces a clause: both stay
    assert name_files("is it true that llamas spit", ["zoo.pdf"]) == (
        "is it true that llamas spit zoo.pdf"
    )
    assert name_files("tell me that story again", ["a.txt"]) == "tell me that story again a.txt"


def test_a_file_name_with_spaces_is_quoted():
    assert (
        name_files("convert this to word", ["my report.pdf"]) == 'convert "my report.pdf" to word'
    )
