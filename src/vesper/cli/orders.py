"""``vesper orders``: standing orders (2026-11-22; core/orders.py, documents/openclaw-features.md).

    vesper orders                 the orders kept, their times and states
    vesper orders approve N       check order N only reads, then run it at its times (typed)
    vesper orders resume N        the same, for an order stopped or paused
    vesper orders stop N          stop it
    vesper orders remove N        forget it

An order is said in words ("every weekday at 8am, is CI passing on eswaroy/vesper") and kept
waiting. Approving is typed here, never from words, a phone or a voice: a dry run of its words
shows the one tool they reach, and only a tool that asks nobody and changes nothing is accepted.
Orders run in vesper core (vesper core start).
"""

import argparse
import sys
import time
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_FAILED = 1


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "orders", help="standing orders: a question vesper asks for you on a schedule",
        description="Standing orders are said in words and kept waiting; approve one here.",
    )  # fmt: skip
    sub = parser.add_subparsers(dest="orders_command")
    parser.set_defaults(handler=_list)
    sub.add_parser("list", help="the orders kept").set_defaults(handler=_list)
    for name, text in (("approve", "check it only reads, then run it at its times"),
                       ("resume", "start a stopped or paused order again"),
                       ("stop", "stop it"), ("remove", "forget it")):  # fmt: skip
        one = sub.add_parser(name, help=text)
        one.add_argument("number", type=int)
        one.set_defaults(handler={"approve": _approve, "resume": _approve, "stop": _stop,
                                  "remove": _remove}[name])  # fmt: skip


def _store() -> Any:
    from vesper.memory import orders

    return orders.OrderStore(key=orders.store_key())


def _list(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import gateway
    from vesper.memory import orders

    store = orders.open_if_any(key=orders.store_key())
    found = []
    if store is not None:
        with store:
            found = store.listed(every=True)
    if not found:
        print('No standing orders. Say one: "every weekday at 8am, is CI passing on '
              'eswaroy/vesper".')  # fmt: skip
        return 0
    for order in found:
        print(f'{order.id:>3}. {order.said}: "{order.request}"')
        line = f"     {order.state}"
        if order.state == "active":
            line += f", runs {order.capability}, next {_when(order.next_due)}"
        if order.state == "pending":
            line += f": vesper orders approve {order.id}"
        if order.why:
            line += f" ({order.why})"
        if order.last_run:
            line += f"; last ran {_when(order.last_run)}: {order.last_outcome}"
        print(line)
    if any(o.state == "active" for o in found) and gateway.running() is None:
        print("Orders run in vesper core, which is not running: vesper core start.")
    return 0


def _when(ts: float) -> str:
    return time.strftime("%a %d %b %H:%M", time.localtime(ts))


def _approve(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.cli.session import open_session
    from vesper.core import orders as ordering

    if not sys.stdin.isatty():
        print("error: a standing order is approved at a terminal, by you", file=sys.stderr)
        return EXIT_FAILED
    with _store() as store:
        order = store.get(args.number)
    if order is None:
        print(f"error: there is no standing order {args.number}", file=sys.stderr)
        return EXIT_FAILED
    print(f'Order {order.id}: {order.said}, "{order.request}". Checking what it reaches...')
    with open_session("cli") as session:
        capability, why = ordering.check(session, order.request)
    if not capability:
        print(f"Not approved: {why}.")
        return EXIT_FAILED
    print(f"It reaches {capability}, which asks nobody and changes nothing. It will run "
          f"{order.said} while vesper core runs, and say what it finds.")  # fmt: skip
    if input("Approve it? [y/N] ").strip().lower() not in ("y", "yes"):
        print("Nothing changed.")
        return 0
    with _store() as store:
        approved = store.approve(order.id, capability)
    print(f"Approved: next run {_when(approved.next_due)}. vesper orders stop {order.id} stops it.")
    from vesper.core import gateway

    if gateway.running() is None:
        print("vesper core is not running: vesper core start (or vesper core startup on).")
    return 0


def _stop(args: argparse.Namespace) -> int:
    tolerant_stdout()
    with _store() as store:
        order = store.get(args.number)
        if order is None:
            print(f"error: there is no standing order {args.number}", file=sys.stderr)
            return EXIT_FAILED
        store.set_state(order.id, "stopped", "stopped by you")
    print(f"Standing order {order.id} stopped. vesper orders resume {order.id} starts it again.")
    return 0


def _remove(args: argparse.Namespace) -> int:
    tolerant_stdout()
    with _store() as store:
        removed = store.forget_ids([args.number])
    print(f"Standing order {args.number} removed." if removed
          else f"There is no standing order {args.number}.")  # fmt: skip
    return 0 if removed else EXIT_FAILED
