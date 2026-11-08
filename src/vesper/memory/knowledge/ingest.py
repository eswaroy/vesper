"""Taking a file into the library, every step recorded so a killed job resumes (P2).

identify -> guard -> parse -> check quality -> chunk, classify, mask -> store (searchable by words)
-> embed (searchable by meaning as vectors arrive) -> probe -> a report: the knowledge card.

The corpus's rules are reused (``sources.check_source``, ``walk``, credential-named files, masking
CRITICAL at storage, sensitivity per passage). A file that looks broken is **quarantined**: its row
says why, nothing of it is searchable, and the owner decides. P3 adds a maths-aware parser ladder;
here a PDF is read by its text layer and a TeX file by its sections.

Library text is data. Nothing here reads a passage as an instruction or fetches a link in one.
"""

import hashlib
import json
import random
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from vesper.memory.corpus import chunkers, sources
from vesper.memory.knowledge.store import KnowledgeStore, normal_title

MAX_FILE_BYTES = 300 * 1024 * 1024
BATCH = 32
ASK_ABOVE_FILES = 20
ASK_ABOVE_BYTES = 1024**3
MIN_TEXT_PAGE_SHARE = 0.5
MIN_WORD_RATE = 0.6
MAX_DAMAGE_RATE = 0.01
EXTRA_SUPPORTED = {".tex": "tex"}
PROBES = 5


class Stopped(Exception):
    """A test's way to kill the pipeline after a named step; a real kill leaves the same state."""


@dataclass(slots=True)
class Card:
    status: str  # ready, quarantined, refused, duplicate, words_only
    title: str = ""
    source_id: int | None = None
    kind: str = ""
    authors: str = ""
    year: int | None = None
    pages: int = 0
    passages: int = 0
    by_type: dict[str, int] = field(default_factory=dict)
    equations: int = 0
    tables: int = 0
    quality: dict[str, Any] = field(default_factory=dict)
    licence_class: str = ""
    skipped: list[str] = field(default_factory=list)
    meaning_ready: bool = False
    reason: str = ""
    probes: dict[str, int] = field(default_factory=dict)
    edition_of: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    def said(self) -> str:
        if self.status == "duplicate":
            return f"{self.title} is already in the library."
        if self.status == "refused":
            return f"I did not take that in: {self.reason}."
        if self.status == "quarantined":
            return f"{self.title or 'That file'} is held back and not searchable: {self.reason}."
        meaning = (
            "meaning search is ready" if self.meaning_ready else "meaning search is still building"
        )
        edition = " (kept as another edition)" if self.edition_of else ""
        return f"Added {self.title}{edition}: {self.passages} passages, {meaning}."


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def file_kind(path: Path) -> str | None:
    return EXTRA_SUPPORTED.get(path.suffix.lower()) or sources.file_type(path)


_TEX_SECTION = re.compile(r"\\(?:section|chapter|subsection)\*?\{([^}]*)\}")
_TEX_TITLE = re.compile(r"\\title\{([^}]*)\}")
_TEX_AUTHOR = re.compile(r"\\author\{([^}]*)\}")
_TEX_MATH = re.compile(r"\$[^$]+\$|\\begin\{(?:equation|align)\*?\}")
_MD_TITLE = re.compile(r"^#\s+(.+?)\s*$", re.MULTILINE)


def _tex_pieces(path: Path) -> Iterator[chunkers.Piece]:
    text = chunkers.read_text(path)
    marks = list(_TEX_SECTION.finditer(text))
    if not marks:
        for part in chunkers.pack([p for p in re.split(r"\n\s*\n", text) if p.strip()]):
            yield chunkers.Piece((), part, "tex", {})
        return
    for index, mark in enumerate(marks):
        end = marks[index + 1].start() if index + 1 < len(marks) else len(text)
        body = text[mark.end() : end]
        for part in chunkers.pack([p for p in re.split(r"\n\s*\n", body) if p.strip()]):
            yield chunkers.Piece((mark.group(1),), part, "tex", {"section": mark.group(1)})


