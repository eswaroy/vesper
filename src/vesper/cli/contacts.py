"""Owner-maintained local contacts and explicit optional Google Contacts lookup."""

import argparse
import json
import sys
from typing import Any

from vesper.capabilities.errors import PreconditionError


def trace_path():
    from vesper.memory.traces import default_db_path

    return default_db_path()


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser("contacts", help="local address book and optional Google lookup")
    parser.set_defaults(handler=_list)
    sub = parser.add_subparsers(dest="contacts_command")
    add = sub.add_parser("add", help="explicitly keep a name and written addresses locally")
    add.add_argument("name")
    add.add_argument("addresses", nargs="+")
    add.add_argument("--alias", action="append", default=[])
    add.set_defaults(handler=_change)
    remove = sub.add_parser(
        "remove", help="remove a local contact entry; existing drafts stay bound"
    )
    remove.add_argument("number", type=int)
    remove.add_argument("--yes", action="store_true")
    remove.set_defaults(handler=_change)
    for action in ("find", "google"):
        lookup = sub.add_parser(
            action,
            help="exact local lookup"
            if action == "find"
            else "explicit search of your saved Google Contacts",
        )
        lookup.add_argument("query")
        lookup.set_defaults(handler=_lookup)


def _lookup(args: argparse.Namespace) -> int:
    from vesper.cli.main import main

    words = (
        f"find contact {args.query}"
        if args.contacts_command == "find"
        else f"search google contacts for {args.query}"
    )
    return main(["run", words])


def _list(args: argparse.Namespace) -> int:
    from vesper.memory.contacts import ContactStore, default_path, store_key

    if not default_path().is_file():
        print("No local contacts. Use `vesper contacts add NAME ADDRESS [--alias ALIAS]`.")
        return 0
    with ContactStore(key=store_key()) as store:
        for contact in store.all():
            print(f"{contact.id}. {contact.name}: {', '.join(contact.addresses)}")
    print("Google Contacts is optional: `vesper google auth --with contacts` at your terminal.")
    return 0


def _change(args: argparse.Namespace) -> int:
    from vesper.memory.contacts import ContactStore, store_key
    from vesper.memory.traces import TraceRecord, TraceWriter

    if args.contacts_command == "remove" and not args.yes:
        answer = input(f"Remove local contact {args.number}? Existing drafts stay bound. [y/N] ")
        if answer.strip().lower() not in {"y", "yes"}:
            print("Kept.")
            return 0
    try:
        with TraceWriter(trace_path(), key=store_key()) as writer:
            intent = TraceRecord(
                entry_point="cli",
                executed=f"maintenance.contacts.{args.contacts_command}",
                route="tool",
                tier="tool",
                outcome="needs_input",
                sensitivity="HIGH",
                retention_class="HIGH",
                decision_detail={"contacts": {"state": "started"}},
            )
            if not writer.submit(intent) or not writer.durable(intent.id):
                raise PreconditionError("contact operation could not be traced; nothing changed")
            error = None
            result = {}
            try:
                with ContactStore(key=store_key()) as store:
                    if args.contacts_command == "add":
                        number = store.add(
                            args.name, args.addresses, aliases=args.alias, source_trace_id=intent.id
                        )
                        result = {"contact_id": number}
                    else:
                        result = {"removed": int(store.remove(args.number))}
            except Exception as failure:  # noqa: BLE001 - terminal receipt is mandatory on failure
                error = failure
            terminal = TraceRecord(
                entry_point="cli",
                parent_id=intent.id,
                executed=intent.executed,
                route="tool",
                tier="tool",
                sensitivity="HIGH",
                retention_class="HIGH",
                outcome="failed" if error else "executed",
                output_text=json.dumps(result),
                error=type(error).__name__ if error else None,
                decision_detail={"contacts": {"state": "failed" if error else "completed"}},
            )
            if not writer.submit(terminal) or not writer.durable(terminal.id):
                raise PreconditionError(
                    "contact state may have changed; its final receipt is missing"
                )
            if error:
                raise error
        print("Contact kept locally." if args.contacts_command == "add" else "Contact removed.")
        return 0
    except Exception as error:  # noqa: BLE001 - no addresses/credential values in command errors
        message = str(error) if isinstance(error, PreconditionError) else type(error).__name__
        print(
            f"vesper contacts: {message}",
            file=sys.stderr,
        )
        return 1
