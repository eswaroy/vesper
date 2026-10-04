"""Incremental indexing of the owner's sources (plan section 18, "Pipeline").

    walk a source (sources.walk: never_index, .gitignore, credentials, placeholders refused)
      -> changed? mtime and size first; the content hash only when they moved
      -> chunk by structure (chunkers.chunk_file)
      -> classify each chunk (the egress gate's rules): sensitivity per chunk, CRITICAL values
         masked and secrets redacted before anything is stored (the trace store's rule)
      -> embed in batches (an unchanged chunk's vector is reused by its text's hash)
      -> store: chunk, BM25 row and vector, one transaction per file, then the manifest

**mtime and hash, never mtime alone** (retrieval-corpus section 2): after a sync or a restore
every mtime moves; a file whose hash did not change is not read or embedded again. A file that
has gone, or that became ignored, loses its chunks from all three tables in the same run.

**Never on the request path** (invariant 5): it runs from ``vesper corpus index``, the
``corpus.reindex`` capability, or the ``corpus.nightly_reindex`` trigger. It can be stopped
between any two files (``should_stop``): each file is one transaction, so a stop leaves every
file either as it was or fully indexed.

The run's numbers (counts and per-stage milliseconds, never a path or a word of content) are
the ``IndexReport``, which the caller writes to the trace store.
"""

import contextlib
import hashlib
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from vesper.core.enums import Sensitivity
from vesper.memory.corpus import chunkers, sources
from vesper.memory.corpus.store import CorpusError, CorpusStore, StoredChunk

EMBED_BATCH = 64  # chunks per embedding call: per-chunk calls are ten times slower (skill s4)
UNOPENED = "could not be opened (in use or no access)"  # tried again on the next run
_ORDER = (Sensitivity.NORMAL, Sensitivity.HIGH, Sensitivity.CRITICAL)


class IndexBusy(CorpusError):
    """Another index run holds the corpus (the nightly trigger, or another window)."""


@contextlib.contextmanager
def index_lock(store_path: Path) -> Iterator[None]:
    """One index run at a time, across processes (Phase 5 review: the tray's nightly trigger
    and a `vesper corpus index` could both be writing). An empty SQLite file beside the store,
    held with an exclusive transaction: a second run is refused at once, and the operating
    system releases the lock if a process dies. Readers of the corpus are never blocked."""
    import sqlite3  # an empty lock file, never the corpus or its key

    lock = Path(store_path).with_name(Path(store_path).name + ".lock")
    conn = sqlite3.connect(lock, timeout=0, isolation_level=None)
    try:
        try:
            conn.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError:
            raise IndexBusy(
                "another index run is going (the nightly reindex, or another window): "
                "try again when it finishes"
            ) from None
        yield
    finally:
        conn.close()  # ends the transaction: the lock is released


@dataclass(slots=True)
class IndexReport:
    """What one run did, as counts and milliseconds only (it goes into a trace row)."""

    sources: int = 0
    seen: int = 0  # supported files found
    unchanged: int = 0  # mtime and size as before: not read
    touched: int = 0  # mtime moved, content hash the same: not read again
    indexed: int = 0  # read, chunked and stored
    skipped: int = 0  # supported type, not read (never_index, gitignore, size, placeholder...)
    failed: int = 0  # could not be read as its type (damaged, password, a scan without OCR)
    removed: int = 0  # gone from disk, ignored now, or its source removed
    chunks_added: int = 0
    chunks_removed: int = 0
    embedded: int = 0  # chunks the embedder computed
    reused: int = 0  # chunks whose vector was already stored (same text)
    above_normal_chunks: int = 0  # HIGH or CRITICAL by the egress gate's rules
    stopped: bool = False
    skip_reasons: dict[str, int] = field(default_factory=dict)
    fail_reasons: dict[str, int] = field(default_factory=dict)
    stage_ms: dict[str, float] = field(default_factory=dict)
    duration_ms: float = 0.0

    def add_stage(self, name: str, started: float) -> None:
        self.stage_ms[name] = self.stage_ms.get(name, 0.0) + (time.perf_counter() - started) * 1e3

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["stage_ms"] = {k: round(v, 1) for k, v in self.stage_ms.items()}
        data["duration_ms"] = round(self.duration_ms, 1)
        return data

    def summary(self) -> str:
        parts = [f"{self.seen} file(s) seen", f"{self.indexed} indexed"]
        if self.unchanged or self.touched:
            parts.append(f"{self.unchanged + self.touched} unchanged")
        if self.removed:
            parts.append(f"{self.removed} removed")
        if self.skipped:
            parts.append(f"{self.skipped} skipped")
        if self.failed:
            parts.append(f"{self.failed} could not be read")
        parts.append(f"{self.chunks_added} chunk(s) added, {self.chunks_removed} removed")
        return ", ".join(parts) + (" (stopped early)" if self.stopped else "")


