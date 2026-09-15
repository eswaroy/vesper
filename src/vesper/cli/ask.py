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


# Tests replace this; nothing else should.
http_client_factory: Callable[[], Any] = _default_http_client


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

    from vesper.core.orchestrator import ask
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.secrets import VaultError
    from vesper.safety.sensitivity import EgressGate

    _tolerant_stdout()
    names = [args.provider] if args.provider else list(DEFAULT_ORDER)
    try:
        vault = secrets_cli.vault_factory()
        gate = EgressGate(vault.redactor())
    except VaultError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAILED

    with (
        TraceWriter(redactor=gate.redactor) as writer,
        TraceStore(writer.db_path) as store,
        http_client_factory() as client,
    ):
        outcome = ask(
            text,
            providers=[PROVIDERS[name] for name in names],
            writer=writer,
            store=store,
            vault=vault,
            gate=gate,
            client=client,
            on_text=_print_piece,
        )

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
    print(f"\nerror: no provider answered. {cascade.error if cascade else ''}", file=sys.stderr)
    print(f"[trace {short_id}]", file=sys.stderr)
    return EXIT_FAILED


def cmd_rate(args: argparse.Namespace) -> int:
    from vesper.memory.traces import AmbiguousTraceIdError, TraceStore, TraceWriter

    with TraceStore() as store:
        try:
            target = store.find_by_prefix(args.trace) if args.trace else store.latest_request("cli")
        except (ValueError, AmbiguousTraceIdError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return EXIT_FAILED
    if target is None:
        print("error: no matching question found to rate", file=sys.stderr)
        return EXIT_FAILED
    with TraceWriter(store.db_path) as writer:
        writer.record_feedback(target["id"], explicit_feedback=1 if args.verdict == "good" else -1)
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


def _tolerant_stdout() -> None:
    """Keep every character when output is piped or redirected.

    A Windows console already receives Unicode, but a pipe or file falls back to a
    legacy code page that turns Telugu, Hindi or emoji into "?". Use UTF-8 there.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        if stream.isatty():
            reconfigure(errors="replace")
        else:
            reconfigure(encoding="utf-8", errors="replace")
