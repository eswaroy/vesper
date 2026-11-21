"""Browsing memory: pages the owner read, kept on this machine (2026-11-21; the owner's yes to the
extension at its fullest, documents/browser-extension.md).

**Off until ``vesper browser memory on``**, and then only pages of sites the owner allowed
(``core/browserprefs.allowed``), never a site ``browserprefs.never_kept`` names, never a page with
a password field, never a private window (the extension is not allowed into one). The extension
sends a page once the owner has read it for ``DWELL_S`` with the tab in front; ``vesper ui``'s
inbox keeps it here.

``data/browser/memory.sqlite``, encrypted with the trace store's key whenever the trace store is.
What is kept: the address, the site, the title, the page's own text (at most ``MAX_TEXT``
characters; CRITICAL values masked and secrets redacted, as the trace store keeps words) and when.
Words are found by FTS5 (BM25), never an embedding (the research radar's measured choice). Each
page kept writes one content-free trace row (``maintenance.browsing_memory``); its id is kept
with the page, so ``vesper forget`` of that row removes it. Older than ``KEEP_DAYS`` is dropped;
``vesper browser memory forget SITE|all`` removes at once.
"""

import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.memory import sqlite as db

DWELL_S = 20  # read this long, tab in front, before a page is kept (the extension's timer)
MAX_TEXT = 20_000
KEEP_DAYS = 90
MAX_PAGES = 5_000


def default_path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "browser" / "memory.sqlite"


def store_key() -> Any:
    from vesper.memory import reminders

    return reminders.store_key()


@dataclass(frozen=True, slots=True)
class Page:
    id: int
    url: str
    site: str
    title: str
    read_at: float
    sensitivity: str
    trace_id: str
    snippet: str = ""

    def as_item(self) -> dict[str, Any]:
        return {"id": self.id, "url": self.url, "site": self.site, "title": self.title,
                "read_at": self.read_at, "sensitivity": self.sensitivity,
                "snippet": self.snippet}  # fmt: skip


