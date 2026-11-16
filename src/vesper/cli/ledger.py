"""``vesper ledger`` — the tamper-evident record (S1, ``safety/ledger.py``).

    vesper ledger                      the same as verify
    vesper ledger verify               is every trace row and journal row as vesper wrote it?
    vesper ledger head                 each chain's newest entry, to write down somewhere else
    vesper ledger key                  the signing key's fingerprint, to give to others
    vesper ledger key new [--replace]  make the signing key (kept in the vault, never shown)
    vesper ledger check-receipt FILE   check a receipt's signature (any machine)

A receipt is written by ``vesper trace ID --receipt --export FILE``.
"""

import argparse
import sqlite3
from pathlib import Path
from typing import Any

from vesper.cli.console import tolerant_stdout


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "ledger", help="prove the record was not altered; signing key; receipts (S1)",
        description="Check that no trace row or journal row was altered, removed or added "
        "outside vesper since it was written, and manage the key receipts are signed with.",
    )  # fmt: skip
    parser.set_defaults(handler=_verify)
    actions = parser.add_subparsers(dest="action")
    actions.add_parser("verify", help="check both records (the default)").set_defaults(
        handler=_verify
    )
    actions.add_parser("head", help="each chain's newest entry").set_defaults(handler=_head)
    key = actions.add_parser("key", help="the signing key's fingerprint; `key new` makes it")
    key.add_argument("make", nargs="?", choices=["new"], help="make the key")
    key.add_argument("--replace", action="store_true", help="replace an existing key")
    key.set_defaults(handler=_key)
    check = actions.add_parser("check-receipt", help="check a receipt's signature")
    check.add_argument("receipt", type=Path)
    check.add_argument("--fingerprint", help="the fingerprint the receipt must be signed by")
    check.set_defaults(handler=_check_receipt)


def _places() -> tuple[Path, Path]:
    from vesper.core.paths import data_dir
    from vesper.memory.traces import default_db_path

    return default_db_path(), data_dir() / "undo" / "journal.sqlite"


def _trace_conn(path: Path, *, read_only: bool = True) -> Any:
    from vesper.cli.store import store_key
    from vesper.memory import sqlite as db

    key = store_key(path) if db.is_encrypted(path) else None
    return db.connect(path, key, read_only=read_only)


def _journal_conn(path: Path) -> Any:
    return sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)


def _reports() -> list[Any]:
    from vesper.safety import ledger

    traces, journal = _places()
    reports = []
    for path, chain, opener in ((traces, ledger.TRACES, _trace_conn),
                                (journal, ledger.JOURNAL, _journal_conn)):  # fmt: skip
        if not path.is_file():
            continue
        conn = opener(path)
        try:
            reports.append(ledger.verify(conn, chain))
        finally:
            conn.close()
    return reports


def _verify(args: argparse.Namespace) -> int:
    tolerant_stdout()
    reports = _reports()
    if not reports:
        print("Nothing recorded yet.")
        return 0
    for report in reports:
        signed = {True: "signed", False: "NOT signed", None: "unsigned (no key)"}[report.signed]
        state = "whole" if report.ok else f"{len(report.problems)} problem(s)"
        print(f"{report.chain:<8} {state}: {report.entries} entries, {report.live} rows "
              f"({report.sealed} sealed from before the ledger), {report.tombstones} "
              f"forgotten, head {report.head}, {signed}")  # fmt: skip
        for problem in report.problems[:50]:
            print(f"  - {problem}")
        if len(report.problems) > 50:
            print(f"  ... and {len(report.problems) - 50} more")
    return 0 if all(report.ok for report in reports) else 3


