"""Retention, purge and forget (Phase 2 step 7).

**Retention classes** (privacy-egress skill, plan section 22), from each request's own
``retention_class`` (its sensitivity when it was recorded):

| Class | Kept for |
|---|---|
| CRITICAL | 30 days |
| HIGH | 180 days |
| NORMAL | indefinitely |
| run folders (``data/runs/``) | 90 days |
| store snapshots (``data/backups/``) | 14 days |

A request is deleted with everything below it (attempt rows, plan steps), and SQLite's
trigger takes its vector and embedding row with it.

**Every deletion reaches every copy.** It is applied to the store *and to every
snapshot*: a forgotten request that survived in a snapshot would not be forgotten. The
snapshot taken just before an operation still protects every *other* row if the
operation deleted more than it should have. Deleted pages are overwritten
(``secure_delete``) and the write-ahead log is truncated, so the text does not linger in
free pages.

**Forget is transitive**: the request tree, its vectors, its run folders, its undo
journal entries and their file backups, and every mention of its id or text hash in the
private labelled sets under ``data/`` (removed from JSON and line-based files, never
text-matched). What cannot be reached is reported, never skipped silently: a paraphrase
of it in a committed derived slice is named by entry id for the owner to decide.
"""

import json
import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vesper.memory import sqlite as db

RETENTION_DAYS = {"CRITICAL": 30, "HIGH": 180}  # NORMAL is kept
RUN_DAYS = 90
SNAPSHOT_DAYS = 14
_DAY = 86_400
_RUN_ID = re.compile(r"runs[\\/]+([0-9a-f]{32})")


class RetentionError(RuntimeError):
    """A purge or forget could not be planned. Nothing was deleted."""


@dataclass(slots=True)
class DeletionReport:
    requests: int = 0  # top-level requests deleted
    rows: int = 0  # every row, attempts and steps included
    by_class: dict[tuple[str, str], int] = field(default_factory=dict)  # (class, source)
    snapshot_rows: dict[str, int] = field(default_factory=dict)  # snapshot name -> rows
    runs: list[Path] = field(default_factory=list)
    tasks: list[Path] = field(default_factory=list)
    journal_entries: int = 0
    private_mentions: dict[str, int] = field(default_factory=dict)  # file -> removed
    derived_slice_entries: list[str] = field(default_factory=list)  # committed paraphrases
    snapshots_pruned: list[Path] = field(default_factory=list)
    snapshot_taken: Path | None = None
    library: list[Path] = field(default_factory=list)  # corpus library folders (Phase 5)
    facts: int = 0  # remembered facts the deleted requests wrote (memory/facts.py, Phase 5)
    reminders: int = 0  # reminders the deleted requests made (memory/reminders.py, 2026-10-09)
    drafts: int = 0  # mail drafts the deleted requests kept (memory/drafts.py, 2026-10-09)
    corpus_chunks: int = 0  # chunks of those folders taken out of the corpus index
    conversation_chunks: int = 0  # the deleted requests' turns in the past-conversations index
    # Stores registered in safety/derived.py (2026-10-16): {name: rows removed, -1: unreadable}
    derived: dict[str, int] = field(default_factory=dict)


# ------------------------------------------------------------------ what is due
# Where a request came from: imported history (is_bootstrap) or live use. A retention
# period counts from when the data came to exist (``ts``, the original chat time for
# imported history), never from when vesper imported it.
IMPORTED, LIVE = "imported", "live"
# What a forgotten list entry becomes in a private labelled set (positions are kept).
FORGOTTEN = "forgotten"


def _source(is_bootstrap: Any) -> str:
    return IMPORTED if is_bootstrap else LIVE


