"""``vesper sources`` — the trusted sources vesper reads, and the owner's switches (2026-10-24;
``core/sources.py`` is the registry, documents/trusted-sources.md the record).

    vesper sources                      the sources vesper reads, on or off, and whether questions
                                        of fact are answered from them
    vesper sources --all [--field F]    every catalogued site too: the best of each field
    vesper sources --json               the same, as JSON
    vesper sources off NAME | on NAME   stop or start reading one source (wikipedia, nist, ...)
    vesper sources grounding off | on   stop or start answering questions of fact from them

Switching a source off means its words are never sent to it; nothing else changes.
"""

import argparse
import json
from typing import Any

from vesper.cli.console import tolerant_stdout


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "sources", help="the trusted sources vesper looks facts up in, and your switches",
        description="List the trusted sources (the most accurate site of each field), and switch "
        "one off or on, or stop answering questions of fact from them.",
    )  # fmt: skip
    parser.add_argument("--all", action="store_true", help="every catalogued site too")
    parser.add_argument("--field", default="", help="only one field (physics, history, ...)")
    parser.add_argument("--json", action="store_true", help="print as JSON")
    sub = parser.add_subparsers(dest="sources_command", metavar="<action>")
    for state in ("on", "off"):
        one = sub.add_parser(state, help=f"switch one source {state}")
        one.add_argument("name", help="the source's id, as listed")
        one.set_defaults(handler=_switch, state=state)
    grounding = sub.add_parser("grounding", help="answer questions of fact from the sources")
    grounding.add_argument("state", choices=("on", "off"))
    grounding.set_defaults(handler=_grounding)
    parser.set_defaults(handler=_list)


def _list(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import sources

    settings = sources.read_settings()
    off = frozenset(settings["off"])
    field = args.field.strip().lower()
    if field and field not in sources.FIELDS:
        print(f"no field {field!r}; fields: {', '.join(sources.FIELDS)}")
        return 1
    rows = [source.as_row(off) for source in (sources.SOURCES if args.all or field
                                              else sources.WIRED)]  # fmt: skip
    if field:
        rows = [row for row in rows if field in row["fields"]]
    if args.json:
        print(json.dumps({"grounding": settings["grounding"], "sources": rows}, indent=1))
        return 0
    state = "on" if settings["grounding"] else "off"
    print(f"Questions of fact answered from these sources, with citations: {state} "
          f"(vesper sources grounding {'off' if state == 'on' else 'on'} to change).")  # fmt: skip
    print()
    for row in rows:
        mark = ("on " if row["on"] else "off") if row["wired"] else "   "
        print(f"  {mark}  {row['id']:<17} {row['name']}  {row['home']}")
        print(f"        {', '.join(row['fields'])}: {row['why']}")
        if row["note"]:
            print(f"        {row['note']}")
    if not (args.all or field):
        print("\nvesper sources --all lists the best site of every field, read by vesper or not.")
    return 0


def _switch(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import sources

    name = args.name.strip().lower()
    if name not in sources.LOOKUP_SOURCES:
        print(f"{name!r} is not a source vesper reads; these are: "
              f"{', '.join(sources.LOOKUP_SOURCES)}")  # fmt: skip
        return 1
    settings = sources.read_settings()
    off = set(settings["off"])
    off.discard(name) if args.state == "on" else off.add(name)
    sources.write_settings({"grounding": settings["grounding"], "off": sorted(off)})
    print(f"{sources.BY_ID[name].name} is {args.state}.")
    return 0


def _grounding(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import sources

    settings = sources.read_settings()
    sources.write_settings({"grounding": args.state == "on", "off": settings["off"]})
    if args.state == "on":
        print("Questions of fact are answered from the trusted sources, with citations.")
    else:
        print("Questions of fact are answered by a model alone again; vesper sources grounding on "
              "brings the sources back.")  # fmt: skip
    return 0
