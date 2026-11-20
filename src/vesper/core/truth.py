"""Truth maintenance (signature capability S8): when something vesper told you stops being true,
it says so.

**What an answer stood on is recorded when it is given.** A grounded answer keeps, in its own
trace row (``plan_json.corpus.cited``), each passage of the owner's files it cited: the chunk,
its file, its heading and a SHA-256 of its text. A library answer keeps each passage it showed
(``plan_json.knowledge.cited``). No store of its own: the index from a source to the answers that
used it is a stated query over the trace store, so forget and purge reach it with the trace.

**The check is a rule, never a model.** For each answer within the owner's window (30 days,
``vesper truth window N``) not rated bad:

- a cited passage still holds when its file (or its book) still has a passage with the same
  text, wherever it now sits: a file edited elsewhere, or re-indexed, changes nothing;
- it **changed** when its file is still indexed but no passage there has that text (what the
  passage under the same heading says now is shown, never said aloud);
- it was **removed** when its file is gone from the disk, or its book from the library;
- a file the owner took out of the index but which is still on the disk is not flagged (that
  was the owner's choice, not a change in the file).

Answers given before S8 recorded chunk ids only. A chunk's id changes whenever anything in its
file changes, so such answers cannot be checked passage by passage, and are left alone rather
than flagged for every edit.

**Saying it**: ``vesper truth`` and the page list what no longer holds; a notice (kind
``answer.stale``) goes through the one attention policy (W08) only when the owner switches its
source on (``vesper triggers enable attention.truth``), and says no word of the file: only that
an answer from a date drew on a passage that has changed, and the command to see it.
"""

import hashlib
import json
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DAY = 86_400
WINDOW_DAYS = 30
MAX_WINDOW_DAYS = 365
KIND = "answer.stale"
_CITE = re.compile(r"\[(\d{1,3})\]")


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ recorded with an answer
def cite_corpus(found: Any) -> list[dict[str, str]]:
    """The passages a grounded answer cites (each ``[n]`` naming an excerpt it was given)."""
    numbers = sorted({int(n) for n in _CITE.findall(found.text or "")})
    cited = []
    for number in numbers:
        if 1 <= number <= len(found.sources):
            hit = found.sources[number - 1]
            cited.append({"chunk": hit.chunk_id, "path": hit.source_path, "title": hit.title,
                          "hash": _hash(hit.text)})  # fmt: skip
    return cited


def cite_library(shown: Sequence[Any], found: Sequence[Any]) -> list[dict[str, Any]]:
    """The library passages an answer showed, fingerprinted by their stored text (``found``: the
    passages as retrieved; ``shown`` may be cut to the budget)."""
    whole = {p.chunk_no: p for p in found}
    cited = []
    for passage in shown:
        original = whole.get(passage.chunk_no, passage)
        cited.append({"chunk": passage.chunk_no, "source": passage.source_id,
                      "title": passage.header, "hash": _hash(original.text)})  # fmt: skip
    return cited


# ------------------------------------------------------------------ the owner's window
def _settings() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "truth" / "settings.json"


def window_days() -> int:
    try:
        days = int(json.loads(_settings().read_text(encoding="utf-8")).get("window_days"))
    except (OSError, ValueError, TypeError):
        return WINDOW_DAYS
    return days if 1 <= days <= MAX_WINDOW_DAYS else WINDOW_DAYS


def set_window_days(days: int) -> None:
    if not 1 <= days <= MAX_WINDOW_DAYS:
        raise ValueError(f"the window is 1 to {MAX_WINDOW_DAYS} days")
    path = _settings()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"window_days": days}), encoding="utf-8")


# ------------------------------------------------------------------ the check
@dataclass(frozen=True, slots=True)
class Finding:
    trace_id: str
    ts: float
    question: str
    store: str  # corpus | library
    title: str  # the passage's place: "file > heading", or the book's header
    path: str  # the file, for the corpus; empty for the library
    state: str  # changed | removed
    now_text: str = ""  # what the passage under the same heading says now, when there is one

    def as_dict(self) -> dict[str, Any]:
        return {"trace_id": self.trace_id, "ts": self.ts, "question": self.question,
                "store": self.store, "title": self.title, "path": self.path,
                "state": self.state, "now_text": self.now_text,
                "said": said(self)}  # fmt: skip


def _answers(conn: Any, since: float) -> list[Any]:
    return conn.execute(
        "SELECT id, ts, raw_text, plan_json FROM traces WHERE parent_id IS NULL "
        "AND is_bootstrap = 0 AND is_shadow = 0 AND ts >= ? AND plan_json LIKE '%\"cited\"%' "
        "AND (explicit_feedback IS NULL OR explicit_feedback >= 0) ORDER BY ts DESC",
        (since,),
    ).fetchall()


