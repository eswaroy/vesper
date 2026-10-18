"""``vesper corpus`` — choose what vesper may search among your own files, and index it.

    vesper corpus                       sources and totals (counts only)
    vesper corpus preview FOLDER        what indexing FOLDER would read: counts by type and
                                        why files would be skipped; reads no file's content
    vesper corpus add FOLDER [--local-only]   index a folder (--local-only: its text may be
                                        searched here but never sent to a hosted model)
    vesper corpus add --drive NAME [--local-only]   index a Google Drive folder (yours to give:
                                        `vesper google auth --with drive` first; 2026-10-17)
    vesper corpus exclude PATH          never read PATH (a folder or a file inside a source);
                                        anything already indexed from it is removed now
    vesper corpus local-only PATH       keep PATH's text on this machine (a folder inside a source)
    vesper corpus remove PATH           forget a source entry (an indexed folder takes its
                                        chunks with it)
    vesper corpus remove --drive NAME   stop indexing a Google Drive folder (its copy goes too)
    vesper corpus index [--source FOLDER]   index what changed (mtime, then content hash)
    vesper corpus reset                 send the whole index to the Recycle Bin (asks first)

**Nothing is indexed until you add a folder.** The index lives in ``data/corpus/``, encrypted
with the trace store's key when the trace store is encrypted. An index run writes one trace
row: counts and stage times only, never a path or a word from your files.
"""

import argparse
import contextlib
import sys
import time
from pathlib import Path
from typing import Any

from vesper.cli.console import tolerant_stdout


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "corpus",
        help="your own files, indexed for search: sources, preview, index",
        description="Choose the folders vesper may search, preview them, and index them.",
    )
    sub = parser.add_subparsers(dest="corpus_command", metavar="<action>")
    parser.set_defaults(handler=_status)

    preview = sub.add_parser("preview", help="what indexing a folder would read (counts only)")
    preview.add_argument("folder", type=Path)
    preview.set_defaults(handler=_preview)

    add = sub.add_parser("add", help="index a folder")
    add.add_argument("folder", type=Path, nargs="?")
    add.add_argument(
        "--library",
        action="store_true",
        help="index what you asked vesper to make: fetched papers, study notes, drafted "
        "documents and decks (copied into data/corpus/library/, kept with their requests)",
    )
    add.add_argument(
        "--drive",
        metavar="NAME",
        help="a Google Drive folder, by its name or id ('My Drive' for all of it): copied into "
        "data/corpus/drive/ at each index run (needs `vesper google auth --with drive`)",
    )
    add.add_argument(
        "--local-only",
        action="store_true",
        help="its text may be searched here, never sent to a hosted model",
    )
    add.set_defaults(handler=_add)

    exclude = sub.add_parser("exclude", help="never read this folder or file")
    exclude.add_argument("path", type=Path)
    exclude.set_defaults(handler=_exclude)

    local = sub.add_parser("local-only", help="keep this folder's text on this machine")
    local.add_argument("path", type=Path)
    local.set_defaults(handler=_local_only)

    remove = sub.add_parser("remove", help="forget a source entry")
    remove.add_argument("path", type=Path, nargs="?")
    remove.add_argument("--drive", metavar="NAME", help="a Google Drive folder added before")
    remove.set_defaults(handler=_remove)

    index = sub.add_parser("index", help="index what changed in the sources")
    index.add_argument("--source", type=Path, help="only this indexed folder")
    index.set_defaults(handler=_index)

    reset = sub.add_parser("reset", help="send the whole index to the Recycle Bin")
    reset.add_argument("--yes", action="store_true", help="do not ask first")
    reset.set_defaults(handler=_reset)


# ------------------------------------------------------------------ factories (tests replace)
def open_store() -> Any:
    from vesper.cli.store import store_key
    from vesper.memory.corpus.store import CorpusStore
    from vesper.memory.traces import default_db_path

    # The trace store's key, through the same vault seam every store command uses.
    return CorpusStore(key=store_key(default_db_path()))


