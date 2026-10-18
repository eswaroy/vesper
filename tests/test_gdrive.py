"""Google Drive folders in the corpus (2026-10-17, feature 9 of the engineer features):
capabilities/tools/gdrive.py, `vesper corpus add --drive` and the sync before an index run.

Nothing reaches Google: a fake answers like the Drive API (listings by parent and by name, a
file's metadata, exports and downloads), the mirror and the index are scratch, and the corpus
is indexed with a stand-in embedder."""

import argparse
import hashlib
import json
import re
from urllib.parse import parse_qs, unquote, urlsplit

import pytest

from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.tools import gdrive, google, web
from vesper.memory.corpus import sources
from vesper.memory.corpus.indexer import Indexer
from vesper.memory.corpus.store import CorpusStore
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate

DOC = "application/vnd.google-apps.document"
SHEET = "application/vnd.google-apps.spreadsheet"
FOLDER = gdrive.FOLDER
WORK = "1WorkFolderIdAbcdefghijkl"


class Drive:
    """The owner's Google Drive, as the Drive API answers for it."""

    def __init__(self):
        self.items: dict[str, dict] = {}
        self.fetched: list[str] = []

    def add(self, file_id, name, mime, parent, content=b"", modified="2026-10-01T09:00:00Z",
            size=None):  # fmt: skip
        self.items[file_id] = {"id": file_id, "name": name, "mimeType": mime, "parent": parent,
                               "content": content, "modifiedTime": modified,
                               **({"size": str(size if size is not None else len(content))}
                                  if mime != FOLDER and not mime.startswith(
                                      "application/vnd.google-apps") else {})}  # fmt: skip

    def call(self, method, url, body=None, *, headers=None):
        parts = urlsplit(url)
        if parts.path.endswith("/files"):
            query = parse_qs(parts.query)["q"][0]
            parent = re.match(r"'([^']+)' in parents", query)
            named = re.match(r"name = '((?:[^'\\]|\\.)*)'", query)
            listed = [
                item for item in self.items.values()
                if (parent and item["parent"] == parent.group(1))
                or (named and item["name"] == named.group(1) and item["mimeType"] == FOLDER)
            ]  # fmt: skip
            return {"files": [{k: v for k, v in i.items() if k not in ("content", "parent")}
                              for i in listed]}  # fmt: skip
        item = self.items.get(unquote(parts.path.rsplit("/", 1)[-1]))
        if item is None:
            raise web.ServiceRefused(gdrive.HOST, 404, "NOT_FOUND")
        return {"id": item["id"], "name": item["name"], "mimeType": item["mimeType"],
                "trashed": False}  # fmt: skip

    def download(self, url, *, max_bytes):
        parts = urlsplit(url)
        segments = [unquote(s) for s in parts.path.split("/")]
        file_id = segments[-2] if segments[-1] == "export" else segments[-1]
        self.fetched.append(file_id)
        content = self.items[file_id]["content"]
        if len(content) > max_bytes:
            raise web.TooLarge("the file at www.googleapis.com is larger than the cap")
        return content


@pytest.fixture
def drive(tmp_path, monkeypatch):
    service = Drive()
    service.add(WORK, "Work", FOLDER, "root")
    monkeypatch.setattr(gdrive, "session_factory", lambda: service)
    monkeypatch.setattr(gdrive, "home_dir", tmp_path / "drive")
    monkeypatch.setattr(sources, "program_folders", lambda: [])  # tmp_path lives in AppData
    return service


IMAGE = "[image1]: <data:image/png;base64," + "iVBORw0KGgo" * 200 + ">"


