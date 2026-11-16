"""S1, the tamper-evident record: every trace row and journal row is committed to a hash chain.

The safety properties, each tested per table: altering, deleting or reordering any single row
(or ledger entry) is detected; forget and purge leave tombstones that keep the chain whole and
say nothing; a forgotten row's salt is gone; a receipt verifies with nothing but its file.
"""

import json
import os
import sqlite3
import subprocess
import sys

import pytest

from vesper.memory.traces import TraceRecord, TraceStore, TraceWriter
from vesper.safety import ledger
from vesper.safety.undo import UndoJournal


def record(text="convert report.pdf to word", parent=None):
    return TraceRecord(entry_point="cli", raw_text=text, parent_id=parent)


@pytest.fixture
def traces(tmp_path):
    """A trace store with three requests, one with a child row."""
    path = tmp_path / "traces.sqlite"
    rows = [record("first"), record("second"), record("third")]
    child = record("a model attempt", parent=rows[1].id)
    with TraceWriter(path) as writer:
        for row in [*rows, child]:
            writer.submit(row)
        writer.flush()
    return path, [r.id for r in rows], child.id


def verify_traces(path):
    with TraceStore(path) as store:
        return ledger.verify(store._conn(), ledger.TRACES)


def raw(path):
    """A connection as a tamperer would use: any SQLite client, outside vesper's writers. The
    trace store needs sqlite-vec loaded (its delete trigger reaches the vectors), so it is
    opened with vesper's own driver; nothing of vesper's writing code runs."""
    if path.name == "journal.sqlite":
        return sqlite3.connect(path, isolation_level=None)
    from vesper.memory import sqlite as db

    conn = db.connect(path)
    conn.isolation_level = None
    return conn


# ------------------------------------------------------------------ an honest record verifies
def test_every_written_row_is_committed_and_the_chain_verifies(traces):
    path, ids, child = traces
    report = verify_traces(path)
    assert report.ok, report.problems
    assert report.live == 4 and report.tombstones == 0


def test_a_rating_after_the_fact_is_committed_too(traces):
    path, ids, _ = traces
    with TraceWriter(path) as writer:
        writer.record_feedback(ids[0], explicit_feedback=1)
        writer.flush()
    assert verify_traces(path).ok


# ------------------------------------------------------------------ tampering, per table
def test_an_altered_trace_row_is_detected(traces):
    path, ids, _ = traces
    conn = raw(path)
    conn.execute("DROP TRIGGER traces_append_only")  # a tamperer removes the store's own guard
    conn.execute("UPDATE traces SET raw_text = 'something else' WHERE id = ?", (ids[1],))
    conn.close()
    report = verify_traces(path)
    assert not report.ok and any("altered" in p and ids[1][:8] in p for p in report.problems)


def test_a_deleted_trace_row_is_detected(traces):
    path, ids, _ = traces
    conn = raw(path)
    conn.execute("DELETE FROM traces WHERE id = ?", (ids[0],))
    conn.close()
    report = verify_traces(path)
    assert not report.ok and any("removed" in p and ids[0][:8] in p for p in report.problems)


def test_a_row_added_behind_vesper_s_back_is_detected(traces):
    path, ids, _ = traces
    conn = raw(path)
    conn.execute(
        "INSERT INTO traces (id, ts, entry_point, raw_text)"
        " VALUES ('f' || hex(randomblob(15)), 1, 'cli', 'x')"
    )
    conn.close()
    assert any("not in the ledger" in p for p in verify_traces(path).problems)


def test_reordered_ledger_entries_are_detected(traces):
    path, _, _ = traces
    conn = raw(path)
    conn.execute("DROP TRIGGER ledger_append_only")
    a, b = conn.execute("SELECT seq, commitment FROM ledger ORDER BY seq LIMIT 2").fetchall()
    conn.execute("UPDATE ledger SET commitment = ? WHERE seq = ?", (b[1], a[0]))
    conn.execute("UPDATE ledger SET commitment = ? WHERE seq = ?", (a[1], b[0]))
    conn.close()
    assert any("chain" in p for p in verify_traces(path).problems)


def test_a_removed_ledger_entry_is_detected(traces):
    path, _, _ = traces
    conn = raw(path)
    conn.execute("DROP TRIGGER ledger_no_delete")
    conn.execute("DELETE FROM ledger WHERE seq = 2")
    conn.close()
    assert not verify_traces(path).ok


