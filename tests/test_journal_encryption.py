"""The undo journal at rest, encrypted with the trace store's key (top-tier).

G1 found the journal the one store left in plaintext beside an encrypted trace store: it holds the
paths of the owner's files and the state of every Google change vesper made, and backups skip it.
Now a journal is SQLCipher's whenever it is given the key, a new default journal follows the trace
store, ``vesper store encrypt`` encrypts an existing one (row for row, its ledger intact), and every
reader opens it through one door. A test never reaches Credential Manager: the key is handed in,
or ``stored_key`` is replaced for the test.
"""

import ast
from pathlib import Path

import pytest

from fakes import FakeEmbedder, InMemoryBackend
from vesper.memory import encryption
from vesper.memory import sqlite as db
from vesper.memory.encryption import EncryptionError, encrypt_journal
from vesper.safety import ledger, undo
from vesper.safety.secrets import SecretsVault
from vesper.safety.undo import UndoJournal

KEY = "ab" * 32
SRC = Path(__file__).resolve().parents[1] / "src" / "vesper"


def binned(into: list):
    return lambda path: into.append(Path(path).name)


def worked(directory: Path, key=None, trace: str = "t-1") -> Path:
    """A journal that has done something: a file made beside it, then a folder."""
    made = directory.parent / "made.txt"
    with UndoJournal(directory, key=key, trash=binned([])) as journal:
        journal.create_file(trace, made, lambda handle: handle.write(b"hello"))
        journal.make_dir(trace, directory.parent / "a folder")
    return made


def journal_file(directory: Path) -> Path:
    return directory / "journal.sqlite"


# ------------------------------------------------------------------ the journal itself
def test_a_journal_given_the_key_is_encrypted_on_disk(tmp_path):
    worked(tmp_path / "undo", key=KEY)
    path = journal_file(tmp_path / "undo")
    assert db.is_encrypted(path)
    assert b"made.txt" not in path.read_bytes()


def test_an_encrypted_journal_reopens_with_its_key_and_still_undoes(tmp_path):
    made = worked(tmp_path / "undo", key=KEY)
    trashed: list = []
    with UndoJournal(tmp_path / "undo", key=KEY, trash=binned(trashed)) as journal:
        assert [e.operation for e in journal.entries("t-1")] == ["create", "mkdir"]
        results = journal.undo("t-1")
    assert all(r.reversed for r in results)
    assert "made.txt" in trashed and not (tmp_path / "a folder").exists()
    assert not made.exists() or "made.txt" in trashed


def test_another_key_does_not_open_it(tmp_path):
    worked(tmp_path / "undo", key=KEY)
    with pytest.raises(db.StoreLockedError):
        UndoJournal(tmp_path / "undo", key="cd" * 32)


def test_without_a_key_an_encrypted_journal_opens_with_the_stored_one(tmp_path, monkeypatch):
    worked(tmp_path / "undo", key=KEY)
    monkeypatch.setattr(db, "stored_key", lambda: KEY)
    with UndoJournal(tmp_path / "undo") as journal:
        assert len(journal.entries("t-1")) == 2


def test_a_new_default_journal_follows_the_trace_store(tmp_path, monkeypatch):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    monkeypatch.setattr(undo, "store_key", lambda: KEY)
    with UndoJournal() as journal:
        journal.make_dir("t-1", tmp_path / "made")
    assert db.is_encrypted(tmp_path / "data" / "undo" / "journal.sqlite")


def test_a_plaintext_trace_store_keeps_a_new_journal_plaintext(tmp_path, monkeypatch):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    monkeypatch.setattr(undo, "store_key", lambda: None)
    with UndoJournal() as journal:
        journal.make_dir("t-1", tmp_path / "made")
    assert not db.is_encrypted(tmp_path / "data" / "undo" / "journal.sqlite")


def test_an_existing_plaintext_journal_is_never_encrypted_by_opening_it(tmp_path, monkeypatch):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    worked(tmp_path / "data" / "undo")
    monkeypatch.setattr(undo, "store_key", lambda: KEY)  # the trace store is encrypted now
    with UndoJournal() as journal:  # only `vesper store encrypt` changes it, asked first
        assert len(journal.entries("t-1")) == 2
    assert not db.is_encrypted(tmp_path / "data" / "undo" / "journal.sqlite")


