"""The encrypted trace store: migration proven row for row, snapshots, key recovery.

Temporary databases only. The vault is ``fakes.InMemoryBackend`` and the Recycle Bin is
an injected list: nothing here touches Credential Manager, the real store or the bin.
"""

import pytest

from fakes import FakeEmbedder, InMemoryBackend
from vesper.memory import encryption
from vesper.memory import sqlite as db
from vesper.memory.encryption import EncryptionError, encrypt_store, export_key, import_key
from vesper.memory.traces import TraceRecord, TraceStore, TraceWriter
from vesper.safety.secrets import SecretsVault

KEY = "ab" * 32


@pytest.fixture
def vault():
    return SecretsVault(InMemoryBackend(), service="vesper-test")


def populate(path, count=5, key=None):
    embedder = FakeEmbedder()
    records = []
    with TraceWriter(path, embedder=embedder, key=key) as writer:
        for number in range(count):
            record = TraceRecord(
                entry_point="cli",
                raw_text=f"request number {number} about ünïcode and pathlib",
                sensitivity="HIGH" if number % 2 else "NORMAL",
                sensitivity_detail={"level": "NORMAL", "kinds": []},
            )
            writer.submit(record, vector=embedder.embed([record.raw_text])[0], vector_model="fake")
            records.append(record)
        writer.flush()
    return records


# ------------------------------------------------------------------ the driver
def test_a_keyed_store_is_encrypted_on_disk_and_refuses_another_key(tmp_path):
    path = tmp_path / "traces.sqlite"
    populate(path, key=KEY)
    assert db.is_encrypted(path)
    assert b"pathlib" not in path.read_bytes()
    with pytest.raises(db.StoreLockedError, match="does not open it"):
        db.connect(path, "cd" * 32)
    with TraceStore(path, key=KEY) as store:
        assert store.pending_embedding_count() == 0


def test_an_encrypted_store_without_its_key_says_how_to_restore_it(tmp_path, monkeypatch):
    path = tmp_path / "traces.sqlite"
    populate(path, key=KEY)

    def missing():
        raise db.StoreLockedError("restore it from your key export")

    monkeypatch.setattr(db, "stored_key", missing)  # never the real Credential Manager
    with pytest.raises(db.StoreLockedError, match="key export"):
        db.connect(path)


def test_a_key_must_be_64_hex_characters(tmp_path):
    with pytest.raises(db.StoreLockedError, match="64 hexadecimal"):
        db.connect(tmp_path / "x.sqlite", "not-a-key")


# ------------------------------------------------------------------ migration
def test_encryption_keeps_every_row_and_vector_then_bins_the_plaintext(tmp_path, vault):
    path = tmp_path / "traces.sqlite"
    records = populate(path)
    with TraceStore(path) as store:
        before = {r.id: store.get(r.id)["raw_text"] for r in records}
        nearest_before = store.nearest(FakeEmbedder().embed([records[2].raw_text])[0], k=1)
    binned: list[str] = []

    report = encrypt_store(path, vault, tmp_path / "backups", trash=binned.append)

    assert db.is_encrypted(path)
    # traces, embeddings, vectors, then S1's ledger: one entry a row, and its head; then C1's
    # prompts and what they quote (none here: test_a_prompt_survives_encryption)
    assert [check.rows for check in report.tables] == [5, 5, 5, 5, 1, 0, 0]
    assert binned == [str(tmp_path / "traces.sqlite.plaintext")]
    assert not db.is_encrypted(report.snapshot)  # the pre-migration snapshot, as it was
    key = vault.require([db.KEY_NAME])[db.KEY_NAME]
    with TraceStore(path, key=key) as store:
        assert {r.id: store.get(r.id)["raw_text"] for r in records} == before
        vector = FakeEmbedder().embed([records[2].raw_text])[0]
        assert store.nearest(vector, k=1) == nearest_before
    with TraceWriter(path, key=key) as writer:  # and it keeps working as a store
        writer.submit(TraceRecord(entry_point="cli", raw_text="after encryption"))
        writer.flush()
    with TraceStore(path, key=key) as store:  # S1: the ledger came across whole and goes on
        from vesper.safety import ledger

        report = ledger.verify(store._conn(), ledger.TRACES)
        assert report.ok, report.problems
        assert report.live == 6


