"""The text of a file about to leave the laptop (core/filetext.py, the Telegram plan's T5): what
is in it has to be read, or it does not go."""

import io
import zipfile

import pytest

from vesper.core import filetext
from vesper.core.filetext import Unreadable, read

PNG = bytes.fromhex("89504e470d0a1a0a") + b"0" * 64


def office(**parts: str | bytes) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as made:
        for name, body in parts.items():
            made.writestr(name, body)
    return out.getvalue()


def test_runs_of_one_paragraph_are_one_text():
    """Word splits a word over runs at will: a number split over two is still that number."""
    body = "<w:p><w:r><w:t>12345</w:t></w:r><w:r><w:t>67890</w:t></w:r></w:p><w:p>next</w:p>"
    text = read("a.docx", office(**{"word/document.xml": body})).text
    assert "1234567890" in text
    assert "67890next" not in text


def test_headers_comments_notes_properties_and_links_are_read():
    data = office(**{
        "word/document.xml": "<w:p>body</w:p>",
        "word/header1.xml": "<w:p>the header</w:p>",
        "word/comments.xml": '<w:comment w:author="Writer"><w:p>a comment</w:p></w:comment>',
        "docProps/core.xml": "<dc:creator>Someone &amp; co</dc:creator>",
        "word/_rels/document.xml.rels":
            '<Relationship Target="https://example.com/x?a=1" TargetMode="External"/>'
            '<Relationship Target="styles.xml"/>',
        "ppt/slides/slide1.xml": '<p:cNvPr id="4" name="Box" descr="what it shows"/>',
    })  # fmt: skip
    text = read("a.docx", data).text
    for words in ("the header", "Writer", "a comment", "Someone & co", "example.com/x?a=1",
                  "what it shows"):  # fmt: skip
        assert words in text
    assert "styles.xml" not in text


def test_cells_of_a_row_are_apart():
    sheet = "<row><c><v>4111</v></c><c><v>1111</v></c></row>"
    assert "41111111" not in read("a.xlsx", office(**{"xl/worksheets/sheet1.xml": sheet})).text


def test_a_part_nobody_can_read_is_refused():
    with pytest.raises(Unreadable, match="something inside"):
        read("a.docx", office(**{"word/document.xml": "x", "word/embeddings/o.bin": b"x"}))
    with pytest.raises(Unreadable, match="something inside"):
        read("a.docx", office(**{"word/document.xml": "x", "word/vbaProject.bin": b"x"}))


def test_pictures_inside_are_counted_not_refused():
    data = office(**{"ppt/slides/slide1.xml": "<a:p>x</a:p>", "ppt/media/image1.png": PNG})
    assert read("a.pptx", data).pictures == 1


def test_an_office_file_that_unpacks_to_too_much_is_refused(monkeypatch):
    monkeypatch.setattr(filetext, "MAX_UNPACKED", 1000)
    with pytest.raises(Unreadable, match="too long"):
        read("a.docx", office(**{"word/document.xml": "x" * 2000}))


def pdf(**how) -> bytes:
    import pymupdf

    with pymupdf.open() as made:
        for words in how.get("pages", ("hello",)):
            made.new_page().insert_text((72, 72), words)
        made.set_metadata({"title": how.get("title", "")})
        if how.get("link"):
            made[0].insert_link({"kind": pymupdf.LINK_URI, "uri": how["link"],
                                 "from": pymupdf.Rect(0, 0, 9, 9)})  # fmt: skip
        if how.get("note"):
            made[0].add_text_annot((50, 50), how["note"])
        if how.get("inside"):
            made.embfile_add("x.txt", b"inside")
        extra = {}
        if how.get("locked"):
            extra = {"encryption": pymupdf.PDF_ENCRYPT_AES_256, "user_pw": "a", "owner_pw": "b"}
        return made.tobytes(**extra)


def test_every_page_the_title_links_and_notes_of_a_pdf_are_read():
    text = read("a.pdf", pdf(pages=("first", "second"), title="The title",
                             link="https://example.com/y", note="a note")).text  # fmt: skip
    for words in ("first", "second", "The title", "example.com/y", "a note"):
        assert words in text


@pytest.mark.parametrize("how", ["inside", "locked"])
def test_a_pdf_with_a_file_inside_or_a_password_is_refused(how):
    with pytest.raises(Unreadable):
        read("a.pdf", pdf(**{how: True}))


def test_a_pdf_without_words_is_pictures():
    assert read("a.pdf", pdf(pages=("",))).pictures == 1


@pytest.mark.parametrize("data", [b"caf\xc3\xa9 au lait", "café au lait".encode("utf-16")])
def test_text_is_read_whole(data):
    assert read("notes.md", data).text == "café au lait"


def test_a_picture_is_known_by_its_bytes():
    assert read("a.png", PNG).pictures == 1
    with pytest.raises(Unreadable):
        read("a.png", b"MZ")


@pytest.mark.parametrize("name", ["setup.exe", "run.bat", "a.zip", "a.docm", "a.html", "a.svg",
                                  "a.py", "a", "a.pdf.lnk"])  # fmt: skip
def test_only_documents_data_and_pictures_go(name):
    with pytest.raises(Unreadable, match="documents, data files and pictures"):
        read(name, b"hello")


@pytest.mark.parametrize("name", ["a.pdf", "a.docx", "a.txt"])
def test_a_program_under_another_name_is_refused(name):
    with pytest.raises(Unreadable):
        read(name, b"MZ" + b"\0" * 200)


def test_size_and_length_are_capped(monkeypatch):
    monkeypatch.setattr(filetext, "MAX_CHARS", 10)
    with pytest.raises(Unreadable, match="too long"):
        read("a.txt", b"x" * 11)
    monkeypatch.setattr(filetext, "MAX_BYTES", 5)
    with pytest.raises(Unreadable, match="MB"):
        read("a.txt", b"x" * 6)
    with pytest.raises(Unreadable, match="empty"):
        read("a.txt", b"")
