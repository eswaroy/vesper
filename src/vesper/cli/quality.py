"""``vesper quality``: the answer-quality set, judged blind by you (eval/quality.py).

    vesper quality                  counts only: drawn, prepared, judged, skipped, by part
    vesper quality prepare          at your terminal: draws the set once, then asks two models
                                    each question (default: the two hosted rungs; --with to
                                    choose), paced for the free tiers; Ctrl+C stops, run again
                                    to go on
    vesper quality label            at your terminal: judge each pair of answers, blind
    vesper quality score            the open part: per pair of models, wins, ties, both bad
    vesper quality score --sealed   the sealed part, in aggregate (for a gate); --record keeps
                                    a content-free line in eval/results/quality.jsonl

``prepare`` sends your own questions (NORMAL ones only, through the same gate as `vesper ask`)
to the models, and ``label`` shows them with the answers, so only you run either: both refuse
without a terminal. Answers are traced at the entry point ``eval``, never counted as use.
"""

import argparse
import sys
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_REFUSED = 2
EXIT_FAILED = 1

INTRO = """\
The answer-quality set: about 150 of your own questions, each answered by two models. You see
the question and both answers, A and B, in an order chosen at random; which model wrote which
is never shown here. Pick the better one, or say they are about the same, or both bad. Skip a
question that needs an earlier conversation, is unclear, or that you would rather not judge.
Every pick is saved at once; q stops, and `vesper quality label` carries on later.
"""


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "quality",
        help="the answer-quality set: two answers to each of your questions, judged blind by you",
        description="Judge pairs of answers to your own questions, blind. The open part is "
        "scored as often as wanted; the sealed part is for a gate, in aggregate only.",
    )
    commands = parser.add_subparsers(dest="quality_command", metavar="<command>")
    commands.add_parser("status", help="counts only")
    prepare = commands.add_parser("prepare", help="draw once, then ask two models each question")
    prepare.add_argument(
        "--with", dest="models", action="append", metavar="PROVIDER[:MODEL]",
        help="one of the two models, by exact id (twice; default: the two hosted rungs)",
    )  # fmt: skip
    prepare.add_argument("--limit", type=int, metavar="N", help="at most N questions this run")
    commands.add_parser("label", help="judge each pair of answers, blind, at your terminal")
    score = commands.add_parser("score", help="per pair of models: wins, ties, both bad")
    score.add_argument("--sealed", action="store_true", help="the sealed part, for a gate")
    score.add_argument("--record", action="store_true", help="keep a content-free results line")
    score.add_argument("--note", default="", help="with --record: what this score is for")
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    command = getattr(args, "quality_command", None)
    if command == "prepare":
        return _prepare(args)
    if command == "label":
        return _label()
    if command == "score":
        return _score(args)
    return _status()


def _load() -> Any:
    from vesper.eval import quality

    return quality.load()


def _status() -> int:
    from vesper.eval import quality

    try:
        found = quality.status(_load())
    except quality.QualityError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_REFUSED
    print(format_status(found))
    return 0


def format_status(found: dict[str, Any]) -> str:
    if not found.get("drawn"):
        return "No answer-quality set yet. You draw and prepare it with `vesper quality prepare`."
    parts = ", ".join(f"{part} {n}" for part, n in found["by_part"].items())
    sources = ", ".join(f"{source} {n}" for source, n in found["by_source"].items())
    judged = found["judged"]
    lines = [
        f"answer-quality set drawn {found['drawn_on']}: {found['drawn']} questions ({parts})",
        f"  from: {sources}",
        f"  pairs prepared {found['prepared']}, judged open {judged['open']} and sealed "
        f"{judged['sealed']}, questions skipped {found['skipped']}, forgotten since "
        f"{found['forgotten']}",
    ]
    for part, digest in found["hash"].items():
        lines.append(f"  {part} part {digest}")
    return "\n".join(lines)


def _at_a_terminal(what: str) -> bool:
    if sys.stdin.isatty() and sys.stdout.isatty():
        return True
    print(
        f"{what} is yours, at a terminal: it uses your own questions. Nothing was done.",
        file=sys.stderr,
    )
    return False


def model_id(config: Any) -> str:
    return f"{config.name}/{config.model}"


def answerer(ask: Any, configs: dict[str, Any], **session: Any) -> Any:
    """``answer(question, model)`` for eval/quality.prepare: one `vesper ask` to one model, at
    the entry point ``eval`` and never a re-ask; the answer's trace id, or None."""

    def answer(question: str, model: str) -> str | None:
        session["writer"].flush()
        outcome = ask(
            question,
            providers=[configs[model]],
            on_text=lambda piece: None,
            entry_point="eval",
            signal_previous=False,
            **session,
        )
        completion = outcome.cascade.completion if outcome.cascade else None
        if outcome.status != "answered" or completion is None:
            return None
        return outcome.trace_id

    return answer


def _visible_hashes() -> set[str]:
    from vesper.eval import DEFAULT_GOLDEN, load_golden
    from vesper.memory.traces import request_hash
    from vesper.safety.redaction import Redactor

    redactor = Redactor()
    return {request_hash(e.request, redactor) for e in load_golden(DEFAULT_GOLDEN).entries}


