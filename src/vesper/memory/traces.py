"""The trace store: an append-only record of every decision vesper makes.

Write path, never in a request's latency path::

    request thread : TraceRecord assembled in memory -> TraceWriter.submit()   (a queue put)
    writer thread  : redact -> batched INSERT -> embed raw_text -> INSERT vector

Guarantees (trace-instrumentation skill):

- ``submit`` never blocks and never raises for storage problems. A full queue drops
  the record and counts it; losing the tail beats stalling a request.
- Nothing reaches disk unredacted, including ``error`` and every JSON column.
- One bad record never loses the rest of its batch.
- Rows are append-only; the database itself rejects other updates.

Reads, embedding backfill and deletion go through ``TraceStore``.
"""

import atexit
import hashlib
import json
import logging
import queue
import threading
import time
import unicodedata
import uuid
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Protocol

from sqlite_vec import serialize_float32

from vesper.core import paths
from vesper.core.enums import (
    Outcome,
    ResolutionPath,
    RetentionClass,
    Route,
    Sensitivity,
    SideEffectLevel,
    Tier,
    validate_entry_point,
)
from vesper.memory.schema import EMBEDDING_DIM, JSON_COLUMNS, TRACE_COLUMN_NAMES, migrate
from vesper.memory.sqlite import Connection, Row, connect, transaction
from vesper.memory.sqlite import Error as DbError
from vesper.safety.redaction import Redactor

logger = logging.getLogger(__name__)

TRACE_DB_FILENAME = "traces.sqlite"
OUTPUT_PREVIEW_CHARS = 500
MAX_OUTPUT_TEXT_CHARS = 200_000  # bounds the database; far above any normal answer
MIN_TRACE_PREFIX = 4

_BOOL_COLUMNS = frozenset({"is_bootstrap", "is_shadow", "escalated", "repaired", "undone"})
_ENUM_FIELDS: dict[str, type] = {
    "sensitivity": Sensitivity,
    "side_effect_level": SideEffectLevel,
    "resolution_path": ResolutionPath,
    "tier": Tier,
    "retention_class": RetentionClass,
    "outcome": Outcome,
    "route": Route,
}
_PROBABILITY_FIELDS = ("propensity", "verifier_score")
_NON_NEGATIVE_FIELDS = ("tokens_in", "tokens_out", "cost_usd", "latency_ms_total")

# Column names come from the schema module, never from input.
_INSERT_SQL = (
    f"INSERT INTO traces ({', '.join(TRACE_COLUMN_NAMES)}) "  # noqa: S608 - constant column names
    f"VALUES ({', '.join(':' + name for name in TRACE_COLUMN_NAMES)})"
)
# C1 (2026-11-27): the messages a model saw, kept beside the row (schema migration 12).
NOT_COLUMNS = frozenset({"prompt", "prompt_cites"})
_PROMPT_SQL = (
    "INSERT OR REPLACE INTO trace_prompts(trace_id, messages, cites, kept_at) VALUES (?, ?, ?, ?)"
)
_CITE_SQL = "INSERT OR IGNORE INTO trace_prompt_cites(trace_id, cited) VALUES (?, ?)"


def default_db_path() -> Path:
    return paths.data_dir() / TRACE_DB_FILENAME


def new_trace_id() -> str:
    """Random 32-hex id. Random prefixes keep short ids unambiguous in `vesper trace`."""
    return uuid.uuid4().hex


def normalize_request(text: str) -> str:
    """Canonical form used for exact-match hashing: NFKC, case-folded, single spaces."""
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def request_hash(text: str, redactor: Redactor) -> str:
    """Hash of the redacted, normalized request. Secrets never feed a hash."""
    return hashlib.sha256(normalize_request(redactor.redact(text)).encode("utf-8")).hexdigest()


class Embedder(Protocol):
    """Anything that turns texts into fixed-size vectors (bge-small arrives in Step 5)."""

    model_name: str
    dim: int

    def embed(self, texts: Sequence[str]) -> Sequence[Sequence[float]]: ...


