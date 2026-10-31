"""W03 slice 1: what the undo journal knows after a stop, and the operation ledger.

A stop (a crash, a kill, the power) runs no cleanup, so everything here is decided from what
was durable before it: the journal's own rows and the disk. A change whose row is ``pending`` is
read back, never assumed made or not made.
"""

import hashlib
import os
import sqlite3

import pytest

from test_undo import FakeRecycleBin
from vesper.safety import operations
from vesper.safety.undo import Operation, UndoJournal


class Stop(BaseException):
    """The process stopping (a BaseException, as a trial's stop is): nothing catches it."""


@pytest.fixture
def bin_(tmp_path):
    return FakeRecycleBin(tmp_path / "recycle-bin")


@pytest.fixture
def journal(tmp_path, bin_):
    with UndoJournal(tmp_path / "undo", trash=bin_) as opened:
        yield opened


@pytest.fixture
def home(tmp_path):
    folder = tmp_path / "Documents ñ"
    folder.mkdir()
    return folder


def write(data):
    return lambda handle: handle.write(data)


def stopped_after_the_change(journal):
    """The change made, its completion never recorded: the boundary a power loss leaves."""

    def stop(*args, **kwargs):
        raise Stop("stopped after the change")

    journal._done = stop  # noqa: SLF001 - the one boundary the roadmap names


def row(journal, entry_id):
    db = sqlite3.connect(journal.directory / "journal.sqlite")
    db.row_factory = sqlite3.Row
    try:
        return dict(db.execute("SELECT * FROM undo_journal WHERE id = ?", (entry_id,)).fetchone())
    finally:
        db.close()


def only_entry(journal, trace_id):
    (entry,) = journal.entries(trace_id)
    return entry


# ------------------------------------------------------------------ create, whole or not at all
def test_a_created_file_appears_whole_under_its_name(journal, home):
    target = home / "notes.txt"
    entry = journal.create_file("t1", target, write(b"hello"))
    assert target.read_bytes() == b"hello"
    assert entry.after_sha256 == hashlib.sha256(b"hello").hexdigest()
    assert [p.name for p in home.iterdir()] == ["notes.txt"]  # no staged file left behind


def test_a_write_that_breaks_leaves_no_file_under_the_name(journal, home, bin_):
    target = home / "notes.txt"

    def broken(handle):
        handle.write(b"half")
        raise OSError("disk full")

    with pytest.raises(OSError):
        journal.create_file("t1", target, broken)
    assert not target.exists() and list(home.iterdir()) == []
    assert only_entry(journal, "t1").status == "failed"


def test_creating_never_replaces_a_file_that_appeared_meanwhile(journal, home):
    target = home / "notes.txt"

    def racing(handle):
        target.write_bytes(b"theirs")  # someone else's file arrives while vesper writes
        handle.write(b"mine")

    with pytest.raises(Exception, match="appeared"):
        journal.create_file("t1", target, racing)
    assert target.read_bytes() == b"theirs"


# ------------------------------------------------------------------ reading back a pending row
def test_a_pending_create_with_its_file_in_place_reads_as_made(journal, home):
    stopped_after_the_change(journal)
    with pytest.raises(Stop):
        journal.create_file("t1", home / "notes.txt", write(b"hello"))
    entry = only_entry(journal, "t1")
    assert entry.status == "pending"
    assert journal.read_back(entry) == "happened"


def test_a_pending_create_with_no_file_reads_as_not_made_and_its_staging_is_cleared(
    journal, home, bin_
):
    target = home / "notes.txt"
    entry_id = journal._record("t1", Operation.CREATE, target, reversible=True)  # noqa: SLF001
    staged = journal.staged_path(target, entry_id)
    staged.write_bytes(b"hal")  # the process stopped mid-write
    entry = only_entry(journal, "t1")
    assert journal.read_back(entry) == "not"
    settled = journal.settle_pending("t1")
    assert settled == {"happened": 0, "not": 1, "unclear": 0}
    assert not staged.exists() and bin_.received == [staged]
    assert only_entry(journal, "t1").status == "failed"


