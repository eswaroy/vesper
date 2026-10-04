"""``vesper memory`` — what you asked vesper to remember (Phase 5, Revision 5).

    vesper memory               every fact kept, numbered
    vesper memory forget N      remove fact N (asks first, unless --yes)

Facts are kept only when you say "remember that ..." (``vesper "remember that I prefer short
answers"``), and used in later answers a model gives when they are relevant. Nothing else is
remembered: not your requests, not your conversations.
"""

import argparse
import sys
from datetime import datetime
from typing import Any


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "memory",
        help='what you asked vesper to remember ("remember that ..."), and forgetting it',
        description='The facts and preferences kept on an explicit "remember that ...".',
    )
    sub = parser.add_subparsers(dest="memory_command", metavar="<action>")
    parser.set_defaults(handler=_list)
    forget = sub.add_parser("forget", help="remove one fact")
    forget.add_argument("number", type=int)
    forget.add_argument("--yes", action="store_true", help="do not ask first")
    forget.set_defaults(handler=_forget)


def open_facts() -> Any:
    from vesper.cli.store import store_key
    from vesper.memory.facts import default_path, open_if_any
    from vesper.memory.traces import default_db_path

    if not default_path().is_file():
        return None
    return open_if_any(key=store_key(default_db_path()))


def _list(args: argparse.Namespace) -> int:
    store = open_facts()
    facts = store.all() if store is not None else []
    if store is not None:
        store.close()
    if not facts:
        print('Nothing is remembered. Say "remember that ..." to keep a fact or a preference.')
        return 0
    for fact in facts:
        when = datetime.fromtimestamp(fact.created_at).strftime("%Y-%m-%d")
        kept = "" if fact.sensitivity == "NORMAL" else "  (personal: never sent off this machine)"
        print(f"  {fact.id:>3}. {fact.text}  [{when}]{kept}")
    return 0


def _forget(args: argparse.Namespace) -> int:
    store = open_facts()
    if store is None:
        print("Nothing is remembered.")
        return 0
    with store:
        fact = next((f for f in store.all() if f.id == args.number), None)
        if fact is None:
            print(f"vesper memory: there is no fact {args.number}", file=sys.stderr)
            return 1
        if not args.yes:
            answer = input(f"Forget {fact.text!r}? [y/N] ")
            if answer.strip().lower() not in {"y", "yes"}:
                print("Kept.")
                return 0
        store.remove([fact.id])
    print(f"Forgotten: {fact.text}")
    return 0