def _corpus_state(corpus: Any, cited: dict[str, Any], cache: dict[str, list]) -> tuple[str, str]:
    """('', '') when the passage still holds; else (state, what that heading says now)."""
    path = cited.get("path") or ""
    if path not in cache:
        cache[path] = corpus.chunks_of(path)
    current = cache[path]
    if any(_hash(chunk["text"]) == cited["hash"] for chunk in current):
        return "", ""
    if not current:
        return ("removed", "") if not Path(path).exists() else ("", "")
    same = next((c["text"] for c in current if c["title"] == cited.get("title")), "")
    return "changed", same


def _library_state(library: Any, cited: dict[str, Any], cache: dict[int, list]) -> tuple[str, str]:
    source = cited.get("source")
    if source not in cache:
        cache[source] = list(library.chunks_of(source)) if library.source(source) else []
    current = cache[source]
    if any(_hash(row["text"]) == cited["hash"] for row in current):
        return "", ""
    if not current:
        return "removed", ""
    same = next((row["text"] for row in current if row["header"] == cited.get("title")), "")
    return "changed", same


def check(
    conn: Any, *, corpus: Any = None, library: Any = None, window_days: int | None = None,
    now: float | None = None,
) -> list[Finding]:  # fmt: skip
    """Every passage an answer in the window stood on that no longer holds, newest first."""
    now = now if now is not None else time.time()
    days = window_days or WINDOW_DAYS
    found: list[Finding] = []
    corpus_cache: dict[str, list] = {}
    library_cache: dict[int, list] = {}
    for row in _answers(conn, now - days * DAY):
        try:
            plan = json.loads(row["plan_json"] or "{}")
        except ValueError:
            continue
        for store_name, reader, cache in (("corpus", corpus, corpus_cache),
                                          ("library", library, library_cache)):  # fmt: skip
            if reader is None:
                continue
            for cited in (plan.get(store_name if store_name == "corpus" else "knowledge") or {}
                          ).get("cited") or []:  # fmt: skip
                state, now_text = (_corpus_state if store_name == "corpus" else _library_state)(
                    reader, cited, cache
                )
                if state:
                    found.append(Finding(row["id"], row["ts"], row["raw_text"] or "", store_name,
                                         cited.get("title", ""), cited.get("path", ""), state,
                                         now_text))  # fmt: skip
    return found


# ------------------------------------------------------------------ saying it
def said(finding: Finding) -> str:
    """One line for the terminal and the page: when, where, what happened; never the words."""
    when = time.strftime("%d %b", time.localtime(finding.ts))
    where = finding.title or Path(finding.path).name
    if finding.store == "corpus" and finding.path and Path(finding.path).name not in where:
        where = f"{Path(finding.path).name} > {where}"
    if finding.state == "changed":
        what = "has changed since"
    else:
        what = "is gone" if finding.store == "corpus" else "is no longer in your library"
    return f"An answer from {when} drew on {where}, which {what}."


def notice(finding: Finding, *, now: float) -> Any:
    """The attention notice: no word of the file, only a date and the command."""
    from vesper.core.attention import Notice

    when = time.strftime("%d %b", time.localtime(finding.ts))
    key = f"truth:{finding.trace_id}:{finding.store}:{finding.title}:{finding.state}"
    body = (f"An answer I gave on {when} drew on a passage that "
            f"{'has changed since' if finding.state == 'changed' else 'is gone'}. "
            "Type `vesper truth` to see it.")  # fmt: skip
    return Notice(key, KIND, now, now + DAY, finding.trace_id, {},
                  display={"title": "An earlier answer may no longer hold", "body": body,
                           "spoken": "An earlier answer may no longer hold."})  # fmt: skip


# ------------------------------------------------------------------ the stores, as they are
def open_all() -> tuple[Any, Any, Any]:
    """(trace connection, corpus or None, library or None), read-only where it can be; the
    caller closes each. Nothing is created that was not there."""
    from vesper.memory import sqlite as db
    from vesper.memory.traces import default_db_path

    traces = default_db_path()
    if not traces.is_file():
        return None, None, None
    key = db.stored_key() if db.is_encrypted(traces) else None
    conn = db.connect(traces, key, read_only=True)
    corpus = library = None
    try:
        from vesper.memory.corpus.store import default_path as corpus_path

        if corpus_path().is_file():
            from vesper.cli.corpus import open_store

            corpus = open_store()
    except Exception:  # noqa: BLE001 - an unreadable corpus is left out, never guessed
        corpus = None
    try:
        from vesper.memory.knowledge import store as knowledge

        if knowledge.default_path().is_file():
            library = knowledge.KnowledgeStore(key=knowledge.store_key())
    except Exception:  # noqa: BLE001 - as above
        library = None
    return conn, corpus, library


def check_now() -> list[Finding]:
    """The check against this machine's own stores, as the command, the page and the night
    shift run it."""
    conn, corpus, library = open_all()
    if conn is None:
        return []
    try:
        return check(conn, corpus=corpus, library=library, window_days=window_days())
    finally:
        conn.close()
        for opened in (corpus, library):
            if opened is not None:
                opened.close()
