"""``vesper purge`` and ``vesper forget`` — deleting history, on purpose and everywhere.

    vesper purge                     delete what is past its retention class (asks first)
    vesper purge --before 2026-01-01 delete every request older than a date
    vesper purge --dry-run           show what would go, and stop
    vesper forget --trace ID         forget one request, everywhere vesper keeps anything of it

Both snapshot the store into ``data/backups/`` first, and both apply the deletion to that
snapshot and every other one too (``vesper.safety.retention``): the snapshot protects the
rest of the history if a deletion goes wrong, never the deleted rows. Neither can be
undone; both say what they will do and ask.
"""

import argparse
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vesper.cli.console import tolerant_stdout
from vesper.cli.store import store_key

EXIT_REFUSED = 1
EXIT_NEEDS_INPUT = 2


def register(subparsers: Any) -> None:
    purge = subparsers.add_parser(
        "purge",
        help="delete history past its retention (or before a date)",
        description="Delete requests past their retention class (CRITICAL 30 days, HIGH 180, "
        "NORMAL kept), with their vectors, from the store and every snapshot; prune run "
        "folders older than 90 days and snapshots older than 14. Asks first.",
    )
    purge.add_argument("--before", metavar="YYYY-MM-DD", help="every request older than this date")
    purge.add_argument("--dry-run", action="store_true", help="show what would go and stop")
    purge.add_argument("--yes", action="store_true", help="do not ask")
    purge.set_defaults(handler=_purge)

    forget = subparsers.add_parser(
        "forget",
        help="forget one request everywhere",
        description="Delete one request with everything derived from it: its rows and "
        "vectors, run folders, undo journal entries and backups, snapshots, and every "
        "mention of it in the private labelled sets. Asks first; cannot be undone.",
    )
    forget.add_argument("--trace", required=True, metavar="ID", help="trace id or its prefix")
    forget.add_argument("--yes", action="store_true", help="do not ask")
    forget.set_defaults(handler=_forget)


def _places() -> dict[str, Path]:
    from vesper.core.paths import data_dir
    from vesper.memory.traces import default_db_path

    data = data_dir()
    return {
        "store": default_db_path(),
        "backups": data / "backups",
        "runs": data / "runs",
        "tasks": data / "tasks",
        "side_effects": data / "side_effects",
        "sensitivity": data / "sensitivity",
        "reports": data / "reports",
        # the held-out golden slice (eval/holdout.py): trace ids and labels, cleaned by forget
        "held_out": data / "eval" / "held-out",
        # the answer-quality set (eval/quality.py): trace ids and picks, cleaned by forget
        "quality": data / "eval" / "quality",
        # the triage pool, labels and batch files (triage/, cli/triage.py): ids, hashes, words
        "triage": data / "triage",
    }


PRIVATE_SETS = ("side_effects", "sensitivity", "held_out", "quality", "triage")


def _private_dirs(places: dict[str, Path]) -> list[Path]:
    """The private labelled sets forget and purge clean of a request's ids."""
    return [places[name] for name in PRIVATE_SETS]


def _ask(question: str, args: argparse.Namespace) -> bool:
    if args.yes:
        return True
    if not sys.stdin.isatty():
        print("Nothing was done: there is no terminal to ask in (--yes to go ahead).")
        return False
    return input(f"{question} [y/N] ").strip().lower() in {"y", "yes"}


def _trash() -> Any:
    from send2trash import send2trash

    return send2trash


