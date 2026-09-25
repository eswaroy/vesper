"""The undo journal: written before every change, and able to put things back.

Everything runs under a temporary folder, and "the Recycle Bin" is a folder there too,
so the suite never fills the real one. One opt-in test uses the real Recycle Bin.
"""

import os
import sqlite3
from pathlib import Path

import pytest

from vesper.safety.undo import Operation, UndoError, UndoJournal

DAY = 86_400


class FakeRecycleBin:
    """Records what was sent to the bin and keeps it, as the real one does."""

    def __init__(self, folder):
        self.folder = folder
        self.folder.mkdir()
        self.received = []

    def __call__(self, path):
        self.received.append(path)
        path.rename(self.folder / f"{len(self.received)}-{path.name}")


class Clock:
    def __init__(self, now=1_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def bin_(tmp_path):
    return FakeRecycleBin(tmp_path / "recycle-bin")


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def journal(tmp_path, bin_, clock):
    with UndoJournal(tmp_path / "undo", clock=clock, trash=bin_) as opened:
        yield opened


@pytest.fixture
def home(tmp_path):
    folder = tmp_path / "Downloads folder ñ"  # a space and non-ASCII: real paths have both
    folder.mkdir()
    return folder


def rows(journal):
    db = sqlite3.connect(journal.directory / "journal.sqlite")
    db.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in db.execute("SELECT * FROM undo_journal ORDER BY id")]
    finally:
        db.close()


def writer(data):
    return lambda handle: handle.write(data)


# ------------------------------------------------------------------ journal first
def test_the_row_is_committed_before_the_file_is_written(journal, home):
    seen = []

    def write(handle):
        seen.extend(rows(journal))  # read through a separate connection, mid-change
        handle.write(b"x")

    journal.create_file("t1", home / "new.txt", write)
    assert [(row["operation"], row["status"]) for row in seen] == [("create", "pending")]
    assert rows(journal)[0]["status"] == "done"


def test_the_backup_exists_before_anything_is_destroyed(journal, home, tmp_path):
    victim = home / "old report.txt"
    victim.write_text("keep me", encoding="utf-8")
    observed = {}

    def trash(path):
        row = rows(journal)[0]
        observed["status"] = row["status"]
        observed["backup"] = Path(row["backup_path"]).read_text(encoding="utf-8")
        path.rename(tmp_path / "gone")

    with UndoJournal(journal.directory, trash=trash) as other:
        other.trash("t1", victim)
    assert observed == {"status": "pending", "backup": "keep me"}


def test_a_change_that_fails_is_recorded_as_failed_and_is_not_undoable(journal, home):
    def explode(handle):
        raise OSError("disk full")

    with pytest.raises(OSError, match="disk full"):
        journal.create_file("t1", home / "new.txt", explode)
    assert rows(journal)[0]["status"] == "failed"
    assert journal.undoable() == []


# ------------------------------------------------------------------ never overwrite
def test_primitives_refuse_to_overwrite_and_change_nothing(journal, home):
    (home / "a.txt").write_text("a", encoding="utf-8")
    (home / "b.txt").write_text("b", encoding="utf-8")
    with pytest.raises(UndoError, match="already exists"):
        journal.create_file("t1", home / "a.txt", writer(b"new"))
    with pytest.raises(UndoError, match="never overwrites"):
        journal.move("t1", home / "a.txt", home / "b.txt")
    assert (home / "a.txt").read_text(encoding="utf-8") == "a"
    assert (home / "b.txt").read_text(encoding="utf-8") == "b"
    assert rows(journal) == []  # refused before anything was recorded


def test_a_missing_folder_is_never_created_silently(journal, home):
    with pytest.raises(UndoError, match="does not exist"):
        journal.make_dir("t1", home / "missing" / "deeper")
    with pytest.raises(UndoError, match="does not exist"):
        journal.create_file("t1", home / "missing" / "f.txt", writer(b"x"))
    assert not (home / "missing").exists()


def test_a_relative_path_is_refused(journal):
    with pytest.raises(UndoError, match="not a full path"):
        journal.make_dir("t1", "relative")


# ------------------------------------------------------------------ each operation undone
def test_a_move_is_moved_back(journal, home):
    (home / "photo.jpg").write_bytes(b"jpg")
    (home / "Images").mkdir()
    journal.move("t1", home / "photo.jpg", home / "Images" / "photo.jpg")
    results = journal.undo("t1")
    assert [r.reversed for r in results] == [True]
    assert (home / "photo.jpg").read_bytes() == b"jpg"
    assert not (home / "Images" / "photo.jpg").exists()


def test_a_trashed_file_is_restored_from_its_backup(journal, home, bin_):
    (home / "notes.txt").write_text("precious", encoding="utf-8")
    journal.trash("t1", home / "notes.txt")
    assert not (home / "notes.txt").exists()
    assert bin_.received == [home / "notes.txt"]  # recoverable, never unlinked
    journal.undo("t1")
    assert (home / "notes.txt").read_text(encoding="utf-8") == "precious"