def _read(path: Path, kind: str) -> list[chunkers.Piece]:
    return list(_tex_pieces(path)) if kind == "tex" else chunkers.chunk_file(path, kind)


def _identify(path: Path, kind: str, pieces: Iterable[chunkers.Piece]) -> dict[str, Any]:
    """Title and the rest, from the file's own metadata or its first words; never a guess."""
    title, authors = "", ""
    if kind == "pdf":
        import pymupdf

        with pymupdf.open(path) as document:
            meta = document.metadata or {}
            title, authors = (meta.get("title") or "").strip(), (meta.get("author") or "").strip()
    elif kind == "tex":
        text = chunkers.read_text(path)
        found = _TEX_TITLE.search(text)
        author = _TEX_AUTHOR.search(text)
        title = found.group(1).strip() if found else ""
        authors = author.group(1).strip() if author else ""
    elif kind == "markdown":
        found = _MD_TITLE.search(chunkers.read_text(path))
        title = found.group(1).strip() if found else ""
    placeholder = normal_title(title) in ("", "untitled", "microsoft word", "unknown")
    if placeholder:
        title = path.stem.replace("_", " ").replace("-", " ").strip()
    return {"title": title, "authors": authors}


def _quality(path: Path, kind: str, pieces: list[chunkers.Piece]) -> dict[str, Any]:
    """Share of pages with text, the rate of real words, damaged glyphs, the heading count."""
    words = re.findall(r"\S+", " ".join(p.text for p in pieces))
    plain = sum(bool(re.fullmatch(r"[^\W\d_]{2,}|\d+", w.strip(".,;:()[]\"'"))) for w in words)
    joined = "".join(p.text for p in pieces)
    damage = sum(ch == "�" or 0xE000 <= ord(ch) <= 0xF8FF for ch in joined)
    result = {
        "words": len(words),
        "word_rate": round(plain / len(words), 3) if words else 0.0,
        "damage_rate": round(damage / max(1, len(joined)), 4),
        "headings": len({p.where for p in pieces if p.where}),
        "equations": len(_TEX_MATH.findall(joined)) if kind == "tex" else 0,
    }
    if kind == "pdf":
        import pymupdf

        with pymupdf.open(path) as document:
            pages = max(1, document.page_count)
        with_text = len({p.locator.get("page") for p in pieces})
        result["pages"] = pages
        result["text_page_share"] = round(with_text / pages, 3)
    return result


def _quarantine_reason(quality: dict[str, Any], kind: str) -> str:
    if kind == "pdf" and quality.get("text_page_share", 1.0) < MIN_TEXT_PAGE_SHARE:
        return (f"only {quality['text_page_share']:.0%} of its pages have text (a scan, probably): "
                "it needs OCR")  # fmt: skip
    if quality["word_rate"] < MIN_WORD_RATE:
        return f"its text does not read as words ({quality['word_rate']:.0%} are): a damaged parse"
    if quality["damage_rate"] > MAX_DAMAGE_RATE:
        return f"too many damaged characters ({quality['damage_rate']:.1%})"
    return ""


def _chunk_rows(
    pieces: list[chunkers.Piece], title: str, gate: Any, licence_class: str
) -> list[dict[str, Any]]:
    """Classified, masked and redacted before anything is stored (the trace store's rule)."""
    redactor = gate.redactor
    rows = []
    for piece in pieces:
        found = gate.classify(piece.text)
        text = redactor.redact(found.mask_critical(piece.text))
        header = redactor.redact(chunkers.SEPARATOR.join((title, *piece.where)))
        level = str(found.level)
        page = piece.locator.get("page")
        rows.append({
            "text": text, "header": header, "type": "prose", "page_from": page, "page_to": page,
            "locator": dict(piece.locator), "tokens": int(len(text.split()) * 1.3),
            "sensitivity": level, "may_leave": licence_class == "open" and level == "NORMAL",
        })  # fmt: skip
    return rows


