"""The corpus library (Phase 5, deliverable 9): taught papers and drafted documents, copied in
by the trace that made them, removed with it. Scratch stores and folders only."""

import json

import pytest

from vesper.memory import sqlite as db
from vesper.memory.corpus import library, sources
from vesper.memory.corpus.indexer import Indexer
from vesper.memory.corpus.store import CorpusStore
from vesper.memory.traces import TraceRecord, TraceWriter
from vesper.safety.redaction import Redactor
from vesper.safety.retention import forget
from vesper.safety.sensitivity import EgressGate


class FakeEmbedder:
    model_name, dim = "fake@1", 4

    def embed(self, texts):
        return [[1.0, 0.0, 0.0, 0.0] for _ in texts]


@pytest.fixture(autouse=True)
def no_appdata_rule_for_tmp_path(monkeypatch):
    monkeypatch.setattr(sources, "program_folders", lambda: [])


@pytest.fixture
def world(tmp_path):
    runs = tmp_path / "runs"
    runs.mkdir()
    notes = runs / "a1" / "study-notes.md"
    notes.parent.mkdir()
    notes.write_text("# Study notes: Attention\n\n## In short\n\nSelf-attention only.\n", "utf-8")
    draft = runs / "b2" / "report.md"
    draft.parent.mkdir()
    draft.write_text("# Report\n\nA draft.\n", "utf-8")
    other = runs / "c3" / "converted.md"
    other.parent.mkdir()
    other.write_text("# Converted\n", "utf-8")
    store_path = tmp_path / "traces.sqlite"
    rows = {
        "kept": TraceRecord(entry_point="cli", raw_text="teach me arxiv 1706.03762",
                            executed="notes.compose@1.0.0", outcome="executed",
                            output_text=json.dumps({"artifact": str(notes)})),
        "draft": TraceRecord(entry_point="cli", raw_text="write a report as a word document",
                             executed="doc.compose@1.0.0", outcome="executed",
                             output_text=json.dumps({"artifact": str(draft)})),
        "other_capability": TraceRecord(entry_point="cli", raw_text="convert x",
                                        executed="doc.convert@1.1.0", outcome="executed",
                                        output_text=json.dumps({"artifact": str(other)})),
        "failed": TraceRecord(entry_point="cli", raw_text="teach me", outcome="failed",
                              executed="notes.compose@1.0.0",
                              output_text=json.dumps({"artifact": str(other)})),
        "imported": TraceRecord(entry_point="import:claude", raw_text="q", is_bootstrap=True,
                                executed="notes.compose@1.0.0", outcome="executed",
                                output_text=json.dumps({"artifact": str(other)})),
        "personal": TraceRecord(entry_point="cli", raw_text="q", sensitivity="HIGH",
                                executed="doc.compose@1.0.0", outcome="executed",
                                output_text=json.dumps({"artifact": str(other)})),
    }  # fmt: skip
    with TraceWriter(store_path) as writer:
        for record in rows.values():
            writer.submit(record)
    return tmp_path, store_path, rows


def test_only_the_owners_own_executed_kept_files_are_candidates(world):
    _, store_path, rows = world
    conn = db.connect(store_path, read_only=True)
    try:
        found = library.candidates(conn)
    finally:
        conn.close()
    assert {(k.trace_id, k.capability) for k in found} == {
        (rows["kept"].id, "notes.compose"),
        (rows["draft"].id, "doc.compose"),
    }


def test_sync_copies_once_and_drops_what_has_no_trace(world):
    tmp, store_path, rows = world
    root = tmp / "library"
    binned: list[str] = []
    conn = db.connect(store_path, read_only=True)
    try:
        first = library.sync(conn, root=root, trash=binned.append, runs_root=tmp / "runs")
        assert (first.added, first.removed) == (2, 0)
        copy = root / rows["kept"].id / "study-notes.md"
        assert copy.read_text("utf-8").startswith("# Study notes")
        copy.write_text("edited by hand", "utf-8")
        again = library.sync(conn, root=root, trash=binned.append, runs_root=tmp / "runs")
        assert again.added == 0 and copy.read_text("utf-8") == "edited by hand"  # never over
        (root / ("0" * 32)).mkdir()  # a folder whose request was forgotten elsewhere
        third = library.sync(conn, root=root, trash=binned.append, runs_root=tmp / "runs")
        assert third.removed == 1
        assert binned == [str(root / ("0" * 32))]
    finally:
        conn.close()