def test_a_trashed_folder_is_restored_whole(journal, home):
    folder = home / "project"
    (folder / "src").mkdir(parents=True)
    (folder / "src" / "main.py").write_text("print()", encoding="utf-8")
    journal.trash("t1", folder)
    journal.undo("t1")
    assert (folder / "src" / "main.py").read_text(encoding="utf-8") == "print()"


def test_an_overwrite_restores_the_previous_version(journal, home, bin_):
    target = home / "config.ini"
    target.write_text("old", encoding="utf-8")
    journal.overwrite("t1", target, writer(b"new"))
    assert target.read_text(encoding="utf-8") == "new"
    journal.undo("t1")
    assert target.read_text(encoding="utf-8") == "old"
    assert len(bin_.received) == 1  # vesper's version went to the bin, not into nothing


def test_a_created_file_goes_to_the_bin(journal, home, bin_):
    journal.create_file("t1", home / "report.docx", writer(b"doc"))
    journal.undo("t1")
    assert not (home / "report.docx").exists()
    assert bin_.received == [home / "report.docx"]


def test_a_created_folder_is_removed_only_when_empty(journal, home):
    journal.make_dir("t1", home / "Archive")
    journal.undo("t1")
    assert not (home / "Archive").exists()


# ------------------------------------------------------------------ undo never overwrites
def test_a_file_edited_after_vesper_wrote_it_is_left_alone(journal, home, bin_):
    journal.create_file("t1", home / "report.docx", writer(b"doc"))
    (home / "report.docx").write_bytes(b"the person's edits")
    [result] = journal.undo("t1")
    assert not result.reversed
    assert "changed after vesper created it" in result.reason
    assert (home / "report.docx").read_bytes() == b"the person's edits"
    assert bin_.received == []


def test_an_overwritten_file_edited_since_is_left_alone(journal, home):
    target = home / "config.ini"
    target.write_text("old", encoding="utf-8")
    journal.overwrite("t1", target, writer(b"new"))
    target.write_text("newer, by hand", encoding="utf-8")
    [result] = journal.undo("t1")
    assert not result.reversed
    assert target.read_text(encoding="utf-8") == "newer, by hand"


def test_a_path_taken_again_is_not_overwritten_to_undo(journal, home):
    (home / "a.txt").write_text("moved", encoding="utf-8")
    (home / "sub").mkdir()
    journal.move("t1", home / "a.txt", home / "sub" / "a.txt")
    (home / "a.txt").write_text("a new file with the old name", encoding="utf-8")
    [result] = journal.undo("t1")
    assert not result.reversed and "taken again" in result.reason
    assert (home / "a.txt").read_text(encoding="utf-8") == "a new file with the old name"
    assert (home / "sub" / "a.txt").read_text(encoding="utf-8") == "moved"


# ------------------------------------------------------------------ batches
def organise(journal, home, trace_id="t1"):
    for name in ("a.pdf", "b.pdf", "c.jpg"):
        (home / name).write_bytes(name.encode())
    journal.make_dir(trace_id, home / "PDF")
    journal.make_dir(trace_id, home / "Images")
    journal.move(trace_id, home / "a.pdf", home / "PDF" / "a.pdf")
    journal.move(trace_id, home / "b.pdf", home / "PDF" / "b.pdf")
    journal.move(trace_id, home / "c.jpg", home / "Images" / "c.jpg")


def test_a_batch_journals_one_row_per_file_and_undoes_newest_first(journal, home):
    organise(journal, home)
    assert [row["operation"] for row in rows(journal)] == [
        "mkdir", "mkdir", "move", "move", "move",
    ]  # fmt: skip
    steps = journal.plan("t1")
    assert [step.entry.operation for step in steps] == [
        Operation.MOVE, Operation.MOVE, Operation.MOVE, Operation.MKDIR, Operation.MKDIR,
    ]  # fmt: skip
    assert all(result.reversed for result in journal.undo("t1"))
    assert sorted(p.name for p in home.iterdir()) == ["a.pdf", "b.pdf", "c.jpg"]


def test_a_batch_can_be_undone_partially_and_says_what_it_left(journal, home):
    organise(journal, home)
    (home / "b.pdf").write_bytes(b"someone put a new b.pdf here")
    results = journal.undo("t1")
    left = [(r.step.entry.target_path.name, r.reason) for r in results if not r.reversed]
    assert left == [
        ("b.pdf", f"{home / 'b.pdf'} is taken again"),
        ("PDF", f"{home / 'PDF'} is no longer empty"),
    ]
    assert (home / "a.pdf").exists() and (home / "c.jpg").exists()
    assert not (home / "Images").exists()


def test_the_preview_counts_the_steps_before_each_one(journal, home):
    """A folder is empty by the time it is removed: the preview must not say otherwise."""
    organise(journal, home)
    assert all(step.possible for step in journal.plan("t1"))