def _embed(store: KnowledgeStore, source_id: int, embedder: Any) -> int:
    pending = store.chunks_without_vector(source_id, embedder.model_name)
    made = 0
    for start in range(0, len(pending), BATCH):
        batch = pending[start : start + BATCH]
        vectors = embedder.embed([f"{row['header']}\n{row['text']}" for row in batch])
        rows = []
        for row, vector in zip(batch, vectors, strict=True):
            array = np.asarray(vector, dtype=np.float32)
            array = array / (np.linalg.norm(array) or 1.0)
            rows.append((row["chunk_no"], embedder.model_name, int(array.size), array.tobytes()))
        store.add_vectors(rows)
        made += len(rows)
    return made


def _probe(store: KnowledgeStore, source_id: int, title: str) -> dict[str, int]:
    """Can sampled passages be found again by their own words, and is the title found?"""
    chunks = store.chunks_of(source_id)
    choice = random.Random(source_id)  # noqa: S311 - a sample, not security
    picks = choice.sample(list(chunks), min(PROBES, len(chunks)))
    found = 0
    for row in picks:
        words = sorted(set(re.findall(r"[^\W\d_]{5,}", row["text"])), key=len, reverse=True)[:5]
        hits = store.search_words(" ".join(words), 20, source_id=source_id) if words else []
        found += any(hit["chunk_no"] == row["chunk_no"] for hit in hits)
    title_hits = store.search_words(title, 5, source_id=source_id)
    return {"sampled": len(picks), "found": found, "title_found": int(bool(title_hits))}


def ingest_file(
    store: KnowledgeStore, path: Path, *, gate: Any, embedder: Any = None,
    licence_class: str = "owner_copy", trace_id: str = "", kind: str | None = None,
    stop_after: str | None = None,
) -> Card:  # fmt: skip
    """One file through every step. ``stop_after`` is a test's kill: a real one leaves the same."""

    def stop(step: str) -> None:
        if step == stop_after:
            raise Stopped(step)

    path = Path(path)
    # guard, by name and place, before reading a byte of it
    if sources.credential_like(path.name):
        return Card("refused", title=path.name, reason="its name says it holds credentials")
    try:
        sources.check_source(path, kind="add")
    except sources.SourceError as error:
        return Card("refused", title=path.name, reason=str(error))
    file_type = file_kind(path)
    if file_type is None:
        return Card(
            "refused",
            title=path.name,
            reason=f"I can't read {path.suffix or 'that kind of'} files yet",
        )
    if path.stat().st_size > MAX_FILE_BYTES:
        return Card("refused", title=path.name, reason="it is over the 300 MB limit")
    digest = sha256_of(path)
    existing = store.by_hash(digest)
    if existing is not None and existing.status == "ready":
        return _duplicate(existing)
    return _run(
        store,
        path,
        file_type,
        digest,
        existing,
        gate,
        embedder,
        licence_class,
        trace_id,
        kind,
        stop,
    )


def _duplicate(existing: Any) -> Card:
    return Card(
        "duplicate",
        title=existing.title,
        source_id=existing.id,
        licence_class=existing.licence_class,
    )


