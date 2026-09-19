"""``vesper usage`` — the daily-use metric and the Phase 2 stop rule.

    vesper usage                     the last 14 days and every week since the first live use
    vesper usage --since 2026-09-20  count from a date (the first live rows were development)
    vesper usage --json              the same, machine-readable
    vesper usage --by-capability     each week split by the capability that ran

Counts only: no request text is read. Looking at the metric is not a use: this command
writes no trace. Exit 3 when the stop rule fires, so a script can notice.
"""

import argparse
import json
from datetime import date, datetime
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_STOP = 3


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "usage",
        help="daily invocations, weekly trend and the Phase 2 stop rule",
        description="Count live requests per day and week, with outcome, failure rate and "
        "latency, and say whether use has fallen two weeks running.",
    )
    parser.add_argument("--since", metavar="YYYY-MM-DD", help="count from this date")
    parser.add_argument("--days", type=int, default=14, help="days to list (default 14)")
    parser.add_argument("--json", action="store_true", help="machine-readable")
    parser.add_argument(
        "--by-capability",
        action="store_true",
        help="also split each week by capability, with conversion and organisation totals",
    )
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.cli.store import store_key
    from vesper.eval.usage import (
        build_report,
        by_capability,
        capability_invocations,
        format_by_capability,
        format_usage,
        invocations,
    )
    from vesper.memory import sqlite as db
    from vesper.memory.traces import default_db_path

    since = None
    if args.since:
        try:
            since = datetime.strptime(args.since, "%Y-%m-%d").date()
        except ValueError:
            print(f"{args.since} is not a date like 2026-09-20.")
            return 2
    store = default_db_path()
    if not store.is_file():
        print("There is no trace store yet: nothing has been used.")
        return 0
    conn = db.connect(store, store_key(store), read_only=True)
    try:
        rows = invocations(conn, since)
        split = capability_invocations(conn, since) if args.by_capability else None
    finally:
        conn.close()
    today = date.today()
    report = build_report(rows, today=today, since=since)
    weeks = by_capability(split, today=today, since=since) if split is not None else None
    if args.json:
        data = report.as_dict()
        if weeks is not None:
            data["by_capability"] = [
                {
                    "start": w.start.isoformat(),
                    "complete": w.complete,
                    "capability": w.capability,
                    "uses": w.uses,
                    "did_work": w.did_work,
                    "stopped": w.stopped,
                    "failed": w.failed,
                    "days_used": w.days_used,
                }
                for w in weeks
            ]
        print(json.dumps(data, indent=2))
    else:
        print(format_usage(report, days_shown=args.days))
        if weeks is not None:
            print()
            print(format_by_capability(weeks))
    return EXIT_STOP if report.stop else 0
