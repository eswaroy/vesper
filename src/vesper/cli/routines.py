"""``vesper routines`` — the routines vesper keeps, and the owner's approval (2026-10-24, stage 4
of the task runner; ``memory/routines.py``; documents/task-runner.md).

    vesper routines                 every routine: its steps, and whether you approved it
    vesper routines show N          its steps, as they will be replayed
    vesper routines approve N       let it run ("run my <name> routine"); only typed here
    vesper routines remove N        forget it
    vesper routines record NAME     "watch me": the extension notes what you do in the browser
    vesper routines stop            stop watching; what was noted is kept, waiting for approval

A routine waiting for approval never runs. Nothing is noted in a password, code or card field.
"""

import argparse
import json
import time
from typing import Any

from vesper.cli.console import tolerant_stdout


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "routines", help="the routines vesper keeps, and your approval of each",
        description="List, show, approve or remove the routines vesper keeps, or record one by "
        "doing it yourself in the browser.",
    )  # fmt: skip
    sub = parser.add_subparsers(dest="routines_command", metavar="<action>")
    for action, words in (("show", "its steps"), ("approve", "let it run"),
                          ("remove", "forget it")):  # fmt: skip
        one = sub.add_parser(action, help=words)
        one.add_argument("number", type=int)
        one.set_defaults(handler=_one, action=action)
    record = sub.add_parser("record", help='"watch me": note what you do in the browser')
    record.add_argument("name", nargs="+")
    record.set_defaults(handler=_record)
    sub.add_parser("stop", help="stop watching and keep what was noted").set_defaults(
        handler=_stop)  # fmt: skip
    parser.set_defaults(handler=_list)


def _store() -> Any:
    from vesper.memory import routines

    return routines.RoutineStore(routines.default_path(), key=routines.store_key())


def _list(args: argparse.Namespace) -> int:
    tolerant_stdout()
    with _store() as store:
        kept = store.all()
    if not kept:
        print(
            "No routines yet. A task vesper finishes in the browser is kept as one, waiting "
            "for your approval; `vesper routines record NAME` keeps one you do yourself."
        )
        return 0
    for routine in kept:
        print(routine.said())
    print('\n`vesper routines approve N` lets one run; then say "run my <name> routine".')
    return 0


def _one(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.capabilities.actions.routines import _said

    with _store() as store:
        routine = store.get(args.number)
        if routine is None:
            print(f"There is no routine {args.number}: `vesper routines` lists them.")
            return 1
        if args.action == "approve":
            store.approve(routine.id)
            print(f'Approved: say "run my {routine.name} routine" to run it.')
        elif args.action == "remove":
            store.remove([routine.id])
            print(f"Removed the routine '{routine.name}'.")
        else:
            print(routine.said())
            if routine.phrase:
                print(f'  from the task: "{routine.phrase}"')
            for number, step in enumerate(routine.steps, 1):
                print(f"  {number}. {_said(step)}")
    return 0


def _recording_file() -> Any:
    from vesper.memory import routines

    return routines.default_dir() / "recording.json"


def _record(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import browserbridge

    name = " ".join(args.name)
    try:
        with browserbridge.connect() as bridge:
            bridge.ask("record", on=True)
    except browserbridge.BridgeError as error:
        print(f"Could not start watching: {error}.")
        return 1
    path = _recording_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"name": name, "started": time.time()}), encoding="utf-8")
    print(
        f"Watching the tab in front for '{name}': do the steps in the browser, then "
        "`vesper routines stop`. Nothing is noted in a password, code or card field."
    )
    return 0


def _stop(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import browserbridge
    from vesper.memory import routines

    path = _recording_file()
    if not path.is_file():
        print("Nothing is being watched: `vesper routines record NAME` starts.")
        return 1
    name = json.loads(path.read_text(encoding="utf-8")).get("name") or "watched routine"
    try:
        with browserbridge.connect() as bridge:
            noted = bridge.ask("record", on=False) or {}
    except browserbridge.BridgeError as error:
        print(f"Could not stop watching: {error}.")
        return 1
    path.unlink(missing_ok=True)  # vesper's own note of what it was watching, never a person's file
    steps = routines.from_watching(noted.get("steps") or [])
    if not steps:
        print("Nothing to keep: no click, typing or choice was noted.")
        return 1
    with _store() as store:
        routine = store.add(name, steps, source="watched")
    print(f"Kept as routine {routine.id}, '{routine.name}', {len(steps)} steps, waiting for your "
          f"approval: `vesper routines show {routine.id}`, then "
          f"`vesper routines approve {routine.id}`.")  # fmt: skip
    return 0
