"""``vesper undo`` — put back what vesper changed.

Every change vesper makes to your files is written to the undo journal before it
happens (``vesper.safety.undo``). This command reads the journal:

    vesper undo              reverse the last operation (one request: every file it touched)
    vesper undo --last 3     the last three operations, newest first
    vesper undo --trace ID   one operation, by its trace id (the [trace ...] line)
    vesper undo --list       what can be undone
    vesper undo --dry-run    show what would happen and stop
    vesper undo --prune      move undo backups older than 30 days to the Recycle Bin

It shows exactly what it will do and asks first. It never overwrites anything to undo:
a file you changed since, or a name that is taken again, is reported and left alone.
"""

import argparse
import sys
import time
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_PARTIAL = 1
EXIT_NEEDS_INPUT = 2


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "undo",
        help="put back what vesper changed",
        description="Reverse operations recorded in the undo journal, newest first. Shows "
        "the exact changes and asks before doing anything.",
    )
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--last", type=int, default=1, metavar="N", help="the last N operations")
    target.add_argument("--trace", metavar="ID", help="one operation, by trace id or its prefix")
    target.add_argument("--list", action="store_true", help="list recent operations")
    target.add_argument("--prune", action="store_true", help="drop undo backups older than 30 days")
    parser.add_argument("--dry-run", action="store_true", help="show the plan and stop")
    parser.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.safety.undo import UndoJournal

    with UndoJournal() as journal:
        if args.list:
            return _list(journal)
        if args.prune:
            count = journal.prune()
            print(f"Pruned {count} backup(s) older than 30 days; those can no longer be undone.")
            return 0
        operations = _select(journal, args)
        if operations is None:
            return EXIT_NEEDS_INPUT
        return _undo(journal, operations, args)


def _select(journal: Any, args: argparse.Namespace) -> list[str] | None:
    if not args.trace:
        return journal.undoable(limit=max(args.last, 1))
    matches = [
        s.trace_id for s in journal.operations(limit=500) if s.trace_id.startswith(args.trace)
    ]
    if len(matches) > 1:
        print(f"{args.trace!r} matches {len(matches)} operations; give more of the trace id.")
        return None
    return matches


def _undo(journal: Any, operations: list[str], args: argparse.Namespace) -> int:
    from vesper.core.orchestrator import run_undo
    from vesper.memory.traces import TraceWriter

    def confirm(plan: dict[str, list[Any]]) -> bool:
        _show(plan)
        if args.dry_run:
            print("\nDry run: nothing was changed.")
            return False
        if args.yes:
            return True
        if not _interactive():
            print("\nNothing was changed: there is no terminal to confirm in. Rerun with --yes.")
            return False
        print("\nUndo these changes? [y/N] ", end="")
        sys.stdout.flush()
        return (sys.stdin.readline() or "").strip().lower() in {"y", "yes"}

    with TraceWriter() as writer:
        outcome = run_undo(
            operations,
            journal=journal,
            writer=writer,
            text="vesper undo " + " ".join(sys.argv[2:]),
            confirm=confirm,
        )

    if outcome.status == "nothing":
        print("Nothing to undo.")
        return 0
    if outcome.status == "declined":
        return 0 if args.dry_run else EXIT_NEEDS_INPUT
    reversed_count = len(outcome.results) - len(outcome.left)
    print(f"\nUndid {reversed_count} of {len(outcome.results)} change(s).")
    for result in outcome.left:
        print(f"  left as it is: {result.step.entry.target_path}\n    {result.reason}")
    sys.stdout.flush()
    print(f"[trace {outcome.trace_id[:8]}]", file=sys.stderr)
    return EXIT_PARTIAL if outcome.left else 0


def _show(plan: dict[str, list[Any]]) -> None:
    for trace_id, steps in plan.items():
        if not steps:
            continue
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(steps[-1].entry.ts))
        print(f"Operation {trace_id[:8]} from {when}: {len(steps)} change(s)")
        for step in steps:
            entry = step.entry
            where = str(entry.target_path)
            if entry.source_path is not None:
                where = f"{entry.target_path}  ->  {entry.source_path}"
            marker = "  " if step.possible else "! "
            print(f"  {marker}{step.action}: {where}")
            if not step.possible:
                print(f"      cannot: {step.reason}")


def _list(journal: Any) -> int:
    summaries = journal.operations(limit=20)
    if not summaries:
        print("The undo journal is empty.")
        return 0
    print(f"{'trace':10} {'when':17} {'changes':>7} {'undoable':>8}  status")
    for summary in summaries:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(summary.started))
        print(
            f"{summary.trace_id[:8]:10} {when:17} {summary.changes:>7} "
            f"{summary.reversible:>8}  {summary.status}"
        )
    return 0


def _interactive() -> bool:
    try:
        return bool(sys.stdin.isatty())
    except (AttributeError, ValueError):
        return False
