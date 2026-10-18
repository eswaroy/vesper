"""``corpus.reindex``: bring the index of the owner's files up to date (Phase 5).

The same incremental run as ``vesper corpus index`` (``memory/corpus/indexer.py``), reachable
from a typed request ("update the index of my files") and from the ``corpus.nightly_reindex``
trigger. It reads only the folders the owner added with ``vesper corpus add`` and writes only
vesper's own index (``data/corpus/``); it never changes a file of the owner's. With no folder
added it refuses, naming the command.

**In process, not sandboxed** (a written reason, like ``env.diagnose_error``): the sandbox
strips the environment, and with it the location of vesper's home and the vault the index's key
comes from; and it writes no file output (a count is its result), which is what the executor's
rule on in-process handlers protects. Its timeout stops the wait, not the work; every file is
its own transaction, so a run cut short leaves each file indexed or untouched.
"""

from typing import Any

from vesper.capabilities.errors import PreconditionError


def _store() -> Any:
    from vesper.memory.corpus.store import CorpusStore, store_key

    return CorpusStore(key=store_key())


def _embedder() -> Any:
    from vesper.triage.embed import BgeSmallEmbedder

    return BgeSmallEmbedder()


def _gate() -> Any:
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    try:
        from vesper.safety.secrets import SecretsVault

        return EgressGate(SecretsVault().redactor())
    except Exception:  # noqa: BLE001 - a locked vault: patterns still mask keys
        return EgressGate(Redactor())


def _sync_library(store: Any) -> None:
    """Copy the library's new files in first, when the library is a source (deliverable 9)."""
    from vesper.memory import sqlite as db
    from vesper.memory.corpus.library import library_dir, sync
    from vesper.memory.traces import default_db_path

    if store.source(library_dir().resolve()) is None or not default_db_path().is_file():
        return
    key = db.stored_key() if db.is_encrypted(default_db_path()) else None
    conn = db.connect(default_db_path(), key, read_only=True)
    try:
        sync(conn)
    finally:
        conn.close()


def _sync_drive(store: Any) -> Any:
    """The Google Drive folders the owner added, copied in step first (1.2.0, feature 9 of
    documents/engineer-features.md); None when there are none. Never fatal to the index of the
    files on this machine: a Drive that cannot be read is said in the result."""
    from vesper.capabilities.tools import gdrive

    try:
        return gdrive.sync_all(store)
    except Exception as error:  # noqa: BLE001 - offline, signed out: said, never the whole run
        report = gdrive.DriveReport()
        report.notes.append(f"Drive was not read: {type(error).__name__}")
        return report


def reindex(folder: str = "") -> dict[str, Any]:
    from pathlib import Path

    from vesper.memory.corpus.indexer import IndexBusy, Indexer, index_lock

    with _store() as store:
        roots = [source.path for source in store.sources() if source.kind == "index"]
        if not roots:
            raise PreconditionError(
                "no folder is indexed yet: add one with `vesper corpus add FOLDER` "
                "(`vesper corpus preview FOLDER` shows what it holds first)"
            )
        only = None
        if folder:
            wanted = Path(folder)
            only = next((root for root in roots if wanted.is_absolute() and root == wanted), None)
            if only is None:
                raise PreconditionError(
                    f"{folder} is not one of the indexed folders (vesper corpus lists them)"
                )
        try:
            with index_lock(store.path):  # never two runs at once (the trigger, a window)
                _sync_library(store)
                drive = _sync_drive(store)
                report = Indexer(store, _embedder(), _gate()).run(only=only, lock=False)
        except IndexBusy as busy:
            raise PreconditionError(str(busy)) from None
        totals = store.counts()
    turns = _sync_conversations()
    return {
        "summary": report.summary(),
        "files_seen": report.seen,
        "indexed": report.indexed,
        "unchanged": report.unchanged + report.touched,
        "removed": report.removed,
        "skipped": report.skipped,
        "failed": report.failed,
        "chunks_added": report.chunks_added,
        "chunks_removed": report.chunks_removed,
        "chunks_total": totals["chunks"],
        "stage_ms": {k: round(v, 1) for k, v in report.stage_ms.items()},
        **({"past_turns_added": turns} if turns is not None else {}),
        **({"drive": {**drive.as_dict(), "notes": drive.notes}} if drive is not None else {}),
    }


def _sync_conversations() -> int | None:
    """New past turns into the conversations index, when the owner built one (`vesper
    conversations index`); None when there is none. Its own lock; a busy index is left for the
    next run rather than failing the reindex of the files."""
    from vesper.memory import sqlite as db
    from vesper.memory.corpus import conversations
    from vesper.memory.corpus.indexer import IndexBusy, index_lock
    from vesper.memory.corpus.store import CorpusStore, store_key
    from vesper.memory.traces import default_db_path

    path = conversations.default_path()
    if not path.is_file() or not default_db_path().is_file():
        return None
    key = store_key()
    try:
        with CorpusStore(path, key=key) as store, index_lock(store.path):
            traces = db.connect(default_db_path(), key, read_only=True)
            try:
                return conversations.sync(store, traces, _embedder(), _gate()).added
            finally:
                traces.close()
    except IndexBusy:
        return None