# ------------------------------------------------------------------ purge
def _purge(args: argparse.Namespace) -> int:
    from vesper.memory.corpus.conversations import default_path as conversations_path
    from vesper.memory.corpus.library import library_dir
    from vesper.memory.corpus.store import default_path as corpus_store_path
    from vesper.memory.drafts import default_path as drafts_store_path
    from vesper.memory.facts import default_path as facts_store_path
    from vesper.memory.reminders import default_path as reminders_store_path

    tolerant_stdout()
    from vesper.memory.encryption import snapshot
    from vesper.safety.retention import plan_purge, purge

    places = _places()
    now = time.time()
    before = None
    if args.before:
        try:
            before = datetime.strptime(args.before, "%Y-%m-%d").replace(tzinfo=UTC).timestamp()
        except ValueError:
            print(f"{args.before} is not a date like 2026-01-01.")
            return EXIT_NEEDS_INPUT
    key = store_key(places["store"])
    counts, _ = plan_purge(places["store"], now=now, before=before, key=key)
    what = f"older than {args.before}" if before else "past their retention class"
    if not counts:
        print(f"No requests {what}. Nothing to purge.")
    else:
        print(f"Requests {what}, with their attempts and vectors (counts only):")
        print(f"  {'class':9} {'imported':>9} {'live':>6}")
        for cls in sorted({c for c, _ in counts}):
            imported, live = counts.get((cls, "imported"), 0), counts.get((cls, "live"), 0)
            print(f"  {cls:9} {imported:>9} {live:>6}")
        print("A retention period counts from when a request was made; for imported history,")
        print("that is the original conversation, not the import.")
        print("They go from the store and from every snapshot. This cannot be undone.")
    print(
        "Run folders, task checkpoints and coding agents' copies older than 90 days, and "
        "snapshots older than 14, go to the Recycle Bin."
    )
    if args.dry_run:
        return 0
    print("This includes their recorded dependent requests and stored results.")
    if not _ask("Purge now?", args):
        return EXIT_NEEDS_INPUT
    from vesper.safety.undo import UndoJournal

    with UndoJournal(places["runs"].parent / "undo") as journal:
        report = purge(
            places["store"], places["backups"], places["runs"], now=now, before=before,
            key=key, trash=_trash(), journal=journal,
            take_snapshot=lambda: snapshot(places["store"], places["backups"], "before-purge", key),
            facts_path=facts_store_path(), conversations_path=conversations_path(),
            reminders_path=reminders_store_path(), drafts_path=drafts_store_path(),
            corpus_path=corpus_store_path(), library_root=library_dir(),
            private_dirs=_private_dirs(places),
            derived_sources=sorted(places["side_effects"].glob("derived*_sources.json")),
            derived=derived_stores(), agents_root=_agents_root(), tasks_root=places["tasks"],
            uploads_root=_uploads_root(),
        )  # fmt: skip
    print(f"Purged {report.requests} request(s), {report.rows} row(s).")
    if report.library:
        print(
            f"  corpus library: {len(report.library)} folder(s), "
            f"{report.corpus_chunks} indexed chunk(s)"
        )
    if report.facts:
        print(f"  remembered facts they wrote: {report.facts}")
    if report.reminders:
        print(f"  reminders they made: {report.reminders}")
    if report.drafts:
        print(f"  mail drafts they kept: {report.drafts}")
    _print_derived(report.derived)
    if report.conversation_chunks:
        print(
            f"  their turns in the past-conversations index: {report.conversation_chunks} chunk(s)"
        )
    for name, rows in report.snapshot_rows.items():
        print(f"  also from snapshot {name}: {rows} row(s)")
    print(f"  run folders pruned: {len(report.runs)}; task folders pruned: "
          f"{len(report.tasks)}; snapshots pruned: {len(report.snapshots_pruned)}")  # fmt: skip
    for path, removed in report.private_mentions.items():
        print(f"  from {Path(path).name}: {removed} labelled mention(s)")
    if report.derived_slice_entries:
        print(
            "Review needed: committed paraphrase entries remain: "
            + ", ".join(report.derived_slice_entries)
        )
    return 0


def _agents_root():
    from vesper.memory.agentruns import work_root

    return work_root()


def _uploads_root():
    from vesper.memory import uploads

    return uploads.default_dir()


def derived_stores() -> list:
    from vesper.safety.derived import stores

    return stores()


