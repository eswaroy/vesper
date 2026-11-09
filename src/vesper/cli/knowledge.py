"""``vesper knowledge``: the library from a terminal (P2).

vesper knowledge                 what is there, and what was held back
vesper knowledge add PATH        include a file or a folder (add --all for a large folder)
vesper knowledge remove N        take a source out of every table
vesper knowledge gaps            what the library could not answer
vesper knowledge implicit on|off answer ordinary questions from it (off until you say)
vesper knowledge build           finish meaning search for what is waiting (plugged in only)
"""

import argparse
import sys
from pathlib import Path


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "knowledge", help="the library of books and papers: add, list, remove"
    )
    sub = parser.add_subparsers(dest="action")
    parser.set_defaults(handler=_list)
    add = sub.add_parser("add", help="include a file or a folder")
    add.add_argument("path")
    add.add_argument("--all", action="store_true", help="take a folder over 20 files or 1 GB")
    add.set_defaults(handler=_add)
    remove = sub.add_parser("remove", help="remove a source by its number")
    remove.add_argument("source")
    remove.set_defaults(handler=_remove)
    build = sub.add_parser("build", help="finish meaning search (plugged in only)")
    build.set_defaults(handler=_build)
    implicit = sub.add_parser("implicit", help="answer ordinary questions from the library")
    implicit.add_argument("state", nargs="?", choices=["on", "off"])
    implicit.set_defaults(handler=_implicit)
    gaps = sub.add_parser("gaps", help="questions the library could not answer")
    gaps.set_defaults(handler=_gaps)


def _list(args: argparse.Namespace) -> int:
    from vesper.capabilities.tools import knowledge

    print(knowledge.listing()["said"])
    print(knowledge.status()["said"])
    return 0


def _add(args: argparse.Namespace) -> int:
    from vesper.capabilities.tools import knowledge

    root = Path(args.path)
    if not root.is_absolute():
        print("error: give the full path; vesper never guesses where a file is", file=sys.stderr)
        return 2
    print(knowledge.add(str(root), all=args.all)["said"])
    return 0


def _remove(args: argparse.Namespace) -> int:
    from vesper.capabilities.errors import CapabilityError
    from vesper.capabilities.tools import knowledge

    try:
        print(knowledge.remove(args.source)["said"])
    except CapabilityError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    return 0


def _build(args: argparse.Namespace) -> int:
    """Typed by the owner, plugged in. Stops on battery or low memory and resumes when run again."""
    from vesper.capabilities.tools import knowledge
    from vesper.core import power
    from vesper.memory.knowledge import ingest, vectors

    def stop() -> str | None:
        state = power.read()
        if state is None or state.on_battery:
            return "the laptop is not plugged in"
        if vectors.free_gb() < vectors.MIN_FREE_GB:
            return "too little memory is free"
        return None

    why = stop()
    if why:
        print(f"Not started: {why}.", file=sys.stderr)
        return 2
    with knowledge._store() as store:
        done = ingest.embed_missing(store, knowledge._embedder(), stop=stop)
    print(f"{done['made']} passages can now be found by meaning.")
    if done["stopped"]:
        print(f"Stopped: {done['stopped']}. Run it again to carry on.")
    return 0


def _gaps(args: argparse.Namespace) -> int:
    from vesper.memory.knowledge import store as library

    with library.KnowledgeStore(key=library.store_key()) as store:
        rows = store.gaps()
    print(f"{len(rows)} questions the library could not answer." if rows else "No gaps yet.")
    for row in rows[:40]:
        print(f"  {row['reason']}")
    return 0


def _implicit(args: argparse.Namespace) -> int:
    from vesper.core import knowledge_answer as ka

    if args.state:
        ka.set_implicit(args.state == "on")
    state = "on" if ka.implicit_on() else "off"
    print(f"Ordinary questions answered from the library: {state}.")
    return 0
