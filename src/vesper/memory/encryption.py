"""Encrypting the trace store at rest, snapshots, and the key's recovery (Phase 2 step 7).

The whole store is encrypted with SQLCipher, not only its CRITICAL and HIGH rows: one
file means no query can forget a second store, and a routing bug cannot put a personal
row into plaintext. The key is random, 256-bit, in Credential Manager as
``trace_store_key``. **Lose it and the history is gone**: ``export_key`` writes it to a
recovery file of the owner's choosing, sealed under a passphrase they type (scrypt, then
AES-256-GCM); ``verify_export`` proves a file restores the key, and ``import_key`` restores
it. No command ever prints the key.

Migration (``encrypt_store``), in order, nothing destroyed before it is proven:

1. snapshot the plaintext store into ``data/backups/`` (SQLite's backup API);
2. build an encrypted store beside it with vesper's own schema and copy every row of
   every table explicitly (``sqlcipher_export`` would copy sqlite-vec's shadow tables as
   plain tables);
3. verify it row for row: counts and a digest of every row of ``traces``,
   ``trace_embeddings`` and ``trace_vec`` (the vectors' bytes), plus SQLCipher's own
   integrity check;
4. swap the files, open the result with the key and verify again;
5. only then send the plaintext original to the Recycle Bin.

A failure at any step leaves the plaintext store where it was.
"""

import hashlib
import json
import secrets
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vesper.memory import sqlite as db
from vesper.memory.schema import migrate

# Every table the store may hold. Anything else is refused rather than silently dropped.
_TABLES = (
    "traces",
    "trace_embeddings",
    "trace_vec",
    "ledger",
    "ledger_head",
    "trace_prompts",
    "trace_prompt_cites",
)  # the last two: C1, migration 12
_ORDER = {"traces": "id", "trace_embeddings": "trace_id", "trace_vec": "trace_id",
          "ledger": "seq", "ledger_head": "chain", "trace_prompts": "trace_id",
          "trace_prompt_cites": "trace_id, cited"}  # fmt: skip
_NOT_COPIED = ("ledger_dirty",)  # S1: a writer's queue, empty between writes
_VEC_SHADOWS = ("trace_vec_",)  # sqlite-vec's own tables: rebuilt, never copied
RECOVERY_VERSION = 2  # 1 was a SQLCipher file (PBKDF2): never used on real data
MIN_PASSPHRASE = 12


class EncryptionError(RuntimeError):
    """The migration stopped. The plaintext store is untouched."""


@dataclass(frozen=True, slots=True)
class TableCheck:
    table: str
    rows: int
    digest: str


@dataclass(frozen=True, slots=True)
class EncryptionReport:
    store: Path
    snapshot: Path
    tables: tuple[TableCheck, ...]
    trashed: Path


# ------------------------------------------------------------------ keys
def new_key() -> str:
    """A random 256-bit key as 64 hex characters, used raw (no key stretching)."""
    return secrets.token_hex(32)


def key_check(hex_key: str) -> str:
    """A short fingerprint that tells two keys apart without revealing either."""
    return hashlib.sha256(("vesper-trace-store:" + hex_key).encode()).hexdigest()[:12]


# The recovery file: scrypt (memory-hard) turns the passphrase into a 256-bit key; that
# key seals the store key with AES-256-GCM. Parameters, salt and nonce are stored in the
# clear and bound in as authenticated data, so none can be changed without detection.
SCRYPT_N = 2**17  # 128 MiB of memory per guess, ~0.5 s here
SCRYPT_R = 8
SCRYPT_P = 1
SALT_BYTES = 16
NONCE_BYTES = 12
RECOVERY_FORMAT = "vesper-trace-store-key"


def _derive(passphrase: str, kdf: dict[str, Any]) -> bytes:
    import base64

    return hashlib.scrypt(
        passphrase.encode("utf-8"),
        salt=base64.b64decode(kdf["salt"]),
        n=int(kdf["n"]),
        r=int(kdf["r"]),
        p=int(kdf["p"]),
        maxmem=256 * 1024 * 1024,
        dklen=32,
    )


def _header_bytes(header: dict[str, Any]) -> bytes:
    return json.dumps(header, sort_keys=True, separators=(",", ":")).encode("utf-8")


