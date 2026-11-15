"""Files the page was handed (2026-11-15, documents/ui-next-level-plan.md, section 3).

A browser gives a page a file's bytes, never its path, so a file dropped in the box is posted
to 127.0.0.1 and kept here, under ``data/uploads/<batch>/<name>``: one batch for the files of
one request, so their bare names read in that folder are the files meant.

What is kept is a **copy**. A capability reads it; none changes the original, and the file
actions refuse it as they refuse everything in vesper's own folder, so "rename this" of a
dropped file is refused and said, never done to the copy.

Rules, each tested:

- a name is a file name only (no folder, nothing Windows reads as more), and never a device's;
- only kinds vesper has a reader for, and the bytes must be what the name says (a PDF begins
  ``%PDF``, an Office file is a zip, an image is told by its bytes); a Windows program is refused
  whatever it is called;
- at most ``MAX_BYTES`` a file, ``MAX_FILES`` a batch;
- never over a file: a second ``notes.md`` in a batch is ``notes (2).md``;
- a batch names its requests' trace ids (``requests.json``: ids only), which is how ``vesper
  forget`` and ``purge`` find and remove it (``safety/derived.py``); ``purge`` also prunes
  batches with the run folders, 90 days on (``safety/retention.py``).
"""

import json
import re
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MAX_BYTES = 25_000_000
MAX_FILES = 10
LINKS = "requests.json"
_BATCH = re.compile(r"[0-9a-f]{16}")
_NAME = re.compile(r"[^\w .()\-]+", re.UNICODE)
_DEVICES = frozenset(
    {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)),
     *(f"lpt{i}" for i in range(1, 10))}
)  # fmt: skip
_IMAGES = frozenset({".png", ".jpg", ".jpeg", ".webp"})
_ZIPPED = frozenset({".docx", ".xlsx", ".pptx"})
_DATA = frozenset({".csv", ".tsv", ".json", ".jsonl", ".parquet"})


class UploadRefused(ValueError):
    """The file is not kept. The message says why, in words for the page."""


@dataclass(frozen=True, slots=True)
class Kept:
    batch: str
    name: str
    size: int
    kind: str  # "image", "document", "data" or "code": how the page labels its chip

    def as_item(self) -> dict[str, Any]:
        return {"batch": self.batch, "name": self.name, "size": self.size, "kind": self.kind}


def default_dir() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "uploads"


def new_batch() -> str:
    return secrets.token_hex(8)


def batch_dir(batch: str, root: Path | None = None) -> Path:
    if not _BATCH.fullmatch(batch or ""):
        raise UploadRefused("that is not a batch of files this page was handed")
    return (root or default_dir()) / batch


def safe_name(name: str) -> str:
    """A file name only; "" when nothing usable is left."""
    plain = _NAME.sub("_", Path(str(name).replace("\\", "/")).name).strip(" .")[:120]
    if not plain or plain.split(".")[0].strip().lower() in _DEVICES:
        return ""
    return plain


def kind_of(name: str, data: bytes) -> str:
    """How the file is labelled, or UploadRefused when vesper has no reader for it or its bytes
    are not what its name says."""
    from vesper.capabilities.models.images import media_type
    from vesper.memory.corpus import sources

    suffix = Path(name).suffix.lower()
    if data[:2] == b"MZ":
        raise UploadRefused(
            f"{name} is a Windows program: vesper takes files to read, never to run"
        )
    if suffix in _IMAGES:
        if media_type(data) is None:
            raise UploadRefused(f"{name} is not a PNG, JPEG or WebP image by its bytes")
        return "image"
    if suffix == ".pdf":
        if not data.startswith(b"%PDF"):
            raise UploadRefused(f"{name} is not a PDF by its bytes")
        return "document"
    if suffix in _ZIPPED:
        if not data.startswith(b"PK"):
            raise UploadRefused(f"{name} is not a Word, Excel or PowerPoint file by its bytes")
        return "data" if suffix == ".xlsx" else "document"
    if suffix in _DATA:
        return "data"
    kind = sources.SUPPORTED.get(suffix)
    if kind is None:
        raise UploadRefused(
            f"{name} is not a kind of file vesper reads (documents, spreadsheets, slides, "
            "images, data files, notebooks, code and text)"
        )
    return "document" if suffix in sources.DOCUMENT_TYPES else "code"


