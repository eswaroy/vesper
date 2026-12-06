"""G1 of the top-tier plan: encrypted snapshots off the machine, and a drill that restores them.

Every test works in scratch folders only, with a made-up key: never the owner's stores, vault or
Drive. Each test names the production change that would make it fail."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from vesper.memory import backup
from vesper.memory import sqlite as db
from vesper.memory.traces import TraceRecord, TraceWriter

KEY = "ab" * 32  # a made-up 256-bit key in hex (tests only)


@pytest.fixture
def home(tmp_path: Path) -> Path:
    """A scratch vesper home: an encrypted trace store, an encrypted second store, a plaintext
    third, and a folder (backups/) that is never a store to back up."""
    data = tmp_path / "home" / "data"
    data.mkdir(parents=True)
    with TraceWriter(data / "traces.sqlite", key=KEY) as writer:
        for number in range(5):
            writer.submit(TraceRecord(entry_point="cli", raw_text=f"request {number}"))
        writer.flush()
    (data / "memory").mkdir()
    facts = db.connect(data / "memory" / "facts.sqlite", KEY)
    facts.execute("CREATE TABLE facts (id INTEGER PRIMARY KEY, text TEXT)")
    facts.execute("INSERT INTO facts (text) VALUES ('likes tea')")
    facts.close()
    plain = db._driver.connect(str(data / "jobs.sqlite"))
    plain.execute("CREATE TABLE jobs (id INTEGER PRIMARY KEY)")
    plain.close()
    (data / "backups").mkdir()
    snapshot = db._driver.connect(str(data / "backups" / "old.sqlite"))
    snapshot.execute("CREATE TABLE t (x)")
    snapshot.close()
    return tmp_path / "home"


@pytest.fixture
def drive(tmp_path: Path) -> Path:
    folder = tmp_path / "drive"  # stands in for the owner's synced Drive folder
    folder.mkdir()
    return folder


def _run(home: Path, drive: Path, **kw) -> backup.Report:
    return backup.run(home / "data", drive, KEY, home=home,
                      now=kw.pop("now", datetime(2026, 11, 28, 12, tzinfo=UTC)))  # fmt: skip


def test_only_encrypted_stores_leave_and_plaintext_ones_are_named(home, drive) -> None:
    """Fails if a plaintext store (readable by anyone) were copied off the machine."""
    report = _run(home, drive)
    assert report.ok and sorted(report.stores) == ["memory/facts.sqlite", "traces.sqlite"]
    assert report.skipped == [{"path": "jobs.sqlite", "why": "plaintext: never copied off the "
                                                             "machine"}]  # fmt: skip
    copied = report.folder
    assert not (copied / "jobs.sqlite").exists() and not (copied / "backups").exists()
    for store in report.stores:  # what reached the destination is still ciphertext
        assert db.is_encrypted(copied / store)


def test_the_manifest_holds_names_and_numbers_never_a_row(home, drive) -> None:
    report = _run(home, drive)
    text = (report.folder / backup.MANIFEST).read_text(encoding="utf-8")
    assert "likes tea" not in text and "request 0" not in text
    manifest = json.loads(text)
    traces = next(s for s in manifest["stores"] if s["path"] == "traces.sqlite")
    assert traces["tables"]["traces"]["rows"] == 5
    assert "key import" in manifest["key"]  # the key is never in a backup, and it says so


def test_the_drill_restores_and_checks_row_for_row(home, drive, tmp_path) -> None:
    _run(home, drive)
    found = backup.newest(drive)
    report = backup.drill(found, KEY, tmp_path / "scratch")
    assert report.ok, report.problems
    assert sorted(report.stores) == ["memory/facts.sqlite", "traces.sqlite"]


def test_the_drill_finds_a_changed_byte(home, drive, tmp_path) -> None:
    """Fails if a damaged copy (sync, disk) could pass the drill."""
    report = _run(home, drive)
    target = report.folder / "memory" / "facts.sqlite"
    data = bytearray(target.read_bytes())
    data[len(data) // 2] ^= 0xFF
    target.write_bytes(bytes(data))
    found = backup.drill(report.folder, KEY, tmp_path / "scratch")
    assert not found.ok and "facts.sqlite: its bytes differ" in found.problems[0]


def test_the_drill_says_when_the_key_does_not_open_a_store(home, drive, tmp_path) -> None:
    report = _run(home, drive)
    found = backup.drill(report.folder, "cd" * 32, tmp_path / "scratch")
    assert not found.ok and all("the key does not open it" in p for p in found.problems)


def test_a_backup_without_a_manifest_is_not_whole(drive, tmp_path) -> None:
    (drive / "vesper-20261128T120000Z").mkdir()
    assert backup.newest(drive) is None
    found = backup.drill(drive / "vesper-20261128T120000Z", KEY, tmp_path / "scratch")
    assert found.problems == ["no readable manifest: not a whole backup"]


@pytest.mark.parametrize("inside", ["data", ""])
def test_the_destination_is_never_inside_vespers_own_folder(home, inside) -> None:
    with pytest.raises(backup.BackupError, match="inside vesper's own folder"):
        backup.run(home / "data", home / inside if inside else home, KEY, home=home)


def test_a_relative_or_missing_destination_is_refused(home, tmp_path) -> None:
    with pytest.raises(backup.BackupError, match="absolute"):
        backup.run(home / "data", Path("relative"), KEY, home=home)
    with pytest.raises(backup.BackupError, match="does not exist"):
        backup.run(home / "data", tmp_path / "nowhere", KEY, home=home)


def test_a_backup_never_overwrites_one_already_there(home, drive) -> None:
    """Fails if a second backup in the same second could replace the first."""
    _run(home, drive)
    with pytest.raises(backup.BackupError):
        _run(home, drive)


def test_the_destination_is_kept_only_when_the_owner_sets_it(home, drive) -> None:
    data = home / "data"
    assert backup.destination(data) is None
    backup.set_destination(data, drive, home=home)
    assert backup.destination(data) == drive.resolve()


def test_runs_and_drills_are_recorded_by_count_only(home, drive, tmp_path) -> None:
    data = home / "data"
    report = _run(home, drive)
    backup.record(data, "run", report, "2026-11-28T12:00:00+05:30")
    lines = backup.history(data)
    assert lines == [{"format": 1, "at": "2026-11-28T12:00:00+05:30", "kind": "run",
                      "stores": 2, "skipped": 1, "problems": 0, "bytes": report.bytes}]  # fmt: skip


def test_the_trace_stores_ledger_is_verified_in_the_drill(home, drive, tmp_path, monkeypatch):
    """Fails if a restored trace store were accepted without S1's ledger check."""
    from vesper.safety import ledger

    seen = []
    real = ledger.verify
    monkeypatch.setattr(ledger, "verify", lambda conn, chain, **kw: seen.append(chain) or real(
        conn, chain, **kw))  # fmt: skip
    _run(home, drive)
    assert backup.drill(backup.newest(drive), KEY, tmp_path / "scratch").ok
    assert seen == [ledger.TRACES]


