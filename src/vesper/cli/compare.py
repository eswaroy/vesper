"""``vesper compare`` — ask each model the same question, blind, and pick the better answer.

    vesper compare "explain write-ahead logging"
    vesper compare --with groq:openai/gpt-oss-20b --with gemini:gemini-3.5-flash-lite "..."
    vesper models --results        what your picks say so far
    vesper compare --history       your past comparisons: questions, answers, picks

Which model to use should be decided by your own judgement of its answers to your own
questions, not by a benchmark or by whichever was fastest on one afternoon. So each answer is
shown under a letter with no name, in a random order, and you pick; only then is it revealed
who said what and how long each took. The verdict is stored on that answer's trace
(``implicit_signals.compare``), where ``vesper models --results`` reads it back.

Every rule of ``vesper ask`` applies to each call: the same sensitivity gate runs before
anything leaves the machine, free tiers get ordinary content only, and every call is traced.
``--with provider:model`` tries a specific model by its exact id: an alias such as
``*-latest`` is refused, because an alias silently changes which model answers and corrupts
the comparison across months. Trying a model here never changes the default; the pins change
only in ``core/provider_config.py``, after a measurement.
"""

import argparse
import random
import sys
import uuid
from dataclasses import replace
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_FAILED = 1
EXIT_NEEDS_INPUT = 2
MAX_MODELS = 4
LETTERS = "ABCD"
HISTORY_DEFAULT = 5


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "compare",
        help="ask each model the same question, blind, and pick the better answer",
        description="Ask two or more models the same question, show the answers without "
        "names in a random order, and record which you prefer. Free-tier content rules "
        "apply: nothing private.",
    )
    parser.add_argument("text", nargs="*", help="the question")
    parser.add_argument(
        "--with",
        dest="models",
        action="append",
        metavar="PROVIDER[:MODEL]",
        help="a model to include, by exact id (repeat for more; default: each pinned model)",
    )
    parser.add_argument(
        "--history",
        action="store_true",
        help="show your past comparisons: the question, each answer, who wrote it, your pick",
    )
    parser.add_argument(
        "--last",
        type=int,
        default=HISTORY_DEFAULT,
        metavar="N",
        help=f"with --history: the newest N comparisons (default {HISTORY_DEFAULT}; 0 = all)",
    )
    parser.set_defaults(handler=cmd_compare)


def parse_models(specs: list[str] | None) -> list[Any]:
    """Provider configs for ``--with`` values; the pinned hosted models when none are given
    (the local model only when named, ``--with local``: it loads on the GPU or CPU)."""
    from vesper.core.enums import Tier
    from vesper.core.provider_config import DEFAULT_ORDER, PROVIDERS

    if not specs:
        return [PROVIDERS[n] for n in DEFAULT_ORDER if PROVIDERS[n].tier is not Tier.LOCAL]
    configs = []
    for spec in specs:
        name, _, model = spec.partition(":")
        if name not in PROVIDERS:
            raise ValueError(f"{name!r} is not a provider; choose from {', '.join(PROVIDERS)}")
        config = PROVIDERS[name]
        if model and config.tier is Tier.LOCAL and model != config.model:
            # Each local model is its own provider, with its own pinned files and footprint.
            local = ", ".join(n for n, c in PROVIDERS.items() if c.tier is Tier.LOCAL)
            raise ValueError(f"{spec!r}: a local model is chosen by its name ({local})")
        if model:
            if "latest" in model.lower() or model != model.strip():
                raise ValueError(
                    f"{model!r} looks like an alias: use the exact model id, so a comparison "
                    "stays about one model"
                )
            config = replace(config, model=model)
        configs.append(config)
    if len(configs) > MAX_MODELS:
        raise ValueError(f"compare at most {MAX_MODELS} models at a time")
    return configs


def cmd_compare(args: argparse.Namespace) -> int:
    tolerant_stdout()
    text = " ".join(args.text).strip()
    if args.history:
        if text:
            print("error: --history shows past comparisons; it takes no question", file=sys.stderr)
            return EXIT_NEEDS_INPUT
        if args.last < 0:
            print("error: --last must be 0 (all) or more", file=sys.stderr)
            return EXIT_NEEDS_INPUT
        return print_history(args.last)
    if not text:
        print('error: nothing to ask. Usage: vesper compare "your question"', file=sys.stderr)
        return EXIT_NEEDS_INPUT
    if not sys.stdin.isatty():
        print(
            "error: compare needs a terminal, so you can pick the better answer.", file=sys.stderr
        )
        return EXIT_NEEDS_INPUT
    try:
        parse_models(args.models)
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_NEEDS_INPUT

    from types import SimpleNamespace

    from vesper.cli import ask as ask_cli
    from vesper.cli import secrets as secrets_cli
    from vesper.memory.sqlite import StoreLockedError
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.secrets import VaultError
    from vesper.safety.sensitivity import EgressGate

    try:
        vault = secrets_cli.vault_factory()
        gate = EgressGate(vault.redactor())
    except VaultError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    try:
        with (
            TraceWriter(redactor=gate.redactor) as writer,
            TraceStore(writer.db_path) as store,
            ask_cli.http_client_factory() as client,
        ):
            session = SimpleNamespace(
                writer=writer, store=store, gate=gate, vault=vault, entry_point="cli"
            )
            return compare_in_session(session, text, client=client, read=input, models=args.models)
    except StoreLockedError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED


def compare_in_session(
    session: Any,
    question: str,
    *,
    client: Any,
    read: Any,
    models: list[str] | None = None,
    rng: random.Random | None = None,
) -> int:
    """Ask every model, show the answers blind, take the pick, record it, reveal.

    ``session`` needs ``writer``, ``store``, ``gate``, ``vault`` and ``entry_point``: a full
    shell session or the small stand-in ``cmd_compare`` builds.
    """
    from vesper.cli import secrets as secrets_cli
    from vesper.core.orchestrator import ask
    from vesper.safety.secrets import VaultError

    try:
        configs = parse_models(models)
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_NEEDS_INPUT
    try:
        vault = session.vault or secrets_cli.vault_factory()
    except VaultError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED

    answers: list[dict[str, Any]] = []
    for index, config in enumerate(configs):
        session.writer.flush()  # the next call must see this one, so all belong to one session
        outcome = ask(
            question,
            providers=[config],
            writer=session.writer,
            store=session.store,
            vault=vault,
            gate=session.gate,
            client=client,
            on_text=lambda piece: None,
            entry_point=session.entry_point,
            signal_previous=index == 0,  # asking the same question again is not a re-ask
        )
        if outcome.status == "blocked":
            kinds = ", ".join(outcome.sensitivity.kinds)
            print(
                f"Not sent to any model: the question contains {kinds}. Nothing left this machine."
            )
            return EXIT_NEEDS_INPUT
        completion = outcome.cascade.completion if outcome.cascade else None
        if outcome.status != "answered" or completion is None:
            reason = outcome.cascade.error if outcome.cascade else "no answer"
            print(f"  {config.name}/{config.model} gave no answer: {reason}", file=sys.stderr)
            continue
        answers.append(
            {
                "config": config,
                "trace_id": outcome.trace_id,
                "text": completion.text,
                "first_word_s": (completion.ttft_ms or 0) / 1000,
                "total_s": completion.total_ms / 1000,
            }
        )
    if len(answers) < 2:
        print("Fewer than two models answered, so there is nothing to compare.")
        return EXIT_FAILED

    # The order must not say who is who. This is blinding, not security, so a plain shuffle will do.
    (rng or random.Random()).shuffle(answers)  # noqa: S311  blinding order, not a secret
    for letter, answer in zip(LETTERS, answers, strict=False):
        print(f"\n===== Answer {letter} =====\n{answer['text'].strip()}")
    letters = LETTERS[: len(answers)]
    prompt = f"\nWhich is better? [{'/'.join(letters)}, t = about the same, Enter = skip] "
    try:
        pick = read(prompt).strip().upper()
    except (EOFError, KeyboardInterrupt):
        pick = ""

    compare_id = uuid.uuid4().hex[:12]
    if pick in {"", "S", "SKIP"} or (pick not in letters and pick != "T"):
        print("\nNo verdict recorded.")
        _reveal(answers, None)
        return 0
    for position, (letter, answer) in enumerate(zip(letters, answers, strict=True)):
        result = "tie" if pick == "T" else ("win" if letter == pick else "loss")
        session.writer.record_feedback(
            answer["trace_id"],
            implicit_signals={
                "compare": {
                    "id": compare_id,
                    "result": result,
                    "position": position,
                    "against": [
                        f"{a['config'].name}/{a['config'].model}"
                        for a in answers
                        if a is not answer
                    ],
                }
            },
        )
    _reveal(answers, pick)
    print("\nRecorded. `vesper models --results` shows what your picks say so far.")
    return 0


def _reveal(answers: list[dict[str, Any]], pick: str | None) -> None:
    print("\nWho said what:")
    for letter, answer in zip(LETTERS, answers, strict=False):
        config = answer["config"]
        mark = "  <- your pick" if pick == letter else ""
        print(
            f"  {letter}: {config.name}/{config.model}  first word {answer['first_word_s']:.1f} s, "
            f"total {answer['total_s']:.1f} s{mark}"
        )


# ------------------------------------------------------------------ --history
_MARKS = {"win": "your pick", "loss": "not picked", "tie": "about the same"}


def print_history(last: int) -> int:
    """Past comparisons, newest first: the question, each answer as you saw it, your pick."""
    from vesper.memory.sqlite import StoreLockedError
    from vesper.memory.traces import TraceStore

    try:
        with TraceStore() as store:
            history = store.compare_history(limit=last or None)
            total = len(store.compare_history()) if last else len(history)
    except StoreLockedError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    if not history:
        print('No judged comparisons yet. Try:  vesper compare "explain write-ahead logging"')
        return 0
    print(format_history(history, total))
    return 0


def format_history(history: list[dict[str, Any]], total: int) -> str:
    """Text for ``--history``; ``total`` is how many judged comparisons exist in all."""
    from datetime import datetime

    lines = [
        f"Your comparisons, newest first ({len(history)} of {total}; "
        "skipped ones recorded no verdict and are not kept as comparisons):"
    ]
    for number, entry in enumerate(history, start=1):
        when = datetime.fromtimestamp(entry["ts"]).strftime("%Y-%m-%d %H:%M")
        picked = [a["executed"] for a in entry["answers"] if a["result"] == "win"]
        verdict = f"you picked {picked[0]}" if picked else "you called them about the same"
        lines += ["", "=" * 78, f"#{number}  {when}  {verdict}", "", "Question:"]
        lines.append(f"  {(entry['question'] or '(question not stored)').strip()}")
        for letter, answer in zip(LETTERS, entry["answers"], strict=False):
            seconds = (answer["latency_ms_total"] or 0) / 1000
            mark = _MARKS.get(answer["result"], answer["result"])
            lines += ["", f"--- Answer {letter}: {answer['executed']}  ({seconds:.1f} s)  {mark}"]
            text = answer["text"]
            lines.append(text.strip() if text else "(this answer's text was not stored)")
    return "\n".join(lines)
