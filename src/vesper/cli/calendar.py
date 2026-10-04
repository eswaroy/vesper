"""``vesper calendar`` — the calendar files vesper may read (Phase 5, read-only).

    vesper calendar                 the registered files
    vesper calendar add FILE        read this .ics file (an export or a synced copy)
    vesper calendar remove FILE     stop reading it

Then ask: ``vesper "what's on my calendar today"`` (``calendar.agenda``). vesper only ever reads
these files; adding an event is not something it does.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "calendar",
        help="the calendar (.ics) files vesper may read; it never writes them",
        description="Register the .ics files `what's on my calendar` reads. Read-only.",
    )
    sub = parser.add_subparsers(dest="calendar_command", metavar="<action>")
    parser.set_defaults(handler=_list)
    add = sub.add_parser("add", help="read this .ics file")
    add.add_argument("file", type=Path)
    add.set_defaults(handler=_add)
    remove = sub.add_parser("remove", help="stop reading this .ics file")
    remove.add_argument("file", type=Path)
    remove.set_defaults(handler=_remove)


def _save(files: list[Path]) -> None:
    from vesper.capabilities.tools.calendar import sources_path

    path = sources_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"files": [str(p) for p in files]}, indent=2), encoding="utf-8")


def _list(args: argparse.Namespace) -> int:
    from vesper.capabilities.tools.calendar import registered

    files = registered()
    if not files:
        print("No calendar is registered. Export your calendar as an .ics file, then")
        print("`vesper calendar add FILE`. vesper only ever reads it.")
        return 0
    for path in files:
        state = "" if path.is_file() else "  (not found)"
        print(f"  {path}{state}")
    return 0


def _add(args: argparse.Namespace) -> int:
    from vesper.capabilities.tools.calendar import registered

    path = args.file.expanduser()
    if not path.is_absolute():
        path = (Path.cwd() / path).resolve()
    if not path.is_file() or path.suffix.lower() != ".ics":
        print(f"vesper calendar: {path} is not an .ics file on this machine", file=sys.stderr)
        return 1
    head = path.read_text(encoding="utf-8-sig", errors="replace")[:200].upper()
    if "BEGIN:VCALENDAR" not in head:
        print(f"vesper calendar: {path.name} does not start like a calendar", file=sys.stderr)
        return 1
    files = registered()
    if path not in files:
        _save([*files, path])
    print(f"vesper will read {path} (read-only).")
    return 0


def _remove(args: argparse.Namespace) -> int:
    from vesper.capabilities.tools.calendar import registered

    files = registered()
    target = args.file.expanduser()
    kept = [p for p in files if p != target and p != target.resolve()]
    if len(kept) == len(files):
        print(f"vesper calendar: {target} is not registered", file=sys.stderr)
        return 1
    _save(kept)
    print(f"vesper no longer reads {target}.")
    return 0