def export_key(vault: Any, destination: Path, passphrase: str) -> str:
    """Write the store key to ``destination``, sealed under ``passphrase``. Returns its
    fingerprint. Never overwrites, never prints the key."""
    import base64

    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if len(passphrase) < MIN_PASSPHRASE:
        raise EncryptionError(f"the passphrase needs at least {MIN_PASSPHRASE} characters")
    destination = Path(destination)
    if destination.exists():
        raise EncryptionError(f"{destination} exists; a recovery file is never overwritten")
    hex_key = vault.require([db.KEY_NAME])[db.KEY_NAME].reveal()
    header = {
        "format": RECOVERY_FORMAT,
        "version": RECOVERY_VERSION,
        "kdf": {
            "name": "scrypt",
            "n": SCRYPT_N,
            "r": SCRYPT_R,
            "p": SCRYPT_P,
            "salt": base64.b64encode(secrets.token_bytes(SALT_BYTES)).decode(),
        },
        "cipher": {
            "name": "AES-256-GCM",
            "nonce": base64.b64encode(secrets.token_bytes(NONCE_BYTES)).decode(),
        },
        "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    sealed = AESGCM(_derive(passphrase, header["kdf"])).encrypt(
        base64.b64decode(header["cipher"]["nonce"]),
        json.dumps({"name": db.KEY_NAME, "key": hex_key}).encode("utf-8"),
        _header_bytes(header),
    )
    document = dict(header, ciphertext=base64.b64encode(sealed).decode())
    destination.write_text(json.dumps(document, indent=2), encoding="utf-8")
    return key_check(hex_key)


def read_recovery(source: Path, passphrase: str) -> tuple[str, str]:
    """(key, fingerprint) from a recovery file. Raises EncryptionError on a wrong
    passphrase, a damaged file, or changed parameters (all fail authentication)."""
    import base64

    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    try:
        document = json.loads(Path(source).read_text(encoding="utf-8"))
        sealed = base64.b64decode(document.pop("ciphertext"))
        if (
            document.get("format") != RECOVERY_FORMAT
            or document.get("kdf", {}).get("name") != "scrypt"
        ):
            raise EncryptionError(f"{Path(source).name} is not a vesper key recovery file")
        plain = AESGCM(_derive(passphrase, document["kdf"])).decrypt(
            base64.b64decode(document["cipher"]["nonce"]), sealed, _header_bytes(document)
        )
    except InvalidTag:
        raise EncryptionError(
            "that passphrase does not open this recovery file (or the file was altered)"
        ) from None
    except (OSError, ValueError, KeyError, TypeError):
        raise EncryptionError(f"{Path(source).name} is not a readable recovery file") from None
    payload = json.loads(plain)
    return payload["key"], key_check(payload["key"])


def verify_export(vault: Any, source: Path, passphrase: str) -> str:
    """Prove a recovery file restores the key in Credential Manager. Returns the
    fingerprint; raises EncryptionError when it does not. Prints and changes nothing."""
    if not vault.has(db.KEY_NAME):
        raise EncryptionError(f"there is no {db.KEY_NAME} in Credential Manager to compare with")
    _, fingerprint = read_recovery(source, passphrase)
    current = key_check(vault.require([db.KEY_NAME])[db.KEY_NAME].reveal())
    if fingerprint != current:
        raise EncryptionError(
            f"this file holds key {fingerprint}, but Credential Manager holds {current}: "
            "it would not restore this store"
        )
    return fingerprint


def import_key(vault: Any, source: Path, passphrase: str, *, replace: bool = False) -> str:
    """Restore the store key from a recovery file into Credential Manager."""
    hex_key, fingerprint = read_recovery(source, passphrase)
    if vault.has(db.KEY_NAME) and not replace:
        current = key_check(vault.require([db.KEY_NAME])[db.KEY_NAME].reveal())
        if current == fingerprint:
            return fingerprint  # already there
        raise EncryptionError(
            f"Credential Manager already holds a different {db.KEY_NAME} ({current}); "
            "export it first, then import with --replace"
        )
    vault.set(db.KEY_NAME, hex_key)
    return fingerprint