def test_the_store_key_is_the_trace_stores_only_when_that_store_is_encrypted(tmp_path, monkeypatch):
    from vesper.memory.traces import TraceWriter

    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    monkeypatch.setattr(db, "stored_key", lambda: KEY)
    assert undo.store_key() is None  # no trace store
    traces = tmp_path / "data" / "traces.sqlite"
    with TraceWriter(traces, embedder=FakeEmbedder()):
        pass
    assert undo.store_key() is None  # a plaintext one
    traces.unlink()
    with TraceWriter(traces, embedder=FakeEmbedder(), key=KEY):
        pass
    assert undo.store_key() == KEY


# ------------------------------------------------------------------ every reader
@pytest.fixture
def encrypted_journal(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "stored_key", lambda: KEY)
    made = worked(tmp_path / "undo", key=KEY)
    return journal_file(tmp_path / "undo"), made


def test_the_loop_guard_still_sees_vespers_own_writes(encrypted_journal):
    from vesper.triggers.watchers import journal_writer

    path, made = encrypted_journal
    assert journal_writer(path)(str(made)) == "t-1"


def test_the_receipt_and_the_explorer_read_it(encrypted_journal):
    from vesper.memory.explorer import undo_summary
    from vesper.memory.receipt import journal_effects

    path, _ = encrypted_journal
    assert [e.operation for e in journal_effects(path, "t-1")] == ["create", "mkdir"]
    assert undo_summary(path, "t-1")["done"] == 2


def test_the_ledger_verifies_it(encrypted_journal):
    path, _ = encrypted_journal
    conn = undo.open_read_only(path)
    try:
        report = ledger.verify(conn, ledger.JOURNAL)
    finally:
        conn.close()
    assert report.ok and not report.problems and report.live == 2


def test_the_night_shifts_ledger_check_reads_it(tmp_path, monkeypatch):
    from vesper.jobs import nighttasks

    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    monkeypatch.setattr(db, "stored_key", lambda: KEY)
    worked(tmp_path / "data" / "undo", key=KEY)
    found = nighttasks.ledger_verify()
    assert found["journal"]["ok"] and found["journal"]["rows"] == 2


def test_no_code_opens_the_journal_with_the_stdlib_driver():
    """A reader left on ``sqlite3`` would fail on an encrypted journal and, catching
    ``sqlite3.Error``, say nothing: the loop guard would stop seeing vesper's own writes."""
    found = []
    for source in SRC.rglob("*.py"):
        text = source.read_text(encoding="utf-8")
        if "sqlite3" not in text:
            continue
        for node in ast.walk(ast.parse(text)):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "connect"
                    and isinstance(node.func.value, ast.Name) and node.func.value.id == "sqlite3"
                    and "journal" in (ast.get_source_segment(text, node) or "").lower()
                    ):  # fmt: skip
                found.append(f"{source.relative_to(SRC)}:{node.lineno}")
    assert found == []


# ------------------------------------------------------------------ encrypting one in place
def rows_of(path: Path, key=None) -> dict[str, list]:
    conn = db.connect(path, key, read_only=True)
    try:
        listed = "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        tables = [r[0] for r in conn.execute(listed)]
        return {t: sorted(repr(tuple(r)) for r in conn.execute(f"SELECT * FROM {t}"))  # noqa: S608
                for t in tables}  # fmt: skip
    finally:
        conn.close()


def schema_of(path: Path, key=None) -> list:
    conn = db.connect(path, key, read_only=True)
    try:
        listed = (
            "SELECT type, name, tbl_name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
        )
        return sorted(tuple(r) for r in conn.execute(listed))
    finally:
        conn.close()


