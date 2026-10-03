"""``vesper replay`` — decide stored requests again with the current code, and compare.

    vesper replay 8f3a2b              one request: the stored decision beside today's
    vesper replay --last 30d          every live request in the window: what would change
    vesper replay --last 30d --no-text   the same without your words

Read-only (eval/replay.py): nothing runs, no model is called, no trace is written. The
candidate policy is the code in this checkout; the golden set stays the gate (`vesper eval`).
"""

import argparse
import json
import time
from typing import Any

from vesper.cli.console import tolerant_stdout


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "replay",
        help="decide stored requests again with the current code and compare",
        description="Re-run resolution and the router (never execution, never a model) on "
        "recorded requests, and show which decisions the current code would change.",
    )
    parser.add_argument("trace_id", nargs="?", help="a trace id or its first characters")
    parser.add_argument("--last", metavar="WINDOW", help="every live request in 7d, 30d, ...")
    parser.add_argument("--no-text", action="store_true", help="leave out your words")
    parser.add_argument("--json", action="store_true", help="machine-readable summary")
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.cli.trace import open_read_only
    from vesper.eval import replay as harness
    from vesper.memory import explorer
    from vesper.memory.traces import AmbiguousTraceIdError, default_db_path

    if (args.trace_id is None) == (args.last is None):
        print("Give one trace id, or a window with --last (for example --last 30d).")
        return 2
    path = default_db_path()
    if not path.is_file():
        print("There is no trace store yet: nothing to replay.")
        return 0
    conn = open_read_only(path)
    try:
        if args.trace_id is not None:
            try:
                found = explorer.find(conn, args.trace_id)
            except (ValueError, AmbiguousTraceIdError) as error:
                print(error)
                return 2
            if found is None:
                print(f"No trace starts with {args.trace_id}.")
                return 1
            rows = [r for r in harness.replayable(conn, found["ts"] - 1) if r["id"] == found["id"]]
            if not rows:
                print("That trace was not a resolved request (a direct model question, an undo, "
                      "a step or an imported row): there is no decision to replay.")  # fmt: skip
                return 1
        else:
            try:
                since = time.time() - explorer.parse_window(args.last)
            except ValueError as error:
                print(error)
                return 2
            rows = harness.replayable(conn, since)
        registry, embedder = _load()
        results = harness.replay(rows, conn, registry=registry, embedder=embedder)
    finally:
        conn.close()

    report = harness.summary(results)
    if args.json:
        print(json.dumps(report, indent=2))
        return 0
    for result in results:
        if args.trace_id is None and not result.changed:
            continue
        words = next(r["raw_text"] for r in rows if r["id"] == result.trace_id)
        shown = json.dumps(words[:70], ensure_ascii=True) if not args.no_text else (
            f"[{result.text_length} chars]"
        )  # fmt: skip
        print(f"{result.trace_id[:8]}  {shown}")
        print(f"  stored  {_decision(result.stored)}")
        print(f"  now     {_decision(result.now)}   ({'changed' if result.changed else 'same'})")
        print(f"          {result.reason_now}")
        if result.vector_source == "embedded":
            print("          (no stored vector from this model: embedded afresh)")
    print(
        f"replayed {report['replayed']}, would change {report['changed']}"
        + (f", embedded afresh {report['embedded_afresh']}" if report["embedded_afresh"] else "")
    )
    if report["read_by_model"]:
        print(
            f"  {report['read_by_model']} were then read by a model: only the rules' own verdict "
            "is compared (replay calls no model)"
            + (
                f"; {report['not_comparable']} predate that record and are not compared"
                if report["not_comparable"]
                else ""
            )  # fmt: skip
        )
    for move, n in report["moves"].items():
        print(f"  {n:>4}  {move}")
    return 0


def _decision(decision: Any) -> str:
    score = f" {decision.score:.4f}" if decision.score is not None else ""
    what = decision.capability or "-"
    return f"{decision.verdict:<13} route {decision.route or '-':<9} {what}{score}"


def _load() -> tuple[Any, Any]:
    """The registry and embedder, as a request would load them (about half a second)."""
    from vesper.capabilities.registry import Registry, default_cache
    from vesper.cli.capabilities import embedder_factory

    embedder = embedder_factory()
    return Registry.load(embedder=embedder, cache=default_cache()), embedder
