"""The owner's past conversations, searchable (the owner's decision of 2026-10-04 on the request
Phase 4 handover 4.17 had deferred: "yes, I want this").

What is a past conversation: every question the owner asked, with the answer they were given:
their imported ChatGPT and Claude history (``import:*`` rows) and their own requests to vesper
(typed, spoken, from the hotkey window or the web page). Never vesper's own work (triggers,
schedules, index runs), never a shadow run.

**Its own index, never the files' one.** ``data/corpus/conversations.sqlite`` has the corpus
schema (chunks, BM25 and vectors deleted together), is encrypted with the trace store's key
whenever the trace store is, and is searched only when the words ask about the past
(``core/past.py``), so a question about the owner's files is answered exactly as before.

**Nothing in it ever leaves this machine.** Every chunk is ``local_only`` by column, so context
assembly never puts one in a hosted model's prompt; only the local model reads them, and a
plain list of the matching turns needs no model at all. The imported history's rule stands as
the owner tightened it: never sent to any API.

**Kept with its trace.** A turn's chunks are keyed ``conversation:<trace id>``: every sync drops
the turns whose trace has gone, and ``vesper forget`` / ``vesper purge`` remove them in the same
pass as the trace (``safety/retention.py``). Trace rows are append-only, so a turn indexed is
never stale: only new turns are read, which makes the nightly sync seconds.
"""

import hashlib
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from vesper.core import paths
from vesper.core.enums import Sensitivity
from vesper.memory.corpus import chunkers
from vesper.memory.corpus.store import CorpusStore, StoredChunk

FILENAME = "conversations.sqlite"
SOURCE = Path("past-conversations")  # the one source row: not a folder, never walked
FILE_TYPE = "conversation"
LIVE_ENTRY_POINTS = ("cli", "shell", "voice", "hotkey", "api", "ui", "ui_voice", "ui_remote",
                     "ui_remote_voice", "signal", "telegram",
                     "telegram_voice", "vscode")  # fmt: skip
MAX_QUESTION_CHARS = 3_000  # a pasted document is not what a question is remembered by
MAX_ANSWER_CHARS = 6_000  # 90% of the imported answers are shorter (5,908 measured)
EMBED_BATCH = 64
_ORDER = (Sensitivity.NORMAL, Sensitivity.HIGH, Sensitivity.CRITICAL)
_SOURCES = {"import:chatgpt": "ChatGPT", "import:claude": "Claude"}


def default_path() -> Path:
    return paths.data_dir() / "corpus" / FILENAME


def path_of(trace_id: str) -> str:
    return f"conversation:{trace_id}"


def trace_of(path: str) -> str | None:
    return path.split(":", 1)[1] if path.startswith("conversation:") else None


@dataclass(frozen=True, slots=True)
class Turn:
    trace_id: str
    ts: float
    source: str  # "ChatGPT", "Claude" or "vesper"
    question: str
    answer: str

    @property
    def day(self) -> str:
        return datetime.fromtimestamp(self.ts).strftime("%Y-%m-%d")

    def digest(self) -> str:
        return hashlib.sha256(f"{self.question}\x00{self.answer}".encode()).hexdigest()


def turns(conn: Any, since: float | None = None) -> list[Turn]:
    """Every past turn the trace store holds (or only those after ``since``), newest first
    (read-only on ``conn``)."""
    imports = " OR ".join("entry_point = ?" for _ in _SOURCES)
    live = ", ".join("?" for _ in LIVE_ENTRY_POINTS)
    rows = conn.execute(
        "SELECT id, ts, entry_point, raw_text, output_text, outcome FROM traces "  # noqa: S608
        "WHERE parent_id IS NULL AND is_shadow = 0 AND raw_text IS NOT NULL AND raw_text != '' "
        f"AND ({imports} OR (is_bootstrap = 0 AND entry_point IN ({live}))) "
        "AND coalesce(executed, '') NOT LIKE 'maintenance.%' "
        "AND coalesce(executed, '') NOT IN ('corpus.index', 'conversations.index') "
        "AND ts > ? ORDER BY ts DESC",
        [*_SOURCES, *LIVE_ENTRY_POINTS, -1.0 if since is None else since],
    ).fetchall()
    found = []
    for trace_id, ts, entry_point, question, output, outcome in rows:
        source = _SOURCES.get(entry_point, "vesper")
        # An answer is what the person was told: a model's answer (imported, or vesper's). A
        # tool's result is data, not a reply; its question is still remembered.
        answer = (output or "") if (source != "vesper" or outcome == "answered") else ""
        found.append(Turn(trace_id, float(ts or 0.0), source, question.strip(), answer.strip()))
    return found


def pieces(turn: Turn) -> list[chunkers.Piece]:
    """The turn as chunks: the question first, then the answer, each self-describing (the date,
    where it was asked, and the question's opening in the title)."""
    question = turn.question[:MAX_QUESTION_CHARS]
    opening = " ".join(question.split())[:80]
    where = (f"{turn.day} ({turn.source})", opening)
    paragraphs = [f"You asked: {question}"]
    if turn.answer:
        answer = turn.answer[:MAX_ANSWER_CHARS]
        cut = " (the answer continues)" if len(turn.answer) > MAX_ANSWER_CHARS else ""
        paragraphs += [f"The answer: {answer}{cut}"]
    locator = {"date": turn.day, "source": turn.source}
    return [
        chunkers.Piece(where, text, FILE_TYPE, dict(locator)) for text in chunkers.pack(paragraphs)
    ]