def test_encrypting_keeps_every_row_the_schema_and_the_ledger(tmp_path):
    directory = tmp_path / "undo"
    worked(directory)
    path = journal_file(directory)
    before, shape = rows_of(path), schema_of(path)
    assert any(before.values()) and "ledger_dirty" in before
    trashed: list = []
    report = encrypt_journal(path, KEY, trash=binned(trashed))
    assert db.is_encrypted(path)
    assert rows_of(path, KEY) == before  # every row, the ledger's included; nothing queued
    assert schema_of(path, KEY) == shape  # every table, index and trigger
    assert {t.table for t in report.tables} >= {"undo_journal", "remote_changes", "operations"}
    assert "journal.sqlite.plaintext" in trashed
    conn = db.connect(path, KEY, read_only=True)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
        assert ledger.verify(conn, ledger.JOURNAL).ok
    finally:
        conn.close()


def test_after_encrypting_undo_takes_back_the_earlier_work(tmp_path):
    made = worked(tmp_path / "undo")
    encrypt_journal(journal_file(tmp_path / "undo"), KEY, trash=binned([]))
    trashed: list = []
    with UndoJournal(tmp_path / "undo", key=KEY, trash=binned(trashed)) as journal:
        assert all(r.reversed for r in journal.undo("t-1"))
        journal.make_dir("t-2", tmp_path / "after")  # and it keeps writing, ledgered
    assert "made.txt" in trashed or not made.exists()
    conn = db.connect(journal_file(tmp_path / "undo"), KEY, read_only=True)
    try:
        assert ledger.verify(conn, ledger.JOURNAL).ok
    finally:
        conn.close()


def test_an_encrypted_journal_is_not_encrypted_twice(tmp_path):
    worked(tmp_path / "undo", key=KEY)
    with pytest.raises(EncryptionError, match="already encrypted"):
        encrypt_journal(journal_file(tmp_path / "undo"), KEY, trash=binned([]))


def test_a_copy_that_differs_is_never_swapped_in(tmp_path, monkeypatch):
    worked(tmp_path / "undo")
    path = journal_file(tmp_path / "undo")
    original = rows_of(path)
    real = encryption.journal_checks
    calls = iter(range(10))

    def drifting(conn):
        checks = real(conn)
        if next(calls) >= 1:  # the copy reads differently from the source
            return checks[:-1]
        return checks

    monkeypatch.setattr(encryption, "journal_checks", drifting)
    trashed: list = []
    with pytest.raises(EncryptionError):
        encrypt_journal(path, KEY, trash=binned(trashed))
    assert not db.is_encrypted(path) and rows_of(path) == original
    assert trashed == ["journal.sqlite.encrypting"]


def test_a_journal_written_while_it_was_copied_is_never_swapped_in(tmp_path, monkeypatch):
    directory = tmp_path / "undo"
    worked(directory)
    path = journal_file(directory)
    real = encryption._export_encrypted

    def and_meanwhile(source, target, key):
        real(source, target, key)
        with UndoJournal(directory, trash=binned([])) as other:  # another vesper writes
            other.make_dir("t-9", tmp_path / "meanwhile")

    monkeypatch.setattr(encryption, "_export_encrypted", and_meanwhile)
    with pytest.raises(EncryptionError, match="written while"):
        encrypt_journal(path, KEY, trash=binned([]))
    assert not db.is_encrypted(path)


def test_a_write_just_before_the_swap_is_never_binned_with_the_original(tmp_path, monkeypatch):
    """A vesper that opens the journal, writes and closes between the last check and the swap
    (an open journal blocks the swap; this is the moment between): its row stays in the journal,
    the plaintext is put back, and no copy is left to block the next attempt."""
    directory = tmp_path / "undo"
    worked(directory)
    path = journal_file(directory)
    real = encryption._swap_in

    def late_writer(store, staging, trash, verify):
        with UndoJournal(directory, trash=binned([])) as other:
            other.make_dir("t-9", tmp_path / "just before")
        return real(store, staging, trash, verify)

    monkeypatch.setattr(encryption, "_swap_in", late_writer)
    trashed: list = []
    with pytest.raises(EncryptionError, match="written while"):
        encrypt_journal(path, KEY, trash=binned(trashed))
    assert not db.is_encrypted(path)
    assert any("t-9" in repr(row) for row in rows_of(path)["undo_journal"])
    assert trashed == ["journal.sqlite.encrypting"]  # the copy only: never the journal


