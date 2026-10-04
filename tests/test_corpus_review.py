"""The Phase 5 review's corpus fixes (2026-10-04): what the walker reads, how code is split, when
a file is read again, and one index run at a time.

Scratch folders under tmp_path only; a deterministic fake embedder; no model, no owner's file.
"""

import ctypes
import sys
from pathlib import Path

import pytest

from test_corpus_index import FakeEmbedder, index
from vesper.memory.corpus import chunkers, sources
from vesper.memory.corpus.indexer import UNOPENED, IndexBusy, Indexer, index_lock
from vesper.memory.corpus.store import CorpusStore
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows file attributes")


@pytest.fixture(autouse=True)
def no_appdata_rule_for_tmp_path(monkeypatch):
    monkeypatch.setattr(sources, "program_folders", lambda: [])


@pytest.fixture
def gate():
    return EgressGate(Redactor())


@pytest.fixture
def corpus(tmp_path):
    with CorpusStore(tmp_path / "corpus.sqlite") as store:
        yield store


def walked(root: Path) -> dict[str, str]:
    """name -> "read" or the reason it is skipped."""
    return {
        item.path.relative_to(root).as_posix(): getattr(item, "reason", "read")
        for item in sources.walk(root)
    }


def hide(path: Path) -> None:
    ctypes.windll.kernel32.SetFileAttributesW(str(path), 0x2 | 0x4)  # HIDDEN | SYSTEM


# ------------------------------------------------------------------ what the walker reads
@windows_only
def test_hidden_and_system_files_and_folders_are_not_read(tmp_path):
    root = tmp_path / "docs"
    (root / "secret-folder").mkdir(parents=True)
    (root / "note.md").write_text("# Note\n\nkept\n", "utf-8")
    (root / "desktop.ini").write_text("[.ShellClassInfo]\n", "utf-16")
    (root / "secret-folder" / "inside.md").write_text("# In\n\nhidden away\n", "utf-8")
    hide(root / "desktop.ini")
    hide(root / "secret-folder")
    found = walked(root)
    assert found["note.md"] == "read"
    assert found["desktop.ini"].startswith("hidden or a system file")
    assert "secret-folder/inside.md" not in found


@windows_only
def test_a_junction_is_never_followed(tmp_path):
    import _winapi

    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "elsewhere.md").write_text("# Elsewhere\n\nnot in the source\n", "utf-8")
    root = tmp_path / "docs"
    root.mkdir()
    (root / "own.md").write_text("# Own\n\nmine\n", "utf-8")
    _winapi.CreateJunction(str(outside), str(root / "My Music"))
    assert walked(root) == {"own.md": "read"}


def make_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / ".git" / "info").mkdir(parents=True)
    (repo / ".git" / "info" / "exclude").write_text("documents/private-analysis.md\n", "utf-8")
    (repo / ".gitignore").write_text("drafts/\n", "utf-8")
    docs = repo / "documents"
    (docs / "drafts").mkdir(parents=True)
    (docs / "plan.md").write_text("# Plan\n\npublic\n", "utf-8")
    (docs / "private-analysis.md").write_text("# Private\n\nkept out of git\n", "utf-8")
    (docs / "drafts" / "wip.md").write_text("# WIP\n\nignored by the root rule\n", "utf-8")
    return repo


def test_a_source_inside_a_repository_keeps_gits_own_exclusions(tmp_path):
    repo = make_repo(tmp_path)
    found = walked(repo / "documents")
    assert found["plan.md"] == "read"
    assert found["private-analysis.md"] == "ignored by .gitignore"  # .git/info/exclude
    assert "drafts/wip.md" not in found  # the repository root's .gitignore, above the source


def test_a_dotfiles_repository_at_home_is_not_a_project(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".git").mkdir(parents=True)
    (home / ".gitignore").write_text("*\n", "utf-8")  # the usual dotfiles rule
    docs = home / "Documents"
    docs.mkdir()
    (docs / "letter.md").write_text("# Letter\n\nmine\n", "utf-8")
    monkeypatch.setattr(Path, "home", lambda: home)
    assert walked(docs) == {"letter.md": "read"}


@pytest.mark.parametrize(
    ("pattern", "prefix", "expected"),
    [
        ("!keep.md", "sub", "!sub/**/keep.md"),
        ("*.log", "sub", "sub/**/*.log"),
        ("build/", "sub", "sub/**/build/"),
        ("/only-here.md", "sub", "sub/only-here.md"),
        ("a/b.md", "sub", "sub/a/b.md"),
        ("*.log", "", "*.log"),
    ],
)
def test_a_nested_gitignore_pattern_keeps_gits_meaning(pattern, prefix, expected):
    assert sources._translate(pattern, prefix) == expected


