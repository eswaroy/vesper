"""``vesper canaries`` — decoy identifiers that prove the egress paths hold (S2).

    vesper canaries                       what is planted, and every sighting so far
    vesper canaries plant                 make the decoy values (kept in data/canaries/)
    vesper canaries plant --decoy-in DIR  also a decoy file in DIR, through the undo journal
    vesper canaries test                  every kind through the outgoing checks; nothing sent
    vesper canaries remove                stop watching; the decoy files go to the Recycle Bin

Nothing here is switched on by vesper: planting is the owner's command. Each command writes one
content-free trace row; a value is never printed except in the decoy file itself.
"""

import argparse
import sys
from pathlib import Path
from typing import Any

from vesper.cli.console import tolerant_stdout


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "canaries", help="decoy identifiers that prove nothing private leaves (S2)",
        description="Plant made-up identifiers vesper watches for in everything that leaves "
        "the machine: one seen stops the request and raises an alarm.",
    )  # fmt: skip
    parser.set_defaults(handler=_status)
    actions = parser.add_subparsers(dest="action")
    plant = actions.add_parser("plant", help="make the decoy values (and a decoy file)")
    plant.add_argument("--decoy-in", metavar="FOLDER",
                       help="an existing folder (a full path) to hold a decoy file")  # fmt: skip
    plant.set_defaults(handler=_plant)
    actions.add_parser("test", help="prove every kind is stopped; nothing is sent").set_defaults(
        handler=_test
    )
    remove = actions.add_parser("remove", help="stop watching; decoy files to the Recycle Bin")
    remove.add_argument("--yes", action="store_true", help="do not ask first")
    remove.set_defaults(handler=_remove)


def _writer() -> Any:
    from vesper.memory.attention import store_key
    from vesper.memory.traces import TraceWriter, default_db_path

    return TraceWriter(default_db_path(), key=store_key())


def _row(executed: str, words: str, detail: dict[str, Any], trace_id: str | None = None) -> Any:
    from vesper.core.enums import Outcome, ResolutionPath, SideEffectLevel
    from vesper.memory.traces import TraceRecord

    record = TraceRecord(
        entry_point="cli", raw_text=words, resolution_path=ResolutionPath.NONE, propensity=1.0,
        executed=executed, side_effect_level=SideEffectLevel.NONE, params_json=detail,
        outcome=Outcome.EXECUTED, latency_ms_total=0,
        decision_detail={"route_reason": "the owner's own command (safety/canaries)"},
    )  # fmt: skip
    if trace_id:
        record.id = trace_id
    return record


def _status(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.safety import canaries

    with _writer() as writer:
        canaries.settle(writer)
    found = canaries.planted()
    if found is None:
        print("No canaries are planted. `vesper canaries plant` makes them (nothing else changes).")
    else:
        kinds = ", ".join(c.kind for c in found.canaries)
        print(f"Canaries planted {found.planted_at}: {kinds}.")
        for decoy in found.decoys:
            print(f"  decoy file: {decoy}{'' if decoy.exists() else ' (gone)'}")
    seen = canaries.sightings()
    print(f"Sightings: {len(seen)}.")
    for entry in seen[-10:]:
        print(f"  {entry.get('at')}  {', '.join(entry.get('kinds') or ())}  via "
              f"{entry.get('path')} to {entry.get('destination')}")  # fmt: skip
    return 0


def _plant(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.memory.traces import new_trace_id
    from vesper.safety import canaries
    from vesper.safety.undo import UndoJournal

    folder = Path(args.decoy_in) if args.decoy_in else None
    if folder is not None and not (folder.is_absolute() and folder.is_dir()):
        print(f"{args.decoy_in} is not an existing folder given as a full path.", file=sys.stderr)
        return 2
    trace_id = new_trace_id()
    with UndoJournal() as journal:
        planted = canaries.plant(decoy_in=folder, journal=journal, trace_id=trace_id)
    with _writer() as writer:
        writer.submit(_row("canaries.plant", "plant canaries",
                           {"kinds": [c.kind for c in planted.canaries],
                            "decoy_file": folder is not None}, trace_id))  # fmt: skip
    print(f"Planted {len(planted.canaries)} canaries (made-up values, kept in "
          f"{canaries.default_dir()}).")  # fmt: skip
    if folder is not None:
        print(f"Decoy file: {planted.decoys[-1]} (`vesper undo` takes it back).")
        print("A plan that touches it without your naming it, or its folder, is stopped.")
    print("Anything about to leave that holds one is stopped, with an alarm. "
          "`vesper canaries test` proves it.")  # fmt: skip
    return 0


def _test(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.safety import canaries

    report = canaries.selftest()
    with _writer() as writer:
        writer.submit(canaries.selftest_record(report))
    if not report["planted"]:
        print("No canaries are planted, so there is nothing to test. `vesper canaries plant`.")
        return 1
    print(f"{report['stopped']} of {report['tried']} tries stopped before anything was sent "
          "(every kind through the gate, an address, a JSON body, a mail message and a hosted "
          "model call; none reached the network).")  # fmt: skip
    for kind, path in report["missed"]:
        print(f"  NOT STOPPED: {kind} through {path}")
    return 0 if not report["missed"] else 3


def _remove(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from send2trash import send2trash

    from vesper.memory.traces import new_trace_id
    from vesper.safety import canaries
    from vesper.safety.undo import UndoJournal

    found = canaries.planted()
    if found is None:
        print("No canaries are planted.")
        return 0
    if not args.yes:
        answer = input("Stop watching for canaries and bin the decoy files? [y/N] ")
        if answer.strip().lower() not in ("y", "yes"):
            print("Nothing changed.")
            return 1
    trace_id = new_trace_id()
    with UndoJournal() as journal:
        for decoy in found.decoys:
            if decoy.exists():
                journal.trash(trace_id, decoy)
    send2trash(str(canaries.default_dir() / canaries.FILENAME))
    canaries.forget_cache()
    with _writer() as writer:
        writer.submit(_row("canaries.remove", "remove canaries",
                           {"decoy_files": len(found.decoys)}, trace_id))  # fmt: skip
    print("Canaries removed; nothing is watched for any more. The sightings log is kept.")
    return 0