def test_a_salt_erased_outside_forget_is_detected(traces):
    path, ids, _ = traces
    conn = raw(path)
    conn.execute("DELETE FROM traces WHERE id = ?", (ids[2],))
    conn.execute("UPDATE ledger SET salt = NULL, ref = NULL WHERE ref = ?", (ids[2],))
    conn.close()
    assert any("tombstone" in p for p in verify_traces(path).problems)


@pytest.fixture
def journal(tmp_path):
    folder = tmp_path / "undo"
    with UndoJournal(folder, trash=lambda p: p.unlink()) as j:
        target = tmp_path / "a.txt"
        j.create_file("t1", target, lambda h: h.write(b"hello"))
        j.make_dir("t2", tmp_path / "made")
        j.ledger.begin("t1", capability="fs.write_text", version="1", params={}, planned=1,
                       entry_point="cli", journaled=True)  # fmt: skip
    return folder


def verify_journal(folder):
    conn = sqlite3.connect(folder / "journal.sqlite")
    try:
        return ledger.verify(conn, ledger.JOURNAL)
    finally:
        conn.close()


def test_the_journal_s_rows_are_committed_and_verify(journal):
    report = verify_journal(journal)
    assert report.ok, report.problems
    assert report.live >= 3


@pytest.mark.parametrize("table", ["undo_journal", "operations"])
def test_an_altered_journal_row_is_detected(journal, table):
    conn = raw(journal / "journal.sqlite")
    column = "ts" if table == "undo_journal" else "updated"
    sql = f"UPDATE {table} SET {column} = {column} + 1 WHERE id = (SELECT min(id) FROM {table})"  # noqa: S608 - fixed names
    conn.execute(sql)  # the test's own table names
    conn.close()
    assert any("altered" in p and table in p for p in verify_journal(journal).problems)


@pytest.mark.parametrize("table", ["undo_journal", "operations"])
def test_a_deleted_journal_row_is_detected(journal, table):
    conn = raw(journal / "journal.sqlite")
    sql = f"DELETE FROM {table} WHERE id = (SELECT min(id) FROM {table})"  # noqa: S608 - fixed names
    conn.execute(sql)  # the test's own table names
    conn.close()
    assert any("removed" in p and table in p for p in verify_journal(journal).problems)


def test_remote_changes_rows_are_committed(tmp_path):
    folder = tmp_path / "undo"
    with UndoJournal(folder, trash=lambda p: p.unlink()) as j:
        j.remote("t9", service="gcal", operation="create", resource="e1", summary="an event",
                 prior_state=None, call=lambda: {"resource": "e1", "etag": "1"})  # fmt: skip
    assert verify_journal(folder).ok
    conn = raw(folder / "journal.sqlite")
    conn.execute("UPDATE remote_changes SET service = 'other'")
    conn.close()
    assert any("remote_changes" in p for p in verify_journal(folder).problems)


# ------------------------------------------------------------------ forgetting still works
def test_forget_leaves_a_tombstone_that_keeps_the_chain_whole(traces, tmp_path):
    from vesper.safety import retention

    path, ids, child = traces
    retention.forget(path, ids[1], tmp_path / "backups", tmp_path / "runs", [],
                     trash=lambda p: None)  # fmt: skip
    report = verify_traces(path)
    assert report.ok, report.problems
    assert report.tombstones == 2  # the request and its child
    conn = raw(path)
    left = conn.execute(
        "SELECT count(*) FROM ledger WHERE ref IN (?, ?)"
        " OR (kind = 'row' AND salt IS NULL AND ref IS NOT NULL)",
        (ids[1], child),
    ).fetchone()[0]
    conn.close()
    assert left == 0  # neither the id nor a salt survives: the commitment says nothing


def test_purge_leaves_tombstones_too(traces, tmp_path):
    from vesper.safety import retention

    path, ids, _ = traces
    retention.purge(path, tmp_path / "backups", tmp_path / "runs", before=10**12,
                    trash=lambda p: None)  # fmt: skip
    report = verify_traces(path)
    assert report.ok and report.live == 0 and report.tombstones == 4