def fill(service):
    service.add(
        "doc1",
        "Design notes",
        DOC,
        WORK,
        f"# Storage\n\nWe keep the index in SQLite.\n\n![][image1]\n\n{IMAGE}\n".encode(),
    )
    service.add("sheet1", "Budget", SHEET, WORK, b"PK\x03\x04 a workbook")
    service.add("pdf1", "paper.pdf", "application/pdf", WORK, b"%PDF-1.7 a paper")
    service.add("zip1", "photos.zip", "application/zip", WORK, b"PK zip")
    service.add("sub1", "Old", FOLDER, WORK)
    service.add("md1", "old notes.md", "text/markdown", "sub1", b"# Old\n\nBefore the move.\n")
    service.add("md2", "old notes.md", "text/markdown", "sub1", b"# Twin\n\nThe same name.\n")


# ------------------------------------------------------------------ the folders added
def test_a_folder_is_found_by_name_or_id_never_picked(drive):
    assert gdrive.find_folder(drive, "Work").folder_id == WORK
    assert gdrive.find_folder(drive, WORK).name == "Work"
    assert gdrive.find_folder(drive, "My Drive").folder_id == "root"
    with pytest.raises(PreconditionError, match="no folder named 'Nope'"):
        gdrive.find_folder(drive, "Nope")
    drive.add("2WorkFolderIdAbcdefghijkl", "Work", FOLDER, "root")
    with pytest.raises(PreconditionError, match="2 folders .* are named 'Work': add one by its id"):
        gdrive.find_folder(drive, "Work")


def test_adding_and_removing_a_folder(drive):
    folder = gdrive.add_folder("Work")
    assert gdrive.folders() == [folder] and folder.mirror.is_dir()
    (folder.mirror / "x.md").write_text("a copy", encoding="utf-8")
    assert gdrive.remove_folder("work") == folder
    assert gdrive.folders() == [] and not folder.mirror.exists()
    assert gdrive.remove_folder("Work") is None


# ------------------------------------------------------------------ the mirror
def test_the_mirror_holds_what_the_corpus_reads_and_only_what_changed_is_fetched_again(drive):
    fill(drive)
    folder = gdrive.add_folder("Work")
    report = gdrive.sync(drive, folder)
    root = folder.mirror
    names = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    assert names == [
        ".vesper-drive.json", "Budget.xlsx", "Design notes.md", "Old/old notes (md2).md",
        "Old/old notes.md", "paper.pdf",
    ]  # fmt: skip
    notes = (root / "Design notes.md").read_text(encoding="utf-8")
    assert "We keep the index in SQLite." in notes and "base64" not in notes  # pictures left out
    assert (report.fetched, report.left_out) == (5, 1)  # the zip is not a kind the index reads
    drive.fetched.clear()
    again = gdrive.sync(drive, folder)
    assert again.unchanged == 5 and drive.fetched == []  # nothing changed: nothing fetched
    drive.items["pdf1"]["modifiedTime"] = "2026-10-02T09:00:00Z"
    drive.items["md1"]["name"] = "renamed.md"
    del drive.items["sheet1"]
    third = gdrive.sync(drive, folder)
    assert sorted(drive.fetched) == ["md1", "pdf1"] and third.removed == 1
    assert not (root / "Budget.xlsx").exists() and (root / "Old" / "renamed.md").is_file()
    assert not (root / "Old" / "old notes.md").exists()  # the old name went with the rename


def test_a_file_too_large_or_failing_is_counted_and_an_old_copy_kept(drive, monkeypatch):
    fill(drive)
    folder = gdrive.add_folder("Work")
    gdrive.sync(drive, folder)
    monkeypatch.setattr(gdrive, "MAX_BYTES", 10)
    drive.items["pdf1"]["modifiedTime"] = "2026-10-03T09:00:00Z"
    report = gdrive.sync(drive, folder)
    assert report.too_large >= 1 and (folder.mirror / "paper.pdf").is_file() is False
    monkeypatch.setattr(gdrive, "MAX_BYTES", 50 * 1024 * 1024)

    def failing(url, *, max_bytes):
        raise web.ServiceRefused(gdrive.HOST, 500, "INTERNAL")

    gdrive.sync(drive, folder)
    drive.items["md2"]["modifiedTime"] = "2026-10-04T09:00:00Z"
    monkeypatch.setattr(drive, "download", failing)
    failed = gdrive.sync(drive, folder)
    assert failed.failed == 1 and (folder.mirror / "Old" / "old notes (md2).md").is_file()