def test_an_encrypted_undo_journal_is_backed_up_and_its_ledger_drilled(home, drive, tmp_path,
                                                                      monkeypatch):  # fmt: skip
    """Fails if the journal, once encrypted, were left out, or restored without its own ledger
    (S1's second chain) checked."""
    from vesper.safety import ledger
    from vesper.safety.undo import UndoJournal

    with UndoJournal(home / "data" / "undo", key=KEY, trash=lambda p: None) as journal:
        journal.make_dir("t-1", tmp_path / "made")
    seen = []
    real = ledger.verify
    monkeypatch.setattr(ledger, "verify", lambda conn, chain, **kw: seen.append(chain) or real(
        conn, chain, **kw))  # fmt: skip
    report = _run(home, drive)
    assert "undo/journal.sqlite" in report.stores
    assert backup.drill(backup.newest(drive), KEY, tmp_path / "scratch").ok
    assert sorted(chain.name for chain in seen) == sorted([ledger.TRACES.name,
                                                          ledger.JOURNAL.name])  # fmt: skip


def test_the_drill_finds_tables_that_differ_from_their_manifest(home, drive, tmp_path) -> None:
    """Fails if the drill trusted a file's hash alone: a manifest whose table record does not
    describe its files (edited, or from another backup) is caught row for row."""
    report = _run(home, drive)
    path = report.folder / backup.MANIFEST
    manifest = json.loads(path.read_text(encoding="utf-8"))
    facts = next(s for s in manifest["stores"] if s["path"] == "memory/facts.sqlite")
    facts["tables"]["facts"]["rows"] = 2
    path.write_text(json.dumps(manifest), encoding="utf-8")
    found = backup.drill(report.folder, KEY, tmp_path / "scratch")
    assert (
        not found.ok and "facts.sqlite: tables differ from the manifest: facts" in found.problems[0]
    )


def test_the_commands_set_run_and_drill_in_a_scratch_home(home, drive, monkeypatch, capsys):
    """The owner's three steps, typed: where, run, drill (never the owner's vault or stores)."""
    from vesper.cli import backup as backup_cli
    from vesper.cli.main import main

    monkeypatch.setenv("VESPER_HOME", str(home))
    monkeypatch.setattr(backup_cli, "_key", lambda data: KEY)
    assert main(["backup", "run"]) == 2  # no destination yet: said, nothing copied
    assert main(["backup", "where", str(drive)]) == 0
    assert main(["backup", "run"]) == 0
    assert main(["backup", "drill"]) == 0
    out = capsys.readouterr().out
    assert "Copied 2 encrypted stores" in out and "not copied: jobs.sqlite" in out
    assert "Passed." in out and "recovery file" in out
    assert main(["backup"]) == 0
    assert "last drill" in capsys.readouterr().out