def test_forgetting_journal_rows_keeps_the_journal_chain_whole(journal):
    with UndoJournal(journal, trash=lambda p: p.unlink()) as j:
        assert j.forget("t1") >= 1
    report = verify_journal(journal)
    assert report.ok, report.problems and report.tombstones >= 2


# ------------------------------------------------------------------ signing and receipts
@pytest.fixture
def signing(monkeypatch):
    """A signing key in the (in-memory) vault, as `vesper ledger key new` makes."""
    public = ledger.new_key(ledger.vault_factory())
    ledger.forget_signer()
    return public


def test_the_head_is_signed_and_a_rewritten_chain_is_caught(traces, signing, tmp_path):
    path, ids, _ = traces
    with TraceWriter(path) as writer:
        writer.submit(record("fourth"))
        writer.flush()
    assert verify_traces(path).signed is True
    conn = raw(path)  # a tamperer rewrites a row and recomputes the whole chain, without the key
    conn.execute("DROP TRIGGER traces_append_only")
    conn.execute("DROP TRIGGER ledger_append_only")
    conn.execute("UPDATE traces SET raw_text = 'forged' WHERE id = ?", (ids[0],))
    rechain_without_key(conn, ledger.TRACES)
    conn.close()
    report = verify_traces(path)
    assert not report.ok and any("signature" in p for p in report.problems)


def test_a_receipt_verifies_on_a_second_machine_with_only_its_file(traces, signing, tmp_path):
    path, ids, _ = traces
    with TraceWriter(path) as writer:
        writer.submit(record("sign me"))
        writer.flush()
    receipt = ledger.export_receipt(path, None, ids[1], lines=["what ran: first"],
                                    destination=tmp_path / "r.json")  # fmt: skip
    body = json.loads(receipt.read_text())
    assert body["fingerprint"] == ledger.fingerprint(signing)
    assert "first" in json.dumps(body["lines"])  # only what --receipt shows
    # A second machine: a fresh interpreter with no vesper home, no database, no vault.
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    bare = {"SYSTEMROOT": os.environ.get("SYSTEMROOT", "")}  # no VESPER_HOME, vault or store
    check = subprocess.run([sys.executable, "-m", "vesper.safety.receipts", str(receipt),
                            "--fingerprint", body["fingerprint"]], cwd=elsewhere,
                           capture_output=True, text=True, env=bare)  # fmt: skip
    assert check.returncode == 0, check.stderr
    body["lines"][0] = "what ran: something else"
    (tmp_path / "forged.json").write_text(json.dumps(body))
    forged = subprocess.run([sys.executable, "-m", "vesper.safety.receipts",
                             str(tmp_path / "forged.json")], cwd=elsewhere,
                            capture_output=True, text=True, env=bare)  # fmt: skip
    assert forged.returncode != 0


def test_no_receipt_without_a_signing_key(traces, tmp_path):
    path, ids, _ = traces
    with pytest.raises(ledger.LedgerError, match="key"):
        ledger.export_receipt(path, None, ids[0], lines=[], destination=tmp_path / "r.json")


def test_the_signing_key_never_appears_in_a_receipt_or_the_store(traces, signing, tmp_path):
    path, ids, _ = traces
    with TraceWriter(path) as writer:
        writer.submit(record("x"))
        writer.flush()
    secret = ledger.vault_factory().require([ledger.KEY_NAME])[ledger.KEY_NAME].reveal()
    receipt = ledger.export_receipt(path, None, ids[0], lines=[], destination=tmp_path / "r.json")
    assert secret not in receipt.read_text()
    assert secret.encode() not in path.read_bytes()


# ------------------------------------------------------------------ an older store
def test_a_store_from_before_the_ledger_is_sealed_once(tmp_path):
    """Rows written before the ledger existed (schema 10) are committed as sealed, then verify."""
    from vesper.memory import schema

    path = tmp_path / "old.sqlite"
    conn = raw(path)
    for statements in schema.MIGRATIONS[:10]:
        for statement in statements:
            conn.execute(statement)
    conn.execute("PRAGMA user_version = 10")
    conn.execute("INSERT INTO traces (id, ts, entry_point, raw_text) VALUES ('a1', 1, 'cli', 'x')")
    conn.close()
    with TraceWriter(path) as writer:
        writer.submit(record("new"))
        writer.flush()
    report = verify_traces(path)
    assert report.ok, report.problems
    assert report.sealed == 1 and report.live == 2


