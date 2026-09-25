"""``vesper undo`` — put back what vesper changed, whichever task it was.

Every change vesper makes to your files is written to the undo journal before it
happens (``vesper.safety.undo``). This command reads the journal:

    vesper undo --list       what can be undone, numbered, newest first, and what each did
    vesper undo              reverse the last operation (one request: every file it touched)
    vesper undo --nth 4      the 4th operation in that list, whichever task it was
    vesper undo --last 3     the last three operations, newest first
    vesper undo --trace ID   one operation, by its trace id (the [trace ...] line)
    vesper undo --dry-run    show what would happen and stop
    vesper undo --prune      move undo backups older than 30 days to the Recycle Bin

Undoing an early task leaves the later ones alone. It shows exactly what it will do and asks
first, and it never overwrites anything to undo: a file changed since (by a later task or by
you), or a name that is taken again, is reported and left alone. When later operations touched
the same files it says so before asking, because some steps may then be refused until those
are undone first.
"""

import argparse
import sys
import time
from collections.abc import Callable
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_PARTIAL = 1
EXIT_NEEDS_INPUT = 2
LIST_LIMIT = 30
_VERBS = {
    "create": "created",
    "mkdir": "made folder",
    "move": "moved",
    "trash": "deleted",
    "overwrite": "changed",
    "app_state": "changed an application",
}


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "undo",
        help="put back what vesper changed (the last task, or any earlier one)",
        description="Reverse operations recorded in the undo journal. Shows the exact "
        "changes and asks before doing anything. Undoing an early task does not undo the "
        "ones after it.",
    )
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--last", type=int, default=1, metavar="N", help="the last N operations")
    target.add_argument("--nth", type=int, metavar="N", help="the Nth operation in --list")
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
            return list_operations(journal)
        if args.prune:
            count = journal.prune()
            print(f"Pruned {count} backup(s) older than 30 days; those can no longer be undone.")
            return 0
        operations = select(journal, args)
        if operations is None:
            return EXIT_NEEDS_INPUT
        return undo_operations(
            journal,
            operations,
            dry_run=args.dry_run,
            yes=args.yes,
            text="vesper undo " + " ".join(sys.argv[2:]),
        )


def select(journal: Any, args: argparse.Namespace) -> list[str] | None:
    """The trace ids to undo, from --nth, --trace or --last; None when the choice is unclear."""
    nth = getattr(args, "nth", None)
    if nth is not None:
        return operation_number(journal, nth)
    if not args.trace:
        return journal.undoable(limit=max(args.last, 1))
    matches = [
        s.trace_id for s in journal.operations(limit=500) if s.trace_id.startswith(args.trace)
    ]
    if len(matches) > 1:
        print(f"{args.trace!r} matches {len(matches)} operations; give more of the trace id.")
        return None
    return matches


def operation_number(journal: Any, number: int) -> list[str] | None:
    """The Nth operation in ``vesper undo --list`` (1 is the newest), or None with a reason."""
    summaries = journal.operations(limit=LIST_LIMIT)
    if not 1 <= number <= len(summaries):
        print(f"There is no operation {number}: `vesper undo --list` shows {len(summaries)}.")
        return None
    chosen = summaries[number - 1]
    if chosen.status == "reversed":
        print(f"Operation {number} ({chosen.trace_id[:8]}) was already undone.")
        return []
    return [chosen.trace_id]


def undo_operations(
    journal: Any,
    operations: list[str],
    *,
    dry_run: bool = False,
    yes: bool = False,
    text: str = "vesper undo",
    entry_point: str = "cli",
    writer: Any = None,
    ask: Callable[[], bool] | None = None,
) -> int:
    """Show what undoing ``operations`` would do, ask, do it, and trace it.

    Shared by the command and the interactive shell (which passes its own trace writer and
    its own way of asking). Returns an exit code.
    """
    from contextlib import nullcontext

    from vesper.core.orchestrator import run_undo
    from vesper.memory.traces import TraceWriter

    later = {
        trace_id: touching
        for trace_id in operations
        if (touching := journal.later_touching(trace_id))
    }
    for trace_id in operations:  # undoing several at once already takes the newer ones first
        for done in operations:
            later.get(trace_id, {}).pop(done, None)

    def confirm(plan: dict[str, list[Any]]) -> bool:
        _show(plan, later)
        if dry_run:
            print("\nDry run: nothing was changed.")
            return False
        if yes:
            return True
        if ask is not None:
            return ask()
        if not _interactive():
            print("\nNothing was changed: there is no terminal to confirm in. Rerun with --yes.")
            return False
        print("\nUndo these changes? [y/N] ", end="")
        sys.stdout.flush()
        return (sys.stdin.readline() or "").strip().lower() in {"y", "yes"}

    with nullcontext(writer) if writer is not None else TraceWriter() as active:
        outcome = run_undo(
            operations,
            journal=journal,
            writer=active,
            text=text,
            confirm=confirm,
            entry_point=entry_point,
        )

    if outcome.status == "nothing":
        print("Nothing to undo.")
        return 0
    if outcome.status == "declined":
        return 0 if dry_run else EXIT_NEEDS_INPUT
    reversed_count = len(outcome.results) - len(outcome.left)
    print(f"\nUndid {reversed_count} of {len(outcome.results)} change(s).")
    for result in outcome.left:
        print(f"  left as it is: {result.step.entry.target_path}\n    {result.reason}")
    sys.stdout.flush()
    print(f"[trace {outcome.trace_id[:8]}]", file=sys.stderr)
    return EXIT_PARTIAL if outcome.left else 0


def _show(plan: dict[str, list[Any]], later: dict[str, dict[str, list[Any]]] | None = None) -> None:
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
        touching = (later or {}).get(trace_id)
        if touching:
            names = ", ".join(t[:8] for t in list(touching)[:3])
            extra = f" (+{len(touching) - 3} more)" if len(touching) > 3 else ""
            print(
                f"  note: {len(touching)} later operation(s) also changed these files: "
                f"{names}{extra}.\n"
                "        Steps a later change built on may be refused; undo those first "
                "(they are newer in `vesper undo --list`) to go back further."
            )


def list_operations(journal: Any) -> int:
    summaries = journal.operations(limit=LIST_LIMIT)
    if not summaries:
        print("The undo journal is empty.")
        return 0
    print(f"{'#':>2}  {'trace':9} {'when':16} {'changes':>7} {'undoable':>8}  {'status':15} what")
    for number, summary in enumerate(summaries, start=1):
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(summary.started))
        print(
            f"{number:>2}  {summary.trace_id[:8]:9} {when:16} {summary.changes:>7} "
            f"{summary.reversible:>8}  {summary.status:15} {_what(journal, summary.trace_id)}"
        )
    print("\n`vesper undo --nth N` undoes one of these, whichever task it was.")
    return 0


def _what(journal: Any, trace_id: str, width: int = 60) -> str:
    """What an operation did, from the journal alone: 'made folder PDF; moved a.pdf; +3 more'."""
    entries = journal.entries(trace_id)
    parts = [
        f"{_VERBS.get(e.operation.value, e.operation.value)} {e.target_path.name}" for e in entries
    ]
    shown = "; ".join(parts[:2]) + (f"; +{len(parts) - 2} more" if len(parts) > 2 else "")
    return shown if len(shown) <= width else shown[: width - 3] + "..."


def _interactive() -> bool:
    try:
        return bool(sys.stdin.isatty())
    except (AttributeError, ValueError):
        return False
