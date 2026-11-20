"""The exposure map (signature capability S6): where on this machine identifiers live, and which
of those places are risky.

**Only folders the owner names**, or, with none named, the two the owner chose as defaults
(Z5, 2026-11-16): Downloads and Documents. The corpus's refusals apply (a drive root, a system
folder, the home folder itself, AppData, vesper's own folders). Inside a named folder, unlike the
corpus, files named like credentials and files a `.gitignore` hides ARE read: that is where keys
and passwords sit. Never read: `.git` and the other tool folders, links and junctions (they lead
elsewhere), cloud placeholders (opening one downloads it), binary files, anything over the caps.

**Rules only; no model reads a file.** The egress gate's own detectors find, per file: card
numbers (`card`), Aadhaar, PAN and US SSN (`identity`), keys in their known formats (`key`), and
passwords (a secret-named assignment, a connection string's password: `password`). Overlapping
finds count once (the longest first), so `GITHUB_TOKEN=ghp_...` is a key, not also a password.

**Places and kinds, never a value**: a place is a path, its kinds with counts, and its risks:
`synced` (inside OneDrive, Google Drive, Dropbox or iCloud), `downloads`, `repository` (inside a
git work tree). The report goes only to vesper's private `data/reports/`; the trace row holds
counts only (`exposure.scan`).

**Moving a file away** (`move`) is the undo journal's own move: the owner's typed command,
asked first, never over a file, taken back by `vesper undo`.
"""

import json
import os
import stat as stat_module
import time
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

KINDS = ("card", "identity", "key", "password")
RISKS = ("synced", "downloads", "repository")
MAX_BYTES = 20_000_000  # a document read through the corpus's readers
MAX_TEXT_BYTES = 5_000_000  # any other file, read as text
_KIND_OF = {"payment_card": "card", "aadhaar": "identity", "pan": "identity", "ssn": "identity"}
_PASSWORDS = {"credential:assigned_secret", "credential:connection_password"}
_NEVER_DIRS = {".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv", ".tox",
               ".mypy_cache", ".pytest_cache", ".ruff_cache", "site-packages"}  # fmt: skip
_SYNCED_NAMES = ("onedrive", "google drive", "my drive", "dropbox", "icloud drive", "iclouddrive")


class ExposureError(ValueError):
    """A folder that may not be scanned, or a move that may not be made. The message says why."""


@dataclass(slots=True)
class Place:
    path: str
    kinds: dict[str, int]
    risks: list[str] = field(default_factory=list)


@dataclass(slots=True)
class Report:
    folders: list[str]
    places: list[Place]
    files_read: int
    skipped: dict[str, int]
    at: str = ""


# ------------------------------------------------------------------ where
def known_folder(name: str) -> Path:
    """Windows' own Downloads or Documents (they may be moved or redirected), else the home's."""
    guids = {"downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
             "documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}"}  # fmt: skip
    fallback = Path.home() / name.capitalize()
    if os.name != "nt":
        return fallback
    import ctypes
    from ctypes import wintypes

    class Guid(ctypes.Structure):
        _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD),  # noqa: RUF012
                    ("d", ctypes.c_ubyte * 8)]  # fmt: skip

    guid = Guid()
    if ctypes.windll.ole32.CLSIDFromString(guids[name], ctypes.byref(guid)) != 0:
        return fallback
    found = ctypes.c_wchar_p()
    if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None,
                                                  ctypes.byref(found)) != 0:  # fmt: skip
        return fallback
    try:
        return Path(found.value or fallback)
    finally:
        ctypes.windll.ole32.CoTaskMemFree(found)


def default_folders() -> list[Path]:
    """The owner's defaults (Z5): Downloads and Documents, those that exist."""
    return [p for p in (known_folder("downloads"), known_folder("documents")) if p.is_dir()]


def _checked(folder: Path) -> Path:
    from vesper.memory.corpus.sources import SourceError, check_source

    try:
        return check_source(Path(folder), "index")
    except SourceError as error:
        raise ExposureError(str(error)) from None


# ------------------------------------------------------------------ reading
def _text_of(path: Path) -> str | None:
    """A file's text, by the corpus's readers for documents, else as text; None when unread."""
    from vesper.memory.corpus import chunkers, sources

    kind = sources.DOCUMENT_TYPES.get(path.suffix.lower())
    try:
        if kind in ("pdf", "docx", "xlsx", "pptx", "notebook"):
            return "\n".join(piece.text for piece in chunkers.chunk_file(path, kind))
        with path.open("rb") as handle:
            head = handle.read(8192)
        if b"\0" in head:
            return None  # binary: a program, a picture, an archive
        return chunkers.read_text(path)
    except Exception:  # noqa: BLE001 - an unreadable file is counted as skipped, never fatal
        return None


def found_in(text: str) -> Counter:
    """Kinds found in ``text``, overlapping finds counted once (the longest first)."""
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    findings = []
    for finding in EgressGate(Redactor()).classify(text).findings:
        if finding.kind in _KIND_OF:
            kind = _KIND_OF[finding.kind]
        elif finding.kind in _PASSWORDS:
            kind = "password"
        elif finding.kind.startswith("credential:") and ":url_parameter" not in finding.kind:
            kind = "key"
        else:
            continue  # email, phone, personal matters: not what this map is about
        findings.append((finding.end - finding.start, kind == "password", finding, kind))
    taken: list[tuple[int, int]] = []
    counts: Counter = Counter()
    for _, _, finding, kind in sorted(findings, key=lambda f: (-f[0], f[1])):
        if any(finding.start < end and start < finding.end for start, end in taken):
            continue
        taken.append((finding.start, finding.end))
        counts[kind] += 1
    return counts


