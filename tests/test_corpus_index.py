"""The personal corpus index (Phase 5, deliverable 1): sources, chunking, the store, incremental
indexing, the corpus.reindex capability and `vesper corpus`.

Every file here is a scratch folder under tmp_path, never the owner's own; the embedder is a
deterministic fake (no model is loaded), and VESPER_HOME points at tmp_path.
"""

import hashlib
import json
import shutil
import sys
from pathlib import Path

import pytest

from vesper.memory import sqlite as db
from vesper.memory.corpus import chunkers, sources
from vesper.memory.corpus.indexer import Indexer, IndexReport, trace_record
from vesper.memory.corpus.store import CorpusError, CorpusStore
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate

FIXTURES = Path(__file__).parent / "fixtures"
CARD = "4111 1111 1111 1111"  # Luhn-valid test number: CRITICAL by the gate's rules
TEST_KEY = "ab" * 32


class FakeEmbedder:
    model_name = "fake-embedder@1"
    dim = 8

    def __init__(self) -> None:
        self.calls = 0
        self.texts = 0

    def embed(self, texts):
        self.calls += 1
        self.texts += len(texts)
        return [[b / 255 for b in hashlib.sha256(t.encode()).digest()[:8]] for t in texts]


@pytest.fixture(autouse=True)
def no_appdata_rule_for_tmp_path(monkeypatch):
    """pytest's tmp_path is under AppData, which a real source may not be."""
    monkeypatch.setattr(sources, "program_folders", lambda: [])


@pytest.fixture
def gate():
    return EgressGate(Redactor())


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    return tmp_path / "home"


@pytest.fixture
def corpus(tmp_path):
    with CorpusStore(tmp_path / "corpus.sqlite") as store:
        yield store


@pytest.fixture
def notes(tmp_path):
    root = tmp_path / "notes"
    (root / "project").mkdir(parents=True)
    (root / "project" / "decisions.md").write_text(
        "# Vesper\n\n## Storage\n\nWe decided to keep the corpus in SQLite, beside the traces.\n"
        "\n## Retrieval\n\nHybrid search: BM25 and dense vectors, fused by rank.\n",
        encoding="utf-8",
    )
    (root / "todo.txt").write_text("Buy milk.\n\nCall the bank about the loan.\n", "utf-8")
    return root.resolve()


def index(store, gate, embedder=None, **kwargs):
    return Indexer(store, embedder or FakeEmbedder(), gate, **kwargs).run()


# ------------------------------------------------------------------ chunking
def test_markdown_is_chunked_by_heading_with_its_path(tmp_path):
    path = tmp_path / "plan.md"
    path.write_text(
        "# Plan\n\nIntro.\n\n## Decisions\n\nUse SQLite.\n\n```\n# not a heading\n```\n"
        "\n### Why\n\nOne file.\n\n## Open\n\nNothing.\n",
        encoding="utf-8",
    )
    pieces = chunkers.chunk_file(path, "markdown")
    titles = [piece.title("plan.md") for piece in pieces]
    assert titles == [
        "plan.md > Plan",
        "plan.md > Plan > Decisions",
        "plan.md > Plan > Decisions > Why",
        "plan.md > Plan > Open",
    ]
    assert "# not a heading" in pieces[1].text  # a fence's lines are not headings
    assert pieces[2].locator == {"heading": "Plan > Decisions > Why"}


def test_a_long_section_splits_at_paragraphs_and_never_inside_a_word():
    paragraphs = [("word " * 120).strip() for _ in range(5)]
    parts = chunkers.pack(paragraphs)
    assert all(len(part) <= chunkers.MAX_CHARS for part in parts)
    assert " ".join(" ".join(parts).split()) == " ".join(" ".join(paragraphs).split())
    long = "x" * 10 + " " + "y" * (chunkers.MAX_CHARS + 50)
    assert chunkers.pack([long]) == ["x" * 10, "y" * (chunkers.MAX_CHARS + 50)]


