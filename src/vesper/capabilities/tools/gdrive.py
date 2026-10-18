"""Google Drive folders in the corpus, only those the owner adds (2026-10-17, feature 9 of
documents/engineer-features.md).

**The permission is the owner's**: reading Drive is not among the three scopes granted on
2026-10-09; it is asked for only when the owner runs ``vesper google auth --with drive``
(``drive.readonly``: vesper can read, and never change, anything in Drive). **What is read is
their choice too**: a folder they name with ``vesper corpus add --drive NAME``; nothing else in
their Drive is listed or read.

**A mirror, then the ordinary index.** Each Drive folder added is copied into vesper's own
``data/corpus/drive/<folder id>/`` (the library's pattern: vesper's folder, added as a source with
no source check) and that folder is an ordinary corpus source, so chunking, the egress gate's
classification of every chunk, ``local_only``, retrieval and forgetting are the corpus's,
unchanged:

- a Google Doc is exported as Markdown (its headings kept, its embedded pictures left out), a
  Sheet as an Excel workbook (every sheet), a Slides deck as PowerPoint; a file the corpus reads
  (PDF, Word, Markdown, text, code, a notebook, Excel, PowerPoint) is downloaded as it is;
  anything else is left out, and counted;
- incremental: a file whose ``modifiedTime`` is what the manifest holds is not fetched again; a
  file gone from Drive (or moved out of the folder) is taken out of the mirror, so its chunks go
  at the next index;
- at most ``MAX_FILES`` files and ``MAX_DEPTH`` folders deep, a file at most ``MAX_BYTES``
  (Google's own cap on an export is 10 MB); names made safe for Windows, two files of one name
  told apart by their id.

**The mirror is plaintext on this disk**, in vesper's data folder like the library's copies (the
index itself is encrypted with the trace store's key); ``vesper corpus remove --drive NAME``
deletes it. It is vesper's own copy of what Drive holds, so it is deleted outright rather than
sent to the Recycle Bin, which would keep a second plaintext copy.

Every call goes through ``google.Session`` (a download through ``web.request_bytes``): no
redirect followed, the address through the egress gate, the token only as a header. What leaves
the machine is file and folder ids and export formats, to the owner's own account.
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

from vesper.capabilities.errors import CapabilityError, PreconditionError

API = "https://www.googleapis.com/drive/v3"
HOST = "www.googleapis.com"
FOLDER = "application/vnd.google-apps.folder"
MAX_FILES = 5_000
MAX_DEPTH = 8
MAX_BYTES = 50 * 1024 * 1024
MANIFEST = ".vesper-drive.json"  # hidden: the corpus walker never reads it
# Google's own formats, exported to one the corpus reads.
EXPORTS = {
    "application/vnd.google-apps.document": ("text/markdown", ".md"),
    "application/vnd.google-apps.spreadsheet": (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".xlsx"),
    "application/vnd.google-apps.presentation": (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation", ".pptx"),
}  # fmt: skip
_UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_ID = re.compile(r"[A-Za-z0-9_-]{20,}")
# A Doc exported as Markdown carries its pictures inline as base64 (reference-style): text no one
# searches for, so it is left out of the mirror.
_IMAGE_INLINE = re.compile(r"!\[[^\]]*\]\(data:[^)]*\)")
_IMAGE_REFERENCE = re.compile(r"^\[[^\]]+\]:\s*<?data:[^\n]*$", re.MULTILINE)
_IMAGE_USE = re.compile(r"!\[[^\]]*\]\[[^\]]+\]")

session_factory: Any = None  # seam for the tests: something with ``call`` and ``download``
home_dir: Path | None = None  # seam for the tests: where the mirrors are kept


def drive_dir() -> Path:
    if home_dir is not None:
        return home_dir
    from vesper.core.paths import data_dir

    return data_dir() / "corpus" / "drive"


def _session() -> Any:
    if session_factory is not None:
        return session_factory()
    from vesper.capabilities.tools import google

    google.require("drive")
    return google.Session()


def _calling(call: Any) -> Any:
    """One call to Drive; a refusal of the permission said in words that say what to do."""
    from vesper.capabilities.tools import google, web

    try:
        return call()
    except web.ServiceRefused as error:
        raise google.refused(error, "drive") from None


# ------------------------------------------------------------------ the folders added
@dataclass(frozen=True, slots=True)
class DriveFolder:
    folder_id: str
    name: str

    @property
    def mirror(self) -> Path:
        return drive_dir() / _safe(self.folder_id)


def _registry() -> Path:
    return drive_dir() / "folders.json"


def folders() -> list[DriveFolder]:
    try:
        data = json.loads(_registry().read_text(encoding="utf-8"))
        return [DriveFolder(str(f["id"]), str(f["name"])) for f in data.get("folders") or []]
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return []


def _write(found: list[DriveFolder]) -> None:
    path = _registry()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    kept = {"folders": [{"id": f.folder_id, "name": f.name} for f in found]}
    temporary.write_text(json.dumps(kept, indent=2), encoding="utf-8")
    temporary.replace(path)


def _safe(name: str) -> str:
    cleaned = _UNSAFE.sub("_", name).strip().rstrip(".") or "untitled"
    return cleaned[:120]


def find_folder(session: Any, named: str) -> DriveFolder:
    """The one Drive folder ``named`` names: its id, "My Drive", or its exact name. A question
    otherwise, never a pick."""
    named = named.strip()
    if named.lower() in ("my drive", "root"):
        return DriveFolder("root", "My Drive")
    if _ID.fullmatch(named):
        found = _calling(lambda: session.call(
            "GET", f"{API}/files/{quote(named, safe='')}?fields=id,name,mimeType,trashed"
                   "&supportsAllDrives=true"))  # fmt: skip
        if found.get("mimeType") != FOLDER or found.get("trashed"):
            raise PreconditionError(f"{named} is not a folder in your Google Drive")
        return DriveFolder(str(found["id"]), str(found.get("name") or named))
    escaped = named.replace("\\", "\\\\").replace("'", "\\'")
    query = {"q": f"name = '{escaped}' and mimeType = '{FOLDER}' and trashed = false",
             "fields": "files(id, name)", "pageSize": "10"}  # fmt: skip
    matches = _calling(lambda: session.call("GET", f"{API}/files?{urlencode(query)}"))
    matches = matches.get("files") or []
    if not matches:
        raise PreconditionError(f"no folder named '{named}' in your Google Drive")
    if len(matches) > 1:
        ids = ", ".join(str(m["id"]) for m in matches[:5])
        raise PreconditionError(f"{len(matches)} folders in your Google Drive are named "
                                f"'{named}': add one by its id ({ids})")  # fmt: skip
    return DriveFolder(str(matches[0]["id"]), str(matches[0]["name"]))


def add_folder(named: str) -> DriveFolder:
    """The folder ``named`` names, registered and its (empty) mirror made. Nothing is read."""
    folder = find_folder(_session(), named)
    kept = [f for f in folders() if f.folder_id != folder.folder_id]
    _write([*kept, folder])
    folder.mirror.mkdir(parents=True, exist_ok=True)
    return folder


def remove_folder(named: str) -> DriveFolder | None:
    """The registered folder ``named`` names (its id or its name), unregistered and its mirror
    deleted; None when no registered folder is named so. Drive itself is never touched."""
    wanted = named.strip().lower()
    found = next((f for f in folders() if wanted in (f.folder_id.lower(), f.name.lower())), None)
    if found is None:
        return None
    _write([f for f in folders() if f.folder_id != found.folder_id])
    _delete_tree(found.mirror)
    return found


def _delete_tree(root: Path) -> None:
    """vesper's own copy of what Drive holds, deleted outright (never the owner's only copy)."""
    if not root.is_dir():
        return
    for path in sorted(root.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if path.is_dir():
            path.rmdir()
        else:
            path.unlink()  # a mirror copy: Drive keeps the original
    root.rmdir()


# ------------------------------------------------------------------ bringing a mirror in step
@dataclass(slots=True)
class DriveReport:
    folders: int = 0
    fetched: int = 0
    unchanged: int = 0
    removed: int = 0
    left_out: int = 0  # files of a kind the corpus does not read
    too_large: int = 0
    failed: int = 0
    notes: list[str] = field(default_factory=list)

    def summary(self) -> str:
        parts = [f"{self.fetched} fetched", f"{self.unchanged} unchanged"]
        if self.removed:
            parts.append(f"{self.removed} gone from Drive, taken out")
        if self.left_out:
            parts.append(f"{self.left_out} of a kind the index does not read")
        if self.too_large:
            parts.append(f"{self.too_large} over {MAX_BYTES // (1024 * 1024)} MB")
        if self.failed:
            parts.append(f"{self.failed} could not be fetched")
        said = f"Google Drive ({self.folders} folder(s)): " + ", ".join(parts)
        return said + ("; " + "; ".join(self.notes) if self.notes else "")

    def as_dict(self) -> dict[str, Any]:
        return {"folders": self.folders, "fetched": self.fetched, "unchanged": self.unchanged,
                "removed": self.removed, "left_out": self.left_out,
                "too_large": self.too_large, "failed": self.failed}  # fmt: skip


def _listing(session: Any, folder_id: str) -> list[dict[str, Any]]:
    """The files and folders directly in one folder (never the trash)."""
    found: list[dict[str, Any]] = []
    token = ""
    while len(found) < MAX_FILES:
        query = {
            "q": f"'{folder_id}' in parents and trashed = false",
            "fields": "nextPageToken, files(id, name, mimeType, modifiedTime, size)",
            "pageSize": "1000", "supportsAllDrives": "true", "includeItemsFromAllDrives": "true",
        }  # fmt: skip
        if token:
            query["pageToken"] = token
        answer = _calling(lambda q=query: session.call("GET", f"{API}/files?{urlencode(q)}"))
        found.extend(answer.get("files") or [])
        token = str(answer.get("nextPageToken") or "")
        if not token:
            break
    return found


def _wanted(item: dict[str, Any]) -> tuple[str, str] | None:
    """(how to fetch it, its extension in the mirror), or None when the corpus does not read it."""
    from vesper.memory.corpus.sources import SUPPORTED

    mime = str(item.get("mimeType") or "")
    if mime in EXPORTS:
        export, extension = EXPORTS[mime]
        return f"export:{export}", extension
    suffix = Path(str(item.get("name") or "")).suffix.lower()
    if mime.startswith("application/vnd.google-apps") or suffix not in SUPPORTED:
        return None
    return "media", suffix


def _name(item: dict[str, Any], extension: str, taken: set[str], previous: str = "") -> str:
    """A Windows-safe name, unique among its folder's: a second of one name gets its id. The name
    a file had before stays while it still fits it, so renaming one of two files of the same name
    never moves the other's copy (and never re-indexes it)."""
    raw = str(item.get("name") or "untitled")
    stem = raw if str(item.get("mimeType", "")).startswith("application/vnd.google-apps") else (
        Path(raw).stem)  # fmt: skip
    stem = _safe(stem)
    plain = f"{stem}{extension}"
    suffixed = f"{stem} ({_safe(str(item['id']))[:8]}){extension}"
    if previous in (plain, suffixed) and previous.lower() not in taken:
        name = previous
    else:
        name = plain if plain.lower() not in taken else suffixed
    taken.add(name.lower())
    return name


