"""``vesper trace`` — why vesper did what it did, from the trace store (plan section 26).

    vesper trace                          the last 20 requests
    vesper trace 8f3a2b                   one decision explained (same as --explain)
    vesper trace 8f3a2b --explain --no-text   the decision without your words or paths
    vesper trace 8f3a2b --receipt         what it did, what left, what it cost, the way back
    vesper trace --receipt                the same for the newest request
    vesper trace --failures --last 7d     what failed, and the checks that said so
    vesper trace --capability doc.convert --stats   one capability's numbers
    vesper trace --stats --last 30d       every capability's numbers

Every number is a stored column; nothing is re-run (memory/explorer.py). Opens the store
read-only and writes no trace: looking is not a use.
"""

import argparse
import json
import time
from pathlib import Path
from typing import Any

from vesper.cli.console import tolerant_stdout

DEFAULT_RECENT = 20


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "trace",
        help="explain a decision, list failures, or show a capability's numbers",
        description="Read the trace store: why one request went the way it did, what failed "
        "recently, and per-capability statistics. Every number is a stored column.",
    )
    parser.add_argument("trace_id", nargs="?", help="a trace id or its first characters")
    parser.add_argument("--explain", action="store_true", help="explain one decision (default)")
    parser.add_argument(
        "--receipt", action="store_true",
        help="what one request did, what left the machine, what it cost and the real way back "
        "(the newest request when no id is given)",
    )  # fmt: skip
    parser.add_argument(
        "--export", metavar="FILE", type=Path,
        help="with --receipt: write it, signed, to a new FILE anyone can check (S1)",
    )  # fmt: skip
    parser.add_argument("--failures", action="store_true", help="requests that failed")
    parser.add_argument("--stats", action="store_true", help="per-capability statistics")
    parser.add_argument("--capability", metavar="ID", help="one capability (implies --stats)")
    parser.add_argument("--last", metavar="WINDOW", help="a window such as 7d, 24h or 2w")
    parser.add_argument(
        "--no-text", action="store_true", help="leave out your words, paths and quoted content"
    )
    parser.add_argument("--json", action="store_true", help="the stored columns, as JSON")
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core.paths import data_dir
    from vesper.memory import explorer
    from vesper.memory.traces import AmbiguousTraceIdError, default_db_path

    if args.json and args.no_text and not (args.stats or args.capability):
        print("--json prints the stored columns, your words included; leave out --no-text.")
        return 2
    if args.export is not None and not args.receipt:
        print("--export writes a receipt; add --receipt.")
        return 2
    if args.receipt and (args.json or args.stats or args.capability or args.failures):
        print("--receipt prints one request's receipt; leave out --json, --stats, --capability "
              "and --failures.")  # fmt: skip
        return 2
    since = 0.0
    if args.last:
        try:
            since = time.time() - explorer.parse_window(args.last)
        except ValueError as error:
            print(error)
            return 2
    path = default_db_path()
    if not path.is_file():
        print("There is no trace store yet: nothing has been recorded.")
        return 0
    conn = open_read_only(path)
    try:
        show_text = not args.no_text
        if args.stats or args.capability:
            stats = explorer.capability_stats(conn, since, args.capability)
            if not stats:
                print("No dispatched requests" + (f" for {args.capability}" if args.capability
                      else "") + " in that window.")  # fmt: skip
                return 0
            if args.json:
                print(json.dumps([_stats_dict(entry) for entry in stats], indent=2))
            elif args.capability:
                print("\n".join(explorer.stats_detail(stats[0])))
            else:
                print("\n".join(explorer.stats_table(stats)))
            return 0
        if args.failures:
            rows = explorer.failures(conn, since)
            if args.json:
                print(json.dumps(rows, indent=2, default=str))
            elif not rows:
                print("No failed requests in that window.")
            else:
                print("\n".join(explorer.failure_lines(rows, show_text=show_text)))
            return 0
        if args.receipt:
            journal = data_dir() / "undo" / "journal.sqlite"
            return print_receipt(conn, args.trace_id, journal, show_text=show_text,
                                 export=args.export)  # fmt: skip
        if args.trace_id is None:
            rows = explorer.recent(conn, since, DEFAULT_RECENT)
            if not rows:
                print("No requests recorded in that window.")
            for row in rows:
                print(explorer.request_line(row, show_text=show_text))
            return 0
        if args.json:
            try:
                row = explorer.find(conn, args.trace_id)
            except (ValueError, AmbiguousTraceIdError) as error:
                print(error)
                return 2
            if row is None:
                print(f"No trace starts with {args.trace_id}.")
                return 1
            print(json.dumps(explorer.tree(conn, row), indent=2, default=str))
            return 0
        journal = data_dir() / "undo" / "journal.sqlite"
        return print_explanation(conn, args.trace_id, journal, show_text=show_text)
    finally:
        conn.close()


def print_explanation(conn: Any, prefix: str, journal: Any, *, show_text: bool = True) -> int:
    """Explain one trace (``vesper trace <id>`` and ``:why`` at the prompt). Exit code."""
    from vesper.memory import explorer
    from vesper.memory.traces import AmbiguousTraceIdError

    try:
        row = explorer.find(conn, prefix)
    except (ValueError, AmbiguousTraceIdError) as error:
        print(error)
        return 2
    if row is None:
        print(f"No trace starts with {prefix}.")
        return 1
    undo = explorer.undo_summary(journal, row["id"])
    print(explorer.explain(explorer.tree(conn, row), undo=undo, show_text=show_text))
    return 0


def print_receipt(conn: Any, prefix: str | None, journal: Any, *, show_text: bool = True,
                  export: Path | None = None) -> int:  # fmt: skip
    """One request's receipt (W02, memory/receipt.py): the newest request when ``prefix`` is
    None. Read-only, like every view here. Exit code."""
    from vesper.memory import explorer, receipt
    from vesper.memory.traces import AmbiguousTraceIdError

    if prefix is None:
        newest = explorer.recent(conn, 0.0, 1)
        if not newest:
            print("No requests recorded yet.")
            return 0
        row: dict[str, Any] | None = newest[0]
    else:
        try:
            row = explorer.find(conn, prefix)
        except (ValueError, AmbiguousTraceIdError) as error:
            print(error)
            return 2
        if row is None:
            print(f"No trace starts with {prefix}.")
            return 1
    effects = receipt.journal_effects(journal, row["id"]) or []
    lines = receipt.render(explorer.tree(conn, row), effects, show_text=show_text)
    print("\n".join(lines))
    if export is not None:  # S1: exactly the lines just shown, signed
        from vesper.cli import ledger

        return ledger.export(conn, row, lines, export)
    return 0


def open_read_only(path: Any) -> Any:
    """The trace store, read-only, with its key when it is encrypted."""
    from vesper.cli.store import store_key
    from vesper.memory import sqlite as db

    return db.connect(path, store_key(path), read_only=True)


def _stats_dict(entry: Any) -> dict[str, Any]:
    return {
        "capability": entry.capability,
        "uses": entry.uses,
        "outcomes": dict(entry.outcomes),
        "entry_points": dict(entry.entry_points),
        "chosen_by": dict(entry.paths),
        "verified": entry.verified,
        "checked": entry.checked,
        "repaired": entry.repaired,
        "undone": entry.undone,
        "asked": entry.asked,
        "approved": entry.approved,
        "latency_p50_ms": entry.p(0.5),
        "latency_p95_ms": entry.p(0.95),
        "cost_usd": round(entry.cost_usd, 6),
    }
