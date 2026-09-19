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
    restore = key_commands.add_parser("import", help="restore the key from a recovery file")
    restore.add_argument("--from", dest="source", required=True, type=Path, metavar="FILE")
    restore.add_argument("--replace", action="store_true", help="replace a different stored key")
    restore.set_defaults(handler=_key_import)


# ------------------------------------------------------------------ helpers
def _vault() -> Any:
    from vesper.cli import secrets as secrets_cli

    return secrets_cli.vault_factory()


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
    print(f"key        {'in Credential Manager (' + fingerprint + ')' if fingerprint else 'none'}")
    if fingerprint:
        print(
            f"exported   {exported[-1] if exported else 'NEVER: vesper store key export --to FILE'}"
        )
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
    path = snapshot(store, backups, "manual")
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
    marker = _marker()
    marker.setdefault("exports", {}).setdefault(fingerprint, []).append(
        datetime.now(UTC).isoformat(timespec="seconds")
    )
    _marker_path().parent.mkdir(parents=True, exist_ok=True)
    _marker_path().write_text(json.dumps(marker, indent=2), encoding="utf-8")
    print(f"Key {fingerprint} written to {args.to}, encrypted with your passphrase.")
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
        return 0
    fingerprint = _fingerprint(vault)
    if fingerprint is None or not _marker().get("exports", {}).get(fingerprint):
        print("Not encrypted: the store key has not been exported. Lose the key and the")
        print("history is gone, so an encrypted store never exists without a recovery file:")
        print("  vesper store key new            (if there is no key yet)")
        print("  vesper store key export --to FILE")
        return EXIT_REFUSED
    print(f"This will encrypt {store} with key {fingerprint}:")
    print(f"  1. snapshot it, as it is (plaintext), into {backups}")
    print("  2. build an encrypted copy and verify it row for row, vectors included")
    print("  3. swap it in, verify again, then send the plaintext original to the Recycle Bin")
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
    print(f"Encrypted. The plaintext original is in the Recycle Bin ({report.trashed.name}).")
    print(f"The plaintext snapshot {report.snapshot.name} is still in {backups}:")
    print("remove it, and empty the Recycle Bin, once you trust the encrypted store.")
    return 0