def test_a_pending_create_with_another_file_there_is_unclear(journal, home):
    stopped_after_the_change(journal)
    target = home / "notes.txt"
    with pytest.raises(Stop):
        journal.create_file("t1", target, write(b"hello"))
    target.write_bytes(b"changed since")
    entry = only_entry(journal, "t1")
    assert journal.read_back(entry) == "unclear"
    assert journal.settle_pending("t1") == {"happened": 0, "not": 0, "unclear": 1}
    stays = only_entry(journal, "t1")
    assert stays.status == "pending" and "unclear" in stays.detail


def test_settling_a_made_change_records_it_done_so_undo_can_take_it_back(journal, home, bin_):
    stopped_after_the_change(journal)
    target = home / "notes.txt"
    with pytest.raises(Stop):
        journal.create_file("t1", target, write(b"hello"))
    del journal._done  # noqa: SLF001 - the next process has its own journal, unstopped
    assert journal.settle_pending("t1") == {"happened": 1, "not": 0, "unclear": 0}
    entry = only_entry(journal, "t1")
    assert entry.status == "done" and entry.after_sha256 == hashlib.sha256(b"hello").hexdigest()
    journal.undo("t1")
    assert not target.exists()


def test_an_overwrite_reads_back_by_the_hash_it_recorded(journal, home, bin_):
    target = home / "budget.txt"
    target.write_bytes(b"old")
    stopped_after_the_change(journal)
    with pytest.raises(Stop):
        journal.overwrite("t1", target, write(b"new"))
    assert journal.read_back(only_entry(journal, "t1")) == "happened"
    target.write_bytes(b"old")  # as the backup: the replace never happened
    assert journal.read_back(only_entry(journal, "t1")) == "not"
    target.write_bytes(b"someone else's")
    assert journal.read_back(only_entry(journal, "t1")) == "unclear"


def test_a_move_reads_back_by_where_the_file_is(journal, home):
    source, target = home / "a.pdf", home / "a renamed.pdf"
    source.write_bytes(b"pdf")
    stopped_after_the_change(journal)
    with pytest.raises(Stop):
        journal.move("t1", source, target)
    entry = only_entry(journal, "t1")
    assert journal.read_back(entry) == "happened"
    target.rename(source)
    assert journal.read_back(entry) == "not"
    target.write_bytes(b"pdf")  # both there: a copy that was never finished, or someone's
    assert journal.read_back(entry) == "unclear"


def test_a_file_error_after_its_effect_does_not_prove_it_was_not_made(journal, home, monkeypatch):
    from vesper.safety import undo

    source, target = home / "before.txt", home / "after.txt"
    source.write_bytes(b"test")

    def moved_then_failed(source, destination, trash):
        source.rename(destination)
        raise OSError("failure after move")

    monkeypatch.setattr(undo, "_move", moved_then_failed)
    with pytest.raises(OSError):
        journal.move("t1", source, target)
    entry = only_entry(journal, "t1")
    assert entry.status == "failed"
    assert journal.read_back(entry) == "happened"


def test_a_trash_reads_back_by_the_path_and_its_backup(journal, home):
    victim = home / "old.txt"
    victim.write_bytes(b"x")
    stopped_after_the_change(journal)
    with pytest.raises(Stop):
        journal.trash("t1", victim)
    entry = only_entry(journal, "t1")
    assert journal.read_back(entry) == "happened"


def test_a_folder_reads_back_by_whether_it_is_there(journal, home):
    stopped_after_the_change(journal)
    with pytest.raises(Stop):
        journal.make_dir("t1", home / "Invoices")
    entry = only_entry(journal, "t1")
    assert journal.read_back(entry) == "happened"
    (home / "Invoices").rmdir()
    assert journal.read_back(entry) == "not"


def test_a_change_on_another_service_reads_back_by_its_own_row(journal):
    def sent():
        return {"resource": "r1"}

    done = journal.remote("t1", service="kaggle", operation="create", resource="me/run",
                          summary="run me/run", prior_state=None, call=sent,
                          reversible=False)  # fmt: skip
    assert journal.read_back(done) == "happened"

    def in_flight():
        raise Stop("stopped while the call was out")

    with pytest.raises(Stop):
        journal.remote("t2", service="kaggle", operation="create", resource="me/run",
                       summary="run me/run", prior_state=None, call=in_flight,
                       reversible=False)  # fmt: skip
    (pending,) = journal.remote_entries("t2")
    assert pending.status == "pending" and journal.read_back(pending) == "unclear"


