"""``vesper reminders`` — your reminders and tasks (2026-10-09).

    vesper reminders              the open ones: overdue and due first, each with its number
    vesper reminders --all        every one, done and cancelled too
    vesper reminders done N       mark reminder N done
    vesper reminders cancel N     cancel reminder N
    vesper reminders reopen N     open reminder N again (after done or cancel)
    vesper reminders delete N     remove reminder N and its words for good (asks first)

Reminders are kept when you ask for one ("remind me to ...", "add a task: ..."); the same words
work at the prompt and on the web page. They live in vesper's own store on this machine; no
alert fires at the due time, and the morning briefing counts the ones that are due.
"""

import argparse
import sys
from datetime import datetime
from typing import Any


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "reminders",
        help='your reminders and tasks ("remind me to ..."): list, done, cancel, reopen',
        description='The reminders and tasks kept when you asked ("remind me to ...", '
        '"add a task: ...").',
    )
    parser.add_argument("--all", action="store_true", help="done and cancelled ones too")
    parser.set_defaults(handler=_list)
    sub = parser.add_subparsers(dest="reminders_command", metavar="<action>")
    for name, status, about in (("done", "done", "mark one done"),
                                ("cancel", "cancelled", "cancel one"),
                                ("reopen", "open", "open one again")):  # fmt: skip
        action = sub.add_parser(name, help=about)
        action.add_argument("number", type=int)
        action.set_defaults(handler=_status, status=status)
    delete = sub.add_parser("delete", help="remove one and its words for good")
    delete.add_argument("number", type=int)
    delete.add_argument("--yes", action="store_true", help="do not ask first")
    delete.set_defaults(handler=_delete)


def open_reminders() -> Any:
    from vesper.cli.store import store_key
    from vesper.memory.reminders import default_path, open_if_any
    from vesper.memory.traces import default_db_path

    if not default_path().is_file():
        return None
    return open_if_any(key=store_key(default_db_path()))


def _list(args: argparse.Namespace) -> int:
    from vesper.memory.reminders import ordered

    store = open_reminders()
    reminders = store.all() if store is not None else []
    if store is not None:
        store.close()
    shown = reminders if args.all else [r for r in reminders if r.status == "open"]
    if not shown:
        print('No reminders. Say "remind me to ..." or "add a task: ..." to keep one.')
        return 0
    now = datetime.now()
    for reminder in ordered(shown, now):
        item = reminder.as_item(now)
        late = ", overdue" if item["overdue"] else ""
        due = f"  (due {item['due']}{late})" if item["due"] else ""
        state = f"  [{reminder.status}]" if reminder.status != "open" else ""
        kept = "" if reminder.sensitivity == "NORMAL" else "  (personal: stays on this machine)"
        print(f"  {reminder.id:>3}. {reminder.text}{due}{state}{kept}")
    return 0


def _status(args: argparse.Namespace) -> int:
    store = open_reminders()
    if store is None:
        print("There are no reminders.")
        return 0
    with store:
        found = store.get(args.number)
        if found is None:
            print(f"vesper reminders: there is no reminder {args.number}", file=sys.stderr)
            return 1
        if found.status == args.status:
            print(f"Reminder {found.id} is {found.status} already: {found.text}")
            return 0
        changed = store.set_status(found.id, args.status)
    print(f"Reminder {changed.id} is {changed.status}: {changed.text}")
    return 0


def _delete(args: argparse.Namespace) -> int:
    store = open_reminders()
    if store is None:
        print("There are no reminders.")
        return 0
    with store:
        found = store.get(args.number)
        if found is None:
            print(f"vesper reminders: there is no reminder {args.number}", file=sys.stderr)
            return 1
        if not args.yes:
            answer = input(f"Delete {found.text!r} for good? [y/N] ")
            if answer.strip().lower() not in {"y", "yes"}:
                print("Kept.")
                return 0
        store.remove([found.id])
    print(f"Deleted: {found.text}")
    return 0
