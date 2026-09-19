"""fs.search: names and contents from ripgrep, every match re-checked on disk.

Runs the real project-local ripgrep (tools/ripgrep) against a folder the test builds.
"""

import shutil

import pytest

from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools.files import PER_FILE, search
from vesper.core.binaries import BinaryUnavailableError, resolve_binary
from vesper.core.executor import Executor
from vesper.core.parameters import extract
from vesper.verify.checks.search import search_results_hold

try:
    resolve_binary("rg")
except BinaryUnavailableError:  # pragma: no cover - a machine without tools/ripgrep
    pytest.skip("ripgrep is not installed in tools/ripgrep", allow_module_level=True)


@pytest.fixture
def folder(tmp_path):
    root = tmp_path / "Documents ñ"
    (root / "sub").mkdir(parents=True)
    (root / "invoice-2026.pdf").write_bytes(b"%PDF binary-ish \x00\x01")
    (root / "notes.txt").write_text("nothing here\nthe INVOICE is due\nbye\n", encoding="utf-8")
    (root / "sub" / "letter.md").write_text("# Letter\nsee the invoice\n", encoding="utf-8")
    (root / "many.txt").write_text("invoice\n" * 10, encoding="utf-8")
    (root / ".hidden.txt").write_text("invoice in a hidden file\n", encoding="utf-8")
    return root


@pytest.fixture(scope="module")
def spec():
    return Registry.load().get("fs.search")


# ------------------------------------------------------------------ the handler
def test_finds_names_and_lines_case_insensitively(folder):
    result = search("invoice", str(folder))
    assert [p.split("\\")[-1].split("/")[-1] for p in result["name_matches"]] == [
        "invoice-2026.pdf"
    ]
    lines = {
        (m["path"].replace("\\", "/").split("/")[-1], m["line"]) for m in result["content_matches"]
    }
    assert ("notes.txt", 2) in lines and ("letter.md", 2) in lines
    assert not result["truncated"]


def test_a_file_contributes_at_most_a_few_lines(folder):
    result = search("invoice", str(folder))
    many = [m for m in result["content_matches"] if m["path"].endswith("many.txt")]
    assert len(many) == PER_FILE


def test_hidden_files_are_skipped_by_default(folder):
    result = search("invoice", str(folder))
    assert not any(".hidden" in m["path"] for m in result["content_matches"])


def test_a_cap_is_said_not_hidden(folder):
    result = search("invoice", str(folder), max_results=2)
    assert len(result["content_matches"]) == 2 and result["truncated"]


def test_nothing_found_is_an_empty_answer_not_an_error(folder):
    result = search("zebra-giraffe", str(folder))
    assert result["name_matches"] == [] and result["content_matches"] == []


def test_an_empty_term_or_missing_folder_cannot_run(folder, tmp_path):
    with pytest.raises(PreconditionError, match="nothing to search for"):
        search("   ", str(folder))
    with pytest.raises(PreconditionError, match="not a folder"):
        search("x", str(tmp_path / "nowhere"))


# ------------------------------------------------------------------ the check
def test_the_check_passes_real_results_and_catches_invented_ones(folder):
    result = search("invoice", str(folder))
    assert search_results_hold(result, {}, None).passed
    notes = next(m for m in result["content_matches"] if m["path"].endswith("notes.txt"))
    lied = dict(result, content_matches=[{**notes, "line": 1}])  # line 1 is "nothing here"
    outcome = search_results_hold(lied, {}, None)
    assert not outcome.passed and "lacks the term" in outcome.reason
    ghost = dict(result, name_matches=[str(folder / "ghost-invoice.pdf")])
    assert not search_results_hold(ghost, {}, None).passed


# ------------------------------------------------------------------ through the executor
def test_runs_sandboxed_and_verified(spec, folder, tmp_path):
    execution = Executor(runs_root=tmp_path / "runs").execute(
        spec, {"query": "invoice", "folder": str(folder)}
    )
    assert execution.succeeded, execution.reason
    assert execution.verification.passed
    assert len(execution.result["content_matches"]) >= 2


# ------------------------------------------------------------------ from the request
def test_the_folder_and_term_come_from_the_words(spec, folder):
    extraction = extract(spec, f'search "{folder}" for invoice')
    assert extraction.complete
    assert extraction.params["query"] == "invoice" and extraction.params["folder"] == str(folder)


def test_no_folder_is_a_question_never_a_guess(spec):
    extraction = extract(spec, "search my files for the one that mentions the invoice")
    assert extraction.params.get("query") == "invoice"
    assert "folder" in extraction.missing  # "my files" names no folder vesper can locate


def test_no_term_is_a_question(spec, folder):
    assert "query" in extract(spec, f'look through "{folder}"').missing


def test_ripgrep_is_the_project_copy_never_path():
    assert "tools" in resolve_binary("rg").parts and shutil.which("rg") != str(resolve_binary("rg"))