def test_a_copy_that_differs_is_never_swapped_in(tmp_path, vault, monkeypatch):
    path = tmp_path / "traces.sqlite"
    populate(path)
    original = path.read_bytes()
    real_copy = encryption._copy_encrypted

    def lossy(source, target, key, version):
        real_copy(source, target, key, version)
        with db.connect(target, key) as conn:
            conn.execute("DELETE FROM traces WHERE rowid = 1")  # one row lost in the copy

    monkeypatch.setattr(encryption, "_copy_encrypted", lossy)
    binned: list[str] = []
    with pytest.raises(EncryptionError, match="differs in traces"):
        encrypt_store(path, vault, tmp_path / "backups", trash=binned.append)
    assert path.read_bytes() == original and not db.is_encrypted(path)
    assert binned == [str(tmp_path / "traces.sqlite.encrypting")]  # only the bad copy


def test_a_store_with_an_unknown_table_is_refused(tmp_path, vault):
    path = tmp_path / "traces.sqlite"
    populate(path)
    with db.connect(path) as conn:
        conn.execute("CREATE TABLE something_else (x)")
    with pytest.raises(EncryptionError, match="something_else"):
        encrypt_store(path, vault, tmp_path / "backups", trash=lambda _: None)
    assert not db.is_encrypted(path)


def test_an_encrypted_store_is_not_encrypted_twice(tmp_path, vault):
    path = tmp_path / "traces.sqlite"
    populate(path, key=KEY)
    with pytest.raises(EncryptionError, match="already encrypted"):
        encrypt_store(path, vault, tmp_path / "backups", trash=lambda _: None)


def test_the_key_is_stored_before_any_encrypted_file_exists(tmp_path, vault, monkeypatch):
    path = tmp_path / "traces.sqlite"
    populate(path)

    def fail(*args):
        raise RuntimeError("stopped mid-way")

    monkeypatch.setattr(encryption, "_copy_encrypted", fail)
    with pytest.raises(RuntimeError):
        encrypt_store(path, vault, tmp_path / "backups", trash=lambda _: None)
    assert vault.has(db.KEY_NAME)


# ------------------------------------------------------------------ snapshots
def test_a_snapshot_of_an_encrypted_store_is_encrypted_with_the_same_key(tmp_path):
    path = tmp_path / "traces.sqlite"
    records = populate(path, key=KEY)
    copy = encryption.snapshot(path, tmp_path / "backups", "test", key=KEY)
    assert db.is_encrypted(copy)
    with TraceStore(copy, key=KEY) as store:
        assert store.get(records[0].id)["raw_text"] == records[0].raw_text


# ------------------------------------------------------------------ recovery
def test_the_key_survives_export_and_import_and_never_appears_in_the_file(tmp_path, vault):
    vault.set(db.KEY_NAME, KEY)
    recovery = tmp_path / "usb" / "vesper-key.recovery"
    recovery.parent.mkdir()
    fingerprint = export_key(vault, recovery, "correct horse battery")
    assert KEY.encode() not in recovery.read_bytes()

    fresh = SecretsVault(InMemoryBackend(), service="vesper-test")  # a new machine
    assert import_key(fresh, recovery, "correct horse battery") == fingerprint
    assert fresh.require([db.KEY_NAME])[db.KEY_NAME].reveal() == KEY


def test_recovery_refuses_a_wrong_passphrase_a_short_one_and_overwriting(tmp_path, vault):
    vault.set(db.KEY_NAME, KEY)
    recovery = tmp_path / "key.recovery"
    with pytest.raises(EncryptionError, match="at least 12"):
        export_key(vault, recovery, "short")
    export_key(vault, recovery, "correct horse battery")
    with pytest.raises(EncryptionError, match="never overwritten"):
        export_key(vault, recovery, "correct horse battery")
    with pytest.raises(EncryptionError, match="does not open"):
        import_key(vault, recovery, "wrong passphrase!!")


def test_import_never_replaces_a_different_key_silently(tmp_path, vault):
    vault.set(db.KEY_NAME, KEY)
    recovery = tmp_path / "key.recovery"
    export_key(vault, recovery, "correct horse battery")
    other = SecretsVault(InMemoryBackend(), service="vesper-test")
    other.set(db.KEY_NAME, "cd" * 32)
    with pytest.raises(EncryptionError, match="different"):
        import_key(other, recovery, "correct horse battery")
    import_key(other, recovery, "correct horse battery", replace=True)
    assert other.require([db.KEY_NAME])[db.KEY_NAME].reveal() == KEY


