"""core/workfolder: the folder in front, for git and GitHub requests (github-expert.md)."""

from pathlib import Path

from vesper.core import workfolder


def test_a_terminal_request_brings_its_folder(tmp_path):
    seen = []

    @workfolder.applied
    def run_request(text, *, entry_point="cli", cwd=None):
        seen.append(workfolder.in_front())

    run_request("x", entry_point="cli", cwd=tmp_path)
    run_request("x", entry_point="shell", cwd=tmp_path)
    run_request("x", entry_point="vscode", cwd=tmp_path)
    assert seen == [tmp_path, tmp_path, tmp_path]


def test_the_page_and_voice_have_no_folder_in_front(tmp_path):
    seen = []

    @workfolder.applied
    def run_request(text, *, entry_point="cli", cwd=None):
        seen.append(workfolder.in_front())

    for door in ("ui", "ui_voice", "voice", "hotkey", "mcp", "trigger:x", "ui_remote"):
        run_request("x", entry_point=door, cwd=tmp_path)
    assert seen == [None] * 7


def test_it_is_gone_after_the_request(tmp_path):
    @workfolder.applied
    def run_request(text, *, entry_point="cli", cwd=None):
        return workfolder.in_front()

    assert run_request("x", cwd=tmp_path) == tmp_path
    assert workfolder.in_front() is None


def test_a_relative_or_missing_folder_is_not_in_front(tmp_path):
    @workfolder.applied
    def run_request(text, *, entry_point="cli", cwd=None):
        return workfolder.in_front()

    assert run_request("x", cwd=Path("relative")) is None
    assert run_request("x", cwd=tmp_path / "gone") is None
    assert run_request("x", cwd=None) is None
