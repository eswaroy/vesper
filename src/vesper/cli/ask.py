"""``vesper ask`` and ``vesper rate``.

The answer streams to stdout; the one-line summary goes to stderr, so
``vesper ask ... > answer.txt`` captures only the answer.
Heavy imports (httpx, keyring) happen inside the commands, never at CLI startup.
"""

import argparse
import sys
from collections.abc import Callable
from typing import Any

from vesper import __version__
from vesper.cli import secrets as secrets_cli
from vesper.cli.console import tolerant_stdout
from vesper.core.provider_config import DEFAULT_ORDER, PROVIDERS

EXIT_FAILED = 1
EXIT_BLOCKED = 3
EXIT_CANCELLED = 130

PRIVACY_NOTE = (
    "Your providers are FREE tiers: Google's terms let it use what you send to improve "
    "its products, and human reviewers may read it. vesper refuses requests containing "
    "credentials, card/Aadhaar/PAN/SSN numbers, email addresses or phone numbers — but it "
    "cannot yet recognise private matters written in plain words. Do not ask about "
    "anything confidential."
)


def _default_http_client() -> Any:
    import httpx

    return httpx.Client(headers={"User-Agent": f"vesper/{__version__}"})


def _default_policy() -> Any:
    from vesper.core.policy import ModelPolicy

    return ModelPolicy()


# Tests replace these; nothing else should. `tests/conftest.py` makes every test
# deterministic (no exploration, no shadows) unless a test opts back in.
http_client_factory: Callable[[], Any] = _default_http_client
policy_factory: Callable[[], Any] = _default_policy
shadow_rate: float = 0.05  # core/shadow.SHADOW_RATE


def register(subparsers: Any) -> None:
    ask_parser = subparsers.add_parser(
        "ask",
        help="ask a hosted model (every request is logged to the local trace store)",
        description=f"Ask a question. {PRIVACY_NOTE}",
    )
    ask_parser.add_argument("text", nargs="*", help="your question (or pipe it on standard input)")
    ask_parser.add_argument(
        "--provider",
        choices=sorted(PROVIDERS),
        help="use only this provider, with no fallback "
        f"(default order: {' -> '.join(DEFAULT_ORDER)})",
    )
    ask_parser.set_defaults(handler=cmd_ask)

    rate_parser = subparsers.add_parser(
        "rate", help="rate an answer good or bad (defaults to your latest question)"
    )
    rate_parser.add_argument("verdict", choices=["good", "bad"])
    rate_parser.add_argument(
        "--trace", help="trace id, or its first characters, shown after an answer"
    )
    rate_parser.set_defaults(handler=cmd_rate)


def cmd_ask(args: argparse.Namespace) -> int:
    text = " ".join(args.text).strip()
    if not text and not sys.stdin.isatty():
        text = sys.stdin.read().strip()
    if not text:
        print("error: nothing to ask. Usage: vesper ask <question>", file=sys.stderr)
        return 2

    from vesper.memory.sqlite import StoreLockedError
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.secrets import VaultError
    from vesper.safety.sensitivity import EgressGate

    tolerant_stdout()
    names = [args.provider] if args.provider else list(DEFAULT_ORDER)
    try:
        vault = secrets_cli.vault_factory()
        gate = EgressGate(vault.redactor())
    except VaultError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAILED

    try:
        with (
            TraceWriter(redactor=gate.redactor) as writer,
            TraceStore(writer.db_path) as store,
            http_client_factory() as client,
        ):
            return run_ask(
                text,
                providers=[PROVIDERS[name] for name in names],
                writer=writer,
                store=store,
                vault=vault,
                gate=gate,
                client=client,
            )
    except StoreLockedError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAILED


