"""``vesper store`` — the trace store at rest: encryption, snapshots, the key's recovery.

    vesper store status                       encrypted?  key present and exported?  snapshots
    vesper store snapshot                     a consistent copy in data/backups/
    vesper store key new                      create the store key in Credential Manager
    vesper store key export --to FILE         write it to a recovery file, under a passphrase
    vesper store key import --from FILE       restore it from a recovery file
    vesper store encrypt                      encrypt the store (asks first; see below)

**Lose the key and the history is gone.** ``encrypt`` therefore refuses until the current
key has been exported, and says so. The key is never printed: the recovery file holds it,
encrypted with a passphrase you type twice and which vesper never stores. Keep the file
somewhere that is not this disk (a USB stick, your password manager), and the passphrase
somewhere that is not the file.
"""

import argparse
import getpass
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_REFUSED = 1
CLEANUP_DAYS = 7  # real use of the encrypted store before its plaintext copies go
EXIT_NEEDS_INPUT = 2
_MARKER = "store-key.json"  # fingerprint and export dates only; never the key


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "store",
        help="the trace store at rest: encryption, snapshots, key recovery",
        description="Encrypt the trace store, take snapshots, and export or restore the key. "
        "The key is never printed.",
    )
    commands = parser.add_subparsers(dest="store_command", required=True)
    commands.add_parser("status", help="encryption, key and snapshots").set_defaults(
        handler=_status
    )
    commands.add_parser("snapshot", help="copy the store into data/backups/").set_defaults(
        handler=_snapshot
    )
    encrypt = commands.add_parser("encrypt", help="encrypt the store in place (asks first)")
    encrypt.add_argument(
        "--yes", action="store_true", help="do not ask (never skips the export check)"
    )
    encrypt.set_defaults(handler=_encrypt)

    key = commands.add_parser("key", help="the store key: new, export, import")
    key_commands = key.add_subparsers(dest="key_command", required=True)
    key_commands.add_parser("new", help="create the key in Credential Manager").set_defaults(
        handler=_key_new
    )
    export = key_commands.add_parser("export", help="write the key to a recovery file")
    export.add_argument("--to", required=True, type=Path, metavar="FILE")
    export.set_defaults(handler=_key_export)
    verify = key_commands.add_parser(
        "verify", help="prove a recovery file restores the key in Credential Manager"
    )
    verify.add_argument("--from", dest="source", required=True, type=Path, metavar="FILE")
    verify.set_defaults(handler=_key_verify)
    cleanup = commands.add_parser(
        "cleanup-plaintext",
        help=f"remove plaintext snapshots, after {CLEANUP_DAYS} days of encrypted use",
    )
    cleanup.add_argument(
        "--from",
        dest="source",
        required=True,
        type=Path,
        metavar="FILE",
        help="your recovery file, proven again before anything is removed",
    )
    cleanup.add_argument("--yes", action="store_true", help="do not ask")
    cleanup.set_defaults(handler=_cleanup)
    restore = key_commands.add_parser("import", help="restore the key from a recovery file")
    restore.add_argument("--from", dest="source", required=True, type=Path, metavar="FILE")
    restore.add_argument("--replace", action="store_true", help="replace a different stored key")
    restore.set_defaults(handler=_key_import)


# ------------------------------------------------------------------ helpers
def _vault() -> Any:
    from vesper.cli import secrets as secrets_cli

    return secrets_cli.vault_factory()


def store_key(store: Path) -> Any:
    """The key an encrypted store needs, from the vault seam (never a second vault);
    None for a plaintext store. Every command passes it on explicitly."""
    from vesper.memory import sqlite as db

    if not db.is_encrypted(store):
        return None
    return _vault().require([db.KEY_NAME])[db.KEY_NAME]


def _paths() -> tuple[Path, Path]:
    from vesper.core.paths import data_dir
    from vesper.memory.traces import default_db_path

    return default_db_path(), data_dir() / "backups"


def _marker_path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / _MARKER