def test_python_is_chunked_by_symbol_and_a_long_class_by_method(tmp_path):
    body = "\n".join(f"        value_{i} = {i}" for i in range(80))
    path = tmp_path / "m.py"
    path.write_text(
        '"""Module doc."""\nimport os\n\n\ndef add(a, b):\n    """Add."""\n    return a + b\n\n\n'
        f'class Big:\n    """A big class."""\n\n    def one(self):\n{body}\n\n'
        f"    def two(self):\n        return 2\n",
        encoding="utf-8",
    )
    pieces = chunkers.chunk_file(path, "python")
    symbols = [p.locator.get("symbol") for p in pieces]
    assert symbols[:1] == ["add"]
    assert "Big" in symbols and "Big.one" in symbols and "Big.two" in symbols
    assert symbols[-1] == "<module>" and "Module doc." in pieces[-1].text
    assert next(p for p in pieces if p.locator.get("symbol") == "add").locator["line"] == 5


def test_broken_python_falls_back_to_blocks(tmp_path):
    path = tmp_path / "broken.py"
    path.write_text("def (:\n    pass\n\nx = 1\n", encoding="utf-8")
    pieces = chunkers.chunk_file(path, "python")
    assert pieces and all(p.chunk_type == "code" for p in pieces)


def test_pdf_chunks_carry_their_page(tmp_path):
    pieces = chunkers.chunk_file(FIXTURES / "three_page.pdf", "pdf")
    assert {p.locator["page"] for p in pieces} == {1, 2, 3}
    with pytest.raises(chunkers.ChunkError, match="OCR"):
        chunkers.chunk_file(FIXTURES / "scanned.pdf", "pdf")


def test_docx_is_chunked_by_heading_style(tmp_path):
    import docx

    document = docx.Document()
    document.add_heading("Budget", level=1)
    document.add_paragraph("We decided to cap spending at twenty dollars.")
    document.add_heading("Risks", level=2)
    document.add_paragraph("Free tiers can change.")
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text, table.rows[0].cells[1].text = "item", "cost"
    path = tmp_path / "plan.docx"
    document.save(path)
    pieces = chunkers.chunk_file(path, "docx")
    assert [p.where for p in pieces] == [("Budget",), ("Budget", "Risks")]
    assert "item | cost" in pieces[1].text


def test_xlsx_chunks_by_sheet_with_the_header_repeated(tmp_path):
    import openpyxl

    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Costs"
    sheet.append(["month", "spend"])
    for month in range(1, 400):
        sheet.append([f"month {month}", month * 3])
    path = tmp_path / "costs.xlsx"
    workbook.save(path)
    pieces = chunkers.chunk_file(path, "xlsx")
    assert len(pieces) > 1
    assert all(p.text.startswith("columns: month | spend") for p in pieces)
    assert pieces[0].locator["sheet"] == "Costs" and pieces[0].locator["rows"].startswith("2-")