def run_ask(
    text: str,
    *,
    providers: Any,
    writer: Any,
    store: Any,
    vault: Any,
    gate: Any,
    client: Any,
    entry_point: str = "cli",
    shadow: Any = None,
) -> int:
    """Ask a model, stream the answer, print the one-line summary, return an exit code.

    The one-shot command and the interactive shell both come through here. Both explore
    (``core/policy.py``) and shadow (``core/shadow.py``): the shell passes its own runner,
    which lives as long as the shell; otherwise one is made here and drained before return.
    """
    from vesper.core.orchestrator import ask

    own_shadow = shadow is None
    runner = shadow or shadow_runner(vault=vault, gate=gate, client=client, writer=writer,
                                     store=store)  # fmt: skip
    facts = None
    try:
        facts, embedder, memory_error = _memory_inputs()
        outcome = ask(
            text,
            providers=providers,
            writer=writer,
            store=store,
            vault=vault,
            gate=gate,
            client=client,
            on_text=_print_piece,
            entry_point=entry_point,
            policy=policy_factory(),
            shadow=runner,
            facts=facts,
            embedder=embedder,
            memory_error=memory_error,
        )
    finally:
        if facts is not None:
            facts.close()
        if own_shadow:
            runner.drain()
    short_id = outcome.trace_id[:8]
    cascade = outcome.cascade
    if outcome.status == "answered" and cascade and cascade.completion:
        if not cascade.completion.text.endswith("\n"):
            print(flush=True)  # stdout must finish its line before stderr writes
        print(_summary(cascade, short_id), file=sys.stderr)
        return 0
    if outcome.status == "blocked":
        kinds = ", ".join(outcome.sensitivity.kinds)
        print(
            f"Not sent. This request contains {kinds} ({outcome.sensitivity.level}).\n"
            f"{PRIVACY_NOTE}\nRemove those details and ask again.  [trace {short_id}]",
            file=sys.stderr,
        )
        return EXIT_BLOCKED
    if outcome.status == "cancelled":
        print(f"\nCancelled.  [trace {short_id}]", file=sys.stderr)
        return EXIT_CANCELLED
    from vesper.core.nomodel import said

    why = said(cascade) or (cascade.error if cascade else "")
    print(f"\nerror: no provider answered. {why}", file=sys.stderr)
    print(f"[trace {short_id}]", file=sys.stderr)
    return EXIT_FAILED


def _memory_inputs() -> tuple[Any, Any, str | None]:
    from vesper.memory.facts import open_if_any, store_key

    try:
        facts = open_if_any(key=store_key())
    except Exception as error:  # noqa: BLE001 - no stale context when the facts store cannot open
        return None, None, type(error).__name__
    if facts is None:
        return None, None, None
    try:
        from vesper.cli.capabilities import embedder_factory

        return facts, embedder_factory(), None
    except Exception as error:  # noqa: BLE001 - traced as unavailable; never reuse stale context
        return facts, None, type(error).__name__


def shadow_runner(*, vault: Any, gate: Any, client: Any, writer: Any, store: Any) -> Any:
    """A shadow runner over the trace store's governor and circuit breaker."""
    from vesper.core.cascade import TraceBreaker
    from vesper.core.governor import Governor
    from vesper.core.shadow import ShadowRunner

    return ShadowRunner(
        vault=vault, gate=gate, client=client, writer=writer,
        governor=Governor(store.spend_since), breaker=TraceBreaker(store.recent_provider_attempts),
        rate=shadow_rate,
    )  # fmt: skip


def latest_by_you(store: Any) -> dict[str, Any] | None:
    """Your most recent request from any front door you type or speak at (core/feedback.PERSON:
    the terminal, the prompt, voice, the hotkey window and the page), so `vesper rate` and the
    shell's :good and :bad find the right one. Until 2026-10-18 the page and the hotkey window
    were left out, so an answer given there was never rated."""
    from vesper.core.feedback import PERSON

    found = [store.latest_request(entry) for entry in PERSON]
    return max((row for row in found if row), key=lambda row: row["ts"], default=None)


def cmd_rate(args: argparse.Namespace) -> int:
    from vesper.memory.traces import AmbiguousTraceIdError, TraceStore, TraceWriter

    with TraceStore() as store:
        try:
            target = store.find_by_prefix(args.trace) if args.trace else latest_by_you(store)
        except (ValueError, AmbiguousTraceIdError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return EXIT_FAILED
    if target is None:
        print("error: no matching question found to rate", file=sys.stderr)
        return EXIT_FAILED
    from vesper.core import feedback

    with TraceWriter(store.db_path) as writer:
        feedback.rate(writer, target["id"], 1 if args.verdict == "good" else -1, "command")
    preview = (target.get("raw_text") or "")[:60]
    print(f"Rated {args.verdict}: {preview!r}  [trace {target['id'][:8]}]")
    return 0


def _summary(cascade: Any, short_id: str) -> str:
    completion = cascade.completion
    parts = [f"{completion.provider}/{completion.model}"]
    if completion.ttft_ms is not None:
        parts.append(f"first word {completion.ttft_ms / 1000:.1f}s")
    parts.append(f"total {completion.total_ms / 1000:.1f}s")
    if completion.tokens_in is not None and completion.tokens_out is not None:
        parts.append(f"{completion.tokens_in}+{completion.tokens_out} tokens")
    failed = [a for a in cascade.attempts if a.error_kind]
    if failed:
        parts.append("after " + ", ".join(f"{a.provider} {a.error_kind}" for a in failed))
    parts.append(f"trace {short_id}")
    return "-- " + " | ".join(parts)


def _print_piece(piece: str) -> None:
    sys.stdout.write(piece)
    sys.stdout.flush()