def embedder_factory() -> Any:
    from vesper.cli.capabilities import embedder_factory as make

    return make()


def gate_factory() -> Any:
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    try:
        from vesper.cli import secrets as secrets_cli

        return EgressGate(secrets_cli.vault_factory().redactor())
    except Exception:  # noqa: BLE001 - a locked vault: patterns still mask keys
        return EgressGate(Redactor())


def sync_library(store: Any) -> Any:
    """Copy the library's new files in, when the library is a source (read-only on traces)."""
    from vesper.memory.corpus.library import library_dir, sync

    if store.source(library_dir().resolve()) is None:
        return None
    from vesper.cli.store import store_key
    from vesper.memory import sqlite as db
    from vesper.memory.traces import default_db_path

    if not default_db_path().is_file():
        return None
    conn = db.connect(default_db_path(), store_key(default_db_path()), read_only=True)
    try:
        return sync(conn)
    finally:
        conn.close()


def sync_drive(store: Any) -> Any:
    """The added Google Drive folders brought in step first (feature 9); None when there are
    none. Offline or without the permission it says why and the rest is indexed as ever."""
    from vesper.capabilities.tools import gdrive

    return gdrive.sync_all(store)


def writer_factory(gate: Any) -> Any:
    from vesper.cli.store import store_key
    from vesper.memory.traces import TraceWriter, default_db_path

    return TraceWriter(redactor=gate.redactor, key=store_key(default_db_path()))


