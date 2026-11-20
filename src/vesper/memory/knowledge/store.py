"""The knowledge library: books, papers and articles the owner chose (P2 of the knowledge plan).

``data/knowledge/knowledge.sqlite``, encrypted with the trace store's key whenever the trace store
is. Apart from the personal corpus (``memory/corpus/``): licences and passage types differ, and
keeping it apart means a question about the owner's own files cannot get worse.

- ``kb_sources``: one work, with its identity, licence class, quality and status. A source is
  searchable only when its status is ``ready``; ``quarantined`` keeps its row and its reason.
- ``kb_sections``, ``kb_chunks``, ``kb_fts`` (FTS5 over header and text), ``kb_math_fts`` (P3),
  ``kb_vectors``, ``kb_terms`` (an index from a term to passages; not a graph), ``kb_gaps``.
- ``kb_steps``: which steps of the pipeline a source has finished, so a job killed part way
  resumes without duplicates. A chunk row is written in one transaction per source.

**One trigger deletes a chunk from every table**, and a chunk's text is never edited in place.
Every row of ``kb_sources`` names the request that added it (``added_by_trace``), so forget and
purge reach it (``safety/derived.py``). A removal bumps ``generation``, which any process
holding the matrix in RAM reads before its next search.
"""

import json
import re
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.memory import sqlite as db

SCHEMA_VERSION = 1
STATUSES = ("identified", "parsed", "stored", "embedded", "ready", "quarantined")
STEPS = ("identified", "guarded", "parsed", "checked", "stored", "embedded", "probed")
LICENCE_CLASSES = ("open", "personal", "owner_copy")


def default_dir() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "knowledge"


def default_path() -> Path:
    return default_dir() / "knowledge.sqlite"


def store_key() -> Any:
    from vesper.memory import reminders

    return reminders.store_key()