class BrowsingStore:
    def __init__(self, path: Path | str | None = None, *, key: Any = None) -> None:
        self.path = Path(path) if path is not None else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = db.connect(self.path, key)
        with db.transaction(self.conn):
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS pages (id INTEGER PRIMARY KEY,"
                " url TEXT NOT NULL UNIQUE, site TEXT NOT NULL, title TEXT NOT NULL,"
                " body TEXT NOT NULL,"
                " sensitivity TEXT NOT NULL, read_at REAL NOT NULL, trace_id TEXT NOT NULL)"
            )
            # Pruning by age and by count reads the oldest first (measured: 22 ms a keep at 5,000
            # pages when every keep scanned the table; 2026-11-21).
            self.conn.execute("CREATE INDEX IF NOT EXISTS pages_read_at ON pages(read_at)")
            self.conn.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS pages_fts USING fts5(title, body,"
                " content='pages', content_rowid='id')"
            )
            # One page, one row in both: the index follows every insert, update and delete.
            self.conn.execute(
                "CREATE TRIGGER IF NOT EXISTS pages_in AFTER INSERT ON pages BEGIN"
                " INSERT INTO pages_fts(rowid, title, body) VALUES (new.id, new.title, new.body);"
                " END"
            )
            self.conn.execute(
                "CREATE TRIGGER IF NOT EXISTS pages_out AFTER DELETE ON pages BEGIN"
                " INSERT INTO pages_fts(pages_fts, rowid, title, body)"
                " VALUES ('delete', old.id, old.title, old.body); END"
            )
            self.conn.execute(
                "CREATE TRIGGER IF NOT EXISTS pages_up AFTER UPDATE ON pages BEGIN"
                " INSERT INTO pages_fts(pages_fts, rowid, title, body)"
                " VALUES ('delete', old.id, old.title, old.body);"
                " INSERT INTO pages_fts(rowid, title, body) VALUES (new.id, new.title, new.body);"
                " END"
            )

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "BrowsingStore":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # ------------------------------------------------------------- keeping
    def keep(self, url: str, site: str, title: str, body: str, *, sensitivity: str,
             trace_id: str, now: float | None = None) -> tuple[int, bool]:  # fmt: skip
        """(the page's id, whether it was new). The same address read again keeps the newest."""
        moment = time.time() if now is None else now
        with db.transaction(self.conn):
            found = self.conn.execute("SELECT id FROM pages WHERE url = ?", (url,)).fetchone()
            if found is not None:
                self.conn.execute(
                    "UPDATE pages SET title=?, body=?, sensitivity=?, read_at=?, trace_id=?"
                    " WHERE id=?",
                    (title, body[:MAX_TEXT], sensitivity, moment, trace_id, found[0]),
                )
                page_id, new = int(found[0]), False
            else:
                cursor = self.conn.execute(
                    "INSERT INTO pages (url, site, title, body, sensitivity, read_at, trace_id)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (url, site, title, body[:MAX_TEXT], sensitivity, moment, trace_id),
                )
                page_id, new = int(cursor.lastrowid), True
            self._prune(moment)
        return page_id, new

    def _prune(self, now: float) -> None:
        self.conn.execute("DELETE FROM pages WHERE read_at < ?", (now - KEEP_DAYS * 86400,))
        over = self.conn.execute("SELECT count(*) FROM pages").fetchone()[0] - MAX_PAGES
        if over > 0:  # the oldest go first
            self.conn.execute(
                "DELETE FROM pages WHERE id IN (SELECT id FROM pages ORDER BY read_at LIMIT ?)",
                (over,),
            )

    # ------------------------------------------------------------- finding
    def find(self, words: Iterable[str], *, since: float | None = None,
             until: float | None = None, limit: int = 5) -> list[Page]:  # fmt: skip
        """Pages holding the words (BM25, the title weighted three times), newest first among
        equals, within the window; with no words, the newest pages in the window."""
        terms = [w for w in words if w]
        bounds = (since if since is not None else 0.0, until if until is not None else 1e12)
        if not terms:
            rows = self.conn.execute(
                "SELECT id, url, site, title, read_at, sensitivity, trace_id, '' FROM pages"
                " WHERE read_at >= ? AND read_at < ? ORDER BY read_at DESC LIMIT ?",
                (*bounds, limit),
            ).fetchall()
        else:
            match = " OR ".join('"' + t.replace('"', "") + '"' for t in terms)
            # Ranked first, the matching line made only for the pages shown (measured: 140 ms
            # for a common word over 5,000 pages when every match was given its line).
            ranked = self.conn.execute(
                "SELECT p.id, p.url, p.site, p.title, p.read_at, p.sensitivity, p.trace_id"
                " FROM pages_fts JOIN pages p ON p.id = pages_fts.rowid WHERE pages_fts MATCH ?"
                " AND p.read_at >= ? AND p.read_at < ?"
                " ORDER BY bm25(pages_fts, 3.0, 1.0), p.read_at DESC LIMIT ?",
                (match, *bounds, limit),
            ).fetchall()
            lines = {}
            for row in ranked:
                found = self.conn.execute(
                    "SELECT snippet(pages_fts, 1, '', '', ' ... ', 12) FROM pages_fts"
                    " WHERE pages_fts MATCH ? AND rowid = ?",
                    (match, row[0]),
                ).fetchone()
                lines[row[0]] = found[0] if found else ""
            rows = [(*row, lines.get(row[0], "")) for row in ranked]
        return [Page(int(r[0]), r[1], r[2], r[3], float(r[4]), r[5], r[6], r[7] or "")
                for r in rows]  # fmt: skip

    def counts(self) -> dict[str, Any]:
        total = self.conn.execute(
            "SELECT count(*), min(read_at), max(read_at) FROM pages"
        ).fetchone()
        sites = self.conn.execute(
            "SELECT site, count(*) FROM pages GROUP BY site ORDER BY count(*) DESC LIMIT 20"
        ).fetchall()
        return {"pages": int(total[0]), "oldest": total[1], "newest": total[2],
                "sites": [{"site": s, "pages": int(n)} for s, n in sites]}  # fmt: skip

    # ------------------------------------------------------------- forgetting
    def forget_site(self, site: str) -> int:
        with db.transaction(self.conn):
            cursor = self.conn.execute("DELETE FROM pages WHERE site = ? OR site LIKE ?",
                                       (site, f"%.{site}"))  # fmt: skip
        return cursor.rowcount

    def forget_all(self) -> int:
        with db.transaction(self.conn):
            cursor = self.conn.execute("DELETE FROM pages")
        return cursor.rowcount

    def forget_traces(self, trace_ids: Iterable[str]) -> int:
        ids = list(trace_ids)
        if not ids:
            return 0
        marks = ",".join("?" for _ in ids)
        with db.transaction(self.conn):
            query = f"DELETE FROM pages WHERE trace_id IN ({marks})"  # noqa: S608 - placeholders only
            cursor = self.conn.execute(query, ids)
        return cursor.rowcount


def open_if_any(*, key: Any = None) -> BrowsingStore | None:
    """The store when one exists (something was kept), else None: reading never makes one."""
    return BrowsingStore(key=key) if default_path().is_file() else None