# ------------------------------------------------------------------ commands
def _status(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.memory.corpus.store import CorpusError

    try:
        store = open_store()
    except CorpusError as error:
        print(f"vesper corpus: {error}", file=sys.stderr)
        return 1
    with store:
        counts = store.counts()
        sources = store.sources()
        model, dim = store.embedding_model()
    if not sources:
        print("No folders are indexed yet. `vesper corpus preview FOLDER` shows what one holds;")
        print("`vesper corpus add FOLDER` indexes it.")
        return 0
    print("sources")
    for source in sources:
        flag = " (local only)" if source.local_only else ""
        print(f"  {source.kind:11} {source.path}{flag}")
    print(
        f"\n{counts['files']} file(s): {counts['indexed']} indexed, {counts['skipped']} skipped, "
        f"{counts['failed']} could not be read"
    )
    print(
        f"{counts['chunks']} chunk(s), {counts['vectors']} vector(s) ({model or 'none yet'}, "
        f"{dim} dimensions); {counts['local_only_chunks']} local-only, "
        f"{counts['above_normal_chunks']} rated above NORMAL"
    )
    return 0


def _preview(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from collections import Counter

    from vesper.memory.corpus import sources

    try:
        root = sources.check_source(args.folder.expanduser())
    except sources.SourceError as error:
        print(f"vesper corpus: {error}", file=sys.stderr)
        return 1
    started = time.perf_counter()
    read: Counter[str] = Counter()
    size: Counter[str] = Counter()
    skipped: Counter[str] = Counter()
    for item in sources.walk(root):
        if isinstance(item, sources.Candidate):
            read[item.file_type] += 1
            size[item.file_type] += item.size
        else:
            skipped[item.reason] += 1
    seconds = time.perf_counter() - started
    print(
        f"indexing {root} would read {sum(read.values())} file(s), "
        f"{sum(size.values()) / 1e6:.1f} MB (walked in {seconds:.1f} s; nothing was opened)"
    )
    for kind, count in read.most_common():
        print(f"  {kind:9} {count:>6} file(s)  {size[kind] / 1e6:8.1f} MB")
    if skipped:
        print("not read:")
        for reason, count in skipped.most_common():
            print(f"  {count:>6}  {reason}")
    print("Other file types (images, installers, archives) are passed over without a word.")
    return 0


def _add(args: argparse.Namespace) -> int:
    from vesper.memory.corpus import sources

    if getattr(args, "drive", None):
        return _add_drive(args.drive, args.local_only)
    if args.library:
        from vesper.memory.corpus.library import library_dir

        library_dir().mkdir(parents=True, exist_ok=True)  # vesper's own: no source check
        with open_store() as store:
            store.add_source(library_dir().resolve(), kind="index", local_only=args.local_only)
        print("added the library of what you asked vesper to make. Each `vesper corpus index` "
              "copies new ones in first.")  # fmt: skip
        return 0
    if args.folder is None:
        print("vesper corpus add: name a folder, or --library", file=sys.stderr)
        return 1
    try:
        root = sources.check_source(args.folder.expanduser())
    except sources.SourceError as error:
        print(f"vesper corpus: {error}", file=sys.stderr)
        return 1
    with open_store() as store:
        store.add_source(root, kind="index", local_only=args.local_only)
        changed = store.set_local_only(root, args.local_only) if store.files() else 0
    flag = " (local only: never sent to a hosted model)" if args.local_only else ""
    print(f"added {root}{flag}. Nothing is read until `vesper corpus index`.")
    if changed:
        print(f"{changed} chunk(s) already indexed there updated.")
    return 0


def _exclude(args: argparse.Namespace) -> int:
    from vesper.memory.corpus import sources

    try:
        path = sources.check_source(args.path.expanduser(), kind="never_index")
    except sources.SourceError as error:
        print(f"vesper corpus: {error}", file=sys.stderr)
        return 1
    with open_store() as store:
        store.add_source(path, kind="never_index")
        files, chunks = store.remove_under(path)
    print(f"{path} will never be read. Removed now: {files} file(s), {chunks} chunk(s).")
    return 0


def _local_only(args: argparse.Namespace) -> int:
    from vesper.memory.corpus import sources

    try:
        path = sources.check_source(args.path.expanduser(), kind="local_only")
    except sources.SourceError as error:
        print(f"vesper corpus: {error}", file=sys.stderr)
        return 1
    with open_store() as store:
        store.add_source(path, kind="local_only")
        changed = store.set_local_only(path, True)
    print(f"{path}: its text stays on this machine. {changed} indexed chunk(s) updated now.")
    return 0


def _add_drive(named: str, local_only: bool) -> int:
    """A Google Drive folder as a source: found by name or id, its mirror made; nothing read."""
    from vesper.capabilities.errors import PreconditionError
    from vesper.capabilities.tools import gdrive

    try:
        folder = gdrive.add_folder(named)
    except PreconditionError as error:
        print(f"vesper corpus: {error}", file=sys.stderr)
        return 1
    with open_store() as store:  # vesper's own folder: no source check, as the library's
        store.add_source(folder.mirror.resolve(), kind="index", local_only=local_only)
    flag = " (local only: never sent to a hosted model)" if local_only else ""
    print(f"added the Google Drive folder '{folder.name}'{flag}. Each `vesper corpus index` "
          "copies what changed in it first; nothing is read until then.")  # fmt: skip
    return 0


def _remove_drive(named: str) -> int:
    from vesper.capabilities.tools import gdrive
    from vesper.memory.corpus.store import CorpusError

    wanted = named.strip().lower()
    found = next(
        (f for f in gdrive.folders() if wanted in (f.folder_id.lower(), f.name.lower())), None
    )
    if found is None:
        print(f"vesper corpus: no Google Drive folder named '{named}' was added", file=sys.stderr)
        return 1
    files = chunks = 0
    with open_store() as store, contextlib.suppress(CorpusError):  # not a source: the copy goes
        files, chunks = store.remove_source(found.mirror.resolve())
    gdrive.remove_folder(found.folder_id)
    print(
        f"removed the Google Drive folder '{found.name}': {files} file(s), {chunks} chunk(s) "
        "taken out of the index, and vesper's copy deleted. Drive itself is untouched."
    )
    return 0


def _remove(args: argparse.Namespace) -> int:
    from vesper.memory.corpus.store import CorpusError

    if getattr(args, "drive", None):
        return _remove_drive(args.drive)
    if args.path is None:
        print("vesper corpus remove: name a source, or --drive NAME", file=sys.stderr)
        return 1
    with open_store() as store:
        path = args.path.expanduser()
        path = path.resolve() if path.exists() else path
        try:
            files, chunks = store.remove_source(path)
        except CorpusError as error:
            print(f"vesper corpus: {error}", file=sys.stderr)
            return 1
    print(f"removed {path}: {files} file(s), {chunks} chunk(s) taken out of the index.")
    return 0


def _index(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.memory.corpus.indexer import IndexBusy, Indexer, index_lock, trace_record
    from vesper.memory.corpus.store import CorpusError

    try:
        store = open_store()
    except CorpusError as error:
        print(f"vesper corpus: {error}", file=sys.stderr)
        return 1
    with store:
        if not any(s.kind == "index" for s in store.sources()):
            print("No folders are indexed yet: `vesper corpus add FOLDER` first.")
            return 0
        only = args.source.expanduser().resolve() if args.source else None
        gate = gate_factory()
        last = [0.0]

        def progress(report: Any) -> None:
            now = time.monotonic()
            if now - last[0] >= 2.0:
                last[0] = now
                print(
                    f"  ... {report.seen} file(s) seen, {report.indexed} indexed, "
                    f"{report.chunks_added} chunk(s)",
                    flush=True,
                )

        try:
            with index_lock(store.path):  # the library sync and the run, one at a time
                synced = sync_library(store)
                if synced is not None and (synced.added or synced.removed):
                    print(f"library: {synced.added} new file(s) copied in, {synced.removed} "
                          "removed (their requests are gone)")  # fmt: skip
                drive = sync_drive(store)
                if drive is not None:
                    print(drive.summary())
                indexer = Indexer(store, embedder_factory(), gate, on_progress=progress)
                error, report = _run_indexer(indexer, only)
        except IndexBusy as busy:
            print(f"vesper corpus: {busy}", file=sys.stderr)
            return 2
        with writer_factory(gate) as writer:
            writer.submit(
                trace_record(report, entry_point="cli", raw_text="vesper corpus index", error=error)
            )
    if error:
        print(f"vesper corpus: the index run failed: {error}", file=sys.stderr)
        return 1
    print(report.summary())
    print(
        f"took {report.duration_ms / 1000:.1f} s ({report.embedded} chunk(s) embedded, "
        f"{report.reused} reused)"
    )
    if report.fail_reasons:
        print("could not be read:")
        for reason, count in sorted(report.fail_reasons.items(), key=lambda kv: -kv[1]):
            print(f"  {count:>5}  {reason}")
    return 0


def _run_indexer(indexer: Any, only: Any) -> tuple[str | None, Any]:
    """The run under the caller's lock: (error or None, report). Ctrl+C keeps what finished."""
    error = None
    started = time.perf_counter()
    try:
        report = indexer.run(only=only, lock=False)
    except KeyboardInterrupt:
        # Every file finished so far is stored (one transaction each); chunks waiting for
        # their embedding batch are not, and are read again next time.
        report = indexer.report
        report.stopped = True
        report.duration_ms = (time.perf_counter() - started) * 1000
    except Exception as failure:  # noqa: BLE001 - recorded, then shown
        from vesper.memory.corpus.indexer import IndexReport

        report, error = IndexReport(), f"{type(failure).__name__}: {failure}"
    return error, report


def _reset(args: argparse.Namespace) -> int:
    from send2trash import send2trash

    from vesper.memory.corpus.store import default_path

    path = default_path()
    if not path.exists():
        print("There is no index to reset.")
        return 0
    if not args.yes:
        answer = input(f"Send the whole index ({path}) to the Recycle Bin? [y/N] ")
        if answer.strip().lower() not in {"y", "yes"}:
            print("Nothing changed.")
            return 0
    for suffix in ("", "-wal", "-shm"):
        part = path.with_name(path.name + suffix)
        if part.exists():
            send2trash(str(part))
    print("The index is in the Recycle Bin; your files were not touched.")
    print("Its source list went with it: add the folders again to index them.")
    return 0