def expired_requests(conn: Any, now: float) -> dict[tuple[str, str], list[str]]:
    """Top-level request ids past their retention, by (class, source)."""
    due: dict[tuple[str, str], list[str]] = {}
    for cls, days in RETENTION_DAYS.items():
        for row in conn.execute(
            "SELECT id, is_bootstrap FROM traces WHERE parent_id IS NULL "
            "AND coalesce(retention_class, sensitivity) = ? AND ts < ?",
            (cls, now - days * _DAY),
        ):
            due.setdefault((cls, _source(row[1])), []).append(row[0])
    return due


def requests_before(conn: Any, cutoff: float) -> dict[tuple[str, str], list[str]]:
    """Top-level request ids older than ``cutoff``, by (class, source)."""
    due: dict[tuple[str, str], list[str]] = {}
    for row in conn.execute(
        "SELECT id, coalesce(retention_class, sensitivity, 'NORMAL'), is_bootstrap FROM traces "
        "WHERE parent_id IS NULL AND ts < ?",
        (cutoff,),
    ):
        due.setdefault((row[1], _source(row[2])), []).append(row[0])
    return due


def tree(
    conn: Any,
    roots: Iterable[str],
    *,
    facts_path: Path | None = None,
    key: Any = None,
    conversations_path: Path | None = None,
) -> list[str]:
    """Every id at or below ``roots``."""
    from vesper.memory.facts import FactStore
    from vesper.memory.lineage import request_tree

    roots = set(roots)
    if not roots:
        return []
    links = []
    if facts_path is not None and Path(facts_path).is_file():
        with FactStore(facts_path, key=key if db.is_encrypted(facts_path) else None) as store:
            links = store.origins()
    return request_tree(conn, roots, links, _past_origins(conversations_path, key))


def _past_origins(path: Path | None, key: Any) -> dict[str, str]:
    if path is None or not Path(path).is_file():
        return {}
    from vesper.memory.corpus.conversations import trace_of

    conn = db.connect(path, key if db.is_encrypted(path) else None, read_only=True)
    try:
        return {
            r[0]: identity
            for r in conn.execute("SELECT id, source_path FROM corpus_chunks")
            if (identity := trace_of(r[1])) is not None
        }
    finally:
        conn.close()


def delete_rows(conn: Any, ids: list[str]) -> int:
    """Delete ``ids`` (the trigger takes vectors along), overwrite freed pages, truncate
    the WAL. Returns rows deleted."""
    from vesper.safety import ledger

    conn.execute("PRAGMA secure_delete = ON")
    deleted = 0
    # S1: each deleted row's ledger entries become tombstones (salt and id destroyed) in the
    # same transaction, and a forget entry names them, so the chain stays whole.
    with db.transaction(conn), ledger.recorded(conn, ledger.TRACES):
        for start in range(0, len(ids), 500):
            chunk = ids[start : start + 500]
            cursor = conn.execute(
                f"DELETE FROM traces WHERE id IN ({', '.join('?' for _ in chunk)})",  # noqa: S608
                chunk,
            )
            deleted += cursor.rowcount
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return deleted


# ------------------------------------------------------------------ copies
def snapshots(backups: Path) -> list[Path]:
    return sorted(backups.glob("traces-*.sqlite")) if backups.is_dir() else []


def _apply_to_snapshots(
    backups: Path,
    ids: list[str],
    key: Any,
    report: DeletionReport,
    *,
    facts_path: Path | None = None,
    conversations_path: Path | None = None,
) -> None:
    for path in snapshots(backups):
        encrypted = db.is_encrypted(path)
        conn = db.connect(path, key if encrypted else None)
        try:
            present: list[str] = []
            for start in range(0, len(ids), 500):
                chunk = ids[start : start + 500]
                marks = ", ".join("?" for _ in chunk)  # placeholders only; values are bound
                sql = f"SELECT id FROM traces WHERE id IN ({marks})"  # noqa: S608  bound values
                present.extend(row[0] for row in conn.execute(sql, chunk))
            if present:
                reached = tree(
                    conn,
                    present,
                    facts_path=facts_path,
                    key=key,
                    conversations_path=conversations_path,
                )
                report.snapshot_rows[path.name] = delete_rows(conn, reached)
        finally:
            conn.close()


