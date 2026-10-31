"""``vesper recover``: what vesper left mid-way when it stopped, and settling it (W03).

    vesper recover              operations waiting for you (partly made, or unclear), numbered
    vesper recover check        read back and settle what a stopped vesper left, now
    vesper recover settle N     you have looked at operation N, and it is as you want it

Every ACTION writes an operation row before it changes anything (``safety/operations.py``). When
vesper stops mid-way (a crash, a kill, the machine going down, a Ctrl+C), that row and the undo
journal's own rows say what was made, and ``core/recovery.py`` reads them back. Opening vesper
does that check by itself, and so does asking for the same thing again. What is left is for you:
a request partly made, or one whose effect vesper cannot read back. This command shows them, with
what the journal holds for each, and settles one you have looked at. It changes no file of yours.
"""

import argparse
import sys
import time
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_NEEDS_INPUT = 2
_STATES = {"done": "made", "failed": "not made", "pending": "unclear", "reversed": "undone",
           "expired": "made (backup expired)"}  # fmt: skip


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "recover",
        help="what vesper left mid-way when it stopped, and settling it",
        description="Operations an interrupted vesper left partly made or unclear. Opening "
        "vesper checks for them by itself; this lists what waits for you and settles one.",
    )
    actions = parser.add_subparsers(dest="recover_action", metavar="<action>")
    actions.add_parser("check", help="read back and settle what a stopped vesper left")
    settle = actions.add_parser("settle", help="you have looked at operation N: settle it")
    settle.add_argument("number", type=int, metavar="N", help="the operation's number")
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    action = getattr(args, "recover_action", None)
    if action == "check":
        return check()
    if action == "settle":
        return settle(args.number)
    return list_waiting()


def list_waiting() -> int:
    from vesper.core import recovery
    from vesper.jobs.queue import JobStore
    from vesper.safety.undo import UndoJournal

    with UndoJournal() as journal:
        waiting = recovery.waiting(journal)
        active = JobStore().active_traces()
        unchecked = [op for op in journal.ledger.abandoned() if op.trace_id not in active]
        for found in waiting:
            _show(found, journal)
    if not waiting:
        print("Nothing is waiting for you: no interrupted request was left partly made or "
              "unclear.")  # fmt: skip
    if unchecked:
        print(
            f"\n{len(unchecked)} interrupted operation(s) not read back yet: vesper recover check"
        )
    return 0


def _show(found: Any, journal: Any) -> None:
    """One waiting operation: what recovery found, and what the journal holds for it."""
    print(f"\n{found.op_id}. {found.capability} (trace {found.earlier[:8]}): {found.said}")
    for entry in [*journal.entries(found.earlier), *journal.remote_entries(found.earlier)]:
        print(f"     {_STATES.get(entry.status, entry.status):9} {entry.operation:9} {entry.where}")


def check() -> int:
    from vesper.cli.session import SessionError, open_session

    try:
        with open_session("cli") as session:  # opening one is the check (cli/session._recover)
            found = list(session.recovered)
    except SessionError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    for one in found:
        print(one.noted)
    if not found:
        print("Nothing was left mid-way.")
    return 0


def settle(number: int) -> int:
    from vesper.core import recovery
    from vesper.safety.undo import UndoJournal

    started = time.perf_counter()
    with UndoJournal() as journal:
        op = journal.ledger.get(number)
        if op is None or not recovery.settle_by_owner(journal, number):
            print(f"Operation {number} is not waiting for you: `vesper recover` lists those.")
            return EXIT_NEEDS_INPUT
    print(f"Settled: operation {number} ({op.capability}) no longer waits. Asking for it again "
          "runs it as asked, through the confirmation gate as always.")  # fmt: skip
    _trace(op, started)
    return 0


def _trace(op: Any, started: float) -> None:
    """One content-free row (invariant 1): which operation the owner settled; never a path."""
    from vesper.cli.store import store_key
    from vesper.core.enums import Outcome, ResolutionPath, SideEffectLevel
    from vesper.memory.traces import TraceRecord, TraceWriter, default_db_path

    record = TraceRecord(
        entry_point="cli", raw_text=f"vesper recover settle {op.id}",
        resolution_path=ResolutionPath.NONE, propensity=1.0, executed="recover.settle",
        side_effect_level=SideEffectLevel.FILESYSTEM_WRITE, outcome=Outcome.EXECUTED,
        latency_ms_total=round((time.perf_counter() - started) * 1000),
        decision_detail={"route_reason": "the owner's command: recovery",
                         "recovery": {"settled": op.id, "earlier": op.trace_id,
                                      "capability": op.capability}},
    )  # fmt: skip
    try:
        with TraceWriter(key=store_key(default_db_path())) as writer:
            writer.submit(record)
    except Exception as failure:  # noqa: BLE001 - it is settled; say the trace was not written
        print(f"(this was not traced: {type(failure).__name__})", file=sys.stderr)