def _marker() -> dict[str, Any]:
    try:
        return json.loads(_marker_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _fingerprint(vault: Any) -> str | None:
    from vesper.memory import sqlite as db
    from vesper.memory.encryption import key_check

    if not vault.has(db.KEY_NAME):
        return None
    return key_check(vault.require([db.KEY_NAME])[db.KEY_NAME].reveal())


def _record(kind: str, fingerprint: str) -> None:
    """Note an export, a verification or the encryption, by key fingerprint. No key."""
    marker = _marker()
    stamp = datetime.now(UTC).isoformat(timespec="seconds")
    if kind == "encrypted_at":
        marker["encrypted_at"] = {"fingerprint": fingerprint, "at": stamp}
    else:
        marker.setdefault(kind, {}).setdefault(fingerprint, []).append(stamp)
    _marker_path().parent.mkdir(parents=True, exist_ok=True)
    _marker_path().write_text(json.dumps(marker, indent=2), encoding="utf-8")


def _passphrase(twice: bool) -> str | None:
    if not sys.stdin.isatty():
        print("A passphrase is typed at a terminal, never passed as an argument.")
        return None
    first = getpass.getpass("Passphrase for the recovery file: ")
    if twice and getpass.getpass("Type it again: ") != first:
        print("The two passphrases differ; nothing was written.")
        return None
    return first


# ------------------------------------------------------------------ commands
def _status(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.memory import sqlite as db

    store, backups = _paths()
    vault = _vault()
    fingerprint = _fingerprint(vault)
    exported = _marker().get("exports", {}).get(fingerprint or "", [])
    print(f"store      {store}")
    print(f"encrypted  {'yes' if db.is_encrypted(store) else 'no'}")
    journal = _journal()
    journal_state = ("none yet" if not journal.is_file()
                     else "encrypted" if db.is_encrypted(journal) else "plaintext")  # fmt: skip
    if journal_state == "plaintext" and db.is_encrypted(store):
        journal_state += " (vesper store encrypt encrypts it, asked first)"
    print(f"journal    {journal_state}")
    print(f"key        {'in Credential Manager (' + fingerprint + ')' if fingerprint else 'none'}")
    if fingerprint:
        print(
            f"exported   {exported[-1] if exported else 'NEVER: vesper store key export --to FILE'}"
        )
        verified = _marker().get("verified", {}).get(fingerprint, [])
        never = "NEVER: vesper store key verify --from FILE"
        print(f"verified   {verified[-1] if verified else never}")
        encrypted_at = _marker().get("encrypted_at")
        if encrypted_at and encrypted_at.get("fingerprint") == fingerprint:
            print(f"encrypted  at {encrypted_at['at']}")
    snapshots = sorted(backups.glob("traces-*.sqlite")) if backups.is_dir() else []
    for path in snapshots:
        kind = "encrypted" if db.is_encrypted(path) else "PLAINTEXT"
        print(f"snapshot   {path.name}  {kind}  {path.stat().st_size // 1024} KB")
    if any(not db.is_encrypted(path) for path in snapshots) and db.is_encrypted(store):
        print("\nA plaintext snapshot holds history the encrypted store protects. Remove it")
        print("once you trust the encrypted store (it goes to the Recycle Bin; empty that too).")
    return 0


def _snapshot(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.memory.encryption import snapshot

    store, backups = _paths()
    path = snapshot(store, backups, "manual", key=store_key(store))
    print(f"Snapshot written: {path}")
    return 0


def _key_new(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.memory import sqlite as db
    from vesper.memory.encryption import new_key

    vault = _vault()
    if vault.has(db.KEY_NAME):
        print(f"A store key already exists ({_fingerprint(vault)}); nothing changed.")
        return 0
    vault.set(db.KEY_NAME, new_key())
    print(f"Store key created in Credential Manager ({_fingerprint(vault)}).")
    print("Export it before encrypting: vesper store key export --to FILE")
    return 0


def _key_export(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.memory.encryption import EncryptionError, export_key

    vault = _vault()
    if _fingerprint(vault) is None:
        print("There is no store key to export: vesper store key new")
        return EXIT_REFUSED
    passphrase = _passphrase(twice=True)
    if passphrase is None:
        return EXIT_NEEDS_INPUT
    try:
        fingerprint = export_key(vault, args.to, passphrase)
    except EncryptionError as error:
        print(f"Not exported: {error}")
        return EXIT_REFUSED
    _record("exports", fingerprint)
    print(f"Key {fingerprint} written to {args.to}, sealed with your passphrase.")
    print(f"Now prove it restores the key: vesper store key verify --from {args.to}")
    print("Keep the file off this disk and the passphrase apart from it. Without both,")
    print("an encrypted store cannot be opened on a new machine or after a Windows reset.")
    return 0


def _key_import(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.memory.encryption import EncryptionError, import_key

    passphrase = _passphrase(twice=False)
    if passphrase is None:
        return EXIT_NEEDS_INPUT
    try:
        fingerprint = import_key(_vault(), args.source, passphrase, replace=args.replace)
    except EncryptionError as error:
        print(f"Not imported: {error}")
        return EXIT_REFUSED
    print(f"Store key {fingerprint} is in Credential Manager.")
    return 0


def _encrypt(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.memory import sqlite as db
    from vesper.memory.encryption import EncryptionError, encrypt_store

    store, backups = _paths()
    vault = _vault()
    if db.is_encrypted(store):
        print("The store is already encrypted.")
        return _encrypt_journal(args, vault)
    fingerprint = _fingerprint(vault)
    if fingerprint is None or not _marker().get("verified", {}).get(fingerprint):
        print("Not encrypted: no VERIFIED recovery export of the store key. Lose the key and")
        print("the history is gone, and an untested backup is not a backup, so an encrypted")
        print("store never exists without a recovery file proven to restore its key:")
        print("  vesper store key new              (if there is no key yet)")
        print("  vesper store key export --to FILE")
        print("  vesper store key verify --from FILE")
        return EXIT_REFUSED
    print(f"This will encrypt {store} with key {fingerprint}:")
    print(f"  1. snapshot it, as it is (plaintext), into {backups}")
    print("  2. build an encrypted copy and verify it row for row, vectors included")
    print("  3. swap it in, verify again, then send the plaintext original to the Recycle Bin")
    if _journal_needs_it():
        print("  4. then the undo journal the same way, with the same key")
    print("A failure at any step leaves the plaintext store where it is.")
    if not args.yes:
        if not sys.stdin.isatty():
            print("Nothing was done: there is no terminal to ask in (--yes to go ahead).")
            return EXIT_NEEDS_INPUT
        if input("Encrypt the trace store now? [y/N] ").strip().lower() not in {"y", "yes"}:
            print("Nothing was done.")
            return EXIT_NEEDS_INPUT
    try:
        report = encrypt_store(store, vault, backups)
    except EncryptionError as error:
        print(f"Stopped, nothing lost: {error}")
        return EXIT_REFUSED
    for check in report.tables:
        print(f"  {check.table:18} {check.rows:6} rows, identical")
    _record("encrypted_at", fingerprint)
    print(f"Encrypted. The plaintext original is in the Recycle Bin ({report.trashed.name}).")
    print(f"The plaintext snapshot {report.snapshot.name} is still in {backups}.")
    print(f"After {CLEANUP_DAYS} days of real use: vesper store cleanup-plaintext --from FILE")
    return _encrypt_journal(args, vault, asked=True)


def _journal() -> Path:
    from vesper.safety.undo import JOURNAL_FILE, default_journal_dir

    return default_journal_dir() / JOURNAL_FILE


def _journal_needs_it() -> bool:
    from vesper.memory import sqlite as db

    journal = _journal()
    return journal.is_file() and not db.is_encrypted(journal)


def _encrypt_journal(args: argparse.Namespace, vault: Any, *, asked: bool = False) -> int:
    """The undo journal, encrypted with the trace store's key once the trace store is (the journal
    holds the paths of the owner's files and the state of every Google change vesper made)."""
    from vesper.memory import sqlite as db
    from vesper.memory.encryption import EncryptionError, encrypt_journal

    journal = _journal()
    if not journal.is_file():
        return 0
    if db.is_encrypted(journal):
        print("The undo journal is encrypted.")
        return 0
    if not asked:
        print(f"The undo journal is not ({journal}): it holds the paths of your files and what")
        print("vesper changed on your Google account. This will:")
        print("  1. copy it under the same key and prove the copy row for row, its ledger included")
        print(
            "  2. swap it in, prove it again, then send the plaintext original to the Recycle Bin"
        )
        print("Close every other vesper first (vesper ui, core, tray, voice): a journal another")
        print("program holds open cannot be swapped, and then nothing changes.")
        if not args.yes:
            if not sys.stdin.isatty():
                print("Nothing was done: there is no terminal to ask in (--yes to go ahead).")
                return EXIT_NEEDS_INPUT
            if input("Encrypt the undo journal now? [y/N] ").strip().lower() not in {"y", "yes"}:
                print("Nothing was done.")
                return EXIT_NEEDS_INPUT
    try:
        report = encrypt_journal(journal, vault.require([db.KEY_NAME])[db.KEY_NAME])
    except EncryptionError as error:
        print(f"The undo journal was not encrypted, nothing lost: {error}")
        return EXIT_REFUSED
    for check in report.tables:
        if not check.table.startswith("("):
            print(f"  {check.table:18} {check.rows:6} rows, identical")
    print(f"The undo journal is encrypted. Its plaintext original is in the Recycle Bin "
          f"({report.trashed.name}).")  # fmt: skip
    print("Its backups folder (copies of files vesper replaced or deleted) is unchanged.")
    return 0


def _key_verify(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.memory.encryption import EncryptionError, verify_export

    passphrase = _passphrase(twice=False)
    if passphrase is None:
        return EXIT_NEEDS_INPUT
    try:
        fingerprint = verify_export(_vault(), args.source, passphrase)
    except EncryptionError as error:
        print(f"Not verified: {error}")
        return EXIT_REFUSED
    _record("verified", fingerprint)
    print(f"Verified: {args.source} restores key {fingerprint}, the one in Credential Manager.")
    print("The key was compared, never shown.")
    return 0


def _cleanup(args: argparse.Namespace) -> int:
    """Remove plaintext snapshots, only once the encrypted store has proven itself."""
    tolerant_stdout()
    import time

    from vesper.memory import sqlite as db
    from vesper.memory.encryption import EncryptionError, verify_export

    store, backups = _paths()
    vault = _vault()
    # (a) the encrypted store opens with the key in Credential Manager
    if not db.is_encrypted(store):
        print("Nothing removed: the trace store is not encrypted.")
        return EXIT_REFUSED
    try:
        db.connect(store, vault.require([db.KEY_NAME])[db.KEY_NAME], read_only=True).close()
    except Exception as error:  # noqa: BLE001  any failure to open means: keep the copies
        print(f"Nothing removed: the encrypted store does not open with the stored key ({error}).")
        return EXIT_REFUSED
    # (c) a verification window of real use
    encrypted = _marker().get("encrypted_at")
    if not encrypted:
        print("Nothing removed: there is no record of when the store was encrypted.")
        return EXIT_REFUSED
    since = datetime.fromisoformat(encrypted["at"]).timestamp()
    days = (time.time() - since) / 86_400
    if days < CLEANUP_DAYS:
        print(f"Nothing removed: the store was encrypted {days:.1f} days ago; the plaintext")
        print(f"copies stay for {CLEANUP_DAYS} days of real use first.")
        return EXIT_REFUSED
    # (b) the verified recovery export still restores that key (proven again, now)
    passphrase = _passphrase(twice=False)
    if passphrase is None:
        return EXIT_NEEDS_INPUT
    try:
        verify_export(vault, args.source, passphrase)
    except EncryptionError as error:
        print(f"Nothing removed: the recovery file does not restore the key ({error}).")
        return EXIT_REFUSED
    plaintext = [
        path for path in sorted(backups.glob("traces-*.sqlite")) if not db.is_encrypted(path)
    ]
    if not plaintext:
        print("There are no plaintext snapshots left.")
        return 0
    print("These plaintext copies of the history will go to the Recycle Bin:")
    for path in plaintext:
        print(f"  {path.name}")
    agreed = args.yes or (
        sys.stdin.isatty() and input("Remove them? [y/N] ").strip().lower() in {"y", "yes"}
    )
    if not agreed:
        print("Nothing removed.")
        return EXIT_NEEDS_INPUT
    from send2trash import send2trash

    for path in plaintext:
        send2trash(str(path))
    print(f"Removed {len(plaintext)} plaintext snapshot(s) to the Recycle Bin.")
    print("Empty the Recycle Bin yourself: until then they are still on disk.")
    print("Even then, on an SSD deleted bytes are not guaranteed gone: the drive may keep old")
    print("blocks until it reuses them. Full-disk encryption (BitLocker) is what covers those")
    print("remnants; vesper cannot.")
    return 0