def _prune_snapshots(backups: Path, now: float, keep: Path | None, trash, report) -> None:
    for path in snapshots(backups):
        if path != keep and path.stat().st_mtime < now - SNAPSHOT_DAYS * _DAY:
            trash(str(path))
            report.snapshots_pruned.append(path)


def _prune_runs(runs_root: Path, now: float, trash, report, *, tasks: bool = False) -> None:
    if not runs_root.is_dir():
        return
    for folder in sorted(runs_root.iterdir()):
        if folder.is_dir() and folder.stat().st_mtime < now - RUN_DAYS * _DAY:
            trash(str(folder))
            (report.tasks if tasks else report.runs).append(folder)


# ------------------------------------------------------------------ purge
def plan_purge(store: Path, *, now: float, before: float | None = None, key: Any = None):
    """What a purge would delete, as counts by (class, source), and the ids. Reads only;
    nothing about the requests but their counts leaves this function's caller."""
    conn = db.connect(store, key, read_only=True)
    try:
        due = requests_before(conn, before) if before is not None else expired_requests(conn, now)
        return {cls: len(ids) for cls, ids in due.items()}, due
    finally:
        conn.close()


def purge(
    store: Path,
    backups: Path,
    runs_root: Path,
    *,
    now: float | None = None,
    before: float | None = None,
    key: Any = None,
    trash: Callable[[str], None],
    take_snapshot: Callable[[], Path] | None = None,
    facts_path: Path | None = None,
    conversations_path: Path | None = None,
    reminders_path: Path | None = None,
    drafts_path: Path | None = None,
    derived: Iterable[Any] = (),
    agents_root: Path | None = None,
    tasks_root: Path | None = None,
    uploads_root: Path | None = None,
    journal: Any = None,
    corpus_path: Path | None = None,
    library_root: Path | None = None,
    private_dirs: Iterable[Path] = (),
    derived_sources: Iterable[Path] = (),
) -> DeletionReport:
    """Delete what is past retention (or older than ``before``) from the store and every
    snapshot; prune old run folders and snapshots. Snapshots the store first. Facts the deleted
    requests asked to be remembered go too, and their turns in the past-conversations index
    (Phase 5), and the reminders they made (2026-10-09)."""
    now = time.time() if now is None else now
    report = DeletionReport()
    counts, due = plan_purge(store, now=now, before=before, key=key)
    report.snapshot_taken = take_snapshot() if take_snapshot is not None else None
    conn = db.connect(store, key)
    try:
        ids = tree(
            conn,
            [i for group in due.values() for i in group],
            facts_path=facts_path,
            key=key,
            conversations_path=conversations_path,
        )
        rows = [
            row
            for start in range(0, len(ids), 500)
            for row in conn.execute(
                "SELECT id, text_hash, output_text, output_preview, verifier_detail, params_json "
                "FROM traces WHERE id IN ("  # noqa: S608 - placeholders
                + ", ".join("?" for _ in ids[start : start + 500])
                + ")",
                ids[start : start + 500],
            )
        ]
        outputs = [row[2] for row in rows]
        report.rows = delete_rows(conn, ids) if ids else 0
    finally:
        conn.close()
    report.requests = sum(counts.values())
    report.by_class = counts
    _remove_runs(rows, runs_root, trash, report)
    if journal is not None:
        report.journal_entries = sum(journal.forget(identity) for identity in ids)
    _apply_to_snapshots(
        backups, ids, key, report, facts_path=facts_path, conversations_path=conversations_path
    )
    report.facts = _remove_facts(facts_path, _fact_ids(outputs), key, trace_ids=ids)
    report.reminders = _remove_reminders(reminders_path, outputs, key)
    report.drafts = _remove_drafts(drafts_path, outputs, key)
    _remove_communication_records(ids, drafts_path, key)
    report.derived = remove_all(derived, outputs, key, trash, ids=ids)
    report.conversation_chunks = _remove_conversations(conversations_path, ids, key)
    _remove_library(ids, library_root, corpus_path, key, trash, report)
    _remove_private_copies(rows, private_dirs, derived_sources, report)
    _prune_snapshots(backups, now, report.snapshot_taken, trash, report)
    _prune_runs(runs_root, now, trash, report)
    if tasks_root is not None:
        _prune_runs(tasks_root, now, trash, report, tasks=True)
    if agents_root is not None:  # the coding agents' copies, after the same 90 days
        _prune_runs(agents_root, now, trash, report)
    if uploads_root is not None:  # files the page was handed (memory/uploads.py), likewise
        _prune_runs(uploads_root, now, trash, report)
    return report


