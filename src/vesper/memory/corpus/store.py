"""The corpus index on disk: ``data/corpus/corpus.sqlite`` (plan sections 18 and 38).

**Its own file, encrypted like the trace store.** The chunks are the owner's own files, as
private as anything in the trace store, so the corpus is opened with the trace store's key
whenever the trace store is encrypted (``store_key``): one key, never a second one to lose. It
is a separate file because it is *derived* data: rebuilt from the sources at any time, so
removing a source or resetting the index is a deletion here and nowhere else, and the trace
store's append-only rules never have to bend for it.

**Three linked tables, one row id.** ``corpus_chunks`` holds the text, title, locator,
sensitivity and ``local_only``; ``corpus_fts`` is an FTS5 index over the same rows
(external content, so the text is stored once) for BM25; ``corpus_vec`` is a sqlite-vec table
of the same rows' vectors (cosine). All three share ``chunk_no``, an explicit INTEGER PRIMARY
KEY (an implicit rowid may be renumbered by VACUUM, which would point a vector at another
chunk). **Deleting a chunk deletes it from all three** (one trigger): an orphaned vector that
still retrieves is a correctness bug and a privacy one (retrieval-corpus skill, section 2).
A chunk's title and text never change in place (a trigger refuses it); a changed file's
chunks are replaced whole.

**The manifest** (``corpus_files``) is the plan's "index manifest": path, content hash, chunk
count, when it was indexed, sensitivity, ``local_only``, and why a file was skipped or failed.
Change detection reads it: mtime and size first, the hash only when they moved.

**Sources** (``corpus_sources``) are what the owner chose: folders to ``index`` (optionally
``local_only``), and folders or files never to read (``never_index``) or to keep on this
machine (``local_only``) inside them. Nothing is indexed that the owner did not add.
"""

import json
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlite_vec import serialize_float32

from vesper.core import paths
from vesper.memory import sqlite as db

CORPUS_DB_FILENAME = "corpus.sqlite"
DEFAULT_DIM = 384  # bge-small-en-v1.5, the embedder until another is admitted (deliverable 3)
KINDS = ("index", "never_index", "local_only")
STATUSES = ("indexed", "skipped", "failed")


def default_path() -> Path:
    return paths.data_dir() / "corpus" / CORPUS_DB_FILENAME


def store_key(trace_db: Path | None = None) -> Any:
    """The key to open the corpus with: the trace store's, when the trace store is encrypted.

    None when it is not (a plaintext store, a scratch home, the tests), so the corpus is never
    more or less protected than the history beside it.
    """
    from vesper.memory.traces import default_db_path

    trace_db = trace_db if trace_db is not None else default_db_path()
    return db.stored_key() if db.is_encrypted(trace_db) else None