@dataclass(slots=True)
class _Pending:
    candidate: sources.Candidate
    source_id: int
    digest: str
    chunks: list[StoredChunk]
    sensitivity: str


class Indexer:
    """Indexes every ``index`` source in ``store`` (or one), incrementally.

    ``embedder`` follows the trace store's Embedder protocol (``model_name``, ``dim``,
    ``embed``); ``gate`` is the egress gate (``classify`` and its ``redactor``).
    """

    def __init__(
        self,
        store: CorpusStore,
        embedder: Any,
        gate: Any,
        *,
        should_stop: Callable[[], bool] | None = None,
        on_progress: Callable[[IndexReport], None] | None = None,
    ) -> None:
        self.store = store
        self.embedder = embedder
        self.gate = gate
        self.should_stop = should_stop or (lambda: False)
        self.on_progress = on_progress
        self._pending: list[_Pending] = []
        self.report = IndexReport()  # the run so far: what a Ctrl+C reports

    def run(self, only: Path | None = None, *, lock: bool = True) -> IndexReport:
        """One run over every source (or ``only``). ``lock=False`` when the caller already
        holds ``index_lock`` (it syncs the library under the same lock first)."""
        if lock:
            with index_lock(self.store.path):
                return self.run(only, lock=False)
        started = time.perf_counter()
        report = self.report = IndexReport()
        self.store.use_embedder(self.embedder.model_name, self.embedder.dim)
        self.store.use_chunker(chunkers.CHUNKER_VERSION)
        entries = self.store.sources()
        roots = [s for s in entries if s.kind == "index"]
        never = [s.path for s in entries if s.kind == "never_index"]
        local = [s.path for s in entries if s.kind == "local_only"]
        if only is not None:
            roots = [s for s in roots if s.path == Path(only)]
        report.sources = len(roots)
        for root in roots:
            if self.should_stop():
                report.stopped = True
                break
            self._index_root(root, roots, never, local, report)
        self._flush(report)
        if only is None and not report.stopped:
            self._remove_orphans(report, {s.id for s in entries if s.kind == "index"})
        report.duration_ms = (time.perf_counter() - started) * 1000
        return report

    # ------------------------------------------------------------------ one source
    def _index_root(
        self, root: Any, roots: Sequence[Any], never: list[Path], local: list[Path], report: Any
    ) -> None:
        inner = [
            other.path
            for other in roots
            if other.path != root.path and other.path.is_relative_to(root.path)
        ]
        seen: set[str] = set()
        stage = time.perf_counter()
        walked = sources.walk(
            root.path, local_only=root.local_only, never=never, local_only_under=local,
            other_roots=inner,
        )  # fmt: skip
        for item in walked:
            report.add_stage("walk", stage)
            if self.should_stop():
                report.stopped = True
                break
            key = str(item.path)
            seen.add(key)
            report.seen += 1
            if isinstance(item, sources.Skipped):
                self._skipped(item, root.id, report)
            else:
                self._candidate(item, root.id, report)
            if len(self._pending_chunks()) >= EMBED_BATCH:
                self._flush(report)
            if self.on_progress is not None:
                self.on_progress(report)
            stage = time.perf_counter()
        if report.stopped:
            return
        gone = [row.path for row in self.store.files(root.id) if row.path not in seen]
        if gone:
            self._flush(report)
            files, chunks = self.store.remove_files(gone)
            report.removed += files
            report.chunks_removed += chunks

    def _skipped(self, item: sources.Skipped, source_id: int, report: IndexReport) -> None:
        report.skipped += 1
        report.skip_reasons[item.reason] = report.skip_reasons.get(item.reason, 0) + 1
        row = self.store.file(str(item.path))
        if row is not None and row.status == "skipped" and row.reason == item.reason:
            return
        report.chunks_removed += row.chunk_count if row is not None else 0
        self.store.record_file(
            str(item.path), source_id=source_id, file_type=item.file_type,
            mtime_ns=item.mtime_ns, size=item.size, sha256=None, status="skipped",
            reason=item.reason,
        )  # fmt: skip

    def _candidate(self, item: sources.Candidate, source_id: int, report: IndexReport) -> None:
        path = str(item.path)
        row = self.store.file(path)
        # Unchanged means read before and nothing to try again (Phase 5 review): a file that was
        # skipped may be readable now (an exclusion lifted, a .gitignore changed, a cloud file
        # downloaded), and one that could not be opened (in use) is tried again.
        settled = row is not None and row.status != "skipped" and row.reason != UNOPENED
        if settled and row.mtime_ns == item.mtime_ns and row.size == item.size:
            report.unchanged += 1
            return
        stage = time.perf_counter()
        try:
            digest = _sha256(item.path)
        except OSError:
            report.add_stage("hash", stage)
            self._failed(item, source_id, None, UNOPENED, report)
            return
        report.add_stage("hash", stage)
        if row is not None and row.sha256 == digest and row.status != "skipped":
            self.store.touch(path, item.mtime_ns, item.size)
            report.touched += 1
            return
        stage = time.perf_counter()
        try:
            pieces = chunkers.chunk_file(item.path, item.file_type)
        except chunkers.ChunkError as error:
            report.add_stage("chunk", stage)
            self._failed(item, source_id, digest, str(error), report)
            return
        report.add_stage("chunk", stage)
        if row is not None:
            report.chunks_removed += row.chunk_count
        stage = time.perf_counter()
        chunks = self._prepare(item, digest, pieces)
        report.add_stage("classify", stage)
        level = max((Sensitivity(c.sensitivity) for c in chunks), key=_ORDER.index,
                    default=Sensitivity.NORMAL)  # fmt: skip
        self._pending.append(_Pending(item, source_id, digest, chunks, str(level)))

    def _failed(
        self, item: Any, source_id: int, digest: str | None, reason: str, report: IndexReport
    ) -> None:
        report.failed += 1
        report.fail_reasons[reason] = report.fail_reasons.get(reason, 0) + 1
        row = self.store.file(str(item.path))
        report.chunks_removed += row.chunk_count if row is not None else 0
        self.store.record_file(
            str(item.path), source_id=source_id, file_type=item.file_type,
            mtime_ns=item.mtime_ns, size=item.size, sha256=digest, status="failed", reason=reason,
        )  # fmt: skip

    def _prepare(
        self, item: sources.Candidate, digest: str, pieces: list[chunkers.Piece]
    ) -> list[StoredChunk]:
        """Each piece classified, masked and redacted: nothing CRITICAL or secret is stored."""
        redactor = self.gate.redactor
        name = item.path.name
        model = self.embedder.model_name
        prepared: list[StoredChunk] = []
        for index, piece in enumerate(pieces):
            found = self.gate.classify(piece.text)
            text = redactor.redact(found.mask_critical(piece.text))
            title = redactor.redact(piece.title(name))
            embedded = f"{title}\n{text}"
            prepared.append(
                StoredChunk(
                    id=hashlib.sha256(f"{item.path}|{digest}|{index}".encode()).hexdigest()[:24],
                    chunk_index=index,
                    chunk_type=piece.chunk_type,
                    title=title,
                    text=text,
                    locator=dict(piece.locator),
                    text_hash=hashlib.sha256(f"{model}|{embedded}".encode()).hexdigest(),
                    sensitivity=str(found.level),
                    local_only=item.local_only,
                )
            )
        return prepared

    # ------------------------------------------------------------------ embedding and writing
    def _pending_chunks(self) -> list[StoredChunk]:
        return [chunk for pending in self._pending for chunk in pending.chunks]

    def _flush(self, report: IndexReport) -> None:
        """Embed every waiting chunk (reusing stored vectors), then write file by file."""
        if not self._pending:
            return
        chunks = self._pending_chunks()
        stage = time.perf_counter()
        known = self.store.vectors_for(c.text_hash for c in chunks)
        report.add_stage("reuse", stage)
        missing = [c for c in chunks if c.text_hash not in known]
        unique = list({c.text_hash: c for c in missing}.values())
        stage = time.perf_counter()
        if unique:
            vectors = self.embedder.embed([f"{c.title}\n{c.text}" for c in unique])
            wrong = next((len(v) for v in vectors if len(v) != self.embedder.dim), None)
            if wrong is not None or len(vectors) != len(unique):
                from vesper.memory.corpus.store import CorpusError

                raise CorpusError(
                    f"{self.embedder.model_name} returned vectors of {wrong} numbers, not "
                    f"{self.embedder.dim}, or the wrong count: nothing from this batch was stored"
                )
            known.update({c.text_hash: list(v) for c, v in zip(unique, vectors, strict=True)})
        report.add_stage("embed", stage)
        report.embedded += len(unique)
        report.reused += len(chunks) - len(missing)
        stage = time.perf_counter()
        for pending in self._pending:
            item = pending.candidate
            self.store.record_file(
                str(item.path), source_id=pending.source_id, file_type=item.file_type,
                mtime_ns=item.mtime_ns, size=item.size, sha256=pending.digest, status="indexed",
                chunks=pending.chunks, vectors=[known[c.text_hash] for c in pending.chunks],
                sensitivity=pending.sensitivity, local_only=item.local_only,
            )  # fmt: skip
            report.indexed += 1
            report.chunks_added += len(pending.chunks)
            report.above_normal_chunks += sum(c.sensitivity != "NORMAL" for c in pending.chunks)
        report.add_stage("write", stage)
        self._pending.clear()

    def _remove_orphans(self, report: IndexReport, source_ids: set[int]) -> None:
        orphans = [row.path for row in self.store.files() if row.source_id not in source_ids]
        if orphans:
            files, chunks = self.store.remove_files(orphans)
            report.removed += files
            report.chunks_removed += chunks


