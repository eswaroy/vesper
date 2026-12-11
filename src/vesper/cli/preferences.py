"""``vesper preferences`` — the owner's preferences between answers, as pairs, and the reward
head trained on them once there are enough (top-tier C5; training/preferences.py,
documents/preference-tuning.md).

    vesper preferences            pairs by source, ratings, how far from enough; the kept head
    vesper preferences train      train the head (refused under the pairs it needs)

Counts only on screen, never a question or an answer. Training reads the words from the
encrypted trace store on this laptop and sends nothing anywhere.
"""

import argparse
import sys
import time
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_FAILED = 1


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "preferences", help="your picks between answers, as pairs for a reward model (C5)",
        description="Count the pairs your blind compare picks, the answer-quality set's open "
        "part and your ratings make, and train a reward head once there are enough. Nothing "
        "uses the head until you admit it.",
    )  # fmt: skip
    parser.add_argument("step", nargs="?", choices=("status", "train"), default="status")
    parser.set_defaults(handler=_run)


def _open() -> Any:
    from vesper.cli.store import store_key
    from vesper.memory import sqlite as db
    from vesper.memory.traces import default_db_path

    path = default_db_path()
    return db.connect(path, store_key(path), read_only=True)


def _quality() -> Any:
    from vesper.eval import quality

    try:
        return quality.load()
    except quality.QualityError:
        return None


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.training import preferences

    conn = _open()
    if args.step == "train":
        return _train(conn)
    state = preferences.status(conn, _quality())
    parts = ", ".join(f"{n} from {s}" for s, n in state["pairs"].items())
    print(f"{state['total']} pairs of {state['enough']} needed ({parts}).")
    print(f"Ratings: {state['ratings']['good']} good and {state['ratings']['bad']} bad "
          "(paired only when one question has both).")  # fmt: skip
    if state["not_the_owners"]:
        print(f"Left out: {state['not_the_owners']} answer-quality picks made for you by "
              "someone else (not your own preference).")  # fmt: skip
    if not state["ready"]:
        print("Pairs grow with each judged vesper compare and vesper quality label.")
    kept = preferences.trained(conn)
    if kept is None:
        print("No reward head is trained.")
    else:
        dev = (kept["report"] or {}).get("dev", {})
        print(f"The reward head: dev accuracy {dev.get('accuracy')} on {dev.get('pairs')} "
              f"pairs (the longer answer wins {dev.get('longer_wins')}); not admitted: "
              "nothing uses it.")  # fmt: skip
        if kept["stale"]:
            print(f"{kept['forgotten']} answers it learnt from are forgotten since: train it "
                  "again (vesper preferences train).")  # fmt: skip
    return 0


def _train(conn: Any) -> int:
    from vesper.training import preferences
    from vesper.triage.embed import BgeSmallEmbedder

    started = time.perf_counter()
    try:
        report = preferences.train(conn, _quality(), embedder=BgeSmallEmbedder())
    except preferences.PreferenceError as error:
        print(f"Not trained: {error}.")
        return EXIT_FAILED
    _trace(started)
    dev = report["dev"]
    print(f"Trained on {report['train']['pairs']} pairs; dev accuracy {dev['accuracy']} "
          f"on {dev['pairs']} (the longer answer wins {dev['longer_wins']}). "
          "Not admitted.")  # fmt: skip
    return 0


def _trace(started: float) -> None:
    """One content-free row (invariant 1): that the head was trained, never what on."""
    from vesper.core.enums import Outcome, ResolutionPath, SideEffectLevel
    from vesper.memory.traces import TraceRecord, TraceWriter

    record = TraceRecord(
        entry_point="cli", raw_text="vesper preferences train", propensity=1.0,
        resolution_path=ResolutionPath.NONE, executed="preferences.train",
        side_effect_level=SideEffectLevel.FILESYSTEM_WRITE, outcome=Outcome.EXECUTED,
        latency_ms_total=round((time.perf_counter() - started) * 1000),
        decision_detail={"route_reason": "the owner's command: the reward head"},
    )  # fmt: skip
    try:
        from vesper.cli.store import store_key
        from vesper.memory.traces import default_db_path

        with TraceWriter(key=store_key(default_db_path())) as writer:
            writer.submit(record)
    except Exception as failure:  # noqa: BLE001 - the head stands; say the trace did not
        print(f"(this was not traced: {type(failure).__name__})", file=sys.stderr)