def test_notebook_cells_are_chunked_and_outputs_ignored(tmp_path):
    path = tmp_path / "nb.ipynb"
    path.write_text(
        json.dumps(
            {
                "cells": [
                    {"cell_type": "markdown", "source": ["# Training\n", "We use AdamW."]},
                    {
                        "cell_type": "code",
                        "source": "model.fit(x)",
                        "outputs": [{"text": "SECRET OUTPUT"}],
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    pieces = chunkers.chunk_file(path, "notebook")
    assert [p.chunk_type for p in pieces] == ["notebook", "code"]
    assert pieces[1].where == ("Training", "cell 2")
    assert not any("SECRET OUTPUT" in p.text for p in pieces)


def test_pptx_chunks_by_slide(tmp_path):
    import pypandoc

    path = tmp_path / "deck.pptx"
    pypandoc.convert_text(
        "# One\n\nFirst point.\n\n# Two\n\nSecond point.\n",
        "pptx",
        format="md",
        outputfile=str(path),
    )
    pieces = chunkers.chunk_file(path, "pptx")
    assert [p.locator["slide"] for p in pieces] == [1, 2]
    assert pieces[0].where == ("slide 1: One",)


# ------------------------------------------------------------------ sources
def test_the_walker_reads_only_what_may_be_read(tmp_path):
    root = tmp_path / "src"
    for relative in (
        "a.md",
        "b.py",
        "photo.png",
        ".hidden/x.md",
        "node_modules/y.md",
        "build/z.md",
        "secrets.yaml",
        ".env.md",
        "~$lock.docx",
        "ignored.md",
        "keep/kept.md",
        "never/n.md",
        "skip-me.md",
        "private/p.md",
        "empty.md",
    ):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("" if relative == "empty.md" else "text", encoding="utf-8")
    (root / ".gitignore").write_text("ignored.md\n", encoding="utf-8")
    never = [root.resolve() / "never", root.resolve() / "skip-me.md"]
    found = list(
        sources.walk(root.resolve(), never=never, local_only_under=[root.resolve() / "private"])
    )
    read = {
        item.path.relative_to(root.resolve()).as_posix()
        for item in found
        if isinstance(item, sources.Candidate)
    }
    skipped = {item.path.name: item.reason for item in found if isinstance(item, sources.Skipped)}
    assert read == {"a.md", "b.py", "keep/kept.md", "private/p.md"}
    assert skipped == {
        "secrets.yaml": "named like a credentials file",
        ".env.md": "named like a credentials file",
        "~$lock.docx": "a temporary or lock file",
        "ignored.md": "ignored by .gitignore",
        "skip-me.md": "marked never_index",  # a never_index folder is not even listed
        "empty.md": "empty",
    }
    local = {
        item.path.name: item.local_only for item in found if isinstance(item, sources.Candidate)
    }
    assert local["p.md"] is True and local["a.md"] is False


def test_a_nested_gitignore_applies_under_its_own_folder(tmp_path):
    root = tmp_path / "repo"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / ".gitignore").write_text("gen.py\n", encoding="utf-8")
    (root / "pkg" / "gen.py").write_text("x = 1", encoding="utf-8")
    (root / "gen.py").write_text("x = 1", encoding="utf-8")
    found = {
        i.path.relative_to(root).as_posix(): type(i).__name__ for i in sources.walk(root.resolve())
    }
    assert found == {"gen.py": "Candidate", "pkg/gen.py": "Skipped"}


def test_sources_that_may_never_be_indexed(home, tmp_path):
    with pytest.raises(sources.SourceError, match="full path"):
        sources.check_source(Path("relative/folder"))
    with pytest.raises(sources.SourceError, match="drive root"):
        sources.check_source(Path(tmp_path.anchor))
    with pytest.raises(sources.SourceError, match="home folder"):
        sources.check_source(Path.home())
    (home / "exported_data").mkdir()
    with pytest.raises(sources.SourceError, match="vesper's own"):
        sources.check_source(home / "exported_data")
    with pytest.raises(sources.SourceError, match="not a folder"):
        sources.check_source(tmp_path / "missing")
    assert sources.check_source(tmp_path) == tmp_path.resolve()


def test_vesper_private_folders_are_never_walked_even_inside_a_source(home):
    (home / "exported_data").mkdir()
    (home / "exported_data" / "chat.md").write_text("private", encoding="utf-8")
    (home / "readme.md").write_text("public", encoding="utf-8")
    names = {item.path.name for item in sources.walk(home.resolve())}
    assert names == {"readme.md"}


# ------------------------------------------------------------------ the store
def test_one_deletion_reaches_chunks_vectors_and_bm25(corpus, notes, gate):
    corpus.add_source(notes)
    index(corpus, gate)
    before = corpus.integrity()
    assert before["chunks"] == 3 and before["fts_rows"] == 3  # todo.txt packs into one
    hits = corpus.conn.execute("SELECT rowid FROM corpus_fts WHERE corpus_fts MATCH 'sqlite'")
    assert len(hits.fetchall()) == 1
    corpus.remove_files([str(notes / "project" / "decisions.md")])
    after = corpus.integrity()
    assert after == {
        "vectors_without_chunk": 0,
        "chunks_without_vector": 0,
        "chunks_without_file": 0,
        "fts_rows": 1,
        "chunks": 1,
    }
    hits = corpus.conn.execute("SELECT rowid FROM corpus_fts WHERE corpus_fts MATCH 'sqlite'")
    assert hits.fetchall() == []


def test_a_chunk_is_never_edited_in_place(corpus, notes, gate):
    corpus.add_source(notes)
    index(corpus, gate)
    with pytest.raises(db.Error, match="replaced, never edited"):
        corpus.conn.execute("UPDATE corpus_chunks SET text = 'changed'")


def test_a_new_embedder_drops_every_vector_and_rereads_every_file(corpus, notes, gate):
    corpus.add_source(notes)
    index(corpus, gate)

    class Other(FakeEmbedder):
        model_name, dim = "other@2", 4

        def embed(self, texts):
            return [vector[:4] for vector in super().embed(texts)]

    report = index(corpus, gate, Other())
    assert report.indexed == 2 and report.unchanged == 0
    assert corpus.embedding_model() == ("other@2", 4)
    assert corpus.integrity()["chunks_without_vector"] == 0


def test_an_embedder_whose_vectors_are_the_wrong_size_is_refused(corpus, notes, gate):
    class Liar(FakeEmbedder):
        dim = 4  # says 4, returns 8

    corpus.add_source(notes)
    with pytest.raises(CorpusError, match="8 numbers, not 4"):
        index(corpus, gate, Liar())
    assert corpus.integrity()["chunks"] == 0  # nothing half-written


def test_removing_a_source_takes_its_chunks(corpus, notes, gate):
    corpus.add_source(notes)
    index(corpus, gate)
    assert corpus.remove_source(notes) == (2, 3)
    assert corpus.counts()["chunks"] == 0 and corpus.integrity()["fts_rows"] == 0


def test_local_only_marks_the_stored_chunks_at_once(corpus, notes, gate):
    corpus.add_source(notes)
    index(corpus, gate)
    assert corpus.set_local_only(notes / "project", True) == 2
    flags = {
        row["title"].split(" > ")[0]: row["local_only"]
        for row in corpus.conn.execute("SELECT title, local_only FROM corpus_chunks")
    }
    assert flags == {"decisions.md": 1, "todo.txt": 0}
    # a sibling sharing the prefix is not inside it
    (notes / "project2").mkdir()
    assert corpus.set_local_only(notes / "proj", True) == 0


def test_an_encrypted_trace_store_means_an_encrypted_corpus(tmp_path):
    path = tmp_path / "corpus.sqlite"
    with CorpusStore(path, key=TEST_KEY) as store:
        store.add_source(tmp_path)
    assert db.is_encrypted(path)
    with pytest.raises(CorpusError, match="no key"):
        CorpusStore(path)
    plain = tmp_path / "plain.sqlite"
    CorpusStore(plain).close()
    with pytest.raises(CorpusError, match="must be too"):
        CorpusStore(plain, key=TEST_KEY)


# ------------------------------------------------------------------ incremental indexing
def test_a_second_run_reads_nothing_and_a_touched_file_is_not_reembedded(corpus, notes, gate):
    corpus.add_source(notes)
    embedder = FakeEmbedder()
    first = index(corpus, gate, embedder)
    assert (first.indexed, first.chunks_added, embedder.texts) == (2, 3, 3)
    second = index(corpus, gate, embedder)
    assert (second.unchanged, second.indexed, embedder.texts) == (2, 0, 3)
    path = notes / "todo.txt"
    path.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")  # same bytes
    stat = path.stat()
    import os

    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
    third = index(corpus, gate, embedder)
    assert (third.touched, third.indexed, embedder.texts) == (1, 0, 3)


def test_an_edit_replaces_only_that_file_and_reuses_unchanged_sections(corpus, notes, gate):
    corpus.add_source(notes)
    embedder = FakeEmbedder()
    index(corpus, gate, embedder)
    path = notes / "project" / "decisions.md"
    path.write_text(path.read_text(encoding="utf-8") + "\n## Later\n\nAdd a reranker.\n", "utf-8")
    report = index(corpus, gate, embedder)
    assert report.indexed == 1 and report.chunks_added == 3 and report.chunks_removed == 2
    assert report.embedded == 1 and report.reused == 2  # only the new section is embedded
    assert corpus.integrity()["chunks"] == 4


def test_a_renamed_file_is_not_embedded_again(corpus, notes, gate):
    corpus.add_source(notes)
    embedder = FakeEmbedder()
    index(corpus, gate, embedder)
    (notes / "todo.txt").rename(notes / "todo-old.txt")
    report = index(corpus, gate, embedder)
    # the title carries the file name, so the renamed file's text hashes differently: embedded
    # again, and the old path's chunks are gone from all three tables
    assert report.removed == 1 and report.indexed == 1
    assert corpus.integrity()["chunks_without_file"] == 0
    shutil.copy(notes / "todo-old.txt", notes / "project" / "todo-old.txt")
    report = index(corpus, gate, embedder)
    assert (
        report.indexed == 1 and report.embedded == 0 and report.reused == 1
    )  # same name, same text


def test_a_file_that_becomes_ignored_loses_its_chunks(corpus, notes, gate):
    corpus.add_source(notes)
    index(corpus, gate)
    (notes / ".gitignore").write_text("todo.txt\n", encoding="utf-8")
    report = index(corpus, gate)
    assert report.skipped == 1 and report.skip_reasons == {"ignored by .gitignore": 1}
    assert corpus.file(str(notes / "todo.txt")).status == "skipped"
    assert corpus.chunks_of(str(notes / "todo.txt")) == []


def test_critical_values_and_secrets_are_never_stored(corpus, tmp_path, gate):
    root = tmp_path / "private"
    root.mkdir()
    (root / "card.md").write_text(
        f"# Bills\n\nMy card is {CARD} for the gym.\n\n"
        "## Server\n\nADMIN_PASSWORD=hunter2hunter2\n",
        encoding="utf-8",
    )
    corpus.add_source(root.resolve())
    report = index(corpus, gate)
    stored = " ".join(row["text"] for row in corpus.chunks_of(str((root / "card.md").resolve())))
    assert CARD not in stored and "[PII:" in stored
    assert "hunter2hunter2" not in stored and "[REDACTED" in stored
    assert report.above_normal_chunks >= 1
    row = corpus.file(str((root / "card.md").resolve()))
    assert row.sensitivity == "CRITICAL"
    fts = corpus.conn.execute("SELECT count(*) FROM corpus_fts WHERE corpus_fts MATCH '4111'")
    assert fts.fetchone()[0] == 0  # the masked number is not searchable either


def test_a_file_that_cannot_be_read_is_counted_and_said(corpus, tmp_path, gate):
    root = tmp_path / "pdfs"
    root.mkdir()
    shutil.copy(FIXTURES / "scanned.pdf", root / "scan.pdf")
    corpus.add_source(root.resolve())
    report = index(corpus, gate)
    assert report.failed == 1 and any("OCR" in reason for reason in report.fail_reasons)
    again = index(corpus, gate)
    assert again.unchanged == 1 and again.failed == 0  # not retried until the file changes


def test_a_stop_between_files_leaves_each_file_whole(corpus, notes, gate):
    corpus.add_source(notes)
    calls = iter([False, True, True, True, True])
    report = index(corpus, gate, should_stop=lambda: next(calls, True))
    assert report.stopped
    assert corpus.integrity()["chunks_without_file"] == 0
    assert corpus.integrity()["chunks_without_vector"] == 0


def test_a_nested_source_is_indexed_once(corpus, notes, gate):
    corpus.add_source(notes)
    corpus.add_source(notes / "project", local_only=True)
    report = index(corpus, gate)
    assert report.seen == 2 and report.indexed == 2
    project = corpus.file(str(notes / "project" / "decisions.md"))
    assert project.local_only is True and project.source_id == corpus.source(notes / "project").id


def test_never_index_and_local_only_entries_apply_inside_a_source(corpus, notes, gate):
    corpus.add_source(notes)
    corpus.add_source(notes / "todo.txt", kind="never_index")
    corpus.add_source(notes / "project", kind="local_only")
    report = index(corpus, gate)
    assert report.indexed == 1 and report.skipped == 1
    chunks = corpus.chunks_of(str(notes / "project" / "decisions.md"))
    assert chunks and all(chunk["local_only"] for chunk in chunks)


def test_the_run_is_one_content_free_trace_row(tmp_path, notes, gate, corpus):
    from vesper.memory.traces import TraceStore, TraceWriter

    corpus.add_source(notes)
    report = index(corpus, gate)
    record = trace_record(report, entry_point="cli", raw_text="vesper corpus index")
    with TraceWriter(tmp_path / "traces.sqlite") as writer:
        writer.submit(record)
    with TraceStore(tmp_path / "traces.sqlite") as store:
        row = store.get(record.id)
    assert row["executed"] == "corpus.index" and row["outcome"] == "executed"
    assert row["plan_json"]["corpus"]["indexed"] == 2
    assert "corpus_embed" in row["latency_by_stage"]
    stored = json.dumps(row)
    assert "decisions" not in stored and "SQLite, beside" not in stored  # no path, no content
    stopped = trace_record(IndexReport(stopped=True), entry_point="cli", raw_text="x")
    assert str(stopped.outcome) == "cancelled"


# ------------------------------------------------------------------ the capability
@pytest.fixture
def capability(monkeypatch, tmp_path, gate):
    from vesper.capabilities.tools import corpus as handler
    from vesper.verify.checks import corpus as checks

    path = tmp_path / "cap-corpus.sqlite"
    monkeypatch.setattr(handler, "_store", lambda: CorpusStore(path))
    monkeypatch.setattr(handler, "_embedder", FakeEmbedder)
    monkeypatch.setattr(handler, "_gate", lambda: gate)
    monkeypatch.setattr(checks, "open_corpus", lambda: CorpusStore(path))
    return handler, path


def test_reindex_refuses_with_no_folder_added(capability):
    from vesper.capabilities.errors import PreconditionError

    handler, _ = capability
    with pytest.raises(PreconditionError, match="vesper corpus add"):
        handler.reindex()


def test_reindex_runs_and_its_check_rereads_the_store(capability, notes):
    from vesper.capabilities.errors import PreconditionError
    from vesper.verify.checks.corpus import corpus_index_consistent

    handler, path = capability
    with CorpusStore(path) as store:
        store.add_source(notes)
    result = handler.reindex()
    assert result["indexed"] == 2 and result["chunks_total"] == 3
    verdict = corpus_index_consistent(result, {}, None)
    assert verdict.passed, verdict.reason
    assert not corpus_index_consistent({**result, "indexed": 5}, {}, None).passed
    with pytest.raises(PreconditionError, match="not one of the indexed folders"):
        handler.reindex(folder=str(notes.parent))
    assert handler.reindex(folder=str(notes))["unchanged"] == 2


def test_the_reindex_spec_loads_and_resolves_its_own_words():
    from vesper.capabilities.registry import Registry

    registry = Registry.load(embedder=None)
    spec = registry.get("corpus.reindex")
    assert spec.handler.sandbox is False and str(spec.side_effects) == "FILESYSTEM_READ"
    assert [s.id for s in registry.triggers("reindex my files")] == ["corpus.reindex"]
    assert [s.id for s in registry.triggers("refresh my file index")] == ["corpus.reindex"]
    assert registry.triggers("index and rename this pdf")[0].id == "pdf.index_and_rename"


# ------------------------------------------------------------------ vesper corpus
@pytest.fixture
def cli(home, monkeypatch, gate, tmp_path):
    from vesper.cli import corpus as corpus_cli

    store_path = home / "data" / "corpus" / "corpus.sqlite"
    monkeypatch.setattr(corpus_cli, "open_store", lambda: CorpusStore(store_path))
    monkeypatch.setattr(corpus_cli, "embedder_factory", FakeEmbedder)
    monkeypatch.setattr(corpus_cli, "gate_factory", lambda: gate)

    from vesper.memory.traces import TraceWriter

    monkeypatch.setattr(
        corpus_cli, "writer_factory", lambda g: TraceWriter(tmp_path / "traces.sqlite")
    )
    from vesper.cli.main import main

    return main


def test_vesper_corpus_end_to_end(cli, notes, capsys, tmp_path):
    from vesper.memory.traces import TraceStore

    assert cli(["corpus"]) == 0
    assert "No folders are indexed yet" in capsys.readouterr().out
    assert cli(["corpus", "preview", str(notes)]) == 0
    out = capsys.readouterr().out
    assert "would read 2 file(s)" in out and "nothing was opened" in out
    assert cli(["corpus", "add", str(notes)]) == 0
    assert "Nothing is read until" in capsys.readouterr().out
    assert cli(["corpus", "index"]) == 0
    assert "2 indexed" in capsys.readouterr().out
    assert cli(["corpus", "exclude", str(notes / "todo.txt")]) == 0
    assert "Removed now: 1 file(s), 1 chunk(s)" in capsys.readouterr().out
    assert cli(["corpus"]) == 0
    out = capsys.readouterr().out
    assert "never_index" in out and "2 chunk(s)" in out
    assert cli(["corpus", "remove", str(notes)]) == 0
    assert "1 file(s), 2 chunk(s) taken out" in capsys.readouterr().out
    with TraceStore(tmp_path / "traces.sqlite") as store:
        rows = store._conn().execute("SELECT executed, outcome FROM traces").fetchall()
    assert [tuple(r) for r in rows] == [("corpus.index", "executed")]


def test_vesper_corpus_refuses_a_bad_source(cli, home, capsys):
    (home / "data").mkdir(exist_ok=True)
    assert cli(["corpus", "add", str(home / "data")]) == 1
    assert "vesper's own private folders" in capsys.readouterr().err


@pytest.mark.skipif(sys.platform != "win32", reason="Windows file attributes")
def test_a_cloud_placeholder_attribute_is_never_read(monkeypatch, tmp_path):
    root = tmp_path / "cloud"
    root.mkdir()
    (root / "a.md").write_text("text", encoding="utf-8")
    real_stat = sources.os.DirEntry.stat if hasattr(sources.os, "DirEntry") else None
    assert real_stat is not None

    class Info:
        def __init__(self, info):
            self._info = info

        def __getattr__(self, name):
            return getattr(self._info, name)

        st_file_attributes = 0x400000

    original = sources._skip_reason

    def as_placeholder(path, name, kind, info, never, spec, relative):
        return original(path, name, kind, Info(info), never, spec, relative)

    monkeypatch.setattr(sources, "_skip_reason", as_placeholder)
    (item,) = list(sources.walk(root))
    assert isinstance(item, sources.Skipped) and "cloud placeholder" in item.reason


def test_a_utf16_file_with_its_byte_order_mark_is_read(corpus, tmp_path, gate):
    root = tmp_path / "scripts"
    root.mkdir()
    (root / "setup.ps1").write_bytes("# Set up the share".encode("utf-16"))
    corpus.add_source(root.resolve())
    report = index(corpus, gate)
    assert report.indexed == 1 and report.failed == 0
    (chunk,) = corpus.chunks_of(str((root / "setup.ps1").resolve()))
    assert chunk["text"] == "# Set up the share"


def test_new_chunkers_reread_every_file_but_reuse_unchanged_vectors(corpus, notes, gate):
    corpus.add_source(notes)
    embedder = FakeEmbedder()
    index(corpus, gate, embedder)
    corpus.conn.execute("UPDATE corpus_meta SET value = '0' WHERE key = 'chunker_version'")
    report = index(corpus, gate, embedder)
    assert report.indexed == 2 and report.touched == 0
    assert report.embedded == 0 and report.reused == 3  # same text, same vectors
