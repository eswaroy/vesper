"""``vesper metrics`` — the first metrics report: tool coverage %, and what the feedback says.

    vesper metrics                     all live history
    vesper metrics --since 2026-09-28  from a date
    vesper metrics --json              the same, machine-readable
    vesper metrics --history           also decide the imported history again with today's rules
                                       (counts only; a few minutes): what share of what you ask
                                       assistants the rules would handle with no model
    vesper metrics --record            append the numbers to eval/results/metrics.jsonl

Counts only: no request text, answer, parameter or error is read or printed (eval/metrics.py).
Looking is not a use: this command writes no trace row.
"""

import argparse
import json
import sys
import time
from datetime import date, datetime
from typing import Any

from vesper.cli.console import tolerant_stdout


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "metrics",
        help="tool coverage %% (the Phase 6 fork) and the feedback the traces hold, counts only",
        description="Share of your requests handled with zero model calls, what the rest "
        "became, and the explicit, implicit and undo signals, from stored columns only.",
    )
    parser.add_argument("--since", metavar="YYYY-MM-DD", help="count from this date")
    parser.add_argument("--json", action="store_true", help="machine-readable")
    parser.add_argument(
        "--history",
        action="store_true",
        help="also decide your imported chat history again with today's rules (counts only)",
    )
    parser.add_argument(
        "--record", action="store_true", help="append to eval/results/metrics.jsonl"
    )
    parser.add_argument("--note", default="", help="with --record: a few words on the context")
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.cli.store import store_key
    from vesper.eval import metrics
    from vesper.memory import sqlite as db
    from vesper.memory.traces import default_db_path

    since = None
    if args.since:
        try:
            since = datetime.strptime(args.since, "%Y-%m-%d").date()
        except ValueError:
            print(f"{args.since} is not a date like 2026-09-28.", file=sys.stderr)
            return 2
    path = default_db_path()
    if not path.is_file():
        print("There is no trace store yet: nothing to measure.")
        return 0
    start = datetime.combine(since, datetime.min.time()).timestamp() if since else 0.0
    conn = db.connect(path, store_key(path), read_only=True)
    try:
        rows = metrics.load(conn, start)
        undo = metrics.undo_counts(conn, start)
        refused = metrics.refused_calls(conn, start)
        projection = _history(conn) if args.history else None
    finally:
        conn.close()
    report = metrics.build(rows, since=since, today=date.today(), undo_by_capability=undo,
                           refused_calls=refused)  # fmt: skip
    data = report.as_dict() | ({"history": projection} if projection else {})
    if args.json:
        print(json.dumps(data, indent=2, sort_keys=True))
    else:
        print(metrics.format_report(report))
        if projection:
            print()
            print(metrics.format_history(projection))
    if args.record:
        from vesper.eval import results

        line = {"format": results.FORMAT, "ts": datetime.now().astimezone().isoformat(
            timespec="seconds")} | data | ({"note": args.note} if args.note else {})  # fmt: skip
        path = results.append(line, results.RESULTS.with_name("metrics.jsonl"))
        if not args.json:
            print(f"\nrecorded in {path.name}")
    return 0


def _history(conn: Any) -> dict[str, Any]:
    """The imported history's distinct NORMAL questions, decided again by today's rules."""
    from vesper.capabilities.registry import Registry, default_cache
    from vesper.cli.capabilities import embedder_factory
    from vesper.eval import metrics

    started = time.perf_counter()
    embedder = embedder_factory()
    registry = Registry.load(embedder=embedder, cache=default_cache())
    found = metrics.history_projection(conn, registry=registry, embedder=embedder)
    found["seconds"] = round(time.perf_counter() - started)
    return found
