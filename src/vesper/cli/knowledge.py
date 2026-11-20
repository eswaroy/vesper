"""``vesper knowledge``: the library from a terminal (P2).

vesper knowledge                 what is there, and what was held back
vesper knowledge add PATH        include a file or a folder (add --all for a large folder)
vesper knowledge remove N        take a source out of every table
vesper knowledge gaps            what the library could not answer
vesper knowledge implicit on|off answer ordinary questions from it (off until you say)
vesper knowledge questions       your own questions of it, labelled by you, scored in aggregate
vesper knowledge build           finish meaning search for what is waiting (plugged in only)
vesper knowledge selftest [run]  how well it answers from each chapter, by its own test questions
"""

import argparse
import sys
from pathlib import Path


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "knowledge", help="the library of books and papers: add, list, remove"
    )
    sub = parser.add_subparsers(dest="action")
    parser.set_defaults(handler=_list)
    add = sub.add_parser("add", help="include a file or a folder")
    add.add_argument("path")
    add.add_argument("--all", action="store_true", help="take a folder over 20 files or 1 GB")
    add.set_defaults(handler=_add)
    remove = sub.add_parser("remove", help="remove a source by its number")
    remove.add_argument("source")
    remove.set_defaults(handler=_remove)
    build = sub.add_parser("build", help="finish meaning search (plugged in only)")
    build.set_defaults(handler=_build)
    implicit = sub.add_parser("implicit", help="answer ordinary questions from the library")
    implicit.add_argument("state", nargs="?", choices=["on", "off"])
    implicit.set_defaults(handler=_implicit)
    gaps = sub.add_parser("gaps", help="questions the library could not answer")
    gaps.set_defaults(handler=_gaps)
    questions = sub.add_parser("questions", help="your real questions: label them, score them")
    questions.add_argument(
        "verb", nargs="?", choices=["status", "label", "score"], default="status"
    )
    questions.set_defaults(handler=_questions)
    tested = sub.add_parser(
        "selftest", help="how well it answers from each chapter (S9): show, or run them now"
    )
    tested.add_argument("verb", nargs="?", choices=["show", "run"], default="show")
    tested.set_defaults(handler=_selftest)


def _list(args: argparse.Namespace) -> int:
    from vesper.capabilities.tools import knowledge

    print(knowledge.listing()["said"])
    print(knowledge.status()["said"])
    return 0


def _add(args: argparse.Namespace) -> int:
    from vesper.capabilities.errors import CapabilityError
    from vesper.capabilities.tools import knowledge
    from vesper.memory.corpus.sources import SourceError

    root = Path(args.path)
    if not root.is_absolute():
        print("error: give the full path; vesper never guesses where a file is", file=sys.stderr)
        return 2
    try:
        print(knowledge.add(str(root), all=args.all)["said"])
    except (CapabilityError, SourceError) as error:  # a refusal is the answer, in a sentence
        print(f"error: {error}", file=sys.stderr)
        return 2
    return 0


def _remove(args: argparse.Namespace) -> int:
    from vesper.capabilities.errors import CapabilityError
    from vesper.capabilities.tools import knowledge

    try:
        print(knowledge.remove(args.source)["said"])
    except CapabilityError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    return 0


def _build(args: argparse.Namespace) -> int:
    """Typed by the owner, plugged in. Stops on battery or low memory and resumes when run again."""
    from vesper.capabilities.tools import knowledge
    from vesper.core import power
    from vesper.memory.knowledge import ingest, vectors

    def stop() -> str | None:
        state = power.read()
        if state is None or state.on_battery:
            return "the laptop is not plugged in"
        if vectors.free_gb() < vectors.MIN_FREE_GB:
            return "too little memory is free"
        return None

    why = stop()
    if why:
        print(f"Not started: {why}.", file=sys.stderr)
        return 2
    with knowledge._store() as store:
        done = ingest.embed_missing(store, knowledge._embedder(), stop=stop)
    print(f"{done['made']} passages can now be found by meaning.")
    if done["stopped"]:
        print(f"Stopped: {done['stopped']}. Run it again to carry on.")
    return 0


