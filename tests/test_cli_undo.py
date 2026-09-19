"""``vesper undo`` from the command line, against a temporary vesper home."""

import pytest

from vesper.cli.main import main
from vesper.safety.undo import UndoJournal


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    (tmp_path / "data").mkdir()
    return tmp_path


@pytest.fixture
def organised(home):
    """One operation that made a folder and moved a file into it."""
    files = home / "files"
    files.mkdir()
    (files / "a.pdf").write_bytes(b"a")
    with UndoJournal() as journal:
        journal.make_dir("op-1", files / "PDF")
        journal.move("op-1", files / "a.pdf", files / "PDF" / "a.pdf")
    return files


def test_an_empty_journal_says_so(home, capsys):
    assert main(["undo", "--list"]) == 0
    assert "The undo journal is empty." in capsys.readouterr().out
    assert main(["undo", "--yes"]) == 0
    assert "Nothing to undo." in capsys.readouterr().out


def test_without_a_terminal_undo_declines_and_changes_nothing(organised, capsys):
    assert main(["undo"]) == 2  # pytest's stdin is not a terminal
    out = capsys.readouterr().out
    assert "move back" in out and "no terminal to confirm in" in out
    assert (organised / "PDF" / "a.pdf").exists()


def test_a_dry_run_shows_the_plan_and_changes_nothing(organised, capsys):
    assert main(["undo", "--dry-run"]) == 0
    assert "Dry run: nothing was changed." in capsys.readouterr().out
    assert (organised / "PDF" / "a.pdf").exists()


def test_yes_undoes_and_lists_it_as_reversed(organised, capsys):
    assert main(["undo", "--yes"]) == 0
    assert "Undid 2 of 2 change(s)." in capsys.readouterr().out
    assert (organised / "a.pdf").exists() and not (organised / "PDF").exists()
    main(["undo", "--list"])
    assert "reversed" in capsys.readouterr().out