def test_a_blocked_swap_leaves_the_plaintext_journal(tmp_path, monkeypatch):
    worked(tmp_path / "undo")
    path = journal_file(tmp_path / "undo")
    original = rows_of(path)
    real_rename = type(path).rename

    def blocked(self, target):
        if str(self).endswith(".encrypting"):
            raise PermissionError("the file is in use")
        return real_rename(self, target)

    monkeypatch.setattr(type(path), "rename", blocked)
    trashed: list = []
    with pytest.raises(EncryptionError, match="open in another program"):
        encrypt_journal(path, KEY, trash=binned(trashed))
    assert not db.is_encrypted(path) and rows_of(path) == original
    assert not (tmp_path / "undo" / "journal.sqlite.plaintext").exists()
    assert trashed == ["journal.sqlite.encrypting"]


# ------------------------------------------------------------------ `vesper store`
@pytest.fixture
def home(tmp_path, monkeypatch):
    from vesper.cli import secrets as secrets_cli
    from vesper.memory.traces import TraceRecord, TraceWriter

    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    vault = SecretsVault(InMemoryBackend(), service="vesper-test")
    monkeypatch.setattr(secrets_cli, "vault_factory", lambda: vault)
    trashed: list[str] = []
    monkeypatch.setattr("send2trash.send2trash", trashed.append)
    store = tmp_path / "data" / "traces.sqlite"
    store.parent.mkdir(parents=True)
    with TraceWriter(store, embedder=FakeEmbedder()) as writer:
        writer.submit(TraceRecord(entry_point="cli", raw_text="a private matter"))
        writer.flush()
    worked(tmp_path / "data" / "undo")
    return tmp_path, vault


def ready(tmp_path, monkeypatch):
    from vesper.cli import main as cli_main

    cli_main.main(["store", "key", "new"])
    replies = iter(["correct horse battery"] * 3)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("getpass.getpass", lambda prompt="": next(replies))
    recovery = tmp_path / "usb" / "vesper.recovery"
    recovery.parent.mkdir(exist_ok=True)
    assert cli_main.main(["store", "key", "export", "--to", str(recovery)]) == 0
    assert cli_main.main(["store", "key", "verify", "--from", str(recovery)]) == 0


def test_store_encrypt_encrypts_the_journal_with_the_trace_store(home, monkeypatch, capsys):
    from vesper.cli import main as cli_main

    tmp_path, vault = home
    ready(tmp_path, monkeypatch)
    assert cli_main.main(["store", "encrypt", "--yes"]) == 0
    out = capsys.readouterr().out
    assert db.is_encrypted(tmp_path / "data" / "traces.sqlite")
    assert db.is_encrypted(tmp_path / "data" / "undo" / "journal.sqlite")
    assert "undo journal" in out and "undo_journal" in out
    assert vault.require([db.KEY_NAME])[db.KEY_NAME].reveal() not in out


def test_with_the_trace_store_encrypted_it_encrypts_the_journal_alone(home, monkeypatch, capsys):
    from vesper.cli import main as cli_main

    tmp_path, vault = home
    ready(tmp_path, monkeypatch)
    journal = tmp_path / "data" / "undo" / "journal.sqlite"
    encryption.encrypt_store(tmp_path / "data" / "traces.sqlite", vault, tmp_path / "backups",
                             trash=lambda p: None)  # fmt: skip
    assert not db.is_encrypted(journal)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert cli_main.main(["store", "encrypt"]) == 2  # nobody to ask: nothing done
    assert not db.is_encrypted(journal)
    assert cli_main.main(["store", "encrypt", "--yes"]) == 0
    out = capsys.readouterr().out
    assert "already encrypted" in out and db.is_encrypted(journal)
    assert cli_main.main(["store", "encrypt", "--yes"]) == 0
    assert "undo journal is encrypted" in capsys.readouterr().out


def test_store_status_says_whether_the_journal_is_encrypted(home, capsys):
    from vesper.cli import main as cli_main

    assert cli_main.main(["store", "status"]) == 0
    assert "journal    plaintext" in capsys.readouterr().out
