"""``vesper calibrate`` — the resolver's score against what you did (top-tier C4).

    vesper calibrate                 the report: calibration error, what the dispatch rule
                                     promises and at what confidence, what the asking band catches
    vesper calibrate --json          the same, machine-readable
    vesper calibrate --record        append it to eval/results/calibration.jsonl

Reads the trace store read-only and decides each labelled request again with today's resolver on
its stored vector (``eval/calibration.py``); never the golden set's requests or the held-out
slice (kept out by their text hashes, never read). Numbers and capability ids only; it writes no
trace row and changes no threshold.
"""

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from vesper.cli.console import tolerant_stdout


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "calibrate",
        help="the resolver's score against live outcomes: error, promise, asking band",
        description="Calibrate the capability resolver's score on what you did with each "
        "request (confirmed, declined, undone, asked again), and say what its dispatch rule "
        "and asking band promise. Numbers only; changes nothing.",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable")
    parser.add_argument("--record", action="store_true", help="append to calibration.jsonl")
    parser.add_argument("--note", default="", help="with --record: a few words on the context")
    parser.add_argument("--alpha", type=float, default=0.05, help="the wrong share to certify")
    parser.add_argument("--confidence", type=float, default=0.9, help="for every bound")
    parser.add_argument("--miss", type=float, default=0.1, help="the asking band's miss rate")
    parser.set_defaults(handler=_run)


def _store_path() -> Path:
    from vesper.memory.traces import default_db_path

    return default_db_path()


def _results_path() -> Path:
    from vesper.eval import results

    return results.RESULTS.with_name("calibration.jsonl")


def _excluded() -> set[str]:
    """The visible golden set's and the held-out slice's text hashes: never labels."""
    from vesper.cli.quality import _visible_hashes
    from vesper.eval import holdout, quality

    return quality.exclusions(_visible_hashes(), holdout.load())


def _points(conn: Any, exclude: set[str]) -> list[Any]:
    from vesper.cli.replay import _load
    from vesper.eval import calibration

    registry, embedder = _load()
    found = calibration.labels(conn, exclude_hashes=exclude)
    return calibration.points_from_store(conn, found, registry=registry, embedder=embedder)


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.cli.store import store_key
    from vesper.eval import calibration, results
    from vesper.memory import sqlite as db

    path = _store_path()
    if not path.is_file():
        print("There is no trace store yet: nothing to calibrate on.")
        return 0
    conn = db.connect(path, store_key(path), read_only=True)
    try:
        points = _points(conn, _excluded())
    finally:
        conn.close()
    report = calibration.measure(
        points, alpha=args.alpha, confidence=args.confidence, miss=args.miss
    )
    print(json.dumps(report, indent=2, sort_keys=True) if args.json
          else calibration.format_report(report))  # fmt: skip
    if args.record:
        when = datetime.now().astimezone().isoformat(timespec="seconds")
        line = {"format": results.FORMAT, "ts": when} | report
        if args.note:
            line["note"] = args.note
        written = results.append(line, _results_path())
        if not args.json:
            print(f"\nrecorded in {written.name}")
    return 0
