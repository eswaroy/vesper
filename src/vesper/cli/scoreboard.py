"""``vesper scoreboard`` — "best" as numbers, every one with its evidence (eval/scoreboard.py).

    vesper scoreboard                     the five boards: trust, quality, coverage, benchmarks,
                                          your life (the trace store's last 30 days, counts only)
    vesper scoreboard --no-store          without reading the trace store
    vesper scoreboard --json              machine-readable
    vesper scoreboard --record --note ..  append the numbers to eval/results/scoreboard.jsonl
    vesper scoreboard estimate MINUTES    your own estimate of time vesper saved you this week
                [--week YYYY-MM-DD]       (or the week holding that day); kept in data/ only

Counts only: no request text, answer or parameter is read or printed. Looking is not a use: this
command writes no trace row.
"""

import argparse
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from vesper.cli.console import tolerant_stdout

WINDOW_DAYS = 30


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "scoreboard",
        help="trust, quality, coverage, benchmarks and your life: every number with its evidence",
        description="The scoreboard of the top-tier plan (A2): each row's number with the "
        "evidence it came from, or 'not measured'.",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable")
    parser.add_argument("--no-store", action="store_true", help="do not read the trace store")
    parser.add_argument(
        "--record", action="store_true", help="append to eval/results/scoreboard.jsonl"
    )
    parser.add_argument("--note", default="", help="with --record: a few words on the context")
    parser.set_defaults(handler=_run)
    sub = parser.add_subparsers(dest="scoreboard_command")
    estimate = sub.add_parser("estimate", help="your estimate of minutes saved in a week")
    estimate.add_argument("minutes", type=int)
    estimate.add_argument("--week", metavar="YYYY-MM-DD", help="a day in the week (default: now)")
    estimate.set_defaults(handler=_estimate)


def _estimate(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.eval import scoreboard

    try:
        week = datetime.strptime(args.week, "%Y-%m-%d").date() if args.week else date.today()
    except ValueError:
        print(f"{args.week} is not a date like 2026-11-23.", file=sys.stderr)
        return 2
    try:
        line = scoreboard.add_estimate(scoreboard.estimates_path(), minutes=args.minutes, week=week)
    except scoreboard.ScoreboardError as error:
        print(str(error), file=sys.stderr)
        return 2
    print(f"Kept: {line['minutes']} minutes saved in the week of {line['week']}.")
    return 0


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.eval import scoreboard

    life = None if args.no_store else _life()
    sources = scoreboard.Sources(
        results=scoreboard.RESULTS_DIR,
        repo=Path(__file__).resolve().parents[3],
        life=life,
        estimates=scoreboard.read_estimates(scoreboard.estimates_path()),
        current=scoreboard.current_versions(),
        today=date.today(),
    )
    board = scoreboard.build(sources)
    line = scoreboard.record_line(board, note=args.note)
    if args.json:
        print(json.dumps(line, indent=2, sort_keys=True))
    else:
        print(scoreboard.format_board(board))
    if args.record:
        from vesper.eval import results

        commit, dirty = results.base_commit(Path(__file__).resolve().parents[3])
        path = scoreboard.append(line | {"commit": commit, "dirty": dirty})
        if not args.json:
            print(f"\nrecorded in {path.name}")
    return 0


def _life() -> dict[str, Any] | None:
    """The trace store's counts over the last 30 days (read-only), or None without a store."""
    from vesper.cli.store import store_key
    from vesper.eval import metrics, usage
    from vesper.memory import sqlite as db
    from vesper.memory.traces import default_db_path

    path = default_db_path()
    if not path.is_file():
        return None
    today = date.today()
    since = today - timedelta(days=WINDOW_DAYS)
    start = datetime.combine(since, datetime.min.time()).timestamp()
    conn = db.connect(path, store_key(path), read_only=True)
    try:
        rows = metrics.load(conn, start)
        undo = metrics.undo_counts(conn, start)
        uses = usage.invocations(conn, since)
    finally:
        conn.close()
    report = metrics.build(rows, since=since, today=today, undo_by_capability=undo)
    weeks = [w for w in usage.build_report(uses, today=today, since=since).weeks if w.complete]
    weekly = (
        {"start": weeks[-1].start.isoformat(), "mean_per_day": round(weeks[-1].mean_per_day, 1)}
        if weeks
        else None
    )
    return {"metrics": report.as_dict(), "weekly": weekly, "read_at": today.isoformat()}