# ------------------------------------------------------------------ snapshots
def snapshot(store: Path, backups: Path, label: str, key: Any = None) -> Path:
    """A consistent copy of ``store`` in ``backups`` (SQLite's backup API, WAL-safe).

    An encrypted store's snapshot is encrypted with the same key; a plaintext store's
    snapshot is plaintext. Never overwrites.
    """
    backups.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    target = backups / f"traces-{stamp}-{label}.sqlite"
    if target.exists():
        raise EncryptionError(f"{target} exists")
    encrypted = key is not None or db.is_encrypted(store)
    if encrypted and key is None:
        key = db.stored_key()
    source = db.connect(store, key)
    destination = db._driver.connect(str(target))
    try:
        if encrypted:  # the backup API copies pages: both ends must share the key
            hex_key = key.reveal() if hasattr(key, "reveal") else str(key)
            destination.execute(f"PRAGMA key = \"x'{db._checked(hex_key)}'\"")
        source.backup(destination)
    finally:
        destination.close()
        source.close()
    return target


# ------------------------------------------------------------------ migration
def table_checks(conn: Any) -> tuple[TableCheck, ...]:
    """Row count and an order-independent-of-storage digest for every store table."""
    checks = []
    for table in _TABLES:
        digest = hashlib.sha256()
        count = 0
        columns = "trace_id, embedding" if table == "trace_vec" else "*"
        for row in conn.execute(f"SELECT {columns} FROM {table} ORDER BY {_ORDER[table]}"):  # noqa: S608
            digest.update(repr(tuple(row)).encode("utf-8"))
            count += 1
        checks.append(TableCheck(table, count, digest.hexdigest()))
    return tuple(checks)


def encrypt_store(
    store: Path,
    vault: Any,
    backups: Path,
    *,
    trash: Callable[[str], None] | None = None,
) -> EncryptionReport:
    """Encrypt ``store`` in place, as the module docstring describes. Refuses a store that
    is already encrypted, or one holding a table vesper does not know."""
    store = Path(store)
    if not store.is_file():
        raise EncryptionError(f"{store} does not exist")
    if db.is_encrypted(store):
        raise EncryptionError(f"{store.name} is already encrypted")
    if trash is None:
        from send2trash import send2trash as trash

    # The key exists in Credential Manager before any encrypted file does.
    if not vault.has(db.KEY_NAME):
        vault.set(db.KEY_NAME, new_key())
    key = vault.require([db.KEY_NAME])[db.KEY_NAME]

    source = db.connect(store)
    try:
        _refuse_unknown_tables(source)
        source.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        expected = table_checks(source)
        version = source.execute("PRAGMA user_version").fetchone()[0]
    finally:
        source.close()
    saved = snapshot(store, backups, "before-encryption")

    staging = store.with_name(store.name + ".encrypting")
    if staging.exists():
        raise EncryptionError(f"{staging} exists: an earlier attempt stopped; remove it first")
    try:
        _copy_encrypted(store, staging, key, version)
        _verify(staging, key, expected, version, "the encrypted copy")
    except BaseException:
        _discard(staging, trash)
        raise

    plaintext = _swap_in(
        store, staging, trash,
        lambda: _verify(store, key, expected, version, "the encrypted store in place"),
    )  # fmt: skip
    return EncryptionReport(store, saved, expected, plaintext)


def _swap_in(store: Path, staging: Path, trash: Callable[[str], None],
             verify: Callable[[], None]) -> Path:  # fmt: skip
    """Put ``staging`` (already proven) in ``store``'s place, ``verify`` it there, then bin the
    plaintext original and its WAL; returns where the original went. A failure puts it back."""
    plaintext = store.with_name(store.name + ".plaintext")
    if plaintext.exists():
        raise EncryptionError(f"{plaintext} exists from an earlier run; nothing was swapped")
    # The swap either completes or is undone: on Windows a file another program holds open
    # cannot be renamed, and a half-swapped store (or a WAL separated from its database)
    # is the one outcome this function must never leave behind.
    moved: list[tuple[Path, Path]] = []
    try:
        store.rename(plaintext)
        moved.append((store, plaintext))
        for suffix in ("-wal", "-shm"):
            sidecar = store.with_name(store.name + suffix)
            if sidecar.exists():
                target = plaintext.with_name(plaintext.name + suffix)
                sidecar.rename(target)
                moved.append((sidecar, target))
        staging.rename(store)
    except OSError as error:
        for original, renamed in reversed(moved):
            renamed.rename(original)
        _discard(staging, trash)
        raise EncryptionError(
            f"the store could not be swapped ({type(error).__name__}): is it open in another "
            "program (a second vesper, a database viewer)? Close it and run encrypt again"
        ) from None
    try:
        verify()
    except BaseException:
        store.rename(staging)  # put the plaintext back; keep the copy for inspection
        plaintext.rename(store)
        raise
    for path in (plaintext, *(plaintext.with_name(plaintext.name + s) for s in ("-wal", "-shm"))):
        if path.exists():
            trash(str(path))
    return plaintext