@dataclass(slots=True, kw_only=True)
class TraceRecord:
    """One row of the trace store. Field names match the schema exactly.

    Invalid values raise ValueError at construction: that is a programming error,
    caught by tests, and never a storage failure hidden from the request.
    """

    entry_point: str
    raw_text: str | None = None
    id: str = field(default_factory=new_trace_id)
    parent_id: str | None = None
    session_id: str | None = None
    ts: float = field(default_factory=time.time)
    text_hash: str | None = None
    is_bootstrap: bool = False
    is_shadow: bool = False
    # triage
    task_type: str | None = None
    domain: str | None = None
    complexity: float | None = None
    sensitivity: Sensitivity | str | None = None
    side_effect_level: SideEffectLevel | str | None = None
    side_effect_detail: dict[str, Any] | None = None  # how the level was reached (migration 3)
    # resolution
    matched_capability: str | None = None
    match_score: float | None = None
    match_runner_up: str | None = None
    match_gap: float | None = None
    propensity: float | None = None
    resolution_path: ResolutionPath | str | None = None
    # execution
    plan_json: dict[str, Any] | list[Any] | None = None
    executed: str | None = None
    tier: Tier | str | None = None
    params_json: dict[str, Any] | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    cost_usd: float | None = None
    latency_ms_total: int | None = None
    latency_by_stage: dict[str, float] | None = None
    # outcome
    verifier_score: float | None = None
    verifier_detail: dict[str, Any] | list[Any] | None = None
    escalated: bool | None = None
    escalation_reason: str | None = None
    repaired: bool | None = None
    error: str | None = None
    undone: bool = False
    # feedback
    explicit_feedback: int | None = None
    implicit_signals: dict[str, Any] | None = None
    output_hash: str | None = None
    output_preview: str | None = None
    retention_class: RetentionClass | str | None = None
    output_text: str | None = None  # full answer (schema migration 2)
    outcome: Outcome | str | None = None  # how the request ended (schema migration 4)
    outcome_reason: str | None = None  # why, for an outcome that is not a failure
    # kinds found, rules version, what was sent where; never text (schema migration 5)
    sensitivity_detail: dict[str, Any] | None = None
    route: Route | str | None = None  # what the router decided (schema migration 6)
    cost_detail: dict[str, Any] | None = None  # the cost governor's verdict (migration 6)
    triage_detail: dict[str, Any] | None = None  # the triage heads' verdicts (migration 9)
    decision_detail: dict[str, Any] | None = None  # why it was decided so (migration 10)
    # Not columns (NOT_COLUMNS): the messages a model was sent, and the trace ids of what they
    # quote (earlier turns, a remembered fact's request). The writer keeps them in
    # ``trace_prompts`` with secrets redacted and CRITICAL masked, and puts only a digest on the
    # row (``decision_detail.prompt``). C1 of the top-tier plan, the owner's Q1 yes, 2026-11-27.
    prompt: Sequence[Any] | None = None
    prompt_cites: Sequence[str] = ()

    def __post_init__(self) -> None:
        validate_entry_point(self.entry_point)
        for name, enum_type in _ENUM_FIELDS.items():
            value = getattr(self, name)
            if value is not None:
                setattr(self, name, enum_type(value))  # raises ValueError on unknown values
        for name in _PROBABILITY_FIELDS:
            value = getattr(self, name)
            if value is not None and not 0.0 <= value <= 1.0:
                raise ValueError(f"{name} must be within [0, 1], got {value}")
        for name in _NON_NEGATIVE_FIELDS:
            value = getattr(self, name)
            if value is not None and value < 0:
                raise ValueError(f"{name} must be >= 0, got {value}")
        if self.explicit_feedback not in (None, -1, 0, 1):
            raise ValueError(f"explicit_feedback must be -1, 0 or 1, got {self.explicit_feedback}")

    def add_stage_latency(self, stage: str, milliseconds: float) -> None:
        """Record one lifecycle stage's latency, e.g. ``add_stage_latency("3_triage", 18.2)``."""
        if self.latency_by_stage is None:
            self.latency_by_stage = {}
        self.latency_by_stage[stage] = round(milliseconds, 3)

    def to_row(self, redactor: Redactor) -> dict[str, Any]:
        """Redacted, SQLite-ready values. Redaction happens before truncation and hashing."""
        row: dict[str, Any] = {}
        for name, value in asdict(self).items():
            if name in NOT_COLUMNS:
                continue
            if value is None:
                row[name] = None
            elif name in JSON_COLUMNS:
                encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
                row[name] = redactor.redact(encoded)
            elif name in _BOOL_COLUMNS:
                row[name] = int(value)
            elif isinstance(value, str):
                row[name] = redactor.redact(str(value))  # also unwraps StrEnum members
            else:
                row[name] = value
        if row["output_preview"] is not None:
            row["output_preview"] = row["output_preview"][:OUTPUT_PREVIEW_CHARS]
        if row["output_text"] is not None:
            row["output_text"] = row["output_text"][:MAX_OUTPUT_TEXT_CHARS]
        if row["text_hash"] is None and row["raw_text"] is not None:
            row["text_hash"] = request_hash(row["raw_text"], redactor)
        return row


def prepared_prompt(messages: Sequence[Any], mask: Callable[[str], str]) -> list[dict[str, Any]]:
    """A prompt as it is kept: each message's role and text with ``mask`` applied (CRITICAL
    values masked; secrets are redacted with the rest of the row), and any part that is not
    text (an image's data: URL) reduced to its type and length: never its bytes."""
    kept: list[dict[str, Any]] = []
    for message in messages:
        if not isinstance(message, dict):
            continue
        item: dict[str, Any] = {"role": str(message.get("role") or "")}
        content = message.get("content")
        if isinstance(content, str):
            item["content"] = mask(content)
        elif isinstance(content, list | tuple):
            parts: list[dict[str, Any]] = []
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    parts.append({"type": "text", "text": mask(str(part.get("text") or ""))})
                elif isinstance(part, dict):
                    encoded = json.dumps(part, ensure_ascii=False, default=str)
                    parts.append({"type": str(part.get("type") or "part"),
                                  "omitted_chars": len(encoded)})  # fmt: skip
            item["content"] = parts
        else:
            item["content"] = None
        kept.append(item)
    return kept