def test_an_emptied_ledger_is_never_sealed_again(traces):
    """Deleting the whole ledger must not make vesper bless the rows again."""
    path, _, _ = traces
    conn = raw(path)
    conn.execute("DROP TRIGGER ledger_no_delete")
    conn.execute("DELETE FROM ledger")
    conn.close()
    with TraceWriter(path) as writer:
        writer.submit(record("after"))
        writer.flush()
    assert sum("not in the ledger" in p for p in verify_traces(path).problems) == 4


def rechain_without_key(conn, chain):
    """What a tamperer without the key can do: commit the rows as they are now with the salts
    the ledger holds, and recompute every link. Only the head's signature can tell."""
    previous = ledger.GENESIS
    rows = conn.execute("SELECT seq, kind, tbl, ref, salt, commitment, covers, at FROM ledger "
                        "ORDER BY seq").fetchall()  # fmt: skip
    for seq, kind, table, ref, salt, committed, covers, at in rows:
        if salt is not None:
            found = ledger._row(conn, chain, table, ref)
            committed = ledger.commitment(table, bytes(salt), ledger.canonical(*found))
        linked = ledger.link(previous, seq, kind, table, bytes(committed), at, covers)
        conn.execute("UPDATE ledger SET commitment = ?, link = ? WHERE seq = ?",
                     (committed, linked, seq))  # fmt: skip
        previous = linked
    conn.execute("UPDATE ledger_head SET seq = ?, link = ? WHERE chain = ?",
                 (rows[-1][0], previous, chain.name))  # fmt: skip


# ------------------------------------------------------------------ the commands
@pytest.fixture
def home(tmp_path, monkeypatch):
    """A scratch VESPER_HOME with a store and a journal, written by vesper's own writers."""
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    from vesper.memory.traces import default_db_path

    first = record("convert report.pdf to word")
    with TraceWriter(default_db_path()) as writer:
        writer.submit(first)
        writer.flush()
    with UndoJournal(tmp_path / "data" / "undo", trash=lambda p: p.unlink()) as journal:
        journal.create_file(first.id, tmp_path / "made.txt", lambda h: h.write(b"x"))
    return tmp_path, first.id


def test_vesper_ledger_verify_says_both_records_are_whole(home, capsys):
    from vesper.cli.main import main

    assert main(["ledger", "verify"]) == 0
    out = capsys.readouterr().out
    assert "traces" in out and "journal" in out and "whole" in out


def test_vesper_ledger_verify_fails_on_a_tampered_record(home, capsys):
    from vesper.cli.main import main
    from vesper.memory.traces import default_db_path

    _, trace_id = home
    conn = raw(default_db_path())
    conn.execute("DELETE FROM traces WHERE id = ?", (trace_id,))
    conn.close()
    assert main(["ledger", "verify"]) == 3
    assert "removed" in capsys.readouterr().out


def test_a_new_key_signs_both_heads_at_once(home, capsys):
    from vesper.cli.main import main

    assert main(["ledger", "key", "new"]) == 0
    printed = capsys.readouterr().out
    assert ledger.fingerprint(ledger.public_key()) in printed
    assert main(["ledger", "verify"]) == 0
    assert "signed" in capsys.readouterr().out
    assert main(["ledger", "key", "new"]) == 2  # never replaced without --replace


def test_trace_receipt_export_writes_a_signed_receipt_through_the_journal(home, capsys):
    from vesper.cli.main import main

    folder, trace_id = home
    assert main(["ledger", "key", "new"]) == 0
    target = folder / "receipt.json"
    assert main(["trace", trace_id[:8], "--receipt", "--no-text", "--export", str(target)]) == 0
    body = json.loads(target.read_text(encoding="utf-8"))
    assert "convert report.pdf" not in json.dumps(body)  # --no-text holds: only what it showed
    assert {r["table"] for r in body["rows"]} >= {"traces", "undo_journal"}
    assert main(["ledger", "check-receipt", str(target)]) == 0
    assert main(["trace", trace_id[:8], "--receipt", "--export", str(target)]) == 2  # never over