@dataclass(slots=True)
class SyncReport:
    turns: int = 0
    added: int = 0
    removed: int = 0
    unchanged: int = 0
    chunks_added: int = 0
    embedded: int = 0
    reused: int = 0
    above_normal_chunks: int = 0
    stopped: bool = False
    duration_ms: float = 0.0
    stage_ms: dict[str, float] = field(default_factory=dict)

    def summary(self) -> str:
        return (f"{self.turns} past turn(s): {self.added} added, {self.removed} removed, "
                f"{self.unchanged} already indexed; {self.chunks_added} chunk(s) added"
                + (" (stopped early)" if self.stopped else ""))  # fmt: skip


def sync(
    store: CorpusStore,
    trace_conn: Any,
    embedder: Any,
    gate: Any,
    *,
    should_stop: Callable[[], bool] | None = None,
    on_progress: Callable[[SyncReport], None] | None = None,
    new_only: bool = False,
) -> SyncReport:
    """Bring the index level with the trace store: new turns in (newest first, so a stopped
    first build already holds the recent ones), turns whose trace has gone out. ``new_only``
    reads only turns newer than the newest indexed one and removes nothing: the catch-up a past
    question makes first (``core/past.py``), cheap enough to run then; the full sync (nightly,
    ``vesper conversations index``) does the rest, and forget and purge remove at once."""
    started = time.perf_counter()
    report = SyncReport()
    should_stop = should_stop or (lambda: False)
    store.use_embedder(embedder.model_name, embedder.dim)
    source = store.source(SOURCE) or store.add_source(SOURCE, kind="index", local_only=True)
    have = {row.path: row for row in store.files(source.id)}
    since = None
    if new_only and have:
        since = max(row.mtime_ns for row in have.values()) / 1e9
    wanted = {path_of(turn.trace_id): turn for turn in turns(trace_conn, since)}
    report.turns = len(wanted)
    gone = [] if new_only else [path for path in have if path not in wanted]
    if gone:
        store.remove_files(gone)
        report.removed = len(gone)
    pending: list[tuple[Turn, str, list[StoredChunk]]] = []
    for path, turn in wanted.items():
        if should_stop():
            report.stopped = True
            break
        digest = turn.digest()
        row = have.get(path)
        if row is not None and row.status == "indexed" and row.sha256 == digest:
            report.unchanged += 1
            continue
        pending.append((turn, digest, _prepare(turn, digest, embedder, gate)))
        if sum(len(chunks) for _, _, chunks in pending) >= EMBED_BATCH:
            _flush(store, source.id, pending, embedder, report)
            if on_progress is not None:
                on_progress(report)
    _flush(store, source.id, pending, embedder, report)
    report.duration_ms = (time.perf_counter() - started) * 1000
    return report


def _prepare(turn: Turn, digest: str, embedder: Any, gate: Any) -> list[StoredChunk]:
    """Classified, masked and redacted before anything is stored (the trace store's rule), and
    local-only, every one."""
    redactor = gate.redactor
    prepared = []
    for index, piece in enumerate(pieces(turn)):
        found = gate.classify(piece.text)
        text = redactor.redact(found.mask_critical(piece.text))
        title = redactor.redact(piece.title("conversation"))
        embedded = f"{title}\n{text}"
        prepared.append(
            StoredChunk(
                id=hashlib.sha256(f"{turn.trace_id}|{digest}|{index}".encode()).hexdigest()[:24],
                chunk_index=index,
                chunk_type=FILE_TYPE,
                title=title,
                text=text,
                locator=dict(piece.locator),
                text_hash=hashlib.sha256(f"{embedder.model_name}|{embedded}".encode()).hexdigest(),
                sensitivity=str(found.level),
                local_only=True,
            )
        )
    return prepared


def _flush(
    store: CorpusStore,
    source_id: int,
    pending: list[tuple[Turn, str, list[StoredChunk]]],
    embedder: Any,
    report: SyncReport,
) -> None:
    if not pending:
        return
    chunks = [chunk for _, _, turn_chunks in pending for chunk in turn_chunks]
    known = store.vectors_for(c.text_hash for c in chunks)
    unique = list({c.text_hash: c for c in chunks if c.text_hash not in known}.values())
    if unique:
        vectors = embedder.embed([f"{c.title}\n{c.text}" for c in unique])
        if len(vectors) != len(unique) or any(len(v) != embedder.dim for v in vectors):
            from vesper.memory.corpus.store import CorpusError

            raise CorpusError(f"{embedder.model_name} returned vectors of the wrong size or count")
        known.update({c.text_hash: list(v) for c, v in zip(unique, vectors, strict=True)})
    report.embedded += len(unique)
    report.reused += len(chunks) - len(unique)
    for turn, digest, turn_chunks in pending:
        level = max((Sensitivity(c.sensitivity) for c in turn_chunks), key=_ORDER.index,
                    default=Sensitivity.NORMAL)  # fmt: skip
        store.record_file(
            path_of(turn.trace_id), source_id=source_id, file_type=FILE_TYPE,
            mtime_ns=int(turn.ts * 1e9), size=len(turn.question) + len(turn.answer),
            sha256=digest, status="indexed", chunks=turn_chunks,
            vectors=[known[c.text_hash] for c in turn_chunks], sensitivity=str(level),
            local_only=True,
        )  # fmt: skip
        report.added += 1
        report.chunks_added += len(turn_chunks)
        report.above_normal_chunks += sum(c.sensitivity != "NORMAL" for c in turn_chunks)
    pending.clear()


def forget(trace_ids: list[str], path: Path | None = None, *, key: Any = None) -> int:
    """Remove these turns (``vesper forget``, ``vesper purge``): returns the chunks removed."""
    path = path or default_path()
    if not path.is_file() or not trace_ids:
        return 0
    with CorpusStore(path, key=key) as store:
        _files, chunks = store.remove_files([path_of(trace_id) for trace_id in trace_ids])
    return chunks
