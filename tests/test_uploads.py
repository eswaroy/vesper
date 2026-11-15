"""The files the page is handed (memory/uploads.py): a scratch folder, never the Recycle Bin."""

import pytest

from vesper.memory import uploads
from vesper.memory.uploads import UploadRefused

PDF = b"%PDF-1.7 a small one"
PNG = bytes.fromhex("89504e470d0a1a0a") + b"rest"
ZIP = b"PK" + bytes(20)


@pytest.fixture
def root(tmp_path):
    return tmp_path / "uploads"


def test_a_file_is_kept_under_its_batch_by_its_name_only(root):
    batch = uploads.new_batch()
    kept = uploads.add(batch, "C:/Users/someone/Desktop/report.pdf", PDF, root=root)
    assert (kept.name, kept.size, kept.kind) == ("report.pdf", len(PDF), "document")
    assert (root / batch / "report.pdf").read_bytes() == PDF
    assert uploads.paths(batch, ["report.pdf"], root=root) == [root / batch / "report.pdf"]
    assert uploads.add(batch, "../../evil/notes.md", b"# hi", root=root).name == "notes.md"
    assert sorted(p.name for p in (root / batch).iterdir()) == ["notes.md", "report.pdf"]


def test_never_over_a_file(root):
    batch = uploads.new_batch()
    assert uploads.add(batch, "notes.md", b"one", root=root).name == "notes.md"
    assert uploads.add(batch, "notes.md", b"two", root=root).name == "notes (2).md"
    assert (root / batch / "notes.md").read_bytes() == b"one"
    assert uploads.names(batch, root=root) == ["notes (2).md", "notes.md"]  # name order


@pytest.mark.parametrize(
    ("name", "data", "kind"),
    [("photo.PNG", PNG, "image"), ("deck.pptx", ZIP, "document"), ("sales.xlsx", ZIP, "data"),
     ("train.jsonl", b"{}", "data"), ("notes.txt", b"hi", "document"),
     ("app.py", b"x = 1", "code")],
)  # fmt: skip
def test_a_kind_vesper_reads_is_kept_and_labelled(root, name, data, kind):
    assert uploads.add(uploads.new_batch(), name, data, root=root).kind == kind


@pytest.mark.parametrize(
    ("name", "data", "why"),
    [
        ("setup.exe", b"MZ" + bytes(10), "Windows program"),
        ("report.pdf", b"MZ" + bytes(10), "Windows program"),  # whatever it is called
        ("report.pdf", b"just text", "not a PDF by its bytes"),
        ("photo.png", b"not an image", "not a PNG, JPEG or WebP"),
        ("sheet.xlsx", b"a,b", "not a Word, Excel or PowerPoint file"),
        ("archive.zip", ZIP, "is not a kind of file"),
        ("notes.md", b"", "is empty"),
        ("nul.txt", b"hi", "no name"),
        ("...", b"hi", "no name"),
    ],
)
def test_what_is_refused_and_why(root, name, data, why):
    batch = uploads.new_batch()
    with pytest.raises(UploadRefused, match=why):
        uploads.add(batch, name, data, root=root)
    assert uploads.names(batch, root=root) == []


def test_a_file_over_25_mb_is_refused(root):
    # Its own test: as a parametrize value, 25 MB of bytes became the test's name.
    batch = uploads.new_batch()
    with pytest.raises(UploadRefused, match="is over 25 MB"):
        uploads.add(batch, "big.txt", bytes(uploads.MAX_BYTES + 1), root=root)
    assert uploads.names(batch, root=root) == []


def test_a_batch_takes_ten_files_and_only_its_own_are_named(root):
    batch = uploads.new_batch()
    for number in range(uploads.MAX_FILES):
        uploads.add(batch, f"n{number}.md", b"x", root=root)
    with pytest.raises(UploadRefused, match="at most 10 files"):
        uploads.add(batch, "one-more.md", b"x", root=root)
    for wrong in ("../other/n0.md", "missing.md", "requests.json"):
        with pytest.raises(UploadRefused, match="not a file this page was handed"):
            uploads.paths(batch, [wrong], root=root)
    for bad in ("", "../x", "zz", "0123456789abcdeg"):
        with pytest.raises(UploadRefused, match="not a batch"):
            uploads.batch_dir(bad, root)


def test_forget_and_purge_reach_a_batch_by_the_requests_that_used_it(root):
    trashed: list[str] = []
    used, other = uploads.new_batch(), uploads.new_batch()
    uploads.add(used, "a.md", b"x", root=root)
    uploads.add(other, "b.md", b"x", root=root)
    uploads.link(used, "trace-1", root=root)
    uploads.link(used, "trace-2", root=root)
    uploads.link(used, "trace-1", root=root)  # once
    uploads.link(other, "trace-9", root=root)
    assert uploads.names(used, root=root) == ["a.md"]  # the links are never one of its files
    assert uploads.forget(root, ["trace-2", "trace-5"], None, trashed.append) == 1
    assert trashed == [str(root / used)]


def test_a_closed_chip_removes_its_file(root):
    trashed: list[str] = []
    batch = uploads.new_batch()
    uploads.add(batch, "a.md", b"x", root=root)
    assert uploads.remove(batch, "a.md", root=root, trash=trashed.append)
    assert trashed == [str(root / batch / "a.md")]
