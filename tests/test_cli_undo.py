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


# ------------------------------------------------------------------ numbered undo
@pytest.fixture
def two_tasks(home):
    """Task op-1 filed a.pdf into PDF; the later task op-2 made an unrelated folder."""
    files = home / "files"
    files.mkdir()
    (files / "a.pdf").write_bytes(b"a")
    with UndoJournal() as journal:
        journal.make_dir("op-1", files / "PDF")
        journal.move("op-1", files / "a.pdf", files / "PDF" / "a.pdf")
        journal.make_dir("op-2", files / "Other")
    return files


def test_the_list_is_numbered_newest_first_and_says_what_each_did(two_tasks, capsys):
    assert main(["undo", "--list"]) == 0
    out = capsys.readouterr().out
    lines = [line for line in out.splitlines() if "op-" in line]
    assert lines[0].split()[0] == "1" and "op-2" in lines[0] and "made folder Other" in lines[0]
    assert lines[1].split()[0] == "2" and "op-1" in lines[1] and "moved a.pdf" in lines[1]
    assert "vesper undo --nth N" in out


def test_nth_undoes_that_task_and_leaves_the_later_one_alone(two_tasks, capsys):
    assert main(["undo", "--nth", "2", "--yes"]) == 0
    assert "Undid 2 of 2 change(s)." in capsys.readouterr().out
    assert (two_tasks / "a.pdf").exists() and not (two_tasks / "PDF").exists()
    assert (two_tasks / "Other").exists()


def test_nth_out_of_range_says_how_many_there_are(two_tasks, capsys):
    assert main(["undo", "--nth", "5", "--yes"]) == 2
    assert "There is no operation 5" in capsys.readouterr().out
    assert (two_tasks / "PDF" / "a.pdf").exists()


def test_nth_on_a_task_already_undone_changes_nothing(two_tasks, capsys):
    main(["undo", "--nth", "2", "--yes"])
    capsys.readouterr()
    assert main(["undo", "--nth", "2", "--yes"]) == 0
    out = capsys.readouterr().out
    assert "already undone" in out and "Nothing to undo." in out


def test_nth_cannot_be_combined_with_another_selector(two_tasks):
    with pytest.raises(SystemExit):
        main(["undo", "--nth", "1", "--last", "2"])


def test_undoing_an_early_task_warns_when_a_later_one_touched_its_files(home, capsys):
    files = home / "files"
    files.mkdir()
    (files / "a.pdf").write_bytes(b"a")
    with UndoJournal() as journal:
        journal.make_dir("early", files / "PDF")
        journal.move("early", files / "a.pdf", files / "PDF" / "a.pdf")
        journal.make_dir("late", files / "Archive")
        journal.move("late", files / "PDF" / "a.pdf", files / "Archive" / "a.pdf")
    assert main(["undo", "--nth", "2", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "1 later operation(s) also changed these files: late" in out
    assert (files / "Archive" / "a.pdf").exists()  # a dry run changed nothing


def test_an_unrelated_later_task_raises_no_warning(two_tasks, capsys):
    assert main(["undo", "--nth", "2", "--dry-run"]) == 0
    assert "later operation(s)" not in capsys.readouterr().out