# ------------------------------------------------------------------ before an index run
def test_offline_or_without_the_permission_nothing_is_read_and_it_is_said(drive, tmp_path,
                                                                          monkeypatch):  # fmt: skip
    from vesper.core import network

    folder = gdrive.add_folder("Work")
    with CorpusStore(tmp_path / "corpus.sqlite") as store:
        assert gdrive.sync_all(store) is None  # added, but not a corpus source: nothing to do
        store.add_source(folder.mirror.resolve(), kind="index")
        monkeypatch.setattr(network, "offline_now", lambda clock=None: True)
        assert "offline" in gdrive.sync_all(store).summary()
        monkeypatch.setattr(network, "offline_now", lambda clock=None: False)
        monkeypatch.setattr(gdrive, "session_factory", None)
        google._write_grant(google.Grant(google.SCOPES, 1.0))  # a scratch grant: no Drive
        said = gdrive.sync_all(store).summary()
    assert "not read: vesper may not read your Google Drive" in said
    assert "vesper google auth --with drive" in said


def test_a_drive_folder_is_indexed_like_any_folder(drive, tmp_path):
    fill(drive)
    gate = EgressGate(Redactor())

    class Embedder:
        model_name, dim = "fake-embedder@1", 8

        def embed(self, texts):
            return [[b / 255 for b in hashlib.sha256(t.encode()).digest()[:8]] for t in texts]

    folder = gdrive.add_folder("Work")
    with CorpusStore(tmp_path / "corpus.sqlite") as store:
        store.add_source(folder.mirror.resolve(), kind="index", local_only=True)
        report = gdrive.sync_all(store)
        indexed = Indexer(store, Embedder(), gate).run()
        rows = {row.path: row for row in store.files()}
        [notes] = [path for path in rows if path.endswith("Design notes.md")]
        chunks = store.chunks_of(notes)
    assert report.fetched == 5 and indexed.indexed >= 3
    assert all(".vesper-drive.json" not in path for path in rows)  # the manifest is never read
    text = " ".join(str(chunk["text"]) for chunk in chunks)
    assert "We keep the index in SQLite." in text and "base64" not in text
    assert all(chunk["local_only"] for chunk in chunks)  # as added: never sent to a hosted model


def test_the_command_adds_and_removes_a_drive_folder(drive, tmp_path, monkeypatch, capsys):
    from vesper.cli import corpus as cli

    path = tmp_path / "corpus.sqlite"
    monkeypatch.setattr(cli, "open_store", lambda: CorpusStore(path))
    added = cli._add(argparse.Namespace(folder=None, library=False, drive="Work", local_only=True))
    assert added == 0 and "added the Google Drive folder 'Work'" in capsys.readouterr().out
    with CorpusStore(path) as store:
        [source] = [s for s in store.sources() if s.kind == "index"]
        assert source.local_only and source.path == gdrive.folders()[0].mirror.resolve()
    removed = cli._remove(argparse.Namespace(path=None, drive="Work"))
    assert removed == 0 and "Drive itself is untouched" in capsys.readouterr().out
    with CorpusStore(path) as store:
        assert not [s for s in store.sources() if s.kind == "index"]
    assert gdrive.folders() == []
    missing = cli._add(argparse.Namespace(folder=None, library=False, drive="Nope",
                                          local_only=False))  # fmt: skip
    assert missing == 1 and "no folder named 'Nope'" in capsys.readouterr().err


def test_what_leaves_is_ids_and_formats_through_the_guarded_download(drive):
    folder = gdrive.add_folder("Work")
    fill(drive)
    gdrive.sync(drive, folder)
    manifest = json.loads((folder.mirror / gdrive.MANIFEST).read_text(encoding="utf-8"))
    assert set(manifest) == {"doc1", "sheet1", "pdf1", "md1", "md2"}
    assert all(set(entry) == {"path", "modified"} for entry in manifest.values())  # no content