# ------------------------------------------------------------------ forget
def forget(
    store: Path,
    trace_prefix: str,
    backups: Path,
    runs_root: Path,
    private_dirs: Iterable[Path],
    *,
    journal: Any = None,
    key: Any = None,
    trash: Callable[[str], None],
    take_snapshot: Callable[[], Path] | None = None,
    derived_sources: Iterable[Path] = (),
    corpus_path: Path | None = None,
    library_root: Path | None = None,
    facts_path: Path | None = None,
    conversations_path: Path | None = None,
    reminders_path: Path | None = None,
    drafts_path: Path | None = None,
    derived: Iterable[Any] = (),
) -> DeletionReport:
    """Forget one request, everywhere vesper keeps anything derived from it.

    Phase 5: a file vesper made for the request and kept in the corpus library
    (``memory/corpus/library.py``) goes too, with its chunks in the corpus index; and the
    request's turn in the past-conversations index (``memory/corpus/conversations.py``).
    2026-10-09: a reminder the request made (``memory/reminders.py``) goes with it, and a mail
    draft it kept (``memory/drafts.py``).
    """
    report = DeletionReport()
    conn = db.connect(store, key)
    try:
        root = _root(conn, trace_prefix)
        ids = tree(
            conn, [root], facts_path=facts_path, key=key, conversations_path=conversations_path
        )
        rows = conn.execute(
            f"SELECT id, text_hash, output_text, output_preview, verifier_detail, params_json "  # noqa: S608
            f"FROM traces WHERE id IN ({', '.join('?' for _ in ids)})",
            ids,
        ).fetchall()
        fact_ids = _fact_ids([row[2] for row in rows])
        outputs = [row[2] for row in rows]
        report.snapshot_taken = take_snapshot() if take_snapshot is not None else None
        report.rows = delete_rows(conn, ids)
    finally:
        conn.close()
    report.requests = 1
    _apply_to_snapshots(
        backups, ids, key, report, facts_path=facts_path, conversations_path=conversations_path
    )
    _remove_runs(rows, runs_root, trash, report)
    if journal is not None:
        report.journal_entries = sum(journal.forget(identity) for identity in ids)
    report.facts = _remove_facts(facts_path, fact_ids, key, trace_ids=ids)
    report.reminders = _remove_reminders(reminders_path, outputs, key)
    report.drafts = _remove_drafts(drafts_path, outputs, key)
    _remove_communication_records(ids, drafts_path, key)
    report.derived = remove_all(derived, outputs, key, trash, ids=ids)
    report.conversation_chunks = _remove_conversations(conversations_path, ids, key)
    _remove_library(ids, library_root, corpus_path, key, trash, report)
    _remove_private_copies(rows, private_dirs, derived_sources, report)
    return report


def _remove_runs(rows, runs_root, trash, report) -> None:
    run_ids = {m for row in rows for value in row[2:] if value for m in _RUN_ID.findall(value)}
    for run_id in sorted(run_ids):
        folder = runs_root / run_id
        if folder.is_dir():
            trash(str(folder))
            report.runs.append(folder)