def test_a_nested_negation_and_a_slashless_pattern_apply_below_their_folder(tmp_path):
    root = tmp_path / "notes"
    (root / "sub" / "deeper").mkdir(parents=True)
    (root / "sub" / ".gitignore").write_text("*.md\n!keep.md\n", "utf-8")
    (root / "sub" / "keep.md").write_text("# Keep\n\nyes\n", "utf-8")
    (root / "sub" / "drop.md").write_text("# Drop\n\nno\n", "utf-8")
    (root / "sub" / "deeper" / "deep.md").write_text("# Deep\n\nno\n", "utf-8")
    found = walked(root)
    assert found["sub/keep.md"] == "read"
    assert found["sub/drop.md"] == "ignored by .gitignore"
    assert found["sub/deeper/deep.md"] == "ignored by .gitignore"


# ------------------------------------------------------------------ how code is split
def test_long_code_is_split_between_lines_never_inside_one():
    lines = [f"    value_{n} = compute(alpha, beta). then(gamma)  # step {n}." for n in range(80)]
    source = "def long_function():\n" + "\n".join(lines) + "\n"
    parts = chunkers.pack_code(source)
    assert len(parts) > 1 and all(len(p) <= chunkers.MAX_CHARS for p in parts)
    original = set(source.splitlines())
    for part in parts:
        assert set(part.splitlines()) <= original  # every line whole, none joined to another


def test_a_long_class_keeps_every_part_of_its_header(tmp_path):
    doc = "\n".join(f"    Field {n}: what it holds and why it is kept here." for n in range(60))
    path = tmp_path / "model.py"
    path.write_text(f'class Model:\n    """\n{doc}\n    """\n\n    def run(self):\n'
                    "        return 1\n", "utf-8")  # fmt: skip
    pieces = chunkers.chunk_file(path, "python")
    header_text = "\n".join(p.text for p in pieces if p.where == ("Model",))
    assert "Field 0:" in header_text and "Field 59:" in header_text


def test_line_numbers_are_exact_whatever_separates_the_blocks(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("a = 1\n\n\n\nb = 2\n  \nc = 3\n", "utf-8")
    blocks = list(chunkers._blocks(path.read_text("utf-8")))
    assert blocks == [(1, "a = 1"), (5, "b = 2"), (7, "c = 3")]


# ------------------------------------------------------------------ when a file is read again
def test_a_store_indexed_before_versions_were_kept_is_read_again(corpus, tmp_path, gate):
    root = tmp_path / "notes"
    root.mkdir()
    (root / "a.md").write_text("# A\n\nfirst\n", "utf-8")
    corpus.add_source(root.resolve())
    index(corpus, gate)
    corpus.conn.execute("DELETE FROM corpus_meta WHERE key = 'chunker_version'")  # as it was
    report = index(corpus, gate)
    assert report.indexed == 1 and report.unchanged == 0


def test_a_skipped_file_whose_reason_went_away_is_read(corpus, tmp_path, gate):
    root = tmp_path / "notes"
    root.mkdir()
    (root / ".gitignore").write_text("later.md\n", "utf-8")
    (root / "later.md").write_text("# Later\n\nignored at first\n", "utf-8")
    corpus.add_source(root.resolve())
    first = index(corpus, gate)
    assert first.skipped == 1 and first.indexed == 0
    (root / ".gitignore").write_text("", "utf-8")  # the file itself is untouched
    second = index(corpus, gate)
    assert second.indexed == 1 and corpus.file(str((root / "later.md").resolve())).status == (
        "indexed"
    )


def test_a_file_that_could_not_be_opened_is_tried_again(corpus, tmp_path, gate):
    root = tmp_path / "notes"
    root.mkdir()
    note = root / "busy.md"
    note.write_text("# Busy\n\nopen elsewhere at first\n", "utf-8")
    corpus.add_source(root.resolve())
    index(corpus, gate)
    stat = note.stat()
    corpus.record_file(str(note.resolve()), source_id=corpus.sources()[0].id, file_type="markdown",
                       mtime_ns=stat.st_mtime_ns, size=stat.st_size, sha256=None,
                       status="failed", reason=UNOPENED)  # fmt: skip
    report = index(corpus, gate)
    assert report.indexed == 1 and corpus.file(str(note.resolve())).status == "indexed"


# ------------------------------------------------------------------ one run at a time
def test_a_second_index_run_is_refused_while_one_holds_the_corpus(corpus, tmp_path, gate):
    root = tmp_path / "notes"
    root.mkdir()
    (root / "a.md").write_text("# A\n\ntext\n", "utf-8")
    corpus.add_source(root.resolve())
    with index_lock(corpus.path), pytest.raises(IndexBusy, match="another index run"):
        Indexer(corpus, FakeEmbedder(), gate).run()
    assert Indexer(corpus, FakeEmbedder(), gate).run().indexed == 1  # released afterwards


def test_a_source_its_repository_ignores_is_not_held_to_that_repositorys_rules(tmp_path):
    """Found by the slice measurement: an export kept in a repository's ignored data folder
    was read as entirely ignored once the enclosing repository's rules applied."""
    repo = make_repo(tmp_path)
    (repo / ".gitignore").write_text("drafts/\ndata/\n", "utf-8")
    export = repo / "data" / "export"
    export.mkdir(parents=True)
    (export / "kept.md").write_text("# Kept\n\nan explicit source\n", "utf-8")
    assert walked(export) == {"kept.md": "read"}
