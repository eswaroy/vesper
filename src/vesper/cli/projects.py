"""``vesper projects`` — the owner's projects (2026-10-17, feature 7 of the engineer features).

    vesper projects                          the projects, the active one marked (nothing read but
                                             vesper's own store)
    vesper projects switch NAME [FOLDER]     work on a project now; with a folder, start it
    vesper projects decisions [NAME]         the decisions logged, newest first
    vesper projects standup [NAME]           what happened since the last working day
    vesper projects remove NAME [--yes]      forget a project and its decisions (asks first; its
                                             folder is never touched)

The same in words: "switch to the atlas project", "log a decision: ...", "give me a standup".
Each command runs the capability's own handler (``capabilities/tools/projects.py``).
"""

import argparse
from typing import Any

from vesper.cli.console import tolerant_stdout


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "projects", help="the owner's projects: switch, decisions, standup",
        description="List the projects, switch to one (or start one in a folder), or show a "
        "project's decisions or its standup.",
    )  # fmt: skip
    sub = parser.add_subparsers(dest="projects_command", metavar="<action>")
    switch = sub.add_parser("switch", help="work on a project now; with a folder, start it")
    switch.add_argument("name")
    switch.add_argument("folder", nargs="?", default="", help="the folder, to start a project")
    switch.set_defaults(handler=_switch)
    decisions = sub.add_parser("decisions", help="the decisions logged, newest first")
    decisions.add_argument("name", nargs="?", default="", help="a project; else the active one")
    decisions.set_defaults(handler=_decisions)
    standup = sub.add_parser("standup", help="what happened since the last working day")
    standup.add_argument("name", nargs="?", default="", help="a project; else the active one")
    standup.set_defaults(handler=_standup)
    remove = sub.add_parser("remove", help="forget a project and its decisions (asks first)")
    remove.add_argument("name")
    remove.add_argument("--yes", action="store_true", help="do not ask first")
    remove.set_defaults(handler=_remove)
    parser.set_defaults(handler=_list)


def _refused(error: Exception) -> int:
    print(f"Not done: {error}")
    return 1


def _list(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.capabilities.tools.projects import projects_now

    found = projects_now()
    if not found["projects"]:
        print('No project yet. Start one: vesper projects switch NAME FOLDER, or say "start a '
              'project called NAME in FOLDER".')  # fmt: skip
        return 0
    for name, root, decisions in found["projects"]:
        mark = "*" if name == found["active"] else " "
        print(f"{mark} {name}  {root}  ({decisions} decision{'s' if decisions != 1 else ''})")
    return 0


def _switch(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.capabilities.errors import CapabilityError, PreconditionError
    from vesper.capabilities.tools import projects

    try:
        found = projects.switch(args.name, args.folder)
    except (CapabilityError, PreconditionError) as error:
        return _refused(error)
    print(found["said"])
    return 0


def _decisions(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.capabilities.errors import CapabilityError, PreconditionError
    from vesper.capabilities.tools import projects

    try:
        found = projects.decisions(project=args.name)
    except (CapabilityError, PreconditionError) as error:
        return _refused(error)
    print(found["said"])
    for row in found["decisions"]:
        print(f"  {row}")
    return 0


def _remove(args: argparse.Namespace) -> int:
    """The project and every decision logged for it; its folder is never touched. Only typed."""
    tolerant_stdout()
    from vesper.memory.projects import open_if_any, store_key

    store = open_if_any(key=store_key())
    found = store.find(args.name) if store is not None else None
    if store is None or found is None:
        if store is not None:
            store.close()
        print(f"Not done: vesper has no project called {args.name}")
        return 1
    with store:
        count = len(store.decisions(found.id))
        if not args.yes:
            try:
                answer = input(f"Forget the project {found.name} and its {count} decision"
                               f"{'s' if count != 1 else ''}, its scoped memories and their "
                               "source history and stored results for good? Its folder stays as it "
                               "is. [y/N] ")  # fmt: skip
            except (EOFError, KeyboardInterrupt):
                answer = ""
            if answer.strip().lower() not in {"y", "yes"}:
                print("Kept.")
                return 0
        from vesper.cli.memory import erasure_report
        from vesper.memory.facts import FactError
        from vesper.memory.maintenance import erase_project

        reports = []
        try:
            erase_project(found.id, reports=reports)
        except FactError as error:
            return _refused(error)
        store.remove(projects=[found.id])
    print(f"Forgot the project {found.name}; {found.root} is untouched.")
    return 0 if erasure_report(reports) else 1


def _standup(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.capabilities.errors import CapabilityError, PreconditionError
    from vesper.capabilities.tools import projects

    try:
        found = projects.standup(project=args.name)
    except (CapabilityError, PreconditionError) as error:
        return _refused(error)
    print(found["said"])
    for heading, rows in (("Commits", found["commits"]), ("Decisions", found["decisions"]),
                          ("Handed to the coding agent", found["agents"])):  # fmt: skip
        if rows:
            print(f"\n{heading}")
            for row in rows:
                print(f"  {row}")
    return 0
