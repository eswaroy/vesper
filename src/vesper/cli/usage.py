"""``vesper usage`` — the daily-use metric and the Phase 2 stop rule.

    vesper usage                     the last 14 days and every week since the first live use
    vesper usage --since 2026-09-20  count from a date (the first live rows were development)
    vesper usage --json              the same, machine-readable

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
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.cli.store import store_key
    from vesper.eval.usage import build_report, format_usage, invocations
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
    finally:
        conn.close()
    report = build_report(rows, today=date.today(), since=since)
    if args.json:
        print(json.dumps(report.as_dict(), indent=2))
    else:
        print(format_usage(report, days_shown=args.days))
    return EXIT_STOP if report.stop else 0