def test_forget_takes_the_library_folder_and_its_chunks(world):
    tmp, store_path, rows = world
    root = tmp / "library"
    conn = db.connect(store_path, read_only=True)
    try:
        library.sync(conn, root=root, trash=lambda path: None, runs_root=tmp / "runs")
    finally:
        conn.close()
    corpus_path = tmp / "corpus.sqlite"
    with CorpusStore(corpus_path) as corpus:
        corpus.add_source(root.resolve())
        Indexer(corpus, FakeEmbedder(), EgressGate(Redactor())).run()
        assert corpus.counts()["files"] == 2
    binned: list[str] = []
    report = forget(store_path, rows["kept"].id[:8], tmp / "backups", tmp / "runs", [],
                    trash=binned.append, corpus_path=corpus_path,
                    library_root=root)  # fmt: skip
    assert report.library == [root / rows["kept"].id]
    assert report.corpus_chunks >= 1
    with CorpusStore(corpus_path) as corpus:
        left = [row.path for row in corpus.files()]
        assert all(rows["kept"].id not in path for path in left) and len(left) == 1
        assert corpus.integrity()["chunks_without_file"] == 0


def test_vesper_corpus_add_library_then_index_copies_and_indexes(tmp_path, monkeypatch, capsys):
    from vesper.cli import corpus as corpus_cli
    from vesper.cli.main import main

    home = tmp_path / "home"
    (home / "data").mkdir(parents=True)
    monkeypatch.setenv("VESPER_HOME", str(home))
    paper = home / "data" / "runs" / "r1" / "paper.md"  # where a real run writes
    paper.parent.mkdir(parents=True)
    paper.write_text("# A paper\n\n## Method\n\nWe used gradient descent.\n", "utf-8")
    with TraceWriter(home / "data" / "traces.sqlite") as writer:
        writer.submit(TraceRecord(entry_point="cli", raw_text="fetch arxiv 1706.03762",
                                  executed="paper.fetch@1.1.0", outcome="executed",
                                  output_text=json.dumps({"artifact": str(paper)})))  # fmt: skip
    store_path = home / "data" / "corpus" / "corpus.sqlite"
    monkeypatch.setattr(corpus_cli, "open_store", lambda: CorpusStore(store_path))
    monkeypatch.setattr(corpus_cli, "embedder_factory", FakeEmbedder)
    monkeypatch.setattr(corpus_cli, "gate_factory", lambda: EgressGate(Redactor()))
    monkeypatch.setattr(corpus_cli, "writer_factory",
                        lambda gate: TraceWriter(tmp_path / "t.sqlite"))  # fmt: skip
    assert main(["corpus", "add", "--library"]) == 0
    assert main(["corpus", "index"]) == 0
    out = capsys.readouterr().out
    assert "library: 1 new file(s) copied in" in out and "1 indexed" in out
    with CorpusStore(store_path) as corpus:
        (row,) = corpus.files()
        assert row.path.endswith("paper.md") and "library" in row.path


def test_a_row_naming_a_file_outside_the_run_folders_is_never_copied(tmp_path):
    """Phase 5 review: the library copies only what vesper wrote into a run folder."""
    private = tmp_path / "elsewhere" / "diary.md"
    private.parent.mkdir()
    private.write_text("# Not a vesper output\n", "utf-8")
    (tmp_path / "runs").mkdir()
    store_path = tmp_path / "traces.sqlite"
    with TraceWriter(store_path) as writer:
        writer.submit(TraceRecord(entry_point="cli", raw_text="write a report",
                                  executed="doc.compose@1.0.0", outcome="executed",
                                  output_text=json.dumps({"artifact": str(private)})))  # fmt: skip
    conn = db.connect(store_path, read_only=True)
    try:
        report = library.sync(conn, root=tmp_path / "library", trash=lambda path: None,
                              runs_root=tmp_path / "runs")  # fmt: skip
    finally:
        conn.close()
    assert (report.added, report.outside) == (0, 1)
    assert not any((tmp_path / "library").rglob("*.md"))
