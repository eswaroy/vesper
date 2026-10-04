"""``vesper conversations`` — your past conversations, searchable (the owner's decision of
2026-10-04).

    vesper conversations                 how many turns are searchable (counts only)
    vesper conversations index           make new turns searchable (the first run takes a while)
    vesper conversations search WORDS    the closest past turns: date, where, how it began
    vesper conversations reset           the whole index to the Recycle Bin

Then ask in your own words: "what did I ask you about sqlite?", "what did you tell me about
decorators?". Only those questions search the past, and nothing from it ever leaves this
machine: the local model reads the turns, or they are listed without a model.
"""

import argparse
import sys
import time
from typing import Any

from vesper.cli.console import tolerant_stdout


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "conversations",
        help="your past conversations, searchable on this machine only",
        description="Your past questions and the answers you were given, searchable locally.",
    )
    sub = parser.add_subparsers(dest="conversations_command", metavar="<action>")
    parser.set_defaults(handler=_status)
    index = sub.add_parser("index", help="make new turns searchable")
    index.set_defaults(handler=_index)
    search = sub.add_parser("search", help="the closest past turns to some words")
    search.add_argument("words", nargs="+")
    search.add_argument("-k", type=int, default=5, help="how many (default 5)")
    search.set_defaults(handler=_search)
    reset = sub.add_parser("reset", help="send the whole index to the Recycle Bin")
    reset.add_argument("--yes", action="store_true", help="do not ask first")
    reset.set_defaults(handler=_reset)


def open_store() -> Any:
    from vesper.cli.store import store_key
    from vesper.memory.corpus.conversations import default_path
    from vesper.memory.corpus.store import CorpusStore
    from vesper.memory.traces import default_db_path

    return CorpusStore(default_path(), key=store_key(default_db_path()))


def open_traces() -> Any:
    from vesper.cli.store import store_key
    from vesper.memory import sqlite as db
    from vesper.memory.traces import default_db_path

    return db.connect(default_db_path(), store_key(default_db_path()), read_only=True)


def embedder_factory() -> Any:
    from vesper.cli.capabilities import embedder_factory as make

    return make()


def gate_factory() -> Any:
    from vesper.cli.corpus import gate_factory as make

    return make()


def writer_factory(gate: Any) -> Any:
    from vesper.cli.corpus import writer_factory as make

    return make(gate)


def _status(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.memory.corpus.conversations import default_path

    if not default_path().is_file():
        print("Past conversations are not searchable yet: `vesper conversations index`.")
        return 0
    with open_store() as store:
        counts = store.counts()
        model, dim = store.embedding_model()
    above = counts["above_normal_chunks"]
    print(f"{counts['indexed']} past turn(s), {counts['chunks']} chunk(s) "
          f"({model}, {dim} dimensions); {above} rated above NORMAL.")  # fmt: skip
    print("Every chunk stays on this machine: only the local model reads them.")
    return 0


def _index(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.memory.corpus import conversations
    from vesper.memory.corpus.indexer import IndexBusy, index_lock

    gate = gate_factory()
    last = [0.0]

    def progress(report: Any) -> None:
        now = time.monotonic()
        if now - last[0] >= 5.0:
            last[0] = now
            print(f"  ... {report.added} turn(s) added, {report.chunks_added} chunk(s)", flush=True)

    error, report = None, conversations.SyncReport()
    with open_store() as store:
        try:
            with index_lock(store.path):
                traces = open_traces()
                try:
                    report = conversations.sync(store, traces, embedder_factory(), gate,
                                                on_progress=progress)  # fmt: skip
                except KeyboardInterrupt:
                    report.stopped = True  # each turn finished so far is stored
                except Exception as failure:  # noqa: BLE001 - recorded, then shown
                    error = f"{type(failure).__name__}: {failure}"
                finally:
                    traces.close()
        except IndexBusy as busy:
            print(f"vesper conversations: {busy}", file=sys.stderr)
            return 2
    with writer_factory(gate) as writer:
        writer.submit(trace_record(report, error))
    if error:
        print(f"vesper conversations: the index run failed: {error}", file=sys.stderr)
        return 1
    print(report.summary())
    print(f"took {report.duration_ms / 1000:.1f} s ({report.embedded} chunk(s) embedded, "
          f"{report.reused} reused)")  # fmt: skip
    return 0


def trace_record(report: Any, error: str | None = None) -> Any:
    """The run as one row: counts only, never a word of a conversation."""
    from dataclasses import asdict

    from vesper.core.enums import Outcome, ResolutionPath, Route, Sensitivity, SideEffectLevel, Tier
    from vesper.memory.traces import TraceRecord

    outcome = Outcome.FAILED if error else Outcome.CANCELLED if report.stopped else Outcome.EXECUTED
    return TraceRecord(
        entry_point="cli", raw_text="vesper conversations index",
        resolution_path=ResolutionPath.NONE, route=Route.TOOL, executed="conversations.index",
        tier=Tier.TOOL, side_effect_level=SideEffectLevel.FILESYSTEM_READ,
        sensitivity=Sensitivity.NORMAL, retention_class="NORMAL",
        plan_json={"conversations": asdict(report)}, latency_ms_total=round(report.duration_ms),
        output_text=report.summary(), outcome=outcome, error=error,
        decision_detail={"route_reason": "the owner's command: index the past conversations"},
    )  # fmt: skip


def _search(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core.past import FOUND_DISTANCE, Conversations

    embedder = embedder_factory()
    from vesper.cli.store import store_key
    from vesper.memory.traces import default_db_path

    found = Conversations.open(embedder, key=store_key(default_db_path()))
    if found is None:
        print("Past conversations are not searchable yet: `vesper conversations index`.")
        return 0
    try:
        retrieval = found.search(" ".join(args.words), k=max(1, args.k))
    finally:
        found.close()
    if not retrieval.hits:
        print("Nothing in our past conversations matches those words.")
        return 0
    for number, hit in enumerate(retrieval.hits, start=1):
        near = hit.dense_distance is not None and hit.dense_distance <= FOUND_DISTANCE
        distance = "" if hit.dense_distance is None else f"  ({hit.dense_distance:.2f}"
        distance += ", close)" if near else ")" if distance else ""
        print(f"[{number}] {hit.citation()}{distance}")
    return 0


def _reset(args: argparse.Namespace) -> int:
    from send2trash import send2trash

    from vesper.memory.corpus.conversations import default_path

    path = default_path()
    if not path.exists():
        print("There is no past-conversations index.")
        return 0
    if not args.yes:
        answer = input(f"Send the past-conversations index ({path}) to the Recycle Bin? [y/N] ")
        if answer.strip().lower() not in {"y", "yes"}:
            print("Nothing changed.")
            return 0
    for suffix in ("", "-wal", "-shm"):
        part = path.with_name(path.name + suffix)
        if part.exists():
            send2trash(str(part))
    print("The index is in the Recycle Bin; your trace history was not touched.")
    return 0
