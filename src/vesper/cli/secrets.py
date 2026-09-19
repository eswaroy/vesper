"""``vesper secrets`` — store, list and remove credentials.

No command prints a secret value, and no command accepts one as an argument:
arguments end up in shell history and in the process list.
"""

import argparse
import getpass
import sys
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from vesper.safety.secrets import SecretsVault

# The secrets module (logging, hmac, json, dataclasses) costs ~30 ms to import, so it
# is imported only when a command that needs it runs, never at CLI startup.


def _default_vault() -> "SecretsVault":
    from vesper.safety.secrets import SecretsVault

    return SecretsVault()


# Tests replace this with an in-memory vault; nothing else should.
vault_factory: Callable[[], "SecretsVault"] = _default_vault


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "secrets",
        help="store, list and remove credentials (values are never shown)",
        description="Credentials live in Windows Credential Manager. Values are never shown.",
    )
    actions = parser.add_subparsers(dest="secrets_command", metavar="<action>", required=True)

    set_parser = actions.add_parser(
        "set",
        help="store or replace a secret (you type the value, hidden)",
        description="Store or replace a secret. The value is typed with hidden input — "
        "never pass it as an argument.",
    )
    set_parser.add_argument("name", help="secret name, e.g. gemini_api_key or groq_api_key")
    set_parser.add_argument(
        "--stdin",
        action="store_true",
        help="read the value from standard input instead (e.g. piped from a password manager)",
    )
    set_parser.set_defaults(handler=cmd_set)

    list_parser = actions.add_parser("list", help="show stored secret names (never values)")
    list_parser.set_defaults(handler=cmd_list)

    rm_parser = actions.add_parser("rm", help="permanently delete a secret")
    rm_parser.add_argument("name", help="secret name")
    rm_parser.add_argument("--yes", action="store_true", help="skip the confirmation prompt")
    rm_parser.set_defaults(handler=cmd_rm)


def cmd_set(args: argparse.Namespace) -> int:
    from vesper.safety.secrets import VaultError

    try:
        vault = vault_factory()
        if args.stdin:
            value = sys.stdin.readline()
        else:
            value = getpass.getpass(f"Value for {args.name} (input is hidden): ")
        info = vault.set(args.name, value)
    except KeyboardInterrupt:
        print("\nCancelled. Nothing stored.", file=sys.stderr)
        return 130
    except VaultError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"Stored {info.name} in {vault.store_name}.")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    from vesper.safety.secrets import VaultError

    try:
        infos = vault_factory().names()
    except VaultError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if not infos:
        print("No secrets stored. Add one with: vesper secrets set <name>")
        return 0
    width = max(len(info.name) for info in infos)
    for info in infos:
        status = (
            f"updated {info.updated_at}"
            if info.present
            else f"MISSING from the credential store - run: vesper secrets set {info.name}"
        )
        print(f"{info.name:<{width}}  {status}")
    return 0


def cmd_rm(args: argparse.Namespace) -> int:
    from vesper.safety.secrets import VaultError

    try:
        vault = vault_factory()
        if not vault.has(args.name):
            print(f"error: no secret named {args.name}", file=sys.stderr)
            return 1
        if _opens_the_encrypted_store(args.name):
            # --yes does not cover this: deleting it destroys the history, not a credential.
            print(
                f"error: {args.name} is the only key to the encrypted trace store; deleting "
                "it makes the history unreadable. It is never removed from here.",
                file=sys.stderr,
            )
            return 1
        if not args.yes and not _confirm(args.name):
            print("Cancelled. Nothing deleted.")
            return 1
        vault.remove(args.name)
    except VaultError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"Deleted {args.name}.")
    return 0


def _opens_the_encrypted_store(name: str) -> bool:
    from vesper.memory import sqlite as db
    from vesper.memory.traces import default_db_path

    return name == db.KEY_NAME and db.is_encrypted(default_db_path())


def _confirm(name: str) -> bool:
    try:
        answer = input(f"Permanently delete secret '{name}'? This cannot be undone. [y/N] ")
    except (EOFError, KeyboardInterrupt):
        return False
    return answer.strip().lower() in {"y", "yes"}