def test_the_recovery_file_uses_scrypt_with_a_random_salt(tmp_path, vault):
    import json

    vault.set(db.KEY_NAME, KEY)
    first, second = tmp_path / "a.recovery", tmp_path / "b.recovery"
    export_key(vault, first, "correct horse battery")
    export_key(vault, second, "correct horse battery")
    a, b = (json.loads(p.read_text()) for p in (first, second))
    assert a["kdf"]["name"] == "scrypt" and a["kdf"]["n"] == 2**17
    assert (a["kdf"]["r"], a["kdf"]["p"]) == (8, 1)
    assert a["cipher"]["name"] == "AES-256-GCM"
    assert a["kdf"]["salt"] != b["kdf"]["salt"] and a["ciphertext"] != b["ciphertext"]


def test_a_weakened_or_altered_file_fails_authentication(tmp_path, vault):
    import json

    vault.set(db.KEY_NAME, KEY)
    recovery = tmp_path / "k.recovery"
    export_key(vault, recovery, "correct horse battery")
    document = json.loads(recovery.read_text())
    document["kdf"]["n"] = 2**10  # an attacker lowering the cost
    recovery.write_text(json.dumps(document))
    with pytest.raises(EncryptionError, match="altered"):
        import_key(vault, recovery, "correct horse battery")


def test_verify_confirms_the_file_restores_this_key_and_nothing_else(tmp_path, vault):
    vault.set(db.KEY_NAME, KEY)
    recovery = tmp_path / "k.recovery"
    fingerprint = export_key(vault, recovery, "correct horse battery")
    assert encryption.verify_export(vault, recovery, "correct horse battery") == fingerprint
    other = SecretsVault(InMemoryBackend(), service="vesper-test")
    other.set(db.KEY_NAME, "cd" * 32)
    with pytest.raises(EncryptionError, match="would not restore"):
        encryption.verify_export(other, recovery, "correct horse battery")
    with pytest.raises(EncryptionError, match="does not open"):
        encryption.verify_export(vault, recovery, "wrong passphrase!!")


def test_a_swap_blocked_by_another_program_is_undone_and_explained(tmp_path, vault, monkeypatch):
    path = tmp_path / "traces.sqlite"
    populate(path)
    original = path.read_bytes()
    real_rename = type(path).rename

    def blocked(self, target):
        if str(self).endswith(".encrypting"):  # the new store cannot take the old one's place
            raise PermissionError("the file is in use")
        return real_rename(self, target)

    monkeypatch.setattr(type(path), "rename", blocked)
    binned: list[str] = []
    with pytest.raises(EncryptionError, match="open in another program"):
        encrypt_store(path, vault, tmp_path / "backups", trash=binned.append)
    assert path.read_bytes() == original and not db.is_encrypted(path)
    assert not (tmp_path / "traces.sqlite.plaintext").exists()
    assert binned == [str(tmp_path / "traces.sqlite.encrypting")]


def test_a_prompt_and_what_it_quotes_survive_encryption(tmp_path, vault):
    """C1: fails if the encrypted copy drops trace_prompts, or forget stops reaching it there."""
    path = tmp_path / "traces.sqlite"
    earlier = TraceRecord(entry_point="ui", raw_text="first")
    later = TraceRecord(entry_point="ui", raw_text="second",
                        prompt=({"role": "user", "content": "first, then second"},),
                        prompt_cites=(earlier.id,))  # fmt: skip
    with TraceWriter(path) as writer:
        for record in (earlier, later):
            writer.submit(record)
        writer.flush()
    report = encrypt_store(path, vault, tmp_path / "backups", trash=lambda _: None)
    assert [check.rows for check in report.tables][-2:] == [1, 1]
    key = vault.require([db.KEY_NAME])[db.KEY_NAME]
    with TraceStore(path, key=key) as store:
        found = store._conn().execute("SELECT messages FROM trace_prompts").fetchall()
        assert len(found) == 1 and "first, then second" in found[0][0]
        store.forget(earlier.id)
        assert store._conn().execute("SELECT count(*) FROM trace_prompts").fetchone()[0] == 0