def _print_derived(derived: dict) -> None:
    for name, removed in derived.items():
        if removed < 0:
            print(f"  {name}: could not be read; nothing removed there")
        else:
            print(f"  {name}: {removed}")


# ------------------------------------------------------------------ forget
def _forget(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.memory.corpus.conversations import default_path as conversations_path
    from vesper.memory.corpus.library import library_dir
    from vesper.memory.corpus.store import default_path as corpus_store_path
    from vesper.memory.drafts import default_path as drafts_path
    from vesper.memory.encryption import snapshot
    from vesper.memory.facts import default_path as facts_path
    from vesper.memory.reminders import default_path as reminders_path
    from vesper.memory.traces import TraceStore
    from vesper.safety.retention import RetentionError, forget
    from vesper.safety.undo import UndoJournal

    places = _places()
    try:
        key = store_key(places["store"])
        with TraceStore(places["store"], key=key) as store:
            found = store.find_by_prefix(args.trace)
    except ValueError as error:  # malformed, or more than one trace starts with it
        print(f"Nothing was forgotten: {error}")
        return EXIT_NEEDS_INPUT
    if found is None:
        print(f"No trace starts with {args.trace!r}.")
        return EXIT_NEEDS_INPUT
    when = datetime.fromtimestamp(found["ts"], UTC).strftime("%Y-%m-%d %H:%M")
    print(f"Forget request {found['id'][:12]} ({when} UTC, {found.get('entry_point')}),")
    print("with its attempts, vectors, run folders, undo entries and their backups, its rows")
    print("in every snapshot, and every mention of it in the private labelled sets.")
    print(
        "For a memory source, this includes its replacement versions and recorded derived answers."
    )
    print("It can no longer be undone, and this cannot be undone either.")
    if not _ask("Forget it?", args):
        return EXIT_NEEDS_INPUT
    try:
        with UndoJournal() as journal:
            report = forget(
                places["store"], found["id"], places["backups"], places["runs"],
                _private_dirs(places),
                journal=journal,
                key=key, trash=_trash(),
                take_snapshot=lambda: snapshot(
                    places["store"], places["backups"], "before-forget", key
                ),
                derived_sources=sorted(places["side_effects"].glob("derived*_sources.json")),
                corpus_path=corpus_store_path(), library_root=library_dir(),
                facts_path=facts_path(), conversations_path=conversations_path(),
                reminders_path=reminders_path(), drafts_path=drafts_path(),
                derived=derived_stores(),
            )  # fmt: skip
    except RetentionError as error:
        print(f"Nothing was forgotten: {error}")
        return EXIT_REFUSED
    print(f"Forgotten: {report.rows} row(s), {len(report.runs)} run folder(s), "
          f"{report.journal_entries} undo entr(ies).")  # fmt: skip
    if report.library:
        print(f"  from the corpus library: {len(report.library)} file folder(s), "
              f"{report.corpus_chunks} chunk(s) out of the index")  # fmt: skip
    if report.conversation_chunks:
        print(f"  from the past-conversations index: {report.conversation_chunks} chunk(s)")
    if report.reminders:
        print(f"  the reminder it made: {report.reminders}")
    if report.drafts:
        print(f"  the mail draft it kept: {report.drafts}")
    _print_derived(report.derived)
    for name, rows in report.snapshot_rows.items():
        print(f"  from snapshot {name}: {rows} row(s)")
    for path, removed in report.private_mentions.items():
        print(f"  from {Path(path).name}: {removed} mention(s)")
    if report.derived_slice_entries:
        print("A committed derived slice holds a paraphrase of it: entries "
              f"{', '.join(report.derived_slice_entries)}. Remove them if you want it gone "
              "from the repository too.")  # fmt: skip
    if places["reports"].is_dir():
        print("data/reports/ may quote it as an example question: regenerate those reports "
              "with vesper analyze tasks.")  # fmt: skip
    print("Anything already in the Recycle Bin stays there until you empty it.")
    return 0
