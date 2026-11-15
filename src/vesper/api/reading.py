"""What an attached file holds, read on this machine as it arrives (2026-11-15, the page plan's
section 6: per-file reading and coverage states).

When the page hands vesper a file (``memory/uploads.py``), it is read here once by the same
readers ``file.ask`` and the corpus use, and the page is told what it found: a PDF page by page
("Reading: page 3 of 12", then how many pages have text and how many are scans), a document's
passages, a text or code file's lines, a data file's size, an image's size. Nothing is sent
anywhere and nothing is decided: the gate still asks when a request uses the file, and a file a
request does not use is never read again. The states live in memory only, by batch and name.

States: ``reading`` (with ``page`` and ``of`` for a PDF), ``read`` (``detail`` says what was
found), ``partial`` (read, but some of it holds no text: a scan), ``unreadable`` (``detail``
says why: password, no text at all, a broken file), ``kept`` (an image or a data file: read only
by the capability a request names, after the gate).
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

MAX_PAGES = 2_000  # a PDF longer than this is said to be read in part


class Readings:
    """The latest state of each file attached here, by (batch, name): memory only."""

    def __init__(self, publish: Callable[[dict[str, Any]], None]) -> None:
        self._publish = publish
        self._states: dict[tuple[str, str], dict[str, Any]] = {}
        self._lock = threading.Lock()

    def state(self, batch: str, name: str) -> dict[str, Any] | None:
        with self._lock:
            found = self._states.get((batch, name))
            return dict(found) if found else None

    def forget(self, batch: str, name: str | None = None) -> None:
        with self._lock:
            for key in [k for k in self._states if k[0] == batch and name in (None, k[1])]:
                del self._states[key]

    def _set(self, batch: str, name: str, **state: Any) -> None:
        event = {"type": "attach_state", "batch": batch, "name": name, **state}
        with self._lock:
            self._states[(batch, name)] = {k: v for k, v in event.items() if k != "type"}
        self._publish(event)

    def start(self, batch: str, name: str, path: Path, kind: str) -> threading.Thread:
        """Read ``path`` on a thread of its own; the page is told as it goes."""
        self._set(batch, name, state="reading")
        thread = threading.Thread(target=self._read, args=(batch, name, path, kind),
                                  name="attach-reading", daemon=True)  # fmt: skip
        thread.start()
        return thread

    def _read(self, batch: str, name: str, path: Path, kind: str) -> None:
        try:
            found = assess(path, kind, progress=lambda page, of: self._set(
                batch, name, state="reading", page=page, of=of))  # fmt: skip
        except Exception as error:  # noqa: BLE001 - a reader's failure is the file's state
            found = {"state": "unreadable", "detail": f"could not be read ({type(error).__name__})"}
        self._set(batch, name, **found)


def assess(path: Path, kind: str, *, progress: Callable[[int, int], None] | None = None
           ) -> dict[str, Any]:  # fmt: skip
    """What ``path`` holds, by the readers vesper answers from. Pure apart from reading it."""
    size = path.stat().st_size
    if kind == "image":
        return {"state": "kept", "detail": f"an image, {_size(size)}: read only by a request "
                "that asks about it, after you say yes"}  # fmt: skip
    if kind == "data":
        return {"state": "kept", "detail": f"a data file, {_size(size)}: inspected when a request "
                "uses it"}  # fmt: skip
    if path.suffix.lower() == ".pdf":
        return _pdf(path, progress)
    from vesper.memory.corpus import chunkers, sources

    file_type = sources.file_type(path)
    if file_type is None:
        return {"state": "kept", "detail": f"{_size(size)}: kept for the request"}
    try:
        pieces = chunkers.chunk_file(path, file_type)
    except chunkers.ChunkError as error:
        return {"state": "unreadable", "detail": str(error)}
    if not pieces:
        return {"state": "unreadable", "detail": "no text to read"}
    if file_type in ("text", "markdown") or file_type in sources.CODE_TYPES.values():
        lines = len(chunkers.read_text(path).splitlines())
        return {"state": "read", "detail": f"{lines:,} lines, every one read"}
    unit = {"pptx": "slide", "notebook": "cell"}.get(file_type, "passage")
    count = len(pieces) if unit == "passage" else len({p.where[0] for p in pieces if p.where})
    return {"state": "read", "detail": f"{count:,} {unit}{'' if count == 1 else 's'} of text read"}


def _pdf(path: Path, progress: Callable[[int, int], None] | None) -> dict[str, Any]:
    import pymupdf

    try:
        document = pymupdf.open(path)
    except Exception as error:  # noqa: BLE001 - PyMuPDF raises its own bare types on bad files
        return {"state": "unreadable", "detail": f"not a readable PDF ({type(error).__name__})"}
    with document:
        if document.needs_pass:
            return {"state": "unreadable", "detail": "password-protected: it cannot be read"}
        pages = document.page_count
        read = min(pages, MAX_PAGES)
        empty: list[int] = []
        for number in range(read):
            if progress is not None and (number == 0 or number % 5 == 4 or number == read - 1):
                progress(number + 1, pages)  # every fifth page: the page is told, not flooded
            text = document[number].get_text("text")
            if not text.strip():
                empty.append(number + 1)
    with_text = read - len(empty)
    pages_word = f"{pages} page{'s' if pages != 1 else ''}"
    if with_text == 0:
        return {"state": "unreadable", "pages": pages, "detail": f"{pages_word}, none with "
                "text: a scan (reading it needs OCR)"}  # fmt: skip
    if empty:
        listed = ", ".join(str(n) for n in empty[:6]) + ("…" if len(empty) > 6 else "")
        return {"state": "partial", "pages": pages, "detail": f"{pages_word}; {len(empty)} "
                f"without text (page {listed}): those cannot be read"}  # fmt: skip
    more = f"; the first {MAX_PAGES} read" if pages > MAX_PAGES else ""
    return {"state": "read", "pages": pages,
            "detail": f"{pages_word}, text on every page{more}"}  # fmt: skip


def _size(size: int) -> str:
    return f"{size / 1_000_000:.1f} MB" if size >= 1_000_000 else f"{max(1, size // 1000)} KB"


__all__ = ["MAX_PAGES", "Readings", "assess"]