def _remove_private_copies(rows, private_dirs, derived_sources, report) -> None:
    needles = {row[0] for row in rows} | {row[1] for row in rows if row[1]}
    # Committed paraphrases are found through the private source maps, so read those
    # before the mentions are removed from them.
    for sources in derived_sources:
        report.derived_slice_entries.extend(_derived_entries(Path(sources), needles))
    for directory in private_dirs:
        for path in sorted(Path(directory).glob("*")):
            # .jsonl: the triage label log and batch files (one record a line, removed whole)
            if path.is_file() and path.suffix in {".json", ".jsonl", ".txt", ".tsv"}:
                removed = _remove_mentions(path, needles)
                if removed:
                    report.private_mentions[str(path)] = removed


def remove_all(
    derived: Iterable[Any],
    outputs: list[Any],
    key: Any,
    trash: Callable[[str], None] | None = None,
    *,
    ids: Iterable[str] = (),
) -> dict[str, int]:
    from vesper.safety.derived import remove_all as remove

    return remove(derived, outputs, key, trash, ids=ids)


def _fact_ids(outputs: list[Any]) -> list[int]:
    from vesper.memory.facts import fact_ids_in

    return fact_ids_in(outputs)


def _remove_reminders(path: Path | None, outputs: list[Any], key: Any) -> int:
    """Reminders made by deleted requests go with them (``reminder_id`` in their results)."""
    from vesper.memory.reminders import ReminderStore, reminder_ids_in

    ids = reminder_ids_in(outputs)
    if path is None or not ids or not Path(path).is_file():
        return 0
    with ReminderStore(path, key=key if db.is_encrypted(path) else None) as store:
        return store.remove(ids)


def _remove_drafts(path: Path | None, outputs: list[Any], key: Any) -> int:
    """Drafts kept by deleted requests go with them (``draft_id`` in their results)."""
    from vesper.memory.drafts import DraftStore, draft_ids_in

    ids = draft_ids_in(outputs)
    if path is None or not ids or not Path(path).is_file():
        return 0
    with DraftStore(path, key=key if db.is_encrypted(path) else None) as store:
        return store.remove(ids)


def _remove_communication_records(ids: Iterable[str], drafts_path: Path | None, key: Any) -> None:
    from vesper.memory.contacts import ContactStore, default_path
    from vesper.memory.drafts import DraftStore

    contacts = default_path()
    if contacts.is_file():
        with ContactStore(contacts, key=key if db.is_encrypted(contacts) else None) as store:
            store.remove_traces(ids)
    if drafts_path is not None and Path(drafts_path).is_file():
        with DraftStore(drafts_path, key=key if db.is_encrypted(drafts_path) else None) as store:
            store.forget_traces(ids)


def _remove_library(ids, root, corpus_path, key, trash, report) -> None:
    """Every reached request's owned library copy and index entries, never external originals."""
    if root is None or not ids:
        return
    from vesper.memory.corpus.library import forget as forget_library

    report.library = forget_library(ids, root=root, trash=trash)
    if report.library and corpus_path is not None and Path(corpus_path).is_file():
        from vesper.memory.corpus.store import CorpusStore

        corpus_key = key if db.is_encrypted(corpus_path) else None
        with CorpusStore(corpus_path, key=corpus_key) as corpus:
            for folder in report.library:
                report.corpus_chunks += corpus.remove_under(folder.resolve())[1]


def _remove_conversations(path: Path | None, trace_ids: list[str], key: Any) -> int:
    """The deleted requests' turns, out of the past-conversations index (Phase 5)."""
    if path is None or not trace_ids or not Path(path).is_file():
        return 0
    from vesper.memory.corpus.conversations import forget as forget_turns

    return forget_turns(list(trace_ids), Path(path), key=key if db.is_encrypted(path) else None)


