"""``vesper inbox``: what the phone handed in (W13). Reading and dismissing; running is the page's
Run, or the same words typed as a request, so a capture is never run by a command with no gate."""

import argparse
import sys
import time
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_FAILED = 1


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "inbox", help="what you kept from your phone, waiting for you",
        description="Ideas, notes and voice notes handed in from the phone. Nothing here runs by "
        "itself: press Run on the page, where it goes through the usual questions.",
    )  # fmt: skip
    parser.add_argument("--all", action="store_true", help="finished and dismissed ones too")
    sub = parser.add_subparsers(dest="inbox_command", metavar="<action>")
    dismiss = sub.add_parser("dismiss", help="put one away (it can be brought back)")
    dismiss.add_argument("number", type=int)
    dismiss.set_defaults(handler=_dismiss)
    parser.set_defaults(handler=_list)


def _list(args: argparse.Namespace) -> int:
    from vesper.memory import inbox

    tolerant_stdout()
    if not inbox.default_path().is_file():
        print("Nothing was handed in yet.")
        return 0
    with inbox.InboxStore(key=inbox.store_key()) as store:
        kept = store.all(None if args.all else ("new", "running"))
    if not kept:
        print("Nothing is waiting.")
        return 0
    now = time.time()
    for capture in kept:
        item = capture.as_item(now)
        days = item["age_s"] // 86400
        when = f"{days} days ago" if days else f"{item['age_s'] // 3600} h ago"
        said = item["words"] or f"(shared) {item['shared'][:60]}"
        state = "too old to run" if item["expired"] else item["state"]
        print(f"  {item['id']:>4}  [{item['kind']}, {when}, {state}] {said[:100]}")
    return 0


def _dismiss(args: argparse.Namespace) -> int:
    from vesper.memory import inbox

    tolerant_stdout()
    with inbox.InboxStore(key=inbox.store_key()) as store:
        done = store.dismiss(args.number)
    if not done:
        print(f"error: {args.number} is not waiting", file=sys.stderr)
        return EXIT_FAILED
    print(f"Put away: {args.number}.")
    return 0