# ------------------------------------------------------------------ the undo journal
@dataclass(frozen=True, slots=True)
class JournalReport:
    journal: Path
    tables: tuple[TableCheck, ...]
    trashed: Path


def journal_checks(conn: Any) -> tuple[TableCheck, ...]:
    """Every table of the undo journal (its own, W03's operations and the S1 ledger's), each with
    its row count and a digest of its rows in sorted order (no table is assumed to have an id),
    then the schema (every table, index and trigger) and ``user_version`` as two more lines."""
    checks = []
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
        "ORDER BY name")]  # fmt: skip
    for table in tables:
        every = f'SELECT * FROM "{table}"'  # noqa: S608 - a name read from sqlite_master
        rows = sorted(repr(tuple(row)) for row in conn.execute(every))
        checks.append(TableCheck(table, len(rows), _digest(rows)))
    listed = "SELECT type, name, tbl_name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
    shape = sorted(repr(tuple(row)) for row in conn.execute(listed))
    checks.append(TableCheck("(schema)", len(shape), _digest(shape)))
    version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    checks.append(TableCheck("(user_version)", version, ""))
    return tuple(checks)


def _digest(lines: Iterable[str]) -> str:
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def encrypt_journal(journal: Path, key: Any, *,
                    trash: Callable[[str], None] | None = None) -> JournalReport:  # fmt: skip
    """Encrypt the undo journal in place with the trace store's ``key``.

    SQLCipher's own export builds the copy (every table, index and trigger; it makes the
    triggers after the rows, as VACUUM does, so the ledger's queue gains nothing). The copy is
    proven row for row against the journal, the journal is read again to prove nobody wrote it
    meanwhile, the files are swapped and the result proven once more; only then does the
    plaintext original go to the Recycle Bin. Any failure leaves the plaintext journal as it
    was. (The trace store is not copied this way: sqlite-vec's shadow tables would become plain
    tables. The journal has none.)"""
    journal = Path(journal)
    if not journal.is_file():
        raise EncryptionError(f"{journal} does not exist")
    if db.is_encrypted(journal):
        raise EncryptionError(f"{journal.name} is already encrypted")
    if trash is None:
        from send2trash import send2trash as trash

    source = db.connect(journal)
    try:
        source.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        expected = journal_checks(source)
    finally:
        source.close()
    staging = journal.with_name(journal.name + ".encrypting")
    if staging.exists():
        raise EncryptionError(f"{staging} exists: an earlier attempt stopped; remove it first")
    try:
        _export_encrypted(journal, staging, key)
        _same(staging, key, expected, "the encrypted copy")
        _same(journal, None, expected, "the journal", why=_WRITTEN_MEANWHILE)
    except BaseException:
        _discard(staging, trash)
        raise
    original = journal.with_name(journal.name + ".plaintext")
    unproven: list[bool] = []

    def proven_in_place() -> None:
        # A vesper that opened, wrote and closed in the moment between the last check and the
        # swap (an open journal blocks the swap) left its row in the original only: proven
        # unchanged here, or everything is put back and that row is never binned.
        unproven.append(True)
        _same(original, None, expected, "the journal", why=_WRITTEN_MEANWHILE)
        _same(journal, key, expected, "the encrypted journal in place")
        unproven.clear()

    try:
        plaintext = _swap_in(journal, staging, trash, proven_in_place)
    except EncryptionError:
        # Put back as it was (``_swap_in`` did): the copy is no longer the journal, and kept it
        # would block the next attempt. The trace store keeps its copy for inspection; this one
        # holds nothing the journal does not. (A refused swap has discarded it already.)
        if unproven and staging.exists() and not db.is_encrypted(journal):
            _discard(staging, trash)
        raise
    return JournalReport(journal, expected, plaintext)


_WRITTEN_MEANWHILE = ("it was written while it was copied: close every other vesper (vesper ui, "
                      "core, tray, voice) and run encrypt again")  # fmt: skip


