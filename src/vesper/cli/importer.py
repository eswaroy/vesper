"""``vesper import <source>`` — load chat history as bootstrap traces, then embed it.

Prints counts only. Message content is never shown: terminal output ends up in
scrollback, screenshots and shared logs.
"""

import argparse
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from vesper.cli import secrets as secrets_cli

# Each parser exposes find_export_files, load_conversations, parse_conversations and
# count_empty_user_messages. Everything after parsing is shared.
PARSER_NAMES = ("claude", "chatgpt")


def _default_embedder() -> Any:
    from vesper.triage import embed

    if not embed.is_installed():
        print(
            "Downloading the embedding model (bge-small-en-v1.5, 127 MB, one time) "
            "to tools/models/ ...",
            file=sys.stderr,
        )
        embed.download(on_progress=_download_progress())
        print(file=sys.stderr)
    return embed.BgeSmallEmbedder()


# Tests replace this; nothing else should.
embedder_factory: Callable[[], Any] = _default_embedder


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "import",
        help="import past chat history as bootstrap traces (local only, nothing is sent)",
        description="Import a chat-history export into the local trace store and embed it on "
        "this machine. Only counts are printed; message content is never shown.",
    )
    parser.add_argument("source", choices=PARSER_NAMES, help="which export to import")
    parser.add_argument(
        "--path",
        type=Path,
        help="export folder (default: exported_data/<source>)",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="parse and report without writing anything"
    )
    parser.add_argument(
        "--no-embed", action="store_true", help="import without computing embeddings"
    )
    parser.set_defaults(handler=cmd_import)


def cmd_import(args: argparse.Namespace) -> int:
    from vesper.core import paths
    from vesper.memory.bootstrap.importer import embed_imported, import_requests
    from vesper.memory.traces import TraceStore, TraceWriter, default_db_path
    from vesper.safety.secrets import VaultError
    from vesper.safety.sensitivity import EgressGate

    parser = _parser_for(args.source)
    folder = args.path or _export_folder(paths.exports_dir(), args.source)
    files = parser.find_export_files(folder) if folder.is_dir() else []
    if not files:
        print(f"error: no conversations*.json found under {folder}", file=sys.stderr)
        return 1
    try:
        conversations = parser.load_conversations(files)
    except (OSError, ValueError) as exc:
        print(f"error: could not read the export: {exc}", file=sys.stderr)
        return 1

    try:
        # Exact redaction of stored keys: people paste API keys into chats.
        gate = EgressGate(secrets_cli.vault_factory().redactor())
    except VaultError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    requests = parser.parse_conversations(conversations)
    empty = parser.count_empty_user_messages(conversations)

    if args.dry_run:
        # Truly read-only: compare against an existing store, never create one.
        db_path = default_db_path()
        store = TraceStore(db_path) if db_path.exists() else None
        try:
            report = import_requests(
                requests, source=args.source, writer=None, store=store, gate=gate, dry_run=True
            )
        finally:
            if store is not None:
                store.close()
        _print_report(report, len(conversations), empty, dry_run=True)
        return 0

    with TraceStore() as store:
        with TraceWriter(store.db_path, redactor=gate.redactor) as writer:
            report = import_requests(
                requests, source=args.source, writer=writer, store=store, gate=gate
            )
        _print_report(report, len(conversations), empty, dry_run=False)
        sys.stdout.flush()  # the report must appear before stderr progress lines
        if args.no_embed:
            return 0 if report.failed == 0 else 1
        try:
            embedder = embedder_factory()
            print("Embedding on this machine ...", file=sys.stderr)
            report.embedded = embed_imported(store, embedder, on_progress=_embed_progress)
            print(file=sys.stderr)
        except KeyboardInterrupt:
            print("\nEmbedding interrupted. Run the same command again to finish.", file=sys.stderr)
            return 130
        print(f"Embedded:           {report.embedded}")
    return 0 if report.failed == 0 else 1


def _parser_for(source: str) -> Any:
    from vesper.memory.bootstrap import chatgpt, claude

    return {"claude": claude, "chatgpt": chatgpt}[source]


def _export_folder(exports_dir: Path, source: str) -> Path:
    """``exported_data/<source>``, matching the folder name however it is capitalised."""
    exact = exports_dir / source
    if exact.is_dir() or not exports_dir.is_dir():
        return exact
    for candidate in sorted(exports_dir.iterdir()):
        if candidate.is_dir() and candidate.name.lower() == source.lower():
            return candidate
    return exact


def _print_report(report: Any, conversations: int, empty: int, dry_run: bool) -> None:
    def day(ts: float | None) -> str:
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d") if ts else "-"

    heading = "Dry run - nothing written" if dry_run else "Import complete"
    print(heading)
    print(f"Conversations:      {conversations}")
    print(f"Questions found:    {report.requests_found}  ({empty} empty messages skipped)")
    print(f"Imported now:       {report.imported}  (+{report.tool_calls} tool-call rows)")
    print(f"Already present:    {report.already_present}")
    if report.duplicate_ids:
        print(f"Duplicate ids:      {report.duplicate_ids}  (skipped, not merged)")
    print(f"Date range:         {day(report.first_ts)} to {day(report.last_ts)}")
    levels = ", ".join(f"{level} {count}" for level, count in sorted(report.sensitivity.items()))
    print(f"Sensitivity:        {levels or '-'}  (CRITICAL values are masked)")
    flags = ", ".join(f"{name} {count}" for name, count in sorted(report.signals.items()))
    print(f"Signals:            {flags or '-'}")
    if report.failed:
        print(f"FAILED to store:    {report.failed}  (see log)")


def _embed_progress(done: int, total: int) -> None:
    print(f"\r  {done}/{total}", end="", file=sys.stderr, flush=True)


def _download_progress() -> Callable[[str, int, int], None]:
    shown: dict[str, int] = {}

    def report(name: str, done: int, total: int) -> None:
        percent = done * 100 // max(total, 1)
        if shown.get(name) != percent:
            shown[name] = percent
            print(f"\r  {name}: {percent}%", end="", file=sys.stderr, flush=True)

    return report