_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS kb_sources(
        id INTEGER PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL,
        authors TEXT NOT NULL DEFAULT '',
        year INTEGER, edition TEXT NOT NULL DEFAULT '', identifiers TEXT NOT NULL DEFAULT '{}',
        domain TEXT NOT NULL DEFAULT '', licence TEXT NOT NULL DEFAULT '',
        licence_class TEXT NOT NULL, origin TEXT NOT NULL, sha256 TEXT NOT NULL UNIQUE,
        parser TEXT NOT NULL DEFAULT '', parse_quality TEXT NOT NULL DEFAULT '{}',
        status TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', edition_of INTEGER,
        added_by_trace TEXT NOT NULL DEFAULT '', added_at REAL NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS kb_sections(
        id INTEGER PRIMARY KEY, source_id INTEGER NOT NULL, parent_id INTEGER,
        ordinal INTEGER NOT NULL,
        heading TEXT NOT NULL, level INTEGER NOT NULL, page_from INTEGER, page_to INTEGER)""",
    """CREATE TABLE IF NOT EXISTS kb_chunks(
        chunk_no INTEGER PRIMARY KEY, source_id INTEGER NOT NULL, section_id INTEGER,
        type TEXT NOT NULL DEFAULT 'prose', text TEXT NOT NULL, header TEXT NOT NULL,
        page_from INTEGER, page_to INTEGER, locator TEXT NOT NULL DEFAULT '{}',
        tokens INTEGER NOT NULL DEFAULT 0, sensitivity TEXT NOT NULL,
        may_leave INTEGER NOT NULL DEFAULT 0, pair_of INTEGER)""",
    """CREATE VIRTUAL TABLE IF NOT EXISTS kb_fts USING fts5(header, text,
        content='kb_chunks', content_rowid='chunk_no',
        tokenize='porter unicode61 remove_diacritics 2')""",
    """CREATE VIRTUAL TABLE IF NOT EXISTS kb_math_fts USING fts5(tokens, chunk_no UNINDEXED)""",
    """CREATE TABLE IF NOT EXISTS kb_vectors(
        chunk_no INTEGER NOT NULL, model TEXT NOT NULL, dim INTEGER NOT NULL, vector BLOB NOT NULL,
        PRIMARY KEY(chunk_no, model))""",
    """CREATE TABLE IF NOT EXISTS kb_terms(
        term TEXT NOT NULL, chunk_no INTEGER NOT NULL, kind TEXT NOT NULL,
        PRIMARY KEY(term, chunk_no, kind))""",
    """CREATE TABLE IF NOT EXISTS kb_gaps(
        id INTEGER PRIMARY KEY, trace_id TEXT NOT NULL DEFAULT '', domain TEXT NOT NULL DEFAULT '',
        reason TEXT NOT NULL, asked_at REAL NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS kb_steps(
        source_id INTEGER NOT NULL, step TEXT NOT NULL, done_at REAL NOT NULL,
        PRIMARY KEY(source_id, step))""",
    """CREATE TABLE IF NOT EXISTS kb_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)""",
    """CREATE INDEX IF NOT EXISTS kb_chunks_source ON kb_chunks(source_id)""",
    """CREATE INDEX IF NOT EXISTS kb_sources_title ON kb_sources(title)""",
    """CREATE TRIGGER IF NOT EXISTS kb_chunks_added AFTER INSERT ON kb_chunks BEGIN
        INSERT INTO kb_fts(rowid, header, text) VALUES (NEW.chunk_no, NEW.header, NEW.text); END""",
    """CREATE TRIGGER IF NOT EXISTS kb_chunks_removed AFTER DELETE ON kb_chunks BEGIN
        INSERT INTO kb_fts(kb_fts, rowid, header, text)
            VALUES ('delete', OLD.chunk_no, OLD.header, OLD.text);
        DELETE FROM kb_vectors WHERE chunk_no = OLD.chunk_no;
        DELETE FROM kb_terms WHERE chunk_no = OLD.chunk_no;
        DELETE FROM kb_math_fts WHERE chunk_no = OLD.chunk_no; END""",
    # S9: the library's own test questions and each chapter's latest score
    """CREATE TABLE IF NOT EXISTS kb_tests(
        id INTEGER PRIMARY KEY, source_id INTEGER NOT NULL, chunk_no INTEGER NOT NULL,
        chapter TEXT NOT NULL, kind TEXT NOT NULL, question TEXT NOT NULL, answer TEXT NOT NULL,
        blank TEXT NOT NULL DEFAULT '', passed INTEGER, tried_at REAL)""",
    """CREATE TABLE IF NOT EXISTS kb_test_scores(
        source_id INTEGER NOT NULL, chapter TEXT NOT NULL, at REAL NOT NULL, made INTEGER NOT NULL,
        answered INTEGER NOT NULL, words INTEGER NOT NULL, broken_rate REAL NOT NULL,
        equations INTEGER NOT NULL, unparsed INTEGER NOT NULL, PRIMARY KEY(source_id, chapter))""",
    """CREATE INDEX IF NOT EXISTS kb_tests_source ON kb_tests(source_id, chapter)""",
    """CREATE TRIGGER IF NOT EXISTS kb_tests_chunk_removed AFTER DELETE ON kb_chunks BEGIN
        DELETE FROM kb_tests WHERE chunk_no = OLD.chunk_no; END""",
    """CREATE TRIGGER IF NOT EXISTS kb_tests_source_removed AFTER DELETE ON kb_sources BEGIN
        DELETE FROM kb_tests WHERE source_id = OLD.id;
        DELETE FROM kb_test_scores WHERE source_id = OLD.id; END""",
)


class KnowledgeError(ValueError):
    """Something the library will not do, in words to show."""


@dataclass(frozen=True, slots=True)
class Source:
    id: int
    kind: str
    title: str
    authors: str
    year: int | None
    identifiers: dict[str, Any]
    licence_class: str
    origin: str
    sha256: str
    parser: str
    status: str
    reason: str
    edition_of: int | None
    quality: dict[str, Any]
    added_at: float
    added_by_trace: str


def _source(row: Any) -> Source:
    return Source(row["id"], row["kind"], row["title"], row["authors"], row["year"],
                  json.loads(row["identifiers"]), row["licence_class"], row["origin"],
                  row["sha256"], row["parser"], row["status"], row["reason"], row["edition_of"],
                  json.loads(row["parse_quality"]), row["added_at"],
                  row["added_by_trace"])  # fmt: skip


def normal_title(title: str) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", title.lower()).split())


class KnowledgeStore:
    def __init__(self, path: Path | str | None = None, *, key: Any = None) -> None:
        self.path = Path(path) if path is not None else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = db.connect(self.path, key)
        self.conn.row_factory = db.Row
        for statement in _SCHEMA:
            self.conn.execute(statement)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "KnowledgeStore":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    # ---------------------------------------------------------------- sources
    def add_source(self, *, kind: str, title: str, sha256: str, origin: str,
                   licence_class: str = "owner_copy", authors: str = "",
                   year: int | None = None, identifiers: dict[str, Any] | None = None,
                   added_by_trace: str = "", edition_of: int | None = None) -> int:  # fmt: skip
        if licence_class not in LICENCE_CLASSES:
            raise KnowledgeError(f"unknown licence class {licence_class!r}")
        cursor = self.conn.execute(
            "INSERT INTO kb_sources(kind, title, authors, year, identifiers, licence_class, "
            "origin, "
            "sha256, status, edition_of, added_by_trace, added_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (kind, title, authors, year, json.dumps(identifiers or {}), licence_class, origin,
             sha256,
             "identified", edition_of, added_by_trace, time.time()),
        )  # fmt: skip
        self.conn.commit()
        return int(cursor.lastrowid)

    def source(self, source_id: int) -> Source | None:
        row = self.conn.execute("SELECT * FROM kb_sources WHERE id = ?", (source_id,)).fetchone()
        return _source(row) if row else None

    def by_hash(self, sha256: str) -> Source | None:
        row = self.conn.execute("SELECT * FROM kb_sources WHERE sha256 = ?", (sha256,)).fetchone()
        return _source(row) if row else None

    def same_title(self, title: str) -> list[Source]:
        wanted = normal_title(title)
        return [source for source in self.sources() if normal_title(source.title) == wanted]

    def sources(self, status: str | None = None) -> list[Source]:
        query = "SELECT * FROM kb_sources"
        rows = (self.conn.execute(query + " WHERE status = ? ORDER BY id", (status,))
                if status else self.conn.execute(query + " ORDER BY id"))  # fmt: skip
        return [_source(row) for row in rows.fetchall()]

    def set_status(self, source_id: int, status: str, *, reason: str = "",
                   parser: str | None = None,
                   quality: dict[str, Any] | None = None) -> None:  # fmt: skip
        if status not in STATUSES:
            raise KnowledgeError(f"unknown status {status!r}")
        sets, args = ["status = ?", "reason = ?"], [status, reason]
        if parser is not None:
            sets.append("parser = ?")
            args.append(parser)
        if quality is not None:
            sets.append("parse_quality = ?")
            args.append(json.dumps(quality))
        self.conn.execute(
            f"UPDATE kb_sources SET {', '.join(sets)} WHERE id = ?",  # noqa: S608 - fixed columns
            (*args, source_id),
        )
        self.conn.commit()

    def remove_source(self, source_id: int) -> int:
        """Removes a source from every table; returns the passages removed."""
        removed = self.conn.execute(
            "SELECT COUNT(*) FROM kb_chunks WHERE source_id = ?", (source_id,)
        ).fetchone()[0]
        with self.conn:
            self.conn.execute("DELETE FROM kb_chunks WHERE source_id = ?", (source_id,))
            self.conn.execute("DELETE FROM kb_sections WHERE source_id = ?", (source_id,))
            self.conn.execute("DELETE FROM kb_steps WHERE source_id = ?", (source_id,))
            self.conn.execute("DELETE FROM kb_sources WHERE id = ?", (source_id,))
            self._bump()
        return int(removed)

    def remove_by_traces(self, trace_ids: Sequence[str]) -> int:
        marks = ",".join("?" * len(trace_ids))
        found = self.conn.execute(
            f"SELECT id FROM kb_sources WHERE added_by_trace IN ({marks})",  # noqa: S608 - marks
            tuple(trace_ids),
        ).fetchall()
        for row in found:
            self.remove_source(int(row["id"]))
        gaps = self.conn.execute(
            f"DELETE FROM kb_gaps WHERE trace_id IN ({marks})",  # noqa: S608 - marks
            tuple(trace_ids),
        ).rowcount
        self.conn.commit()
        return len(found) + gaps

    # ---------------------------------------------------------------- pipeline bookkeeping
    def done(self, source_id: int) -> set[str]:
        rows = self.conn.execute("SELECT step FROM kb_steps WHERE source_id = ?", (source_id,))
        return {row["step"] for row in rows.fetchall()}

    def mark(self, source_id: int, step: str) -> None:
        self.conn.execute("INSERT OR REPLACE INTO kb_steps(source_id, step, done_at) "
                          "VALUES (?,?,?)",
                          (source_id, step, time.time()))  # fmt: skip
        self.conn.commit()

    # ---------------------------------------------------------------- passages
    def store_chunks(self, source_id: int, chunks: Iterable[dict[str, Any]]) -> int:
        """All of a source's passages, in one transaction: a kill leaves none or all."""
        count = 0
        chunks = list(chunks)
        numbers: list[int] = []
        with self.conn:
            self.conn.execute("DELETE FROM kb_chunks WHERE source_id = ?", (source_id,))
            for chunk in chunks:
                cursor = self.conn.execute(
                    "INSERT INTO kb_chunks(source_id, section_id, type, text, header, page_from, "
                    "page_to, locator, tokens, sensitivity, may_leave) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (source_id, chunk.get("section_id"), chunk.get("type", "prose"), chunk["text"],
                     chunk["header"], chunk.get("page_from"), chunk.get("page_to"),
                     json.dumps(chunk.get("locator", {})), chunk.get("tokens", 0),
                     chunk["sensitivity"], 1 if chunk.get("may_leave") else 0),
                )  # fmt: skip
                numbers.append(int(cursor.lastrowid))
                count += 1
            for number, chunk in zip(numbers, chunks, strict=True):
                pair = chunk.get("pair_index")
                if pair is not None:
                    self.conn.execute("UPDATE kb_chunks SET pair_of = ? WHERE chunk_no = ?",
                                      (numbers[pair], number))  # fmt: skip
                for term, kind in chunk.get("terms", ()):
                    self.conn.execute("INSERT OR IGNORE INTO kb_terms(term, chunk_no, kind) "
                                      "VALUES (?,?,?)", (term.lower(), number, kind))  # fmt: skip
                if chunk.get("math"):
                    self.conn.execute("INSERT INTO kb_math_fts(tokens, chunk_no) VALUES (?,?)",
                                      (chunk["math"], number))  # fmt: skip
        return count

    def chunks_of(self, source_id: int) -> list[Any]:
        return self.conn.execute(
            "SELECT * FROM kb_chunks WHERE source_id = ? ORDER BY chunk_no", (source_id,)
        ).fetchall()

    def chunks_without_vector(self, source_id: int, model: str) -> list[Any]:
        return self.conn.execute(
            "SELECT c.chunk_no, c.header, c.text FROM kb_chunks c "
            "LEFT JOIN kb_vectors v ON v.chunk_no = c.chunk_no AND v.model = ? "
            "WHERE c.source_id = ? AND v.chunk_no IS NULL ORDER BY c.chunk_no",
            (model, source_id),
        ).fetchall()

    def add_vectors(self, rows: Iterable[tuple[int, str, int, bytes]]) -> None:
        with self.conn:
            self.conn.executemany(
                "INSERT OR REPLACE INTO kb_vectors(chunk_no, model, dim, vector) VALUES (?,?,?,?)",
                rows,
            )
            self._bump()

    def search_words(self, query: str, k: int = 60, *, source_id: int | None = None) -> list[Any]:
        """BM25 over ready sources only: a quarantined source's words are never found."""
        terms = [t for t in re.findall(r"\w+", query) if len(t) > 1]
        if not terms:
            return []
        match = " OR ".join('"' + t.replace('"', "") + '"' for t in terms)
        extra, args = "", [match]
        if source_id is not None:
            extra = " AND c.source_id = ?"
            args.append(source_id)
        args.append(k)
        return self.conn.execute(
            "SELECT c.chunk_no, c.header, c.text, c.source_id, c.page_from, s.title, "  # noqa: S608 - fixed text
            "bm25(kb_fts, 2.0, 1.0) AS score FROM kb_fts "
            "JOIN kb_chunks c ON c.chunk_no = kb_fts.rowid "
            "JOIN kb_sources s ON s.id = c.source_id "
            f"WHERE kb_fts MATCH ? AND s.status = 'ready'{extra} "
            "ORDER BY score LIMIT ?",
            tuple(args),
        ).fetchall()

    # ---------------------------------------------------------------- views
    def counts(self) -> dict[str, int]:
        one = self.conn.execute
        return {
            "sources": one("SELECT COUNT(*) FROM kb_sources").fetchone()[0],
            "ready": one("SELECT COUNT(*) FROM kb_sources WHERE status = 'ready'").fetchone()[0],
            "quarantined": one(
                "SELECT COUNT(*) FROM kb_sources WHERE status = 'quarantined'"
            ).fetchone()[0],
            "passages": one("SELECT COUNT(*) FROM kb_chunks").fetchone()[0],
            "vectors": one("SELECT COUNT(*) FROM kb_vectors").fetchone()[0],
        }

    def add_gap(self, reason: str, trace_id: str = "", domain: str = "") -> None:
        self.conn.execute("INSERT INTO kb_gaps(trace_id, domain, reason, asked_at) "
                          "VALUES (?,?,?,?)",
                          (trace_id, domain, reason, time.time()))  # fmt: skip
        self.conn.commit()

    def gaps(self, limit: int = 200) -> list[Any]:
        return self.conn.execute(
            "SELECT * FROM kb_gaps ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()

    def _bump(self) -> None:
        self.conn.execute(
            "INSERT INTO kb_meta(key, value) VALUES ('generation', '1') ON CONFLICT(key) DO "
            "UPDATE SET value = CAST(CAST(value AS INTEGER) + 1 AS TEXT)"
        )

    def generation(self) -> int:
        row = self.conn.execute("SELECT value FROM kb_meta WHERE key = 'generation'").fetchone()
        return int(row["value"]) if row else 0

    def all_vectors(self, model: str) -> list[Any]:
        return self.conn.execute(
            "SELECT v.chunk_no, v.vector, v.dim FROM kb_vectors v "
            "JOIN kb_chunks c ON c.chunk_no = v.chunk_no "
            "JOIN kb_sources s ON s.id = c.source_id WHERE v.model = ? AND s.status = 'ready' "
            "ORDER BY v.chunk_no", (model,)
        ).fetchall()  # fmt: skip
