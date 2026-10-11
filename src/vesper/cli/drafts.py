"""``vesper drafts`` — the mail drafts kept on this machine (2026-10-09).

    vesper drafts              the drafts kept, each with its number
    vesper drafts --all        sent ones too
    vesper drafts show N       one draft in full
    vesper drafts revert N     put back what draft N was before its last change
    vesper drafts delete N     remove a draft for good (asks first)

A draft is kept when you ask ("draft an email to someone@example.com saying ...", or "write an
email to the team about friday" and a model writes it). It never reaches Gmail's Drafts folder;
"send it" or "send draft N" sends it, and vesper always asks first. "make it shorter" changes it
(a model again), keeping the earlier words for ``revert``.
"""

import argparse
import sys
from typing import Any


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "drafts",
        help='your mail drafts, kept on this machine ("write an email to ..."): list, show, '
        "revert, delete",
        description="The email drafts kept on this machine. 'send draft N' sends one (it asks).",
    )
    parser.add_argument("--all", action="store_true", help="sent ones too")
    parser.set_defaults(handler=_list)
    sub = parser.add_subparsers(dest="drafts_command", metavar="<action>")
    show = sub.add_parser("show", help="one draft in full")
    show.add_argument("number", type=int)
    show.set_defaults(handler=_show)
    revert = sub.add_parser("revert", help="put back what it was before its last change")
    revert.add_argument("number", type=int)
    revert.set_defaults(handler=_revert)
    delete = sub.add_parser("delete", help="remove one for good")
    delete.add_argument("number", type=int)
    delete.add_argument("--yes", action="store_true", help="do not ask first")
    delete.set_defaults(handler=_delete)


def open_drafts() -> Any:
    from vesper.cli.store import store_key
    from vesper.memory.drafts import default_path, open_if_any
    from vesper.memory.traces import default_db_path

    if not default_path().is_file():
        return None
    return open_if_any(key=store_key(default_db_path()))


def listing(include_sent: bool = False) -> list[dict[str, Any]]:
    """The drafts as the command lists them (and the web page shows them)."""
    store = open_drafts()
    if store is None:
        return []
    with store:
        drafts = store.all() if include_sent else store.all("kept")
    return [draft.as_item() for draft in drafts]


def _list(args: argparse.Namespace) -> int:
    shown = listing(args.all)
    if not shown:
        print('No drafts. Say "draft an email to someone@example.com saying ..." to keep one.')
        return 0
    for item in shown:
        subject = f"'{item['subject']}'" if item["subject"] else "(no subject)"
        state = "" if item["status"] == "kept" else f"  [{item['status']}]"
        print(f"  {item['id']:>3}. to {_to(item['to'])}: {subject}, "
              f"{item['characters']} characters{state}")  # fmt: skip
    print("\nSay 'send draft N' to send one (vesper asks first).")
    return 0


def _show(args: argparse.Namespace) -> int:
    store = open_drafts()
    found = None
    if store is not None:
        with store:
            found = store.get(args.number)
    if found is None:
        print(f"vesper drafts: there is no draft {args.number}", file=sys.stderr)
        return 1
    print(f"Draft {found.id} ({found.status})\n  to:      {_to(found.to)}")
    print(f"  subject: {found.subject or '(no subject)'}\n\n{found.body}")
    return 0


def _delete(args: argparse.Namespace) -> int:
    store = open_drafts()
    if store is None:
        print("There are no drafts.")
        return 0
    with store:
        found = store.get(args.number)
        if found is None:
            print(f"vesper drafts: there is no draft {args.number}", file=sys.stderr)
            return 1
        if not args.yes:
            answer = input(f"Delete draft {found.id} to {_to(found.to)} for good? [y/N] ")
            if answer.strip().lower() not in {"y", "yes"}:
                print("Kept.")
                return 0
        store.remove([found.id])
    print(f"Deleted draft {found.id}.")
    return 0


def _revert(args: argparse.Namespace) -> int:
    store = open_drafts()
    if store is None:
        print("There are no drafts.")
        return 0
    with store:
        found = store.get(args.number)
        if found is None:
            print(f"vesper drafts: there is no draft {args.number}", file=sys.stderr)
            return 1
        if found.status != "kept":
            print(f"vesper drafts: draft {found.id} was sent already", file=sys.stderr)
            return 1
        earlier = store.revert(found.id)
    if earlier is None:
        print(f"Draft {found.id} has not been changed: there is nothing to put back.")
        return 0
    print(f"Draft {earlier.id} is back as it was.\n  subject: {earlier.subject or '(no subject)'}")
    print(f"\n{earlier.body}")
    return 0


def _to(people: Any) -> str:
    return ", ".join(people) if people else "nobody yet"
