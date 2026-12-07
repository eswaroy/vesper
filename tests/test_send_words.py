"""The words that ask for a file on the owner's phone (core/sendwords.py, Telegram T5)."""

import pytest

from vesper.core.sendwords import asked


@pytest.mark.parametrize(("words", "thing"), [
    ("send me report.pdf", "report.pdf"),
    ("send me the file report.pdf", "report.pdf"),
    ("can you send me budget.xlsx from my documents", "budget.xlsx"),
    ("please send D:/Work/minutes.docx to my phone", "D:/Work/minutes.docx"),
    ('send me "C:/My Work/final notes.docx"', "C:/My Work/final notes.docx"),
    ("send me my resume 2026.pdf", "resume 2026.pdf"),
    ("send my resume.pdf to me on telegram", "resume.pdf"),
    ("share slides.pptx with my phone", "slides.pptx"),
    ("text me notes.md", "notes.md"),
        (r"send me D:\Work\a.docx", r"D:\Work\a.docx"),
    ("send it to my phone", "it"),
    ("send me the pdf", "the pdf"),
    ("send the presentation to my telegram", "the presentation"),
    ("send that file to my phone.", "that file"),
])  # fmt: skip
def test_a_file_asked_for(words, thing):
    assert asked(words) == thing


@pytest.mark.parametrize("words", [
    "email me report.pdf",
    "send me report.pdf by email",
    "send report.pdf to ravi@example.com",
    "send report.pdf to ravi",
    "send me report.pdf on whatsapp",
    "send me the latest papers on diffusion",
    "send me a summary of report.pdf",
    "send me a reminder at 5pm",
    "send me the weather",
    "how do I send report.pdf to my phone",
    "can my phone open report.pdf",
    "send draft 3",
    "send it to ravi",
    "send it",
    "send me an email saying hi",
    "send me an email saying see report.pdf",
    "send me a note about budget.xlsx",
    "send me report.pdf and then delete it",
    "send me report.pdf and budget.xlsx",
    "open report.pdf",
    "send a message to my phone",
    "send me example.com",
    "send me setup.exe",
    "what did I send to my phone",
])  # fmt: skip
def test_anything_else_is_not(words):
    assert asked(words) is None