def _run(
    store: KnowledgeStore, path: Path, file_type: str, digest: str, existing: Any, gate: Any,
    embedder: Any, licence_class: str, trace_id: str, kind: str | None, stop: Callable[[str], None],
) -> Card:  # fmt: skip
    try:
        pieces = _read(path, file_type)
    except chunkers.ChunkError as error:
        return _quarantined(
            store, existing, path, digest, str(error), kind, file_type, licence_class, trace_id
        )
    identity = _identify(path, file_type, pieces)
    if existing is None:
        earlier = store.same_title(identity["title"])
        source_id = store.add_source(
            kind=kind or file_type, title=identity["title"], sha256=digest, origin=str(path),
            licence_class=licence_class, authors=identity["authors"],
            added_by_trace=trace_id, edition_of=earlier[0].id if earlier else None,
        )  # fmt: skip
    else:
        source_id = existing.id
    store.mark(source_id, "identified")
    store.mark(source_id, "guarded")
    stop("identified")
    store.set_status(
        source_id, "parsed", parser="pymupdf-text" if file_type == "pdf" else file_type
    )
    store.mark(source_id, "parsed")
    stop("parsed")
    source = store.source(source_id)
    quality = _quality(path, file_type, pieces)
    reason = _quarantine_reason(quality, file_type)
    store.mark(source_id, "checked")
    if reason:
        store.set_status(source_id, "quarantined", reason=reason, quality=quality)
        return Card("quarantined", title=source.title, source_id=source_id, kind=source.kind,
                    quality=quality, reason=reason, licence_class=source.licence_class)  # fmt: skip
    if "stored" not in store.done(source_id):
        rows = _chunk_rows(pieces, source.title, gate, source.licence_class)
        store.store_chunks(source_id, rows)
        store.mark(source_id, "stored")
    store.set_status(source_id, "stored", quality=quality)
    stop("stored")
    meaning_ready = False
    if embedder is not None:
        _embed(store, source_id, embedder)
        store.mark(source_id, "embedded")
        meaning_ready = True
    stop("embedded")
    probes = _probe(store, source_id, source.title)
    store.mark(source_id, "probed")
    store.set_status(source_id, "ready", quality=quality)
    return _card(store, source_id, quality, probes, meaning_ready)


def _quarantined(
    store, existing, path, digest, reason, kind, file_type, licence_class, trace_id
) -> Card:
    if existing is None:
        source_id = store.add_source(kind=kind or file_type, title=path.stem, sha256=digest,
                                     origin=str(path), licence_class=licence_class,
                                     added_by_trace=trace_id)  # fmt: skip
    else:
        source_id = existing.id
    store.set_status(source_id, "quarantined", reason=reason)
    source = store.source(source_id)
    return Card(
        "quarantined", title=source.title, source_id=source_id, kind=source.kind, reason=reason
    )


def _card(
    store: KnowledgeStore,
    source_id: int,
    quality: dict[str, Any],
    probes: dict[str, int],
    meaning: bool,
) -> Card:
    source = store.source(source_id)
    chunks = store.chunks_of(source_id)
    by_type: dict[str, int] = {}
    for row in chunks:
        by_type[row["type"]] = by_type.get(row["type"], 0) + 1
    return Card(
        "ready", title=source.title, source_id=source_id, kind=source.kind, authors=source.authors,
        year=source.year, pages=int(quality.get("pages", 0)), passages=len(chunks), by_type=by_type,
        equations=int(quality.get("equations", 0)), quality=quality,
        licence_class=source.licence_class, meaning_ready=meaning, probes=probes,
        edition_of=source.edition_of,
    )  # fmt: skip


@dataclass(frozen=True, slots=True)
class Folder:
    files: tuple[Path, ...]
    bytes: int
    skipped: tuple[str, ...]


def read_folder(root: Path) -> Folder:
    """What a folder holds, by the corpus's walker: credentials, hidden and ignored files never."""
    sources.check_source(root)
    files, total, skipped = [], 0, []
    for entry in sources.walk(root):
        if isinstance(entry, sources.Skipped):
            skipped.append(f"{entry.path.name}: {entry.reason}")
            continue
        files.append(entry.path)
        total += entry.size
    return Folder(tuple(files), total, tuple(skipped))


def too_big_to_start(found: Folder) -> bool:
    return len(found.files) > ASK_ABOVE_FILES or found.bytes > ASK_ABOVE_BYTES


def ingest_folder(
    store: KnowledgeStore, root: Path, *, gate: Any, embedder: Any = None, **options: Any
) -> list[Card]:
    return [
        ingest_file(store, path, gate=gate, embedder=embedder, **options)
        for path in read_folder(root).files
    ]


def quality_report(card: Card) -> str:
    return json.dumps(card.quality, sort_keys=True)