# ------------------------------------------------------------------ the ledger
def test_the_key_leaves_out_the_words_and_is_order_free():
    one = operations.key("xlsx.set_cell", {"path": "C:/a.xlsx", "cell": "B5", "asked": "x"})
    two = operations.key("xlsx.set_cell", {"cell": "B5", "path": "C:/a.xlsx", "asked": "y"})
    assert one == two and len(one) == 64
    assert one != operations.key("xlsx.set_cell", {"path": "C:/a.xlsx", "cell": "B6"})


def test_a_running_row_holds_no_words_paths_or_values(journal):
    ledger = journal.ledger
    op = ledger.begin("t1", capability="fs.write_text", version="1.0.0",
                      params={"path": "C:/secret plans.txt", "text": "launch codes"},
                      planned=1, journaled=True, entry_point="cli")  # fmt: skip
    stored = " ".join(str(v) for v in ledger.get(op).as_row().values())
    assert "secret" not in stored and "launch" not in stored
    assert ledger.get(op).state == "running"


def test_only_a_row_nothing_is_running_is_abandoned(journal):
    ledger = journal.ledger
    op = ledger.begin("t1", capability="fs.write_text", version="1.0.0", params={"path": "x"},
                      planned=1, journaled=True)  # fmt: skip
    key = operations.key("fs.write_text", {"path": "x"})
    assert ledger.abandoned(key) == []  # this process is running it
    ledger.release(op)  # the stop unwound it
    assert [row.id for row in ledger.abandoned(key)] == [op]
    ledger.traced("t1")  # its trace row was written: nothing to recover
    assert ledger.abandoned(key) == []


def test_a_request_unwound_after_its_action_returned_lets_its_row_go(journal):
    """A stop between the executor returning and the trace row being written (in the shell, a
    Ctrl+C): the request path unwinds through ``releasing``, so a retry here finds the row."""
    import threading

    key = operations.key("fs.write_text", {"path": "x"})
    begun = []

    def never(path):
        raise AssertionError(f"nothing here is sent to the bin: {path}")

    def request(trace_id, stop):
        with UndoJournal(journal.directory, trash=never) as own:
            begun.append(own.ledger.begin(trace_id, capability="fs.write_text", version="1.0.0",
                                          params={"path": "x"}, planned=1,
                                          journaled=True))  # fmt: skip
        if stop:
            raise KeyboardInterrupt

    elsewhere = threading.Thread(target=operations.releasing(request), args=("t1", False))
    elsewhere.start()
    elsewhere.join()
    assert len(begun) == 1 and journal.ledger.abandoned(key) == []  # still running it
    with pytest.raises(KeyboardInterrupt):
        operations.releasing(request)("t2", True)
    assert [op.trace_id for op in journal.ledger.abandoned(key)] == ["t2"]  # only its own


def test_another_process_holding_a_row_is_asked_whether_it_still_runs(journal, monkeypatch):
    ledger = journal.ledger
    op = ledger.begin("t1", capability="fs.write_text", version="1.0.0", params={"path": "x"},
                      planned=1, journaled=True)  # fmt: skip
    ledger.release(op)
    journal._db.execute("UPDATE operations SET holder = '1:2' WHERE id = ?", (op,))  # noqa: SLF001
    key = operations.key("fs.write_text", {"path": "x"})
    monkeypatch.setattr(operations, "running", lambda holder: True)
    assert ledger.abandoned(key) == []
    monkeypatch.setattr(operations, "running", lambda holder: False)
    assert [row.id for row in ledger.abandoned(key)] == [op]


def test_this_process_is_running(monkeypatch):
    assert operations.running(operations.HOLDER)
    pid = os.getpid()
    assert not operations.running(f"{pid}:1")  # the same id, another process's start time


def test_forgetting_a_request_takes_its_operation_rows_too(journal):
    ledger = journal.ledger
    op = ledger.begin("t1", capability="fs.write_text", version="1.0.0", params={},
                      planned=1, journaled=True)  # fmt: skip
    journal.forget("t1")
    assert ledger.get(op) is None