# ------------------------------------------------------------------ how an attacker would try
def test_a_row_planted_behind_vesper_s_back_is_never_blessed_by_its_later_writes(traces):
    """The queue of written ids is read only past the writer's own mark, inside its own lock:
    a row an outsider added stays a finding however many writes follow."""
    path, _, _ = traces
    conn = raw(path)
    conn.execute(
        "INSERT INTO traces (id, ts, entry_point, raw_text) VALUES ('planted', 1, 'cli', 'x')"
    )
    conn.close()
    with TraceWriter(path) as writer:
        for n in range(3):
            writer.submit(record(f"later {n}"))
        writer.flush()
    problems = verify_traces(path).problems
    assert [p for p in problems if "planted"[:8] in p] and len(problems) == 1


def test_a_rolled_back_record_is_caught_against_a_receipt_someone_holds(traces, signing, tmp_path):
    """Keep an old signed head, delete everything after it, put the old head back: the store
    alone cannot tell (the stated limit), a receipt made in between can."""
    path, ids, _ = traces
    with TraceWriter(path) as writer:  # the head the tamperer keeps is a signed one
        writer.submit(record("signed before"))
        writer.flush()
    conn = raw(path)
    old_head = conn.execute("SELECT chain, seq, link, key_id, signature, at FROM ledger_head"
                            ).fetchone()  # fmt: skip
    keep = conn.execute("SELECT max(seq) FROM ledger").fetchone()[0]
    conn.close()
    later = record("the request to hide")
    with TraceWriter(path) as writer:
        writer.submit(later)
        writer.flush()
    receipt = ledger.export_receipt(path, None, later.id, lines=["what ran"],
                                    destination=tmp_path / "r.json")  # fmt: skip
    conn = raw(path)  # the rollback
    conn.execute("DROP TRIGGER ledger_no_delete")
    conn.execute("DELETE FROM traces WHERE id = ?", (later.id,))
    conn.execute("DELETE FROM ledger WHERE seq > ?", (keep,))
    conn.execute("DELETE FROM ledger_dirty")
    conn.execute("DELETE FROM ledger_head")
    conn.execute("INSERT INTO ledger_head VALUES (?, ?, ?, ?, ?, ?)", tuple(old_head))
    conn.close()
    assert verify_traces(path).ok  # the limit: on its own the store looks whole
    with TraceStore(path) as store:
        found = ledger.against_receipt(store._conn(), ledger.TRACES,
                                       json.loads(receipt.read_text()))  # fmt: skip
    assert found and "rolled back" in found[0]


def test_forget_keeps_a_snapshot_s_chain_whole_too(traces, tmp_path):
    from vesper.memory import encryption
    from vesper.safety import retention

    path, ids, _ = traces
    backups = tmp_path / "backups"
    snap = encryption.snapshot(path, backups, "before")
    retention.forget(path, ids[0], backups, tmp_path / "runs", [], trash=lambda p: None)
    assert verify_traces(snap).ok and verify_traces(snap).tombstones == 1


def test_on_this_machine_a_receipt_signed_by_another_key_is_refused(home, capsys):
    """check-receipt compares with this machine's own key when one exists, without being told."""
    from vesper.cli.main import main

    folder, trace_id = home
    assert main(["ledger", "key", "new"]) == 0
    target = folder / "receipt.json"
    assert main(["trace", trace_id[:8], "--receipt", "--export", str(target)]) == 0
    assert main(["ledger", "key", "new", "--replace"]) == 0  # this machine's key is another now
    capsys.readouterr()
    assert main(["ledger", "check-receipt", str(target)]) != 0
    assert "different key" in capsys.readouterr().out


def test_a_queued_name_outside_the_chain_is_never_read(traces):
    """settle reads only the chain's own tables, whatever the queue says."""
    from vesper.memory import sqlite as db

    path, _, _ = traces
    conn = db.connect(path)
    conn.isolation_level = None
    with db.transaction(conn):
        mark = ledger.marker(conn)
        conn.execute("INSERT INTO ledger_dirty (tbl, ref, op) VALUES ('sqlite_master', '1', 'w')")
        before = ledger._last(conn)[0]
        ledger.settle(conn, ledger.TRACES, mark)
        assert ledger._last(conn)[0] == before
    conn.close()
