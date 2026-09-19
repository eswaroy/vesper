"""``vesper store``: encryption refuses without an exported key, and the key is guarded.

VESPER_HOME is a temporary folder, the vault is in memory and the Recycle Bin is a list:
nothing here touches the real store, Credential Manager or the bin.
"""

import pytest

from fakes import FakeEmbedder, InMemoryBackend
from vesper.cli import main as cli_main
from vesper.cli import secrets as secrets_cli
from vesper.memory import sqlite as db
from vesper.memory.traces import TraceRecord, TraceWriter
from vesper.safety.secrets import SecretsVault


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    vault = SecretsVault(InMemoryBackend(), service="vesper-test")
    monkeypatch.setattr(secrets_cli, "vault_factory", lambda: vault)
    binned: list[str] = []
    monkeypatch.setattr("send2trash.send2trash", binned.append)
    store = tmp_path / "data" / "traces.sqlite"
    store.parent.mkdir(parents=True)
    with TraceWriter(store, embedder=FakeEmbedder()) as writer:
        writer.submit(TraceRecord(entry_point="cli", raw_text="a private matter"))
        writer.flush()
    return tmp_path, vault, binned


def typed(monkeypatch, *answers):
    replies = iter(answers)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("getpass.getpass", lambda prompt="": next(replies))


def test_encryption_is_refused_until_the_key_is_exported(home, capsys):
    tmp_path, vault, _ = home
    assert cli_main.main(["store", "encrypt", "--yes"]) == 1
    assert "no VERIFIED recovery export" in capsys.readouterr().out
    assert cli_main.main(["store", "key", "new"]) == 0
    assert cli_main.main(["store", "encrypt", "--yes"]) == 1  # a key, but no export yet
    assert not db.is_encrypted(tmp_path / "data" / "traces.sqlite")


def ready(tmp_path, monkeypatch):
    """Key created, exported, and the export verified: what encrypt requires."""
    cli_main.main(["store", "key", "new"])
    typed(monkeypatch, "correct horse battery", "correct horse battery", "correct horse battery")
    recovery = tmp_path / "usb" / "vesper.recovery"
    recovery.parent.mkdir(exist_ok=True)
    assert cli_main.main(["store", "key", "export", "--to", str(recovery)]) == 0
    assert cli_main.main(["store", "key", "verify", "--from", str(recovery)]) == 0
    return recovery


def test_an_export_that_was_never_verified_is_not_enough(home, monkeypatch, capsys):
    tmp_path, _, _ = home
    cli_main.main(["store", "key", "new"])
    typed(monkeypatch, "correct horse battery", "correct horse battery")
    cli_main.main(["store", "key", "export", "--to", str(tmp_path / "k.recovery")])
    assert cli_main.main(["store", "encrypt", "--yes"]) == 1
    assert "untested backup is not a backup" in capsys.readouterr().out
    assert not db.is_encrypted(tmp_path / "data" / "traces.sqlite")


def test_verify_rejects_a_file_holding_another_key(home, monkeypatch, capsys):
    tmp_path, vault, _ = home
    recovery = ready(tmp_path, monkeypatch)
    vault.set(db.KEY_NAME, "cd" * 32)  # the stored key changed since the export
    typed(monkeypatch, "correct horse battery")
    assert cli_main.main(["store", "key", "verify", "--from", str(recovery)]) == 1
    assert "would not restore" in capsys.readouterr().out


def test_new_export_encrypt_then_status(home, monkeypatch, capsys):
    tmp_path, vault, binned = home
    ready(tmp_path, monkeypatch)
    assert cli_main.main(["store", "encrypt", "--yes"]) == 0
    out = capsys.readouterr().out
    assert "identical" in out and "Recycle Bin" in out
    store = tmp_path / "data" / "traces.sqlite"
    assert db.is_encrypted(store) and binned  # the plaintext original went to the bin
    assert cli_main.main(["store", "status"]) == 0
    status = capsys.readouterr().out
    assert "encrypted  yes" in status and "PLAINTEXT" in status  # the pre-migration snapshot
    assert "verified   20" in status and "encrypted  at 20" in status
    assert vault.require([db.KEY_NAME])[db.KEY_NAME].reveal() not in status


def test_the_store_key_cannot_be_deleted_while_the_store_needs_it(home, monkeypatch, capsys):
    tmp_path, vault, _ = home
    ready(tmp_path, monkeypatch)
    cli_main.main(["store", "encrypt", "--yes"])
    assert cli_main.main(["secrets", "rm", db.KEY_NAME, "--yes"]) == 1
    assert "never removed from here" in capsys.readouterr().err
    assert vault.has(db.KEY_NAME)


