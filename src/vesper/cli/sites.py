"""``vesper sites`` — the sites vesper opens and searches by name (2026-10-24, stage 1 of the task
runner; ``core/sites.py``; documents/task-runner.md).

    vesper sites                    every site vesper knows by name: its address, its named pages,
                                    and whether "search <site> for ..." opens its own search
    vesper sites --json             the same, as JSON
    vesper sites find WORDS         where "go to WORDS" leads: the catalogue, a named page, or one
                                    of your bookmarks, and when two addresses share the name
    vesper sites bookmarks on|off   whether your browsers' bookmarks are read for names (on): their
                                    names and addresses only, on this computer, never the history
"""

import argparse
import json
from typing import Any

from vesper.cli.console import tolerant_stdout


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "sites", help="the sites vesper opens and searches by name, and your bookmarks switch",
        description="List the sites vesper knows by name, say where a name leads, or switch "
        "reading your browsers' bookmarks off or on.",
    )  # fmt: skip
    parser.add_argument("--json", action="store_true", help="print as JSON")
    sub = parser.add_subparsers(dest="sites_command", metavar="<action>")
    find = sub.add_parser("find", help='where "go to WORDS" leads')
    find.add_argument("words", nargs="+", help="a site's name, a named page, or a bookmark's")
    find.set_defaults(handler=_find)
    bookmarks = sub.add_parser("bookmarks", help="read your bookmarks for names (on) or not")
    bookmarks.add_argument("state", nargs="?", choices=("on", "off"))
    bookmarks.set_defaults(handler=_bookmarks)
    parser.set_defaults(handler=_list)


def _list(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import sites

    rows = [{"id": site.id, "names": list(site.names), "home": site.home,
             "searches": bool(site.search), "pages": sorted(site.pages),
             "in_vesper": site.tool} for site in sites.CATALOGUE]  # fmt: skip
    if args.json:
        print(json.dumps({"bookmarks": sites.read_settings()["bookmarks"], "sites": rows},
                         indent=1))  # fmt: skip
        return 0
    for row in rows:
        marks = ["searches"] if row["searches"] else []
        if row["in_vesper"]:
            marks.append(f"listed in vesper by {row['in_vesper']}")
        print(f"  {row['id']:<22} {row['home']}" + (f"  ({', '.join(marks)})" if marks else ""))
        others = [name for name in row["names"] if name != row["id"]]
        if others:
            print(f"  {'':<22} also: {', '.join(others)}")
        if row["pages"]:
            print(f"  {'':<22} pages: {', '.join(row['pages'])}")
    state = "on" if sites.read_settings()["bookmarks"] else "off"
    print(f"\n{len(rows)} sites. Your bookmarks are read for names too: {state} "
          f"(vesper sites bookmarks {'off' if state == 'on' else 'on'} to change).")  # fmt: skip
    return 0


def _find(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import sites

    words = " ".join(args.words)
    try:
        found = sites.place(words)
    except sites.Ambiguous as two:
        print(f'"{two.name}" names {len(two.places)} different addresses; say which:')
        for place in two.places:
            print(f"  {place.label}: {place.address}")
        return 1
    if found is None:
        hint = 'write the address itself ("go to example.com"), or see `vesper sites`'
        print(f'No site, named page or bookmark is called "{words}": {hint}.')
        return 1
    where = "from your bookmarks" if found.source == "bookmark" else "from vesper's list"
    print(f"{found.label}: {found.address}  ({where})")
    return 0


def _bookmarks(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import sites

    settings = sites.read_settings()
    if args.state is None:
        state = "on" if settings["bookmarks"] else "off"
        print(f"Your browsers' bookmarks are read for names: {state}.")
        return 0
    sites.write_settings({**settings, "bookmarks": args.state == "on"})
    if args.state == "on":
        print("Your bookmarks are read for names again (their names and addresses only, on this "
              "computer).")  # fmt: skip
    else:
        print("Your bookmarks are no longer read; only vesper's own list of sites is used.")
    return 0