def test_the_preview_follows_a_chain_of_renames(journal, home):
    (home / "a.txt").write_text("a", encoding="utf-8")
    (home / "b.txt").write_text("b", encoding="utf-8")
    journal.move("t1", home / "a.txt", home / "c.txt")
    journal.move("t1", home / "b.txt", home / "a.txt")  # a.txt is taken by b's content now
    assert all(step.possible for step in journal.plan("t1"))
    assert all(result.reversed for result in journal.undo("t1"))
    assert (home / "a.txt").read_text(encoding="utf-8") == "a"
    assert (home / "b.txt").read_text(encoding="utf-8") == "b"


def test_an_operation_is_undone_once(journal, home):
    organise(journal, home)
    journal.undo("t1")
    assert journal.plan("t1") == []
    assert journal.undoable() == []


# ------------------------------------------------------------------ listing
def test_operations_are_listed_newest_first_with_their_state(journal, home):
    organise(journal, home, "first")
    journal.create_file("second", home / "x.txt", writer(b"x"))
    assert journal.undoable(limit=5) == ["second", "first"]
    journal.undo("second")
    summaries = {s.trace_id: s for s in journal.operations()}
    assert summaries["second"].status == "reversed"
    assert summaries["first"].status == "done"
    assert summaries["first"].changes == 5


def test_a_row_left_pending_by_a_crash_is_never_undone(journal, home):
    journal._record("crashed", Operation.MOVE, home / "x", source_path=home / "y", reversible=True)  # noqa: SLF001  simulates a crash between record and done
    assert journal.plan("crashed") == []
    assert journal.undoable() == []


# ------------------------------------------------------------------ backups expire
def test_old_backups_are_pruned_and_their_rows_expire(journal, home, bin_, clock):
    (home / "old.txt").write_text("old", encoding="utf-8")
    journal.trash("old-op", home / "old.txt")
    clock.now += 31 * DAY
    (home / "new.txt").write_text("new", encoding="utf-8")
    journal.trash("new-op", home / "new.txt")

    assert journal.prune(days=30) == 1
    assert journal.undoable(limit=5) == ["new-op"]
    assert {s.trace_id: s.status for s in journal.operations()}["old-op"] == "expired"
    assert bin_.received[-1].parent == journal.backups  # the backup folder, via the bin


def test_pruning_only_ever_touches_the_journal_backup_folder(tmp_path, bin_, clock, home):
    snapshots = tmp_path / "data" / "backups"  # where trace-store snapshots live
    snapshots.mkdir(parents=True)
    (snapshots / "traces-snapshot.sqlite").write_bytes(b"snapshot")
    with UndoJournal(tmp_path / "data" / "undo", clock=clock, trash=bin_) as journal:
        (home / "f.txt").write_text("f", encoding="utf-8")
        journal.trash("t1", home / "f.txt")
        clock.now += 60 * DAY
        journal.prune()
    assert (snapshots / "traces-snapshot.sqlite").read_bytes() == b"snapshot"


# ------------------------------------------------------------------ the real Recycle Bin
@pytest.mark.skipif(
    os.environ.get("VESPER_TEST_RECYCLE_BIN") != "1",
    reason="set VESPER_TEST_RECYCLE_BIN=1 to send one small file to the real Recycle Bin",
)
def test_trash_uses_the_real_recycle_bin(tmp_path, home):
    with UndoJournal(tmp_path / "undo") as journal:
        (home / "vesper-undo-test.txt").write_text("safe to delete", encoding="utf-8")
        journal.trash("t1", home / "vesper-undo-test.txt")
        assert not (home / "vesper-undo-test.txt").exists()
        journal.undo("t1")
        assert (home / "vesper-undo-test.txt").read_text(encoding="utf-8") == "safe to delete"


# ------------------------------------------------------------------ later operations
def test_later_touching_names_operations_that_changed_the_same_files(journal, home):
    (home / "a.pdf").write_bytes(b"a")
    journal.make_dir("early", home / "PDF")
    journal.move("early", home / "a.pdf", home / "PDF" / "a.pdf")
    journal.make_dir("unrelated", home / "Other")
    journal.make_dir("archive-1", home / "Archive")
    journal.move("archive-1", home / "PDF" / "a.pdf", home / "Archive" / "a.pdf")

    found = journal.later_touching("early")
    assert list(found) == ["archive-1"]  # the folder made for something else is not flagged
    assert journal.later_touching("archive-1") == {}  # nothing came after it


def test_later_touching_an_operation_with_no_entries_is_empty(journal):
    assert journal.later_touching("never-happened") == {}


def test_a_later_operation_that_was_already_undone_is_not_a_warning(journal, home):
    (home / "a.pdf").write_bytes(b"a")
    journal.make_dir("early", home / "PDF")
    journal.move("early", home / "a.pdf", home / "PDF" / "a.pdf")
    journal.make_dir("later", home / "Archive")
    journal.move("later", home / "PDF" / "a.pdf", home / "Archive" / "a.pdf")
    journal.undo("later")
    assert journal.later_touching("early") == {}