def _fetch(session: Any, file_id: str, how: str) -> bytes:
    if how.startswith("export:"):
        mime = how.split(":", 1)[1]
        url = f"{API}/files/{quote(file_id, safe='')}/export?mimeType={quote(mime, safe='')}"
    else:
        url = f"{API}/files/{quote(file_id, safe='')}?alt=media&supportsAllDrives=true"
    data = _calling(lambda: session.download(url, max_bytes=MAX_BYTES))
    if how == "export:text/markdown":
        text = data.decode("utf-8", "replace")
        text = _IMAGE_USE.sub("", _IMAGE_REFERENCE.sub("", _IMAGE_INLINE.sub("", text)))
        data = text.encode("utf-8")
    return data


def _manifest(root: Path) -> dict[str, dict[str, str]]:
    try:
        data = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
        return {str(k): dict(v) for k, v in data.items()}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def _keep_manifest(root: Path, entries: dict[str, dict[str, str]]) -> None:
    temporary = root / (MANIFEST + ".tmp")
    temporary.write_text(json.dumps(entries, indent=1), encoding="utf-8")
    temporary.replace(root / MANIFEST)


def sync(session: Any, folder: DriveFolder, report: DriveReport | None = None) -> DriveReport:
    """The mirror of ``folder`` brought in step with Drive (see the module's docstring)."""
    from vesper.capabilities.tools.web import TooLarge

    report = report or DriveReport()
    report.folders += 1
    root = folder.mirror
    root.mkdir(parents=True, exist_ok=True)
    known = _manifest(root)
    kept: dict[str, dict[str, str]] = {}
    queue: list[tuple[str, Path, int]] = [(folder.folder_id, Path(), 0)]
    files = 0
    while queue:
        parent, relative, depth = queue.pop(0)
        taken: set[str] = set()
        for item in _listing(session, parent):
            if item.get("mimeType") == FOLDER:
                if depth + 1 <= MAX_DEPTH:
                    queue.append((str(item["id"]), relative / _name(item, "", taken), depth + 1))
                continue
            how = _wanted(item)
            if how is None:
                report.left_out += 1
                continue
            if files >= MAX_FILES:
                report.notes.append(f"stopped at {MAX_FILES} files")
                queue.clear()
                break
            files += 1
            file_id = str(item["id"])
            if int(item.get("size") or 0) > MAX_BYTES:
                report.too_large += 1
                continue
            before = known.get(file_id)
            had = Path(before["path"]) if before else None
            previous = had.name if had is not None and had.parent == relative else ""
            entry = {"path": (relative / _name(item, how[1], taken, previous)).as_posix(),
                     "modified": str(item.get("modifiedTime") or "")}  # fmt: skip
            if before == entry and (root / entry["path"]).is_file():
                kept[file_id] = entry
                report.unchanged += 1
                continue
            try:
                data = _fetch(session, file_id, how[0])
            except TooLarge:
                report.too_large += 1
                continue
            except (CapabilityError, PreconditionError):
                report.failed += 1
                if before is not None and (root / before["path"]).is_file():
                    kept[file_id] = before  # the copy from before stays until a fetch works
                continue
            target = root / entry["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            partial = target.with_name(target.name + ".part")
            partial.write_bytes(data)
            partial.replace(target)
            if before is not None and before["path"] != entry["path"]:
                (root / before["path"]).unlink(missing_ok=True)  # renamed or moved in Drive
            kept[file_id] = entry
            report.fetched += 1
    for file_id, before in known.items():
        if file_id not in kept:
            (root / before["path"]).unlink(missing_ok=True)  # gone from Drive: a copy only
            report.removed += 1
    _keep_manifest(root, kept)
    _prune_empty(root)
    return report


def _prune_empty(root: Path) -> None:
    for path in sorted(root.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if path.is_dir() and not any(path.iterdir()):
            path.rmdir()


def sync_all(store: Any) -> DriveReport | None:
    """Every added Drive folder that is still a corpus source, brought in step before an index
    run; None when there is none. Offline, or without the owner's Drive permission, nothing is
    fetched and the reason is in the report: the files on this machine are indexed as ever."""
    from vesper.core import network

    added = [f for f in folders() if store.source(f.mirror.resolve()) is not None]
    if not added:
        return None
    report = DriveReport()
    if network.offline_now():
        report.notes.append("offline: Drive was not read; the copies from before are indexed")
        return report
    try:
        session = _session()
        for folder in added:
            sync(session, folder, report)
    except PreconditionError as error:
        report.notes.append(f"not read: {error}")
    finally:
        if session_factory is None and "session" in locals():
            session.close()
    return report