def _walk(root: Path, skipped: Counter) -> list[Path]:
    from vesper.memory.corpus import sources

    private = sources.vesper_private_folders()
    files: list[Path] = []
    stack = [root]
    while stack:
        folder = stack.pop()
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name.lower())
        except OSError:
            skipped["could not be listed"] += 1
            continue
        for entry in entries:
            path = Path(entry.path)
            if entry.is_symlink() or entry.is_junction():
                skipped["a link or junction (it leads elsewhere)"] += 1
                continue
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
                info = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if is_dir:
                if entry.name.lower() in _NEVER_DIRS or any(path == p for p in private):
                    continue
                stack.append(path)
                continue
            if getattr(info, "st_file_attributes", 0) & sources._CLOUD_ATTRIBUTES:  # noqa: SLF001
                skipped["a cloud placeholder (reading it would download it)"] += 1
                continue
            if not stat_module.S_ISREG(info.st_mode) or info.st_size == 0:
                continue
            documents = path.suffix.lower() in sources.DOCUMENT_TYPES
            if info.st_size > (MAX_BYTES if documents else MAX_TEXT_BYTES):
                skipped["over the size cap"] += 1
                continue
            files.append(path)
    return files


def risks_of(path: Path) -> list[str]:
    from vesper.memory.corpus.sources import _git_root

    risks = []
    key = os.path.normcase(str(path))
    clouds = [os.environ.get(v) for v in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial")]
    if any(c and key.startswith(os.path.normcase(c.rstrip("\\/")) + os.sep) for c in clouds) or \
            any(part.lower().startswith(_SYNCED_NAMES) for part in path.parts):  # fmt: skip
        risks.append("synced")
    downloads = os.path.normcase(str(known_folder("downloads")))
    if key.startswith(downloads.rstrip("\\/") + os.sep):
        risks.append("downloads")
    if _git_root(path.parent) is not None:
        risks.append("repository")
    return risks


def scan(folders: list[Path]) -> Report:
    """Every place under ``folders`` (or the defaults) holding an identifier, by kind."""
    chosen = [_checked(f) for f in folders] if folders else [_checked(f) for f in default_folders()]
    skipped: Counter = Counter()
    places: list[Place] = []
    read = 0
    for root in chosen:
        for path in _walk(root, skipped):
            text = _text_of(path)
            if text is None:
                skipped["binary or unreadable"] += 1
                continue
            read += 1
            counts = found_in(text)
            if counts:
                places.append(Place(str(path), dict(sorted(counts.items())), risks_of(path)))
    places.sort(key=lambda p: p.path.lower())
    return Report([str(f) for f in chosen], places, read, dict(skipped),
                  time.strftime("%Y-%m-%dT%H:%M:%S"))  # fmt: skip


# ------------------------------------------------------------------ the report
def reports_dir() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "reports"


def save(report: Report) -> Path:
    folder = reports_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"exposure-{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps(asdict(report), indent=1), encoding="utf-8")
    return path


def latest() -> dict[str, Any] | None:
    found = sorted(reports_dir().glob("exposure-*.json")) if reports_dir().is_dir() else []
    if not found:
        return None
    return json.loads(found[-1].read_text(encoding="utf-8"))


def trace_record(report: Report) -> Any:
    """One content-free row per scan: how many folders, files, places, by kind and risk."""
    from vesper.core.enums import Outcome, ResolutionPath, SideEffectLevel
    from vesper.memory.traces import TraceRecord

    kinds: Counter = Counter()
    risky: Counter = Counter()
    for place in report.places:
        kinds.update(place.kinds.keys())
        risky.update(place.risks)
    return TraceRecord(
        entry_point="cli", raw_text="exposure scan", resolution_path=ResolutionPath.NONE,
        propensity=1.0, executed="exposure.scan", side_effect_level=SideEffectLevel.FILESYSTEM_READ,
        params_json={"folders": len(report.folders), "files_read": report.files_read,
                     "places": len(report.places), "kinds": dict(kinds), "risky": dict(risky),
                     "skipped": dict(report.skipped)},
        outcome=Outcome.EXECUTED, latency_ms_total=0,
        decision_detail={"route_reason": "the owner's own command (safety/exposure)"},
    )  # fmt: skip


# ------------------------------------------------------------------ moving one away
def move(number: int, to: Path, *, journal: Any, trace_id: str) -> Path:
    """Move place ``number`` (1-based, the latest report) into the folder ``to``, through the
    undo journal: never over a file, never into a folder that does not exist."""
    report = latest()
    places = (report or {}).get("places") or []
    if not 1 <= number <= len(places):
        raise ExposureError(f"there is no place {number} in the latest report")
    source = Path(places[number - 1]["path"])
    if not source.is_file():
        raise ExposureError(f"{source} is no longer there")
    target_folder = _checked(Path(to))
    target = target_folder / source.name
    if target.exists():
        raise ExposureError(f"{target} exists; vesper never moves a file over another")
    journal.move(trace_id, source, target)
    return target