def _selftest(args: argparse.Namespace) -> int:
    """The library's own test questions, by chapter (S9). ``run`` asks every one now, through
    the same find-and-show path an answer uses; no model writes or marks a question."""
    from vesper.memory.knowledge import selftest
    from vesper.memory.knowledge import store as library

    if not library.default_path().is_file():
        print("Your knowledge library has nothing in it yet.")
        return 0
    if args.verb == "run":
        from vesper.core.knowledge_answer import Library
        from vesper.memory.attention import store_key
        from vesper.memory.traces import TraceWriter, default_db_path
        from vesper.triage.embed import BgeSmallEmbedder

        opened = Library.open(BgeSmallEmbedder(), key=library.store_key())
        if opened is None:
            print("Nothing in your library is ready to test yet.")
            return 0
        try:
            done = selftest.run(opened)
        finally:
            opened.close()
        with TraceWriter(default_db_path(), key=store_key()) as writer:
            writer.submit(selftest.trace_record(done))
        flagged_now = f"{done['flagged']} chapter{'' if done['flagged'] == 1 else 's'} flagged"
        print(f"Asked {done['made']} test questions of {done['chapters']} chapters: "
              f"{done['answered']} answered, {flagged_now}.")  # fmt: skip
    with library.KnowledgeStore(key=library.store_key()) as store:
        scores = selftest.scores(store)
    if not scores:
        print("Not tested yet: `vesper knowledge selftest run` (or the night shift) tests it.")
        return 0
    flagged = [s for s in scores if s.flags]
    tested = f"{len(scores)} chapter{'' if len(scores) == 1 else 's'} tested"
    print(f"{tested}; {len(flagged)} flagged. These questions use the "
          "book's own words, so they are easier than yours: a low score is a sure sign of "
          "trouble, a high one is not proof.")  # fmt: skip
    for score in flagged + [s for s in scores if not s.flags]:
        print(f"  {'!' if score.flags else ' '} {selftest.said(score)}")
    return 0


def _gaps(args: argparse.Namespace) -> int:
    from vesper.memory.knowledge import store as library

    with library.KnowledgeStore(key=library.store_key()) as store:
        rows = store.gaps()
    print(f"{len(rows)} questions the library could not answer." if rows else "No gaps yet.")
    for row in rows[:40]:
        print(f"  {row['reason']}")
    from vesper.memory.knowledge import proposals

    if suggested := proposals.said(row["reason"] for row in rows):
        print(suggested)
    return 0


def _trace_connection() -> object:
    from vesper.cli.store import store_key
    from vesper.memory import sqlite as db
    from vesper.memory.traces import default_db_path

    path = default_db_path()
    return db.connect(path, key=store_key(path))


def _questions(args: argparse.Namespace) -> int:
    """Labelled at the owner's terminal only; a session never labels or reads this slice."""
    from vesper.eval import realquestions as rq

    data = rq.load()
    if args.verb == "status":
        print(rq.status(data))
        return 0
    if args.verb == "label":
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            print("Your questions are labelled by you, at a terminal: it shows your own words.")
            return 2
        return _label_questions(data)
    return _score_questions(data)


def _text_of(connection: object) -> object:
    def read(trace_id: str) -> str | None:
        row = connection.execute("SELECT raw_text FROM traces WHERE id = ?", (trace_id,)).fetchone()
        return row["raw_text"] if row else None

    return read


def _label_questions(data: dict) -> int:
    import random

    from vesper.eval import realquestions as rq
    from vesper.memory.knowledge import store as library
    from vesper.memory.knowledge.retrieve import Retriever

    connection = _trace_connection()
    if not data["drawn"]:
        data["drawn"] = rq.draw(rq.candidates(connection))
    print(f"{len(data['drawn'])} of your questions. For each, type the numbers of the passages "
          "that answer it, n if none does, s to skip, q to stop. Saved after each.")  # fmt: skip
    read = _text_of(connection)
    with library.KnowledgeStore(key=library.store_key()) as store:
        retriever = Retriever(store)
        for trace_id in data["drawn"]:
            text = read(trace_id)
            if trace_id in data["labels"] or text is None:
                continue
            found = retriever.search(text, k=rq.K, ways=("bm25",), rerank=False).passages
            shown = random.sample(list(found), len(found))  # order hidden, on purpose  # noqa: S311
            print(f"\n{text}")
            for number, passage in enumerate(shown, 1):
                print(f"  {number}. {passage.title}: {passage.text[:300]}")
            answer = input("> ").strip().lower()
            if answer == "q":
                break
            if answer == "s":
                continue
            picked = [] if answer == "n" else [int(n) for n in answer.split() if n.isdigit()]
            chunks = [shown[n - 1].chunk_no for n in picked if 0 < n <= len(shown)]
            data["labels"][trace_id] = {"chunks": chunks}
            rq.save(data)
    rq.save(data)
    print(rq.status(data))
    return 0


def _score_questions(data: dict) -> int:
    from vesper.eval import realquestions as rq
    from vesper.memory.knowledge import store as library
    from vesper.memory.knowledge.retrieve import Retriever

    connection = _trace_connection()
    with library.KnowledgeStore(key=library.store_key()) as store:
        retriever = Retriever(store)

        def find(text: str) -> list[int]:
            found = retriever.search(text, k=rq.K, ways=("bm25",), rerank=False)
            return [p.chunk_no for p in found.passages]

        print(rq.score(data, _text_of(connection), find))
    return 0


def _implicit(args: argparse.Namespace) -> int:
    from vesper.core import knowledge_answer as ka

    if args.state:
        ka.set_implicit(args.state == "on")
    state = "on" if ka.implicit_on() else "off"
    print(f"Ordinary questions answered from the library: {state}.")
    return 0