def trace_record(
    report: IndexReport, *, entry_point: str, raw_text: str, error: str | None = None
) -> Any:
    """The run as one trace row (invariant 1): counts and stage times, never a path or a word
    of the files. ``executed = corpus.index``, beside ``vesper undo`` and the maintenance
    reports as work vesper does on its own store at the owner's command."""
    from vesper.core.enums import Outcome, ResolutionPath, Route, SideEffectLevel, Tier
    from vesper.memory.traces import TraceRecord

    outcome = Outcome.FAILED if error else Outcome.CANCELLED if report.stopped else Outcome.EXECUTED
    record = TraceRecord(
        entry_point=entry_point,
        raw_text=raw_text,
        resolution_path=ResolutionPath.NONE,
        route=Route.TOOL,
        executed="corpus.index",
        tier=Tier.TOOL,
        side_effect_level=SideEffectLevel.FILESYSTEM_READ,
        sensitivity=Sensitivity.NORMAL,
        retention_class="NORMAL",
        plan_json={"corpus": report.as_dict()},
        latency_ms_total=round(report.duration_ms),
        latency_by_stage={f"corpus_{k}": round(v, 3) for k, v in report.stage_ms.items()},
        output_text=report.summary(),
        outcome=outcome,
        outcome_reason="stopped before every file was read" if report.stopped else None,
        error=error,
        decision_detail={"route_reason": "the owner's command: index the corpus sources"},
    )
    return record


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()
