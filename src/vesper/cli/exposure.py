"""``vesper exposure`` — where on this machine your identifiers live (S6).

    vesper exposure                       scan Downloads and Documents (the defaults you chose)
    vesper exposure --folder DIR [...]    scan only the folders named
    vesper exposure show                  the latest report again
    vesper exposure move N --to DIR       move place N away (asked first; undoable)

Places and kinds only, never a value. The report stays in vesper's private reports folder.
"""

import argparse
import sys
from pathlib import Path
from typing import Any

from vesper.cli.console import tolerant_stdout


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "exposure", help="where your card numbers, IDs, keys and passwords sit (S6)",
        description="Find files holding card numbers, identity numbers, keys and passwords in "
        "the folders you name (default: Downloads and Documents), and mark the risky ones.",
    )  # fmt: skip
    parser.add_argument("--folder", action="append", type=Path, default=[],
                        help="a folder to scan (a full path); repeat for more")  # fmt: skip
    parser.set_defaults(handler=_scan)
    actions = parser.add_subparsers(dest="action")
    actions.add_parser("show", help="the latest report").set_defaults(handler=_show)
    move = actions.add_parser("move", help="move one place away, asked first")
    move.add_argument("number", type=int)
    move.add_argument("--to", type=Path, required=True, help="an existing folder (a full path)")
    move.set_defaults(handler=_move)


def _writer() -> Any:
    from vesper.memory.attention import store_key
    from vesper.memory.traces import TraceWriter, default_db_path

    return TraceWriter(default_db_path(), key=store_key())


def _print(report: dict[str, Any]) -> None:
    places = report.get("places") or []
    print(f"Scanned {', '.join(report['folders']) or 'nothing'}: {report['files_read']} files "
          f"read, {len(places)} hold identifiers (values are never shown).")  # fmt: skip
    for number, place in enumerate(places, 1):
        kinds = ", ".join(f"{count} {kind}" for kind, count in place["kinds"].items())
        risky = f"  [{', '.join(place['risks'])}]" if place["risks"] else ""
        print(f"  {number:>3}  {kinds:<24}{risky}  {place['path']}")
    for reason, count in (report.get("skipped") or {}).items():
        print(f"  not read: {count} ({reason})")
    if places:
        print("Move one away: vesper exposure move N --to FOLDER (asked first; undoable).")


def _scan(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from dataclasses import asdict

    from vesper.safety import exposure

    try:
        report = exposure.scan(list(args.folder))
    except exposure.ExposureError as error:
        print(error)
        return 2
    saved = exposure.save(report)
    with _writer() as writer:
        writer.submit(exposure.trace_record(report))
    _print(asdict(report))
    print(f"Report: {saved}")
    return 0


def _show(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.safety import exposure

    report = exposure.latest()
    if report is None:
        print("No scan yet: vesper exposure")
        return 0
    _print(report)
    return 0


def _move(args: argparse.Namespace) -> int:
    tolerant_stdout()
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("Moving a file is typed at a terminal and asked first.")
        return 2
    from vesper.memory.traces import new_trace_id
    from vesper.safety import exposure
    from vesper.safety.undo import UndoJournal

    report = exposure.latest() or {}
    places = report.get("places") or []
    if not 1 <= args.number <= len(places):
        print(f"There is no place {args.number} in the latest report.")
        return 2
    source = places[args.number - 1]["path"]
    answer = input(f"Move {source} into {args.to}? [y/N] ")
    if answer.strip().lower() not in ("y", "yes"):
        print("Nothing changed.")
        return 1
    trace_id = new_trace_id()
    try:
        with UndoJournal() as journal:
            target = exposure.move(args.number, args.to, journal=journal, trace_id=trace_id)
    except exposure.ExposureError as error:
        print(error)
        return 2
    print(f"Moved to {target}. `vesper undo` puts it back.")
    return 0