def _export_encrypted(source: Path, target: Path, key: Any) -> None:
    hex_key = db._checked(key.reveal() if hasattr(key, "reveal") else str(key))
    conn = db.connect(source, read_only=True)
    try:
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        conn.execute("ATTACH DATABASE ? AS encrypted KEY ?", (str(target), f"x'{hex_key}'"))
        try:
            conn.execute("SELECT sqlcipher_export('encrypted')")
            conn.execute(f"PRAGMA encrypted.user_version = {version}")
        finally:
            conn.execute("DETACH DATABASE encrypted")
    finally:
        conn.close()


def _same(path: Path, key: Any, expected: tuple[TableCheck, ...], what: str, *,
          why: str = "") -> None:  # fmt: skip
    conn = db.connect(path, key, read_only=True)
    try:
        if key is not None:
            problems = [row[0] for row in conn.execute("PRAGMA cipher_integrity_check")]
            if problems:
                raise EncryptionError(f"{what} fails SQLCipher's integrity check: {problems[:3]}")
        actual = journal_checks(conn)
    finally:
        conn.close()
    if actual != expected:
        differs = next((w.table for w, g in zip(expected, actual, strict=False) if w != g),
                       "its tables")  # fmt: skip
        raise EncryptionError(why and f"{what} changed: {why}" or
                              f"{what} differs from the journal in {differs}")  # fmt: skip
    if key is not None and not db.is_encrypted(path):
        raise EncryptionError(f"{what} is not encrypted on disk")


def _refuse_unknown_tables(conn: Any) -> None:
    names = [
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        if not row[0].startswith(("sqlite_", *_VEC_SHADOWS)) and row[0] not in _NOT_COPIED
    ]
    unknown = sorted(set(names) - set(_TABLES))
    if unknown:
        raise EncryptionError(
            f"the store holds tables vesper does not know ({', '.join(unknown)}); "
            "nothing was encrypted"
        )


def _copy_encrypted(source_path: Path, target: Path, key: Any, version: int) -> None:
    target_conn = db.connect(target, key)
    source = db.connect(source_path)
    try:
        migrate(target_conn)  # vesper's own schema, sqlite-vec tables built by sqlite-vec
        with db.transaction(target_conn):
            for table in _TABLES:
                columns = (
                    ["trace_id", "embedding"]
                    if table == "trace_vec"
                    else [r[1] for r in source.execute(f"PRAGMA table_info({table})")]
                )
                listed = ", ".join(columns)
                marks = ", ".join("?" for _ in columns)
                rows = source.execute(f"SELECT {listed} FROM {table}")  # noqa: S608
                target_conn.executemany(
                    f"INSERT INTO {table} ({listed}) VALUES ({marks})",  # noqa: S608
                    (tuple(row) for row in rows),
                )
            # The copy's own inserts queued every row for the ledger: the copied ledger already
            # commits them (S1), so the queue is emptied, never settled.
            target_conn.execute("DELETE FROM ledger_dirty")
        if target_conn.execute("PRAGMA user_version").fetchone()[0] != version:
            raise EncryptionError("the encrypted copy has a different schema version")
    finally:
        source.close()
        target_conn.close()


def _verify(path: Path, key: Any, expected: Iterable[TableCheck], version: int, what: str):
    conn = db.connect(path, key)
    try:
        problems = [row[0] for row in conn.execute("PRAGMA cipher_integrity_check")]
        if problems:
            raise EncryptionError(f"{what} fails SQLCipher's integrity check: {problems[:3]}")
        if conn.execute("PRAGMA user_version").fetchone()[0] != version:
            raise EncryptionError(f"{what} has a different schema version")
        actual = table_checks(conn)
    finally:
        conn.close()
    for want, got in zip(expected, actual, strict=True):
        if want != got:
            raise EncryptionError(
                f"{what} differs in {want.table}: {got.rows} rows against {want.rows}, "
                "or the rows' contents differ"
            )
    if not db.is_encrypted(path):
        raise EncryptionError(f"{what} is not encrypted on disk")


def _discard(path: Path, trash: Callable[[str], None]) -> None:
    for candidate in (path, path.with_name(path.name + "-wal"), path.with_name(path.name + "-shm")):
        if candidate.exists():
            trash(str(candidate))
