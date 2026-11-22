"""``vesper places`` and ``vesper nodes``: the places the owner names, and what each paired phone
may tell vesper (2026-11-22; core/nodes.py, documents/openclaw-features.md).

    vesper places                   the places you named
    vesper places add NAME          name one: home, work, the gym (no address, no coordinates)
    vesper places remove NAME
    vesper nodes                    each paired phone and what it may tell vesper
    vesper nodes allow PHONE location   let it say when it arrives at or leaves a place (typed)
    vesper nodes deny PHONE [location]  stop it (a revoked phone loses everything at once)

The phone's own automation app knows where each place is and sends only its name and
"arrive" or "leave". A reminder said "when I get home" waits for that.
"""

import argparse
import sys
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_FAILED = 1


def register(subparsers: Any) -> None:
    places = subparsers.add_parser(
        "places", help="the places you name, for reminders like 'when I get home'",
    )  # fmt: skip
    places_sub = places.add_subparsers(dest="places_command")
    places.set_defaults(handler=_places)
    for name, text, handler in (("add", "name a place", _add), ("remove", "forget one", _remove)):
        one = places_sub.add_parser(name, help=text)
        one.add_argument("name", nargs="+")
        one.set_defaults(handler=handler)
    nodes = subparsers.add_parser(
        "nodes", help="what each paired phone may tell vesper (off until you allow it)",
    )  # fmt: skip
    nodes_sub = nodes.add_subparsers(dest="nodes_command")
    nodes.set_defaults(handler=_nodes)
    allow = nodes_sub.add_parser("allow", help="allow one ability for one phone (typed)")
    allow.add_argument("phone", help="its id, from vesper remote devices")
    allow.add_argument("ability", choices=("location",))
    allow.set_defaults(handler=_allow)
    deny = nodes_sub.add_parser("deny", help="stop one ability, or all, for one phone")
    deny.add_argument("phone")
    deny.add_argument("ability", nargs="?", choices=("location",))
    deny.set_defaults(handler=_deny)


def _places(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import nodes

    found = nodes.places()
    if not found:
        print("No places named. vesper places add home (then: vesper nodes allow PHONE location).")
        return 0
    print("Places: " + ", ".join(found))
    return 0


def _add(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import nodes

    try:
        name = nodes.add_place(" ".join(args.name))
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    print(f'Named "{name}". Your phone\'s automation app tells vesper when you arrive or leave '
          "(vesper nodes says how); vesper never holds where it is.")  # fmt: skip
    return 0


def _remove(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import nodes

    try:
        removed = nodes.remove_place(" ".join(args.name))
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    print("Removed." if removed else "That is not a place you named.")
    return 0 if removed else EXIT_FAILED


def _nodes(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.api.remote import Pairing
    from vesper.core import nodes

    phones = Pairing().listing()
    held = nodes.abilities()
    if not phones:
        print("No phone is paired: vesper remote on, then pair one from the page (:phone).")
        return 0
    for phone in phones:
        allowed = ", ".join(sorted(held.get(phone["id"], {}))) or "nothing beyond the page"
        print(f"  {phone['id']}  may tell vesper: {allowed}")
    print("vesper nodes allow PHONE location lets one say when it arrives at or leaves a place.")
    return 0


def _allow(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.api import remote
    from vesper.core import nodes

    if not sys.stdin.isatty():
        print("error: a phone's abilities are allowed at a terminal, by you", file=sys.stderr)
        return EXIT_FAILED
    if args.phone not in remote.Pairing().ids():
        print(f"error: no phone {args.phone}: vesper remote devices lists them", file=sys.stderr)
        return EXIT_FAILED
    print(
        f"Phone {args.phone} would {nodes.ABILITIES[args.ability]}, through your tailnet only "
        f"({', '.join(nodes.places()) or 'no places named yet: vesper places add home'})."
    )
    if input("Allow it? [y/N] ").strip().lower() not in ("y", "yes"):
        print("Nothing changed.")
        return 0
    key = nodes.allow(args.phone, args.ability)
    host = remote.described().get("host") or "<your laptop's tailnet name>"
    print("\nIn the phone's automation app, for each place, on arriving and on leaving:")
    print(f"  POST https://{host}{remote.NODE_PATH}")
    print(f"  header   {nodes.HEADER}: {key}")
    print('  body     {"place": "home", "event": "arrive"}   (or "leave")')
    print("\nThis key is shown once and never again (vesper keeps only its hash). Keep it in the "
          f"app only. vesper nodes deny {args.phone} stops it.")  # fmt: skip
    return 0


def _deny(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import nodes

    stopped = nodes.deny(args.phone, args.ability)
    print("Stopped: refused from its next event." if stopped else "It had nothing allowed.")
    return 0