def _prepare(args: argparse.Namespace) -> int:
    if not _at_a_terminal("Preparing the answer-quality set"):
        return EXIT_REFUSED
    from vesper.cli import ask as ask_cli
    from vesper.cli import secrets as secrets_cli
    from vesper.cli.compare import parse_models
    from vesper.cli.store import store_key
    from vesper.core.orchestrator import ask
    from vesper.eval import holdout, quality
    from vesper.memory import sqlite as db
    from vesper.memory.traces import TraceStore, TraceWriter, default_db_path
    from vesper.safety.secrets import VaultError
    from vesper.safety.sensitivity import EgressGate

    try:
        configs = parse_models(args.models)
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_REFUSED
    if len(configs) != 2:
        print("error: a pair is two models (--with twice, or neither)", file=sys.stderr)
        return EXIT_REFUSED
    by_id = {model_id(c): c for c in configs}
    store_path = default_db_path()
    if not store_path.is_file():
        print("There is no trace store yet: nothing to draw from.")
        return 0
    try:
        data = quality.load()
        vault = secrets_cli.vault_factory()
        gate = EgressGate(vault.redactor())
    except (quality.QualityError, holdout.HeldOutError, VaultError) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    conn = db.connect(store_path, store_key(store_path), read_only=True)
    try:
        if data is None:
            excluded = quality.exclusions(_visible_hashes(), holdout.load())
            chosen = quality.draw(quality.candidates(conn, exclude_hashes=excluded))
            data = quality.new_set(chosen)
            quality.save(data)
            print(f"Drew {len(chosen)} of your questions.")
        print(f"Asking {len(by_id)} models each question, paced for the free tiers. "
              "Ctrl+C stops; run it again to go on.")  # fmt: skip
        with (
            TraceWriter(redactor=gate.redactor) as writer,
            TraceStore(writer.db_path) as store,
            ask_cli.http_client_factory() as client,
        ):
            answer = answerer(
                ask, by_id, writer=writer, store=store, vault=vault, gate=gate, client=client
            )
            counts = quality.prepare(
                data, models=list(by_id), answer=answer, text_of=holdout.store_texts(conn),
                save_to=quality.save, limit=args.limit,
            )  # fmt: skip
    except KeyboardInterrupt:
        print("\nStopped; every answer so far is kept.")
        return 0
    finally:
        conn.close()
    print(
        f"Prepared {counts['prepared']} this time ({counts['already']} were already), "
        f"{counts['failed']} still missing an answer, {counts['gone']} forgotten since."
    )
    return 0


def answers_of(conn: Any) -> Any:
    def answer_of(trace: str) -> str | None:
        row = conn.execute("SELECT output_text FROM traces WHERE id = ?", (trace,)).fetchone()
        return row[0] if row and row[0] else None

    return answer_of


def _label() -> int:
    if not _at_a_terminal("Judging the answer-quality set"):
        return EXIT_REFUSED
    from vesper.cli.store import store_key
    from vesper.eval import holdout, quality
    from vesper.memory import sqlite as db
    from vesper.memory.traces import default_db_path

    try:
        data = quality.load()
    except quality.QualityError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_REFUSED
    if data is None or not quality.status(data)["prepared"]:
        print("Nothing to judge yet: `vesper quality prepare` asks the models first.")
        return 0
    store_path = default_db_path()
    conn = db.connect(store_path, store_key(store_path), read_only=True)
    try:
        print(INTRO)
        print(quality.HELP)
        result = quality.label_session(
            data, text_of=holdout.store_texts(conn), answer_of=answers_of(conn),
            ask=input, say=print, save_to=quality.save,
        )  # fmt: skip
    except (EOFError, KeyboardInterrupt):
        print("\nStopped; every pick so far is saved.")
        return 0
    finally:
        conn.close()
    print(
        f"\nJudged {result['judged']} this time, skipped {result['skipped']}; "
        f"{result['left']} left."
    )
    return 0


def format_score(pairs: list[dict[str, Any]], part: str) -> str:
    if not pairs:
        return f"No judged pairs in the {part} part yet."
    lines = [f"The {part} part, per pair of models:"]
    for pair in pairs:
        first, second = pair["models"]
        decided = pair["wins"][first] + pair["wins"][second]
        verdict = (
            f"{pair['leader']} is better (sign test p = {pair['p']})"
            if pair["leader"]
            else f"no difference shown (sign test p = {pair['p']})"
        )
        lines += [
            f"  {first} against {second}: {pair['judged']} judged",
            f"    wins {pair['wins'][first]} to {pair['wins'][second]}, about the same "
            f"{pair['ties']}, both bad {pair['both_bad']}",
            f"    the answer shown first won {pair['first_shown_won']} of {decided}",
            f"    {verdict}",
        ]
    return "\n".join(lines)


def _commit() -> str | None:
    from pathlib import Path

    from vesper.eval.results import base_commit

    head, dirty = base_commit(Path(__file__).resolve().parents[3])
    return f"{head}+dirty" if head and dirty else head


def _score(args: argparse.Namespace) -> int:
    from vesper.eval import quality

    part = "sealed" if args.sealed else "open"
    try:
        data = _load()
    except quality.QualityError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_REFUSED
    if data is None:
        print("No answer-quality set yet.")
        return 0
    print(format_score(quality.score(data, part), part))
    if args.record:
        if not args.note:
            print("error: --record needs --note: say what this score is for", file=sys.stderr)
            return EXIT_REFUSED
        line = quality.record_line(data, part, note=args.note, commit=_commit())
        path = quality.append(line)
        print(f"Recorded in {path.name} ({part} part {line['hash'][:12]}).")
    return 0
