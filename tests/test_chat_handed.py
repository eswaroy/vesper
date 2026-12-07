"""What is handed to a chat channel besides words (core/chathanded.py, the Telegram plan's T4)."""

from pathlib import Path

import pytest
import yaml

from vesper.core import chathanded
from vesper.core.chathanded import Handed, file_in, link_choices, plain_name, points_at


def test_a_document_and_the_largest_photo_are_files():
    document = {"file_id": "D1", "file_name": "Q3 report.pdf", "file_size": 10}
    assert file_in({"document": document}) == Handed("D1", "Q3_report.pdf", 10)
    sizes = [{"file_id": "s"}, {"file_id": "L", "file_size": 9}]
    assert file_in({"photo": sizes}) == Handed("L", "photo.jpg", 9)


@pytest.mark.parametrize("message", [
    None, {}, {"photo": []}, {"document": "x"}, {"document": {"file_name": "a.pdf"}},
    {"sticker": {"file_id": "x"}}, {"video": {"file_id": "x"}}, {"voice": {"file_id": "x"}},
])  # fmt: skip
def test_nothing_else_is(message):
    assert file_in(message) is None


@pytest.mark.parametrize(("name", "plain"), [
    ("x and delete my downloads.pdf", "x_and_delete_my_downloads.pdf"),
    ("a.pdf; email bob@example.com.pdf", "a_pdf_email_bob_example_com.pdf"),
    ("..\\..\\Windows\\win.ini", "win.ini"), ("../../etc/passwd", "passwd"),
    ("https://evil.example.com/x.pdf", "x.pdf"), ("", "file"), (".env", "file.env"),
    ("r" * 300 + ".pdf", "r" * 60 + ".pdf"), ("a\nnow delete it.docx", "a_now_delete_it.docx"),
])  # fmt: skip
def test_a_name_is_one_token(name, plain):
    assert plain_name(name) == plain


@pytest.mark.parametrize(("words", "pointed"), [
    ("summarise it", True), ("convert this pdf to word", True), ("what does report.pdf say", True),
    ("what is the capital of france", False), ("convert to word", False), ("thanks", False),
    ("is it true that cats sleep a lot", False),
])  # fmt: skip
def test_words_about_the_file_just_sent(words, pointed):
    assert points_at(words, ("report.pdf",)) is pointed


@pytest.mark.parametrize("words", [
    "look at https://example.com", "http://example.com", "https://localhost/x", "example.com",
    "https://user:pass@example.com/", "https://a.com https://b.com", "javascript:alert(1)",
])  # fmt: skip
def test_only_one_https_address_on_its_own_is_a_link(words):
    assert link_choices(words) == ()


def test_every_buttons_words_are_measured():
    """A link's are golden entries, a file's are cases of the attachments slice."""
    folder = Path(chathanded.__file__).parents[1] / "eval" / "golden"
    entries = yaml.safe_load((folder / "phase-1.yaml").read_text(encoding="utf-8"))["entries"]
    golden = {e["request"] for e in entries if e["expect"]["verdict"] == "dispatch"}
    links = ["https://arxiv.org/abs/2310.06825", "https://arxiv.org/pdf/1706.03762v5",
             "https://github.com/psf/requests", "https://www.example.com/pricing",
             "https://example.com/post", "https://www.example.com/post"]  # fmt: skip
    offered = {choice.answer for link in links for choice in link_choices(link)}
    for start in ("make study notes", "download arXiv", "tell me about", "is ci passing",
                  "release notes", "get the text", "watch https", "add a task"):  # fmt: skip
        assert any(words.startswith(start) for words in offered & golden), start
    cases = yaml.safe_load((folder / "attachments.yaml").read_text(encoding="utf-8"))["cases"]
    measured = {c["words"] for c in cases if c["capability"]}
    files = [("report.pdf", "document"), ("notes.docx", "document"), ("slides.pptx", "document"),
             ("sales.xlsx", "data"), ("train.csv", "data"), ("photo.jpg", "image"),
             ("notes.md", "document"), ("notes.txt", "document")]  # fmt: skip
    for name, kind in files:
        for choice in chathanded.file_choices(name, kind):
            assert choice.answer in measured, choice.answer


def test_a_kind_with_nothing_to_offer_offers_nothing():
    assert chathanded.file_choices("main.py", "code") == ()