def add(batch: str, name: str, data: bytes, *, root: Path | None = None) -> Kept:
    """Keep one file of a batch. Never over a file; UploadRefused says why it was not kept."""
    folder = batch_dir(batch, root)
    plain = safe_name(name)
    if not plain:
        raise UploadRefused("that file has no name vesper can keep it under")
    if not data:
        raise UploadRefused(f"{plain} is empty")
    if len(data) > MAX_BYTES:
        raise UploadRefused(f"{plain} is over {MAX_BYTES // 1_000_000} MB")
    kind = kind_of(plain, data)
    folder.mkdir(parents=True, exist_ok=True)
    if len(names(batch, root=root)) >= MAX_FILES:
        raise UploadRefused(f"one request takes at most {MAX_FILES} files")
    stem, suffix = Path(plain).stem, Path(plain).suffix
    for number in range(1, MAX_FILES + 2):
        candidate = plain if number == 1 else f"{stem} ({number}){suffix}"
        try:
            with (folder / candidate).open("xb") as handle:  # exclusive: never over a file
                handle.write(data)
        except FileExistsError:
            continue
        return Kept(batch, candidate, len(data), kind)
    raise UploadRefused(f"{plain} is already there too many times")


def names(batch: str, *, root: Path | None = None) -> list[str]:
    """The files of a batch, in name order: deterministic (two files written in the same instant
    share a modification time, found by the suite), and a request names its own order anyway."""
    folder = batch_dir(batch, root)
    if not folder.is_dir():
        return []
    return sorted(p.name for p in folder.iterdir() if p.is_file() and p.name != LINKS)


def paths(batch: str, wanted: list[str], *, root: Path | None = None) -> list[Path]:
    """The kept files a request names, in its order. UploadRefused for one that is not kept
    (a name is only ever looked for inside its batch: no folder in it is followed)."""
    folder = batch_dir(batch, root)
    kept = set(names(batch, root=root))
    found = []
    for name in wanted:
        if not isinstance(name, str) or name not in kept:
            raise UploadRefused(f"{name!s:.80} is not a file this page was handed")
        found.append(folder / name)
    return found


def remove(batch: str, name: str, *, root: Path | None = None, trash: Any = None) -> bool:
    """Take one kept file back out (the page's chip was closed)."""
    found = paths(batch, [name], root=root)
    (trash or _trash)(str(found[0]))
    return True


def link(batch: str, trace_id: str, *, root: Path | None = None) -> None:
    """Record that a request used this batch: ids only, read by forget and purge."""
    folder = batch_dir(batch, root)
    if not folder.is_dir() or not trace_id:
        return
    ids = _linked(folder)
    if trace_id not in ids:
        ids.append(trace_id)
        staged = folder / (LINKS + ".tmp")
        staged.write_text(json.dumps({"requests": ids}), encoding="utf-8", newline="\n")
        staged.replace(folder / LINKS)


def _linked(folder: Path) -> list[str]:
    try:
        data = json.loads((folder / LINKS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    found = data.get("requests") if isinstance(data, dict) else None
    return [str(i) for i in found] if isinstance(found, list) else []


def _trash(path: str) -> None:
    from send2trash import send2trash

    send2trash(path)


def forget(root: Path, trace_ids: list[str], key: Any = None, trash: Any = None) -> int:
    """Remove every batch one of these requests used; the number of batches removed.
    ``safety/derived.py`` calls this with what forget and purge deleted."""
    if not root.is_dir():
        return 0
    gone, removed = set(trace_ids), 0
    for folder in root.iterdir():
        if folder.is_dir() and _BATCH.fullmatch(folder.name) and gone & set(_linked(folder)):
            (trash or _trash)(str(folder))
            removed += 1
    return removed