def _head(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.safety import ledger

    traces, journal = _places()
    public = ledger.public_key()
    print(f"key {ledger.fingerprint(public) if public else '(none: vesper ledger key new)'}")
    for path, chain, opener in ((traces, ledger.TRACES, _trace_conn),
                                (journal, ledger.JOURNAL, _journal_conn)):  # fmt: skip
        if not path.is_file():
            continue
        conn = opener(path)
        try:
            if ledger.present(conn):
                seq, linked = ledger._last(conn)  # noqa: SLF001 - the module's own reading
                print(f"{chain.name:<8} entry {seq}  link {linked.hex()}")
        finally:
            conn.close()
    return 0


def _key(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.safety import ledger

    if args.make != "new":
        public = ledger.public_key()
        print(ledger.fingerprint(public) if public else "No signing key yet: vesper ledger key new")
        return 0
    try:
        public = ledger.new_key(ledger.vault_factory(), replace=args.replace)
    except ledger.LedgerError as error:
        print(error)
        return 2
    _sign_heads_now()
    print(f"Signing key made and kept in the vault; it never leaves this machine.\n"
          f"Fingerprint: {ledger.fingerprint(public)}\n"
          "Give the fingerprint to anyone who will check your receipts.")  # fmt: skip
    return 0


def _sign_heads_now() -> None:
    """Sign each chain's head at once, so a store with no write since still verifies."""
    from vesper.memory import sqlite as db
    from vesper.safety import ledger
    from vesper.safety.undo import UndoJournal

    traces, journal = _places()
    if traces.is_file():
        conn = _trace_conn(traces, read_only=False)
        try:
            if ledger.present(conn):
                with db.transaction(conn):
                    ledger.sign_head(conn, ledger.TRACES)
        finally:
            conn.close()
    if journal.is_file():
        with UndoJournal(journal.parent) as opened:
            ledger.resign(opened._db, ledger.JOURNAL)  # noqa: SLF001 - its own connection


def _check_receipt(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.safety import ledger, receipts

    # On this machine its own key is the one a receipt of vesper's must carry, said or not.
    expected = args.fingerprint
    if expected is None and (own := ledger.public_key()) is not None:
        expected = ledger.fingerprint(own)
    argv = [str(args.receipt)] + (["--fingerprint", expected] if expected else [])
    code = receipts.main(argv)
    if code != 0:
        return code
    return _against_this_machine(args.receipt)


def _against_this_machine(receipt: Path) -> int:
    """On the owner's machine, the receipt is also an anchor: do the records still hold what it
    names? (A record cut back to an older signed head is caught only this way.)"""
    import json

    from vesper.safety import ledger

    body = json.loads(receipt.read_text(encoding="utf-8"))
    traces, journal = _places()
    found: list[str] = []
    for path, chain, opener in ((traces, ledger.TRACES, _trace_conn),
                                (journal, ledger.JOURNAL, _journal_conn)):  # fmt: skip
        if path.is_file() and chain.name in (body.get("heads") or {}):
            conn = opener(path)
            try:
                found += ledger.against_receipt(conn, chain, body)
            finally:
                conn.close()
    for problem in found:
        print(f"ON THIS MACHINE: {problem}")
    return 3 if found else 0


def export(conn: Any, row: dict[str, Any], lines: list[str], destination: Path) -> int:
    """``vesper trace ID --receipt --export FILE``: the receipt lines just shown, signed, written
    through the undo journal as a new file. Exit code."""
    from vesper.memory.traces import new_trace_id
    from vesper.safety import ledger
    from vesper.safety.undo import UndoJournal

    if not destination.is_absolute():
        destination = Path.cwd() / destination
    if destination.exists():
        print(f"{destination} exists; a receipt is never written over a file.")
        return 2
    traces, journal_path = _places()
    from vesper.cli.store import store_key
    from vesper.memory import sqlite as db

    key = store_key(traces) if db.is_encrypted(traces) else None
    try:
        with UndoJournal(journal_path.parent) as journal:
            ledger.export_receipt(traces, journal_path, row["id"], lines=lines,
                                  destination=destination, key=key, journal=journal,
                                  journal_trace=new_trace_id())  # fmt: skip
    except ledger.LedgerError as error:
        print(error)
        return 2
    print(f"Receipt written to {destination} (signed; `vesper undo` takes the file back).")
    print(f"Fingerprint: {ledger.fingerprint(ledger.public_key())}")
    return 0