_MIGRATION_1: tuple[str, ...] = (
    "CREATE TABLE corpus_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    "CREATE TABLE corpus_sources ("
    " id INTEGER PRIMARY KEY,"
    " path TEXT NOT NULL UNIQUE,"
    " kind TEXT NOT NULL CHECK (kind IN ('index', 'never_index', 'local_only')),"
    " local_only INTEGER NOT NULL DEFAULT 0 CHECK (local_only IN (0, 1)),"
    " added_at REAL NOT NULL)",
    "CREATE TABLE corpus_files ("
    " path TEXT PRIMARY KEY,"
    " source_id INTEGER NOT NULL,"
    " file_type TEXT NOT NULL,"
    " mtime_ns INTEGER NOT NULL,"
    " size INTEGER NOT NULL,"
    " sha256 TEXT,"
    " status TEXT NOT NULL CHECK (status IN ('indexed', 'skipped', 'failed')),"
    " reason TEXT,"
    " chunk_count INTEGER NOT NULL DEFAULT 0,"
    " sensitivity TEXT,"
    " local_only INTEGER NOT NULL DEFAULT 0 CHECK (local_only IN (0, 1)),"
    " indexed_at REAL NOT NULL)",
    "CREATE INDEX idx_files_source ON corpus_files(source_id)",
    "CREATE TABLE corpus_chunks ("
    " chunk_no INTEGER PRIMARY KEY,"
    " id TEXT NOT NULL UNIQUE,"
    " source_path TEXT NOT NULL,"
    " source_hash TEXT NOT NULL,"
    " chunk_index INTEGER NOT NULL,"
    " chunk_type TEXT NOT NULL,"
    " title TEXT NOT NULL,"
    " text TEXT NOT NULL,"
    " locator TEXT,"
    " text_hash TEXT NOT NULL,"
    " indexed_at REAL NOT NULL,"
    " sensitivity TEXT NOT NULL,"
    " local_only INTEGER NOT NULL CHECK (local_only IN (0, 1)))",
    "CREATE INDEX idx_chunks_path ON corpus_chunks(source_path)",
    "CREATE INDEX idx_chunks_text_hash ON corpus_chunks(text_hash)",
    # BM25 over the same rows: external content, so the text is stored once.
    "CREATE VIRTUAL TABLE corpus_fts USING fts5(title, text, content='corpus_chunks', "
    "content_rowid='chunk_no', tokenize='porter unicode61 remove_diacritics 2')",
    f"CREATE VIRTUAL TABLE corpus_vec USING vec0(embedding FLOAT[{DEFAULT_DIM}] "
    "distance_metric=cosine)",
    "CREATE TRIGGER corpus_chunks_added AFTER INSERT ON corpus_chunks BEGIN "
    "INSERT INTO corpus_fts(rowid, title, text) VALUES (NEW.chunk_no, NEW.title, NEW.text); END",
    # One deletion reaches all three tables: no orphaned vector or BM25 row can survive.
    "CREATE TRIGGER corpus_chunks_removed AFTER DELETE ON corpus_chunks BEGIN "
    "INSERT INTO corpus_fts(corpus_fts, rowid, title, text) "
    "VALUES ('delete', OLD.chunk_no, OLD.title, OLD.text); "
    "DELETE FROM corpus_vec WHERE rowid = OLD.chunk_no; END",
    # The FTS index is only right while the indexed columns never change in place.
    "CREATE TRIGGER corpus_chunks_fixed BEFORE UPDATE OF title, text, chunk_no ON corpus_chunks "
    "BEGIN SELECT RAISE(ABORT, 'a chunk is replaced, never edited in place'); END",
)

MIGRATIONS: tuple[tuple[str, ...], ...] = (_MIGRATION_1,)
SCHEMA_VERSION = len(MIGRATIONS)


class CorpusError(RuntimeError):
    """The corpus cannot do what was asked. The message says why, in words to act on."""


@dataclass(frozen=True, slots=True)
class SourceRow:
    id: int
    path: Path
    kind: str
    local_only: bool
    added_at: float


@dataclass(frozen=True, slots=True)
class FileRow:
    path: str
    source_id: int
    file_type: str
    mtime_ns: int
    size: int
    sha256: str | None
    status: str
    reason: str | None
    chunk_count: int
    sensitivity: str | None
    local_only: bool
    indexed_at: float


@dataclass(frozen=True, slots=True)
class StoredChunk:
    """One chunk ready to store: what the chunker made, after redaction and classification."""

    id: str
    chunk_index: int
    chunk_type: str
    title: str
    text: str
    locator: dict[str, Any]
    text_hash: str  # of the embedded text and the embedder: identical text reuses its vector
    sensitivity: str
    local_only: bool


class CorpusStore:
    """Synchronous access to the corpus. One connection, used from the thread that made it."""

    def __init__(self, path: Path | str | None = None, *, key: Any = None) -> None:
        self.path = Path(path) if path is not None else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if key is None and db.is_encrypted(self.path):
            raise CorpusError(
                f"{self.path.name} is encrypted and no key was given: open it with the trace "
                "store's key (corpus.store.store_key)"
            )
        plaintext = self.path.is_file() and not db.is_encrypted(self.path)
        if key is not None and plaintext and self.path.stat().st_size > 0:
            raise CorpusError(
                f"{self.path.name} is not encrypted but the trace store is: the index holds "
                "your files' text, so it must be too. Reset it (vesper corpus reset) and "
                "index again"
            )
        self._conn: db.Connection | None = db.connect(self.path, key)
        self._migrate()

    # ------------------------------------------------------------------ lifecycle
    def _migrate(self) -> None:
        conn = self.conn
        with db.transaction(conn):
            current = conn.execute("PRAGMA user_version").fetchone()[0]
            if current > SCHEMA_VERSION:
                raise CorpusError(
                    f"the corpus is at schema {current}; this code knows up to {SCHEMA_VERSION}"
                )
            for statements in MIGRATIONS[current:]:
                for statement in statements:
                    conn.execute(statement)
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    @property
    def conn(self) -> db.Connection:
        if self._conn is None:
            raise CorpusError("the corpus store is closed")
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def __enter__(self) -> "CorpusStore":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # ------------------------------------------------------------------ embedder
    def embedding_model(self) -> tuple[str | None, int]:
        """(model name, dimension) the stored vectors were made with; (None, dim) when empty."""
        rows = dict(self.conn.execute("SELECT key, value FROM corpus_meta").fetchall())
        return rows.get("embedding_model"), int(rows.get("embedding_dim", DEFAULT_DIM))

    def use_embedder(self, model_name: str, dim: int) -> bool:
        """Make the vectors the ones ``model_name`` makes. True when every vector was dropped
        (a different model or size): each chunk is then embedded again by the next index run.

        Vectors from two models never share an index: their similarities do not compare.
        """
        current, current_dim = self.embedding_model()
        if current == model_name and current_dim == dim:
            return False
        conn = self.conn
        with db.transaction(conn):
            changed = current is not None or current_dim != dim
            if changed:
                conn.execute("DROP TABLE corpus_vec")
                conn.execute(
                    f"CREATE VIRTUAL TABLE corpus_vec USING vec0(embedding FLOAT[{int(dim)}] "
                    "distance_metric=cosine)"
                )
                # Every file must be read again: its chunks are kept, their vectors are gone. The
                # hash goes too, or the unchanged content would only be "touched", never re-read.
                conn.execute(
                    "UPDATE corpus_files SET mtime_ns = -1, sha256 = NULL WHERE status = 'indexed'"
                )
            conn.executemany(
                "INSERT INTO corpus_meta(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                [("embedding_model", model_name), ("embedding_dim", str(int(dim)))],
            )
        return changed

    def use_chunker(self, version: int) -> bool:
        """Re-read every file when the chunkers changed since the last run. True when they did.

        Stored hashes are cleared so nothing is merely "touched"; vectors stay, and a chunk
        whose text did not change reuses its own.
        """
        rows = dict(self.conn.execute("SELECT key, value FROM corpus_meta").fetchall())
        if rows.get("chunker_version") == str(version):
            return False
        conn = self.conn
        # A store with files but no version was indexed before versions were kept (the Phase 5
        # review found the owner's index so: its old readers' failures were never retried).
        stale = "chunker_version" in rows or bool(
            conn.execute("SELECT 1 FROM corpus_files LIMIT 1").fetchone()
        )
        with db.transaction(conn):
            if stale:
                conn.execute("UPDATE corpus_files SET mtime_ns = -1, sha256 = NULL")
            conn.execute(
                "INSERT INTO corpus_meta(key, value) VALUES ('chunker_version', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (str(version),),
            )
        return stale

    # ------------------------------------------------------------------ sources
    def add_source(self, path: Path, *, kind: str = "index", local_only: bool = False) -> SourceRow:
        if kind not in KINDS:
            raise CorpusError(f"a source is one of {', '.join(KINDS)}, not {kind!r}")
        path = Path(path)
        conn = self.conn
        with db.transaction(conn):
            existing = conn.execute(
                "SELECT id FROM corpus_sources WHERE path = ?", (str(path),)
            ).fetchone()
            if existing is not None:
                conn.execute(
                    "UPDATE corpus_sources SET kind = ?, local_only = ? WHERE id = ?",
                    (kind, int(local_only), existing[0]),
                )
            else:
                conn.execute(
                    "INSERT INTO corpus_sources(path, kind, local_only, added_at) "
                    "VALUES (?, ?, ?, ?)",
                    (str(path), kind, int(local_only), time.time()),
                )
        source = self.source(path)
        if source is None:  # just written in the transaction above
            raise CorpusError(f"{path} could not be recorded as a source")
        return source

    def source(self, path: Path) -> SourceRow | None:
        row = self.conn.execute(
            "SELECT * FROM corpus_sources WHERE path = ?", (str(Path(path)),)
        ).fetchone()
        return _source(row) if row else None

    def sources(self) -> list[SourceRow]:
        rows = self.conn.execute("SELECT * FROM corpus_sources ORDER BY path").fetchall()
        return [_source(row) for row in rows]

    def remove_source(self, path: Path) -> tuple[int, int]:
        """Forget a source entry. An ``index`` root takes its files and chunks with it.
        Returns (files, chunks) removed."""
        source = self.source(path)
        if source is None:
            raise CorpusError(f"{path} is not a corpus source")
        conn = self.conn
        files = chunks = 0
        with db.transaction(conn):
            if source.kind == "index":
                files, chunks = self._delete_files(
                    [
                        row[0]
                        for row in conn.execute(
                            "SELECT path FROM corpus_files WHERE source_id = ?", (source.id,)
                        )
                    ]
                )
            conn.execute("DELETE FROM corpus_sources WHERE id = ?", (source.id,))
        return files, chunks

    def set_local_only(self, prefix: Path, local_only: bool) -> int:
        """Mark every stored chunk under ``prefix`` local-only (or not). Returns chunks changed.

        Used when a flag changes after indexing, so the column is right at once: enforcement
        reads the column (context assembly), never the path.
        """
        prefix = Path(prefix)
        conn = self.conn
        inside = [
            row[0]
            for row in conn.execute("SELECT path FROM corpus_files")
            if Path(row[0]) == prefix or Path(row[0]).is_relative_to(prefix)
        ]
        changed = 0
        with db.transaction(conn):
            for path in inside:
                conn.execute(
                    "UPDATE corpus_files SET local_only = ? WHERE path = ?", (int(local_only), path)
                )
                changed += conn.execute(
                    "UPDATE corpus_chunks SET local_only = ? WHERE source_path = ?",
                    (int(local_only), path),
                ).rowcount
        return changed

    # ------------------------------------------------------------------ files
    def file(self, path: str) -> FileRow | None:
        row = self.conn.execute("SELECT * FROM corpus_files WHERE path = ?", (path,)).fetchone()
        return _file(row) if row else None

    def files(self, source_id: int | None = None) -> list[FileRow]:
        if source_id is None:
            rows = self.conn.execute("SELECT * FROM corpus_files ORDER BY path").fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM corpus_files WHERE source_id = ? ORDER BY path", (source_id,)
            ).fetchall()
        return [_file(row) for row in rows]

    def touch(self, path: str, mtime_ns: int, size: int) -> None:
        """The file's time moved but its content did not: remember the new time, nothing else."""
        with db.transaction(self.conn):
            self.conn.execute(
                "UPDATE corpus_files SET mtime_ns = ?, size = ? WHERE path = ?",
                (mtime_ns, size, path),
            )

    def record_file(
        self,
        path: str,
        *,
        source_id: int,
        file_type: str,
        mtime_ns: int,
        size: int,
        sha256: str | None,
        status: str,
        reason: str | None = None,
        chunks: Sequence[StoredChunk] = (),
        vectors: Sequence[Sequence[float]] = (),
        sensitivity: str | None = None,
        local_only: bool = False,
    ) -> None:
        """Replace everything stored for ``path`` in one transaction: its old chunks go (from
        all three tables), the new ones and their vectors come in, and the manifest row says
        what happened. A crash mid-way leaves the file as it was before."""
        if status not in STATUSES:
            raise CorpusError(f"a file's status is one of {', '.join(STATUSES)}")
        if len(chunks) != len(vectors):
            raise CorpusError(f"{len(chunks)} chunks but {len(vectors)} vectors")
        now = time.time()
        conn = self.conn
        with db.transaction(conn):
            conn.execute("DELETE FROM corpus_chunks WHERE source_path = ?", (path,))
            for chunk, vector in zip(chunks, vectors, strict=True):
                cursor = conn.execute(
                    "INSERT INTO corpus_chunks(id, source_path, source_hash, chunk_index, "
                    "chunk_type, title, text, locator, text_hash, indexed_at, sensitivity, "
                    "local_only) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        chunk.id, path, sha256 or "", chunk.chunk_index, chunk.chunk_type,
                        chunk.title, chunk.text, json.dumps(chunk.locator), chunk.text_hash,
                        now, chunk.sensitivity, int(chunk.local_only),
                    ),
                )  # fmt: skip
                conn.execute(
                    "INSERT INTO corpus_vec(rowid, embedding) VALUES (?, ?)",
                    (cursor.lastrowid, serialize_float32(list(vector))),
                )
            conn.execute(
                "INSERT INTO corpus_files(path, source_id, file_type, mtime_ns, size, sha256, "
                "status, reason, chunk_count, sensitivity, local_only, indexed_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(path) DO UPDATE SET "
                "source_id = excluded.source_id, file_type = excluded.file_type, "
                "mtime_ns = excluded.mtime_ns, size = excluded.size, sha256 = excluded.sha256, "
                "status = excluded.status, reason = excluded.reason, "
                "chunk_count = excluded.chunk_count, sensitivity = excluded.sensitivity, "
                "local_only = excluded.local_only, indexed_at = excluded.indexed_at",
                (
                    path, source_id, file_type, mtime_ns, size, sha256, status, reason,
                    len(chunks), sensitivity, int(local_only), now,
                ),
            )  # fmt: skip

    def remove_under(self, prefix: Path) -> tuple[int, int]:
        """Delete every stored file at or under ``prefix`` (it was just marked never_index)."""
        prefix = Path(prefix)
        inside = [
            row[0]
            for row in self.conn.execute("SELECT path FROM corpus_files")
            if Path(row[0]) == prefix or Path(row[0]).is_relative_to(prefix)
        ]
        return self.remove_files(inside)

    def remove_files(self, paths_: Iterable[str]) -> tuple[int, int]:
        """Delete files from the manifest and their chunks from all three tables."""
        with db.transaction(self.conn):
            return self._delete_files(list(paths_))

    def _delete_files(self, paths_: list[str]) -> tuple[int, int]:
        conn = self.conn
        files = chunks = 0
        for path in paths_:
            chunks += conn.execute(
                "DELETE FROM corpus_chunks WHERE source_path = ?", (path,)
            ).rowcount
            files += conn.execute("DELETE FROM corpus_files WHERE path = ?", (path,)).rowcount
        return files, chunks

    # ------------------------------------------------------------------ chunks
    def vectors_for(self, text_hashes: Iterable[str]) -> dict[str, list[float]]:
        """Stored vectors for these embedded-text hashes: a renamed or copied file, or an
        unchanged section of an edited one, is not embedded again."""
        found: dict[str, list[float]] = {}
        wanted = list(dict.fromkeys(text_hashes))
        for start in range(0, len(wanted), 500):
            part = wanted[start : start + 500]
            marks = ", ".join("?" for _ in part)  # placeholders only; values are bound
            rows = self.conn.execute(
                "SELECT c.text_hash, v.embedding FROM corpus_chunks c "  # noqa: S608
                f"JOIN corpus_vec v ON v.rowid = c.chunk_no WHERE c.text_hash IN ({marks})",
                part,
            ).fetchall()
            for row in rows:
                found.setdefault(row[0], _floats(row[1]))
        return found

    def chunk(self, chunk_id: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM corpus_chunks WHERE id = ?", (chunk_id,)).fetchone()
        return _chunk(row) if row else None

    def chunks_of(self, path: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM corpus_chunks WHERE source_path = ? ORDER BY chunk_index", (path,)
        ).fetchall()
        return [_chunk(row) for row in rows]

    def counts(self) -> dict[str, int]:
        """Content-free totals: what `vesper corpus status` prints."""
        conn = self.conn
        by_status = dict(
            conn.execute("SELECT status, count(*) FROM corpus_files GROUP BY status").fetchall()
        )
        return {
            "sources": conn.execute(
                "SELECT count(*) FROM corpus_sources WHERE kind = 'index'"
            ).fetchone()[0],
            "files": sum(by_status.values()),
            "indexed": by_status.get("indexed", 0),
            "skipped": by_status.get("skipped", 0),
            "failed": by_status.get("failed", 0),
            "chunks": conn.execute("SELECT count(*) FROM corpus_chunks").fetchone()[0],
            "vectors": conn.execute("SELECT count(*) FROM corpus_vec").fetchone()[0],
            "local_only_chunks": conn.execute(
                "SELECT count(*) FROM corpus_chunks WHERE local_only = 1"
            ).fetchone()[0],
            "above_normal_chunks": conn.execute(
                "SELECT count(*) FROM corpus_chunks WHERE sensitivity != 'NORMAL'"
            ).fetchone()[0],
        }

    def integrity(self) -> dict[str, int]:
        """Rows one table has and another lacks: all zero, or a deletion went wrong."""
        conn = self.conn
        return {
            "vectors_without_chunk": conn.execute(
                "SELECT count(*) FROM corpus_vec WHERE rowid NOT IN "
                "(SELECT chunk_no FROM corpus_chunks)"
            ).fetchone()[0],
            "chunks_without_vector": conn.execute(
                "SELECT count(*) FROM corpus_chunks WHERE chunk_no NOT IN "
                "(SELECT rowid FROM corpus_vec)"
            ).fetchone()[0],
            "chunks_without_file": conn.execute(
                "SELECT count(*) FROM corpus_chunks WHERE source_path NOT IN "
                "(SELECT path FROM corpus_files)"
            ).fetchone()[0],
            "fts_rows": conn.execute("SELECT count(*) FROM corpus_fts").fetchone()[0],
            "chunks": conn.execute("SELECT count(*) FROM corpus_chunks").fetchone()[0],
        }


# ------------------------------------------------------------------ helpers
def _source(row: Any) -> SourceRow:
    return SourceRow(
        id=row["id"],
        path=Path(row["path"]),
        kind=row["kind"],
        local_only=bool(row["local_only"]),
        added_at=row["added_at"],
    )


def _file(row: Any) -> FileRow:
    data = dict(row)
    data["local_only"] = bool(data["local_only"])
    return FileRow(**data)


def _chunk(row: Any) -> dict[str, Any]:
    data = dict(row)
    data["locator"] = json.loads(data["locator"]) if data.get("locator") else {}
    data["local_only"] = bool(data["local_only"])
    return data


def _floats(blob: bytes) -> list[float]:
    import numpy as np

    return np.frombuffer(blob, dtype=np.float32).tolist()
