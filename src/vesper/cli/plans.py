"""``vesper plans``: the chains of capabilities vesper's plans keep completing (W04 item 8).

    vesper plans               the chains that ran and completed at least five times (counts)
    vesper plans --all         every chain a plan ran and completed, however often
    vesper plans draft N       write chain N as a draft COMPOSITE for you to complete and review

Reads the trace store read-only and prints counts, dates and capability ids, never your words.
A draft goes to data/reports/chains/ (never over a file) and does not load until you complete
it: vesper never registers a capability by itself.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from vesper.cli.console import tolerant_stdout


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "plans",
        help="the chains vesper's plans keep completing, and drafts of them for review",
        description="List the chains of capabilities that vesper's plans ran and completed "
        "at least five times, and write one as a draft COMPOSITE for you to complete and "
        "review. Reads the trace store; registers nothing.",
    )
    _arguments(parser)
    parser.set_defaults(handler=_run)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="vesper plans")
    _arguments(parser)
    return parser


def _arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("action", nargs="?", choices=("draft",), help="draft: write chain N")
    parser.add_argument("number", nargs="?", type=int, help="the chain's number, as listed")
    parser.add_argument("--all", action="store_true", help="every chain, however often it ran")
    parser.add_argument("--json", action="store_true", help="machine-readable output")


def _store_path() -> Path:
    from vesper.memory.traces import default_db_path

    return default_db_path()


def _chains() -> list[Any] | None:
    from vesper.cli.store import store_key
    from vesper.memory import chains
    from vesper.memory import sqlite as db

    path = _store_path()
    if not path.is_file():
        return None
    conn = db.connect(path, store_key(path), read_only=True)
    try:
        return chains.load(conn)
    finally:
        conn.close()


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.memory import chains as chain_store

    found = _chains()
    if found is None:
        print("There is no trace store yet: no plan has run.")
        return 0
    listed = found if args.all else chain_store.repeated(found)
    if args.action == "draft":
        if args.number is None or not 1 <= args.number <= len(listed):
            print(f"Say which chain: 1 to {len(listed)} (vesper plans lists them).",
                  file=sys.stderr)  # fmt: skip
            return 2
        from vesper.capabilities.registry import Registry

        try:
            path = chain_store.write_draft(listed[args.number - 1], Registry.load())
        except FileExistsError as error:
            print(f"Not written: {error.filename} is there already; nothing was changed.")
            return 1
        print(f"Draft written to {path}. Complete and review it before it can load.")
        return 0
    if args.json:
        print(json.dumps([chain.as_dict() for chain in listed], indent=2))
        return 0
    if not listed:
        floor = "" if args.all else f" {chain_store.MIN_OCCURRENCES} times or more"
        print(f"No chain of capabilities has run and completed{floor} yet.")
        return 0
    for number, chain in enumerate(listed, start=1):
        print(f"{number}. {' -> '.join(chain.capabilities)}")
        print(f"   {chain.count} times, on {chain.days} day(s), in {chain.conversations} "
              f"conversation(s); last {chain.as_dict()['last']}")  # fmt: skip
    print("\nvesper plans draft N writes one as a draft COMPOSITE for you to review.")
    return 0