def _remove_facts(
    facts_path: Path | None, fact_ids: list[int], key: Any, *, trace_ids: Iterable[str] = ()
) -> int:
    """Remembered facts written by deleted requests go with them (Phase 5)."""
    if facts_path is None or not Path(facts_path).is_file():
        return 0
    from vesper.memory.facts import FactStore

    with FactStore(facts_path, key=key if db.is_encrypted(facts_path) else None) as store:
        return store.remove(fact_ids) + store.remove_traces(trace_ids)


def _root(conn: Any, prefix: str) -> str:
    if len(prefix) < 4:
        raise RetentionError("give at least 4 characters of the trace id")
    matches = conn.execute(
        "SELECT id, parent_id FROM traces WHERE id LIKE ? LIMIT 2", (prefix + "%",)
    ).fetchall()
    if not matches:
        raise RetentionError(f"no trace starts with {prefix}")
    if len(matches) > 1:
        raise RetentionError(f"{prefix} matches more than one trace; give more of the id")
    trace_id, parent = matches[0]
    while parent is not None:  # a request is forgotten whole, from its top
        trace_id, parent = conn.execute(
            "SELECT id, parent_id FROM traces WHERE id = ?", (parent,)
        ).fetchone()
    return trace_id


def _remove_mentions(path: Path, needles: set[str]) -> int:
    """Drop every entry naming one of ``needles`` (ids, hashes) from a private data file.

    JSON: dict keys and list items that are, or contain as a value, a needle. Line files:
    whole lines containing one. Matching is exact on identifiers, never on text.
    """
    text = path.read_text(encoding="utf-8", errors="replace")
    if not any(needle in text for needle in needles):
        return 0
    if path.suffix == ".json":
        data = json.loads(text)
        cleaned, removed = _strip(data, needles)
        path.write_text(json.dumps(cleaned), encoding="utf-8")
        return removed
    kept, removed = [], 0
    for line in text.splitlines(keepends=True):
        if any(needle in line for needle in needles):
            removed += 1
        else:
            kept.append(line)
    path.write_text("".join(kept), encoding="utf-8")
    return removed


def _strip(value: Any, needles: set[str]) -> tuple[Any, int]:
    if isinstance(value, dict):
        out, removed = {}, 0
        for k, v in value.items():
            if k in needles or (isinstance(v, str) and v in needles):
                removed += 1
                continue
            if isinstance(v, dict) and any(isinstance(x, str) and x in needles for x in v.values()):
                removed += 1
                continue
            out[k], inner = _strip(v, needles)
            removed += inner
        return out, removed
    if isinstance(value, list):
        # Lists keep their length: other files refer to entries by position (a label per
        # index), and removing one would move every later label onto the wrong question.
        # The entry becomes a tombstone that names nothing; a structural "split" stays.
        out_list, removed = [], 0
        for item in value:
            if isinstance(item, str) and item in needles:
                removed += 1
                out_list.append(FORGOTTEN)
                continue
            if isinstance(item, dict) and any(
                isinstance(x, str) and x in needles for x in item.values()
            ):
                removed += 1
                tombstone: dict[str, Any] = {FORGOTTEN: True}
                if isinstance(item.get("split"), str):
                    tombstone["split"] = item["split"]
                out_list.append(tombstone)
                continue
            item, inner = _strip(item, needles)
            removed += inner
            out_list.append(item)
        return out_list, removed
    return value, 0


def _derived_entries(sources: Path, needles: set[str]) -> list[str]:
    """Committed derived-slice entry ids whose private source is one of ``needles``."""
    if not sources.is_file():
        return []
    try:
        data = json.loads(sources.read_text(encoding="utf-8"))
    except ValueError:
        return []
    pairs = data.items() if isinstance(data, dict) else []
    return sorted(
        str(entry)
        for entry, source in pairs
        if (isinstance(source, str) and source in needles)
        or (
            isinstance(source, dict)
            and any(v in needles for v in source.values() if isinstance(v, str))
        )
    )