def prompt_digest(kept: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """What the ledgered row says of its prompt: the hash of the kept form, never a word."""
    canonical = json.dumps(list(kept), ensure_ascii=False, sort_keys=True)
    chars = 0
    for message in kept:
        content = message.get("content")
        if isinstance(content, str):
            chars += len(content)
        elif isinstance(content, list):
            chars += sum(len(p.get("text") or "") for p in content if p.get("type") == "text")
    return {"sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
            "messages": len(kept), "chars": chars}  # fmt: skip


class _Kind:
    INSERT = "insert"
    FEEDBACK = "feedback"
    FLUSH = "flush"
    STOP = "stop"


class TraceWriter:
    """Asynchronous, batched, redacting writer. One per process."""

    def __init__(
        self,
        db_path: Path | str | None = None,
        *,
        redactor: Redactor | None = None,
        embedder: Embedder | None = None,
        max_queue: int = 10_000,
        batch_size: int = 256,
        key: Any = None,
    ) -> None:
        if embedder is not None and embedder.dim != EMBEDDING_DIM:
            raise ValueError(f"embedder dim {embedder.dim} != trace store dim {EMBEDDING_DIM}")
        self.db_path = Path(db_path) if db_path is not None else default_db_path()
        self._key = key  # None: plaintext, or the key from Credential Manager if encrypted
        self._redactor = redactor or Redactor()
        self._gate: Any = None  # C1: built on the writer's thread the first time a prompt comes
        self._embedder = embedder
        self._batch_size = batch_size
        self._queue: queue.Queue[tuple[Any, ...]] = queue.Queue(maxsize=max_queue)
        self._stats: Counter[str] = Counter()
        self._stats_lock = threading.Lock()
        self._closed = False

        _ensure_schema(self.db_path, self._key)  # startup only, before any request is traced
        self._thread = threading.Thread(target=self._run, name="vesper-trace-writer", daemon=True)
        self._thread.start()
        atexit.register(self.close)

    # ------------------------------------------------------------ request side
    def submit(
        self,
        record: TraceRecord,
        *,
        vector: Sequence[float] | None = None,
        vector_model: str | None = None,
    ) -> bool:
        """Queue a trace. Never blocks. Returns False if the record was dropped.

        ``vector`` is an embedding the caller has *already* computed — the resolver
        embeds every request to route it, so handing that vector over makes the trace
        searchable at once for nothing. Without it, vectors wait for the writer's own
        embedder, or for ``TraceStore.embed_pending``.
        """
        if vector is not None and vector_model is None:
            raise ValueError("a supplied vector must name the model that produced it")
        return self._enqueue((_Kind.INSERT, record, vector, vector_model))

    def protection_key(self) -> Any:
        """The existing store key for sensitive derived state, or None for plaintext.

        This never creates or prints a key. The returned ``SecretValue`` is unwrapped only at
        the authenticated file or SQLCipher boundary.
        """
        if self._key is not None:
            return self._key
        from vesper.memory import sqlite as db

        return db.stored_key() if db.is_encrypted(self.db_path) else None

    def record_feedback(
        self,
        trace_id: str,
        *,
        undone: bool | None = None,
        explicit_feedback: int | None = None,
        implicit_signals: dict[str, Any] | None = None,
    ) -> bool:
        """Queue a post-hoc update. ``implicit_signals`` is merged into existing signals."""
        if explicit_feedback not in (None, -1, 0, 1):
            raise ValueError(f"explicit_feedback must be -1, 0 or 1, got {explicit_feedback}")
        return self._enqueue(
            (_Kind.FEEDBACK, trace_id, undone, explicit_feedback, implicit_signals)
        )

    def flush(self, timeout: float = 30.0) -> bool:
        """Block until everything queued so far is written. For tests and shutdown only."""
        done = threading.Event()
        try:
            self._queue.put((_Kind.FLUSH, done), timeout=timeout)
        except queue.Full:
            return False
        return done.wait(timeout)

    def durable(self, trace_id: str, timeout: float = 30.0) -> bool:
        """Whether a submitted trace is now committed and readable from the store.

        ACTION recovery uses this as its durability boundary.  A queue acknowledgement is not
        enough: serialization, a full disk, or a process stop can still leave no SQLite row.
        Other request paths remain asynchronous and do not call this method.
        """
        if not self.flush(timeout):
            return False
        conn = None
        try:
            conn = connect(self.db_path, self._key)
            # Ordinary tracing uses WAL/NORMAL for its asynchronous latency budget. A complete
            # FULL checkpoint syncs the WAL before copying and syncs the database afterward;
            # a busy/incomplete checkpoint must not settle an operation's FULL-sync ledger.
            checkpoint = conn.execute("PRAGMA wal_checkpoint(FULL)").fetchone()
            if checkpoint is None or checkpoint[0] or checkpoint[1] != checkpoint[2]:
                return False
            return (
                conn.execute("SELECT 1 FROM traces WHERE id = ?", (trace_id,)).fetchone()
                is not None
            )
        except Exception:  # noqa: BLE001 - recovery must fail closed when the store cannot be read
            logger.exception("could not confirm trace %s was durable", trace_id)
            return False
        finally:
            if conn is not None:
                conn.close()

    def close(self, timeout: float = 30.0) -> None:
        """Write what is queued, then stop. Called automatically at interpreter exit."""
        if self._closed:
            return
        self._closed = True
        atexit.unregister(self.close)
        try:
            self._queue.put((_Kind.STOP,), timeout=timeout)
        except queue.Full:
            logger.error("trace writer queue full at shutdown; queued traces may be lost")
            return
        self._thread.join(timeout)

    def stats(self) -> dict[str, int]:
        """Counters: submitted, written, dropped, failed, embedded, embed_failed."""
        with self._stats_lock:
            return dict(self._stats)

    def __enter__(self) -> "TraceWriter":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def _enqueue(self, item: tuple[Any, ...]) -> bool:
        if self._closed:
            self._count("dropped")
            return False
        try:
            self._queue.put_nowait(item)
        except queue.Full:
            dropped = self._count("dropped")
            if dropped == 1 or dropped % 1000 == 0:
                logger.warning("trace queue full: %d traces dropped so far", dropped)
            return False
        if item[0] == _Kind.INSERT:
            self._count("submitted")
        return True

    def _count(self, name: str, amount: int = 1) -> int:
        with self._stats_lock:
            self._stats[name] += amount
            return self._stats[name]

    # ------------------------------------------------------------- writer thread
    def _run(self) -> None:
        try:
            conn = connect(self.db_path, self._key)
        except Exception:
            self._closed = True  # later submits count as dropped instead of filling a dead queue
            logger.exception("trace writer could not open %s; tracing is OFF", self.db_path)
            return
        try:
            stop = False
            while not stop:
                batch = [self._queue.get()]
                while len(batch) < self._batch_size:
                    try:
                        batch.append(self._queue.get_nowait())
                    except queue.Empty:
                        break
                stop = self._process(conn, batch)
        finally:
            conn.close()

    def _process(self, conn: Connection, batch: list[tuple[Any, ...]]) -> bool:
        stop = False
        inserts: list[TraceRecord] = []
        supplied: list[tuple[str, Sequence[float], str]] = []

        def drain() -> None:
            """Write queued inserts and their vectors together.

            Both, and in this order, before anything else in the batch is handled: a
            flush that returned while vectors were still pending would let a reader
            (``embed_pending``) see a row as unembedded and race the writer for it.
            """
            nonlocal inserts, supplied
            if inserts:
                self._guarded(self._write_inserts, conn, inserts)
                inserts = []
            if supplied:
                self._guarded(self._write_vectors, conn, supplied)
                supplied = []

        for item in batch:
            kind = item[0]
            if kind == _Kind.INSERT:
                inserts.append(item[1])
                if len(item) > 2 and item[2] is not None:
                    supplied.append((item[1].id, item[2], item[3]))
                continue
            drain()  # preserve queue order: earlier inserts land before this item
            if kind == _Kind.FEEDBACK:
                self._guarded(self._write_feedback, conn, *item[1:])
            elif kind == _Kind.FLUSH:
                item[1].set()
            elif kind == _Kind.STOP:
                stop = True
        drain()
        return stop

    def _guarded(self, func: Any, *args: Any) -> None:
        """The writer thread must survive anything: log, count, continue."""
        try:
            func(*args)
        except Exception:
            self._count("failed")
            logger.exception("unexpected trace writer error")

    def _write_inserts(self, conn: Connection, records: list[TraceRecord]) -> None:
        if not records:
            return
        rows = []
        prompts: dict[str, tuple[str, str]] = {}
        for record in records:
            kept = self._kept_prompt(record)  # its digest goes on the row before it is written
            try:
                rows.append(record.to_row(self._redactor))
            except Exception:
                self._count("failed")
                logger.exception("trace %s could not be serialized", record.id)
                continue
            if kept is not None:
                prompts[record.id] = kept
        from vesper.safety import ledger

        try:
            with transaction(conn), ledger.recorded(conn, ledger.TRACES):
                conn.executemany(_INSERT_SQL, rows)
            written = rows
        except DbError:
            written = []  # retry one by one so a single bad row costs only itself
            for row in rows:
                try:
                    with transaction(conn), ledger.recorded(conn, ledger.TRACES):
                        conn.execute(_INSERT_SQL, row)
                    written.append(row)
                except DbError as exc:
                    self._count("failed")
                    logger.error("trace %s not written: %s", row["id"], exc)
        self._count("written", len(written))
        if prompts and written:
            self._write_prompts(conn, {r["id"]: prompts[r["id"]] for r in written
                                       if r["id"] in prompts})  # fmt: skip
        if self._embedder is not None and written:
            self._embed(conn, [(row["id"], row["raw_text"]) for row in written])

    def _kept_prompt(self, record: TraceRecord) -> tuple[str, str] | None:
        """C1: a record's prompt as it is kept (CRITICAL masked, then secrets redacted), its
        digest on the record's ``decision_detail``; None without a prompt or when it cannot be
        prepared (counted: the row is written either way)."""
        if not record.prompt:
            return None
        try:
            if self._gate is None:
                from vesper.safety.sensitivity import EgressGate

                self._gate = EgressGate(self._redactor)
            gate, redactor = self._gate, self._redactor

            def mask(text: str) -> str:
                return redactor.redact(gate.classify(text).mask_critical(text))

            kept = prepared_prompt(record.prompt, mask)
            record.decision_detail = {**(record.decision_detail or {}),
                                      "prompt": prompt_digest(kept)}  # fmt: skip
            cites = sorted({str(c) for c in record.prompt_cites if c and c != record.id})
            return (json.dumps(kept, ensure_ascii=False, sort_keys=True), json.dumps(cites))
        except Exception:
            self._count("prompt_failed")
            logger.exception("trace %s: its prompt could not be kept", record.id)
            return None

    def _write_prompts(self, conn: Connection, prompts: dict[str, tuple[str, str]]) -> None:
        """After their rows: a prompt that cannot be written costs only itself, never a row."""
        now = time.time()
        for trace_id, (messages, cites) in prompts.items():
            try:
                with transaction(conn):
                    conn.execute(_PROMPT_SQL, (trace_id, messages, cites, now))
                    for cited in json.loads(cites):
                        conn.execute(_CITE_SQL, (trace_id, cited))
                self._count("prompts")
            except DbError as exc:
                self._count("prompt_failed")
                logger.error("trace %s: prompt not kept: %s", trace_id, type(exc).__name__)

    def _write_vectors(
        self, conn: Connection, items: list[tuple[str, Sequence[float], str]]
    ) -> None:
        """Store vectors the caller computed. A duplicate is skipped, never an error."""
        written = 0
        with transaction(conn):
            for trace_id, vector, model in items:
                if len(vector) != EMBEDDING_DIM:
                    # A caller whose embedder does not match the store. Tracing must not
                    # fail the request over it: drop the vector, count it, carry on. The
                    # text is still there, so embed_pending can fix it later.
                    self._count("embed_failed")
                    logger.error(
                        "trace %s: vector has %d dimensions, the store holds %d",
                        trace_id,
                        len(vector),
                        EMBEDDING_DIM,
                    )
                    continue
                exists = conn.execute(
                    "SELECT 1 FROM trace_embeddings WHERE trace_id = ?", (trace_id,)
                ).fetchone()
                if exists:
                    continue
                conn.execute(
                    "INSERT INTO trace_vec(trace_id, embedding) VALUES (?, ?)",
                    (trace_id, serialize_float32(list(vector))),
                )
                conn.execute(
                    "INSERT INTO trace_embeddings(trace_id, model, embedded_at) VALUES (?, ?, ?)",
                    (trace_id, model, time.time()),
                )
                written += 1
        self._count("embedded", written)

    def _embed(self, conn: Connection, items: list[tuple[str, str | None]]) -> None:
        items = [(trace_id, text) for trace_id, text in items if text]
        if not items or self._embedder is None:
            return
        try:
            _store_embeddings(conn, self._embedder, items)  # texts are already redacted
            self._count("embedded", len(items))
        except Exception:
            self._count("embed_failed", len(items))
            logger.exception(
                "embedding failed for %d traces; TraceStore.embed_pending retries", len(items)
            )

    def _write_feedback(
        self,
        conn: Connection,
        trace_id: str,
        undone: bool | None,
        explicit_feedback: int | None,
        implicit_signals: dict[str, Any] | None,
    ) -> None:
        assignments: list[str] = []
        params: list[Any] = []
        if undone is not None:
            assignments.append("undone = ?")
            params.append(int(undone))
        if explicit_feedback is not None:
            assignments.append("explicit_feedback = ?")
            params.append(explicit_feedback)
        if implicit_signals:
            encoded = json.dumps(implicit_signals, ensure_ascii=False, sort_keys=True, default=str)
            assignments.append("implicit_signals = json_patch(COALESCE(implicit_signals, '{}'), ?)")
            params.append(self._redactor.redact(encoded))
        if not assignments:
            return
        from vesper.safety import ledger

        with transaction(conn), ledger.recorded(conn, ledger.TRACES):
            cursor = conn.execute(
                f"UPDATE traces SET {', '.join(assignments)} WHERE id = ?",  # noqa: S608 - fixed fragments
                (*params, trace_id),
            )
        if cursor.rowcount == 0:
            self._count("failed")
            logger.warning("feedback for unknown trace %s ignored", trace_id)


class AmbiguousTraceIdError(ValueError):
    """A trace id prefix matches more than one trace."""


class TraceStore:
    """Synchronous access for reads, embedding backfill and deletion.

    Holds one connection, opened on first use and reused: opening a connection costs
    ~2 ms, which the 5 ms session-resolution budget cannot absorb per call. Use a
    TraceStore only from the thread that created it (sqlite3 enforces this).
    """

    def __init__(self, db_path: Path | str | None = None, *, key: Any = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else default_db_path()
        self._key = key
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        # Open eagerly, at construction: the first connection in a process also loads
        # sqlite-vec from disk, and that cost must not land inside a request stage.
        self._connection: Connection | None = connect(self.db_path, self._key)
        migrate(self._connection)

    def _conn(self) -> Connection:
        if self._connection is None:  # reopened after close()
            self._connection = connect(self.db_path, self._key)
        return self._connection

    def close(self) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    def another(self) -> "TraceStore":
        """The same store on a new connection, for another thread (a job worker): a connection
        may not cross threads, and the key is never handed around separately."""
        return TraceStore(self.db_path, key=self._key)

    def __enter__(self) -> "TraceStore":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def get(self, trace_id: str) -> dict[str, Any] | None:
        row = self._conn().execute("SELECT * FROM traces WHERE id = ?", (trace_id,)).fetchone()
        return _decode(row) if row else None

    def latest_request(self, entry_point: str) -> dict[str, Any] | None:
        """The most recent top-level, non-imported request from ``entry_point``.

        The WHERE clause must match the partial index idx_traces_requests exactly,
        or SQLite sorts every request instead of reading one index entry.
        """
        row = (
            self._conn()
            .execute(
                "SELECT * FROM traces WHERE entry_point = ? AND parent_id IS NULL "
                "AND is_bootstrap = 0 ORDER BY ts DESC LIMIT 1",
                (entry_point,),
            )
            .fetchone()
        )
        return _decode(row) if row else None

    def latest_result(self, capability: str, since: float = 0.0) -> dict[str, Any] | None:
        """The newest live, top-level request that ran ``capability`` and ended executed, with
        its result (``reminders.from_mail`` reads the last inbox triage's action items,
        2026-10-17). Never imported history or a shadow (``traces_live``)."""
        row = (
            self._conn()
            .execute(
                "SELECT id, ts, output_text, sensitivity FROM traces_live "
                "WHERE parent_id IS NULL AND matched_capability = ? AND outcome = 'executed' "
                "AND ts >= ? ORDER BY ts DESC LIMIT 1",
                (capability, since),
            )
            .fetchone()
        )
        return dict(row) if row else None

    def unmet_requests(self, since: float = 0.0) -> list[dict[str, Any]]:
        """Live requests vesper could not act on, oldest first: the wish list's raw material.

        ``no_capability`` (nothing scored the floor) and ``unavailable`` (a capability fits
        but cannot run here now). Read from ``traces_live``, so imported history and shadow
        runs never count, and from columns already written: the closest capability and its
        score are what the resolver recorded at the time. ``sensitivity`` lets a listing that is
        itself traced quote only NORMAL requests (``gaps.list``, 2026-10-10); ``session_id``
        lets the capability factory count separate conversations (2026-10-18).
        """
        rows = (
            self._conn()
            .execute(
                "SELECT id, ts, raw_text, entry_point, matched_capability, match_score, "
                "outcome, outcome_reason, sensitivity, session_id FROM traces_live "
                "WHERE parent_id IS NULL AND outcome IN ('no_capability', 'unavailable') "
                "AND raw_text IS NOT NULL AND raw_text != '' AND ts >= ? ORDER BY ts",
                (since,),
            )
            .fetchall()
        )
        return [dict(row) for row in rows]

    def unmet_count(self, since: float = 0.0) -> int:
        """How many requests ``unmet_requests`` would return: a count, never their words
        ("what can you do", 2026-10-11)."""
        row = (
            self._conn()
            .execute(
                "SELECT count(*) FROM traces_live "
                "WHERE parent_id IS NULL AND outcome IN ('no_capability', 'unavailable') "
                "AND raw_text IS NOT NULL AND raw_text != '' AND ts >= ?",
                (since,),
            )
            .fetchone()
        )
        return int(row[0])

    def session_requests(self, session_id: str, limit: int = 10) -> list[dict[str, Any]]:
        """A session's latest requests that dispatched a capability and ran (or were shown as a
        dry run), newest first: what the reference ladder reads (core/session.py).

        Live rows only (never imported history or a shadow), served by ``idx_traces_session``.
        """
        rows = (
            self._conn()
            .execute(
                "SELECT id, ts, matched_capability, params_json, output_text, outcome "
                "FROM traces WHERE session_id = ? AND parent_id IS NULL AND is_bootstrap = 0 "
                "AND is_shadow = 0 AND outcome IN ('executed', 'dry_run') "
                "AND matched_capability IS NOT NULL "
                "AND resolution_path IN ('trigger', 'embedding', 'rerank', 'model', 'session') "
                "ORDER BY ts DESC LIMIT ?",
                (session_id, limit),
            )
            .fetchall()
        )
        return [_decode(row) for row in rows]

    def session_turns(self, session_id: str, limit: int = 200) -> list[dict[str, Any]]:
        """Every request of a live session, oldest first: what "my first question" and "what
        did I just ask" read (``core/past.py``). Unlike ``session_requests``, plain questions and
        chat count too; never imported history or a shadow."""
        rows = (
            self._conn()
            .execute(
                "SELECT id, ts, raw_text FROM traces WHERE session_id = ? AND parent_id IS NULL "
                "AND is_bootstrap = 0 AND is_shadow = 0 AND raw_text IS NOT NULL "
                "ORDER BY ts LIMIT ?",
                (session_id, limit),
            )
            .fetchall()
        )
        return [dict(row) for row in rows]

    def delivered_copies(self, parent_ids: Sequence[str]) -> dict[str, list[tuple[str, str]]]:
        """{request id: [(folder, file name), ...]}: the copies ``--out`` made, which are what
        the person has (``workspace.deliver`` child rows that did not fail)."""
        found: dict[str, list[tuple[str, str]]] = {}
        for parent_id in parent_ids:
            rows = (
                self._conn()
                .execute(
                    "SELECT params_json FROM traces WHERE parent_id = ? "
                    "AND executed = 'workspace.deliver' AND error IS NULL",
                    (parent_id,),
                )
                .fetchall()
            )
            for row in rows:
                detail = json.loads(row["params_json"] or "{}")
                for name in detail.get("files") or ():
                    found.setdefault(parent_id, []).append((detail.get("destination", ""), name))
        return found

    def capability_outcomes(self, since: float = 0.0) -> list[dict[str, Any]]:
        """How each capability's live requests ended: (capability, outcome, count, undone).

        For ``ambiguous`` the capability is the top candidate and ``runner_up`` the one it
        could not be told apart from: the pair that needs a sharper anti-example.
        """
        rows = (
            self._conn()
            .execute(
                "SELECT matched_capability AS capability, outcome, "
                "CASE WHEN outcome = 'ambiguous' THEN match_runner_up END AS runner_up, "
                "count(*) AS n, sum(coalesce(undone, 0)) AS undone FROM traces_live "
                "WHERE parent_id IS NULL AND matched_capability IS NOT NULL AND ts >= ? "
                "AND outcome IN ('executed', 'failed', 'needs_input', 'ambiguous', 'declined') "
                "GROUP BY matched_capability, outcome, runner_up",
                (since,),
            )
            .fetchall()
        )
        return [dict(row) for row in rows]

    def environment_failures(
        self, capability_id: str, *, before: str, limit: int
    ) -> list[list[str]]:
        """The machine-side precondition failures on this capability's last ``limit`` requests
        other than ``before``, newest first (Phase 6, capabilities/health.py).

        One list per request: the ``plan_json.preconditions.environment`` labels its row
        recorded, empty when it did not fail for the machine (it ran, or failed for its input).
        A request reached the capability when it ran it (``executed``) or failed planning it.
        """
        rows = (
            self._conn()
            .execute(
                "SELECT json_extract(plan_json, '$.preconditions.environment') FROM traces_live "
                "WHERE parent_id IS NULL AND id != ? AND (executed LIKE ? OR "
                "(matched_capability = ? AND outcome = 'failed')) ORDER BY ts DESC LIMIT ?",
                (before, f"{capability_id}@%", capability_id, limit),
            )
            .fetchall()
        )
        found = []
        for (raw,) in rows:
            try:
                value = json.loads(raw) if raw else []
            except ValueError:
                value = []
            found.append([str(v) for v in value] if isinstance(value, list) else [])
        return found

    def recent_provider_attempts(self, executed: str, limit: int = 12) -> list[dict[str, Any]]:
        """A provider's latest attempt rows, newest first: the circuit breaker's memory.

        The WHERE clause matches the partial index ``idx_traces_executed`` (migration 7).
        Shadow attempts count: a provider that fails in the shadow is failing.
        """
        rows = (
            self._conn()
            .execute(
                "SELECT ts, error, params_json FROM traces WHERE executed = ? "
                "AND parent_id IS NOT NULL ORDER BY ts DESC LIMIT ?",
                (executed, limit),
            )
            .fetchall()
        )
        return [_decode(row) for row in rows]

    def spend_since(self, since: float) -> float:
        """Dollars spent since ``since``: live and shadow rows, never imported history.

        Read from ``traces_costed`` because shadow runs are real spend. Only rows that made
        a call carry ``cost_usd`` (a request's parent row, a shadow row), so summing every
        row never counts one call twice. This is the cost governor's month-to-date figure.
        """
        row = (
            self._conn()
            .execute(
                "SELECT coalesce(sum(cost_usd), 0.0) FROM traces_costed WHERE ts >= ?", (since,)
            )
            .fetchone()
        )
        return float(row[0])

    def compare_results(self, since: float = 0.0) -> list[dict[str, Any]]:
        """Answers that took part in a `vesper compare`, with the person's verdict on each.

        One row per answer: which model gave it, how long it took, and whether the person
        picked it (``win``), preferred another (``loss``) or called it even (``tie``). These
        are the person's own preference labels on their own questions, which is the
        measurement the model choice is decided on (plan section 30, the N-of-1 reward).
        """
        rows = (
            self._conn()
            .execute(
                "SELECT executed, latency_ms_total, "
                "json_extract(implicit_signals, '$.compare.result') AS result, "
                "json_extract(implicit_signals, '$.compare.id') AS compare_id "
                "FROM traces_live WHERE parent_id IS NULL AND ts >= ? "
                "AND json_extract(implicit_signals, '$.compare.result') IS NOT NULL "
                "ORDER BY ts",
                (since,),
            )
            .fetchall()
        )
        return [dict(row) for row in rows]

    def compare_history(self, limit: int | None = None) -> list[dict[str, Any]]:
        """Each judged `vesper compare`, newest first: the question, every answer and the pick.

        One entry per comparison: ``{"id", "ts", "question", "answers"}``, where ``answers``
        are in the order the person saw them (A, B, ...), each with ``executed``, ``text``,
        ``latency_ms_total`` and ``result`` (win, loss or tie). A skipped comparison recorded
        no verdict and is not here. ``limit`` keeps the newest that many. Reads only.
        """
        rows = (
            self._conn()
            .execute(
                "SELECT ts, raw_text, output_text, executed, latency_ms_total, "
                "json_extract(implicit_signals, '$.compare.result') AS result, "
                "json_extract(implicit_signals, '$.compare.id') AS compare_id, "
                "json_extract(implicit_signals, '$.compare.position') AS position "
                "FROM traces_live WHERE parent_id IS NULL "
                "AND json_extract(implicit_signals, '$.compare.result') IS NOT NULL "
                "ORDER BY ts"
            )
            .fetchall()
        )
        comparisons: dict[str, dict[str, Any]] = {}
        for row in rows:
            entry = comparisons.setdefault(
                row["compare_id"],
                {"id": row["compare_id"], "ts": row["ts"], "question": row["raw_text"],
                 "answers": []},
            )  # fmt: skip
            entry["ts"] = max(entry["ts"], row["ts"])
            entry["answers"].append(
                {
                    "executed": row["executed"],
                    "text": row["output_text"],
                    "latency_ms_total": row["latency_ms_total"],
                    "result": row["result"],
                    "position": row["position"] if row["position"] is not None else 99,
                }
            )
        history = sorted(comparisons.values(), key=lambda entry: entry["ts"], reverse=True)
        for entry in history:
            entry["answers"].sort(key=lambda answer: answer["position"])
        return history[:limit] if limit else history

    def find_by_prefix(self, prefix: str) -> dict[str, Any] | None:
        """Find a trace by the first characters of its id, as shown by `vesper ask`."""
        prefix = prefix.strip().lower()
        if len(prefix) < MIN_TRACE_PREFIX or any(c not in "0123456789abcdef" for c in prefix):
            raise ValueError(
                f"trace id must be at least {MIN_TRACE_PREFIX} hexadecimal characters, "
                f"got {prefix!r}"
            )
        rows = (
            self._conn()
            .execute(
                "SELECT * FROM traces WHERE id >= ? AND id < ? ORDER BY ts DESC LIMIT 2",
                (prefix, prefix + "g"),  # range scan on the primary key; "g" sorts after "f"
            )
            .fetchall()
        )
        if len(rows) > 1:
            raise AmbiguousTraceIdError(
                f"more than one trace starts with {prefix}; use more characters"
            )
        return _decode(rows[0]) if rows else None

    def children(self, parent_id: str) -> list[dict[str, Any]]:
        """Plan steps, provider attempts and shadow runs of a trace, oldest first."""
        rows = (
            self._conn()
            .execute("SELECT * FROM traces WHERE parent_id = ? ORDER BY ts", (parent_id,))
            .fetchall()
        )
        return [_decode(row) for row in rows]

    def vectors_for(self, trace_ids: Sequence[str]) -> dict[str, Any]:
        """The stored vectors of ``trace_ids`` that have one, each a unit numpy array: the
        resolver's own vector for a live request, so nothing is embedded again (the capability
        factory groups the wish list with them, 2026-10-18)."""
        import numpy as np

        found: dict[str, Any] = {}
        ids = list(dict.fromkeys(trace_ids))
        for start in range(0, len(ids), 400):
            chunk = ids[start : start + 400]
            marks = ",".join("?" for _ in chunk)
            for row in self._conn().execute(
                f"SELECT trace_id, embedding FROM trace_vec WHERE trace_id IN ({marks})",  # noqa: S608 - placeholders only
                chunk,
            ):
                vector = np.frombuffer(row[1], dtype=np.float32).astype(float)
                norm = float(np.linalg.norm(vector))
                if norm > 0:
                    found[row[0]] = vector / norm
        return found

    def nearest(self, embedding: Sequence[float], k: int = 10) -> list[tuple[str, float]]:
        """The ``k`` most similar traces as (trace_id, cosine distance), closest first."""
        rows = (
            self._conn()
            .execute(
                "SELECT trace_id, distance FROM trace_vec WHERE embedding MATCH ? AND k = ? "
                "ORDER BY distance",
                (serialize_float32(list(embedding)), k),
            )
            .fetchall()
        )
        return [(row["trace_id"], row["distance"]) for row in rows]

    _PENDING_EMBEDDINGS = (
        "FROM traces t LEFT JOIN trace_embeddings e ON e.trace_id = t.id "
        "WHERE e.trace_id IS NULL AND t.raw_text IS NOT NULL AND t.raw_text != ''"
    )

    def pending_embedding_count(self) -> int:
        return self._conn().execute(f"SELECT count(*) {self._PENDING_EMBEDDINGS}").fetchone()[0]  # noqa: S608 - constant

    def ids_for_entry_point(self, entry_point: str) -> set[str]:
        rows = self._conn().execute("SELECT id FROM traces WHERE entry_point = ?", (entry_point,))
        return {row["id"] for row in rows}

    def embed_pending(
        self,
        embedder: Embedder,
        batch_size: int = 64,
        on_progress: Callable[[int], None] | None = None,
    ) -> int:
        """Embed traces that have text but no vector yet. Returns how many were embedded.

        Resumable: an interrupted run leaves committed batches in place.
        """
        if embedder.dim != EMBEDDING_DIM:
            raise ValueError(f"embedder dim {embedder.dim} != trace store dim {EMBEDDING_DIM}")
        conn = self._conn()
        total = 0
        while True:
            rows = conn.execute(
                f"SELECT t.id, t.raw_text {self._PENDING_EMBEDDINGS} ORDER BY t.ts LIMIT ?",  # noqa: S608 - constant
                (batch_size,),
            ).fetchall()
            if not rows:
                return total
            _store_embeddings(conn, embedder, [(row["id"], row["raw_text"]) for row in rows])
            total += len(rows)
            if on_progress is not None:
                on_progress(total)

    def forget(self, trace_id: str) -> int:
        """Delete a trace, its descendants and all derived data. Returns rows deleted.

        Vectors and embedding metadata go with it (database trigger). Later derived
        stores (cache entries, training rows) must be added here when they exist.
        """
        from vesper.safety import ledger

        conn = self._conn()
        # The statement must start with DELETE: sqlite3 reports rowcount -1 for WITH ...
        with transaction(conn), ledger.recorded(conn, ledger.TRACES):
            cursor = conn.execute(
                "DELETE FROM traces WHERE id IN ("
                " WITH RECURSIVE tree(id) AS ("
                "  SELECT id FROM traces WHERE id = ?"
                "  UNION ALL SELECT t.id FROM traces t JOIN tree ON t.parent_id = tree.id)"
                " SELECT id FROM tree)",
                (trace_id,),
            )
        return cursor.rowcount


# ------------------------------------------------------------------ helpers
def _ensure_schema(db_path: Path, key: Any = None) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with _closing(connect(db_path, key)) as conn:
        migrate(conn)


def _store_embeddings(conn: Connection, embedder: Embedder, items: list[tuple[str, str]]) -> None:
    vectors = embedder.embed([text for _, text in items])
    if len(vectors) != len(items):
        raise ValueError(f"embedder returned {len(vectors)} vectors for {len(items)} texts")
    now = time.time()
    with transaction(conn):
        for (trace_id, _), vector in zip(items, vectors, strict=True):
            conn.execute(
                "INSERT INTO trace_vec(trace_id, embedding) VALUES (?, ?)",
                (trace_id, serialize_float32(list(vector))),
            )
            conn.execute(
                "INSERT INTO trace_embeddings(trace_id, model, embedded_at) VALUES (?, ?, ?)",
                (trace_id, embedder.model_name, now),
            )


def _decode(row: Row) -> dict[str, Any]:
    record = dict(row)
    for name in JSON_COLUMNS:
        if record.get(name) is not None:
            record[name] = json.loads(record[name])
    return record


class _closing:
    """Close a connection on exit (sqlite3's own context manager does not close)."""

    def __init__(self, conn: Connection) -> None:
        self.conn = conn

    def __enter__(self) -> Connection:
        return self.conn

    def __exit__(self, *exc_info: object) -> None:
        self.conn.close()