def test_a_passphrase_is_never_an_argument(home, monkeypatch, capsys):
    tmp_path, _, _ = home
    cli_main.main(["store", "key", "new"])
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert cli_main.main(["store", "key", "export", "--to", str(tmp_path / "k")]) == 2
    assert "typed at a terminal" in capsys.readouterr().out


# ------------------------------------------------------------------ purge and forget
def test_purge_dry_run_changes_nothing(home, capsys):
    tmp_path, _, binned = home
    store = tmp_path / "data" / "traces.sqlite"
    before = store.read_bytes()
    assert cli_main.main(["purge", "--dry-run"]) == 0
    assert "Nothing to purge" in capsys.readouterr().out
    assert store.read_bytes() == before and binned == []


def test_forget_asks_and_needs_a_terminal_or_yes(home, monkeypatch, capsys):
    tmp_path, _, _ = home
    from vesper.memory.traces import TraceStore

    with TraceStore(tmp_path / "data" / "traces.sqlite") as store:
        trace_id = store._conn().execute("SELECT id FROM traces").fetchone()[0]
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert cli_main.main(["forget", "--trace", trace_id[:8]]) == 2
    assert "no terminal" in capsys.readouterr().out
    assert cli_main.main(["forget", "--trace", trace_id[:8], "--yes"]) == 0
    out = capsys.readouterr().out
    assert "Forgotten: 1 row(s)" in out and "Recycle Bin" in out
    with TraceStore(tmp_path / "data" / "traces.sqlite") as store:
        assert store.get(trace_id) is None
    assert list((tmp_path / "data" / "backups").glob("traces-*-before-forget.sqlite"))


def test_forget_refuses_a_bad_prefix(home, capsys):
    assert cli_main.main(["forget", "--trace", "zz", "--yes"]) == 2
    assert "Nothing was forgotten" in capsys.readouterr().out


# ------------------------------------------------------------------ cleanup-plaintext
def encrypted_days_ago(tmp_path, days):
    import json
    from datetime import UTC, datetime, timedelta

    marker = tmp_path / "data" / "store-key.json"
    data = json.loads(marker.read_text())
    data["encrypted_at"]["at"] = (datetime.now(UTC) - timedelta(days=days)).isoformat()
    marker.write_text(json.dumps(data))


def test_cleanup_waits_for_seven_days_of_use(home, monkeypatch, capsys):
    tmp_path, _, _ = home
    recovery = ready(tmp_path, monkeypatch)
    cli_main.main(["store", "encrypt", "--yes"])
    assert cli_main.main(["store", "cleanup-plaintext", "--from", str(recovery), "--yes"]) == 1
    assert "7 days of real use" in capsys.readouterr().out
    assert any(not db.is_encrypted(p) for p in (tmp_path / "data" / "backups").glob("*.sqlite"))


def test_cleanup_removes_only_plaintext_after_proving_the_key(home, monkeypatch, capsys):
    tmp_path, _, binned = home
    recovery = ready(tmp_path, monkeypatch)
    cli_main.main(["store", "encrypt", "--yes"])
    cli_main.main(["store", "snapshot"])  # an encrypted snapshot, which must stay
    encrypted_days_ago(tmp_path, 8)
    binned.clear()
    typed(monkeypatch, "correct horse battery")
    assert cli_main.main(["store", "cleanup-plaintext", "--from", str(recovery), "--yes"]) == 0
    out = capsys.readouterr().out
    assert "Empty the Recycle Bin yourself" in out and "SSD" in out and "BitLocker" in out
    assert len(binned) == 1 and "before-encryption" in binned[0]
    kept = [p for p in (tmp_path / "data" / "backups").glob("*.sqlite") if str(p) not in binned]
    assert kept and all(db.is_encrypted(p) for p in kept)  # the fake bin moves nothing


def test_cleanup_refuses_when_the_recovery_file_fails(home, monkeypatch, capsys):
    tmp_path, _, binned = home
    recovery = ready(tmp_path, monkeypatch)
    cli_main.main(["store", "encrypt", "--yes"])
    encrypted_days_ago(tmp_path, 8)
    binned.clear()
    typed(monkeypatch, "wrong passphrase here")
    assert cli_main.main(["store", "cleanup-plaintext", "--from", str(recovery), "--yes"]) == 1
    assert "does not restore the key" in capsys.readouterr().out and binned == []
