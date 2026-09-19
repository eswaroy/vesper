"""``fs.organise`` — sort the files at the top of a folder into subfolders.

The Phase 2 exit criterion: ``vesper "organise my downloads by type and date"`` works,
confirms, and is fully undoable. The rules are fixed and deterministic, so the same
folder always gets the same plan, and the plan is what the person confirms:

- **by type** — each file's extension picks a category folder (Documents, Images, …).
- **by date** — each file's modification month, as ``YYYY-MM``.
- **by type and date** — ``<category>/<YYYY-MM>``.

What is left alone, always: subfolders (only the files at the top level move, so a
project folder on the desktop is never touched), hidden and system files, downloads
still in progress (``.crdownload``, ``.part``, …) and Office lock files (``~$…``). A
name already taken at the destination gets a number — ``report (1).pdf`` — never an
overwrite. Existing category folders are reused, not recreated.

Tier 1 of the automation ladder: ``pathlib`` and the undo journal, through the file
operations in ``capabilities.actions.filesystem``.
"""

import stat
import time
from pathlib import Path
from typing import Any

from vesper.capabilities.actions.filesystem import FileAction, FilePlan, PlanError

BY = ("type", "date", "type_and_date")

# Extension -> category folder. Lowercase, without the dot.
CATEGORIES: dict[str, tuple[str, ...]] = {
    "Documents": ("pdf", "doc", "docx", "odt", "rtf", "txt", "md", "tex", "epub"),
    "Spreadsheets": ("xls", "xlsx", "xlsm", "ods", "csv", "tsv"),
    "Presentations": ("ppt", "pptx", "odp", "key"),
    "Images": ("jpg", "jpeg", "png", "gif", "bmp", "webp", "svg", "heic", "tif", "tiff", "ico"),
    "Audio": ("mp3", "wav", "flac", "aac", "m4a", "ogg", "wma"),
    "Video": ("mp4", "mkv", "avi", "mov", "wmv", "webm", "m4v"),
    "Archives": ("zip", "rar", "7z", "tar", "gz", "bz2", "xz", "tgz"),
    "Installers": ("exe", "msi", "msix", "appx", "iso", "dmg", "deb", "rpm", "apk"),
    "Code": ("py", "ipynb", "js", "ts", "java", "c", "cpp", "h", "cs", "go", "rs", "html",
             "css", "json", "xml", "yaml", "yml", "sql", "sh", "ps1", "bat"),
}  # fmt: skip
OTHER = "Other"
_BY_EXTENSION = {ext: folder for folder, exts in CATEGORIES.items() for ext in exts}

# Never moved: a download still arriving, or a lock file an open application holds.
IN_PROGRESS = frozenset({".crdownload", ".part", ".partial", ".download", ".tmp", ".opdownload"})
_SYSTEM_NAMES = frozenset({"desktop.ini", "thumbs.db", ".ds_store"})


def category_of(path: Path) -> str:
    return _BY_EXTENSION.get(path.suffix.lower().lstrip("."), OTHER)


def month_of(path: Path) -> str:
    return time.strftime("%Y-%m", time.localtime(path.stat().st_mtime))


def destination_folder(folder: Path, path: Path, by: str) -> Path:
    """Where ``path`` belongs inside ``folder`` under the ``by`` rule."""
    if by == "type":
        return folder / category_of(path)
    if by == "date":
        return folder / month_of(path)
    return folder / category_of(path) / month_of(path)


def left_alone(path: Path) -> str | None:
    """Why a top-level entry is not moved, or None when it is."""
    if not path.is_file():
        return "a folder: only files at the top level move"
    name = path.name.lower()
    if name in _SYSTEM_NAMES or name.startswith("."):
        return "hidden or system file"
    if path.name.startswith("~$"):
        return "a lock file an open application holds"
    if path.suffix.lower() in IN_PROGRESS:
        return "a download still in progress"
    attributes = getattr(path.stat(), "st_file_attributes", 0)
    if attributes & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM):
        return "hidden or system file"
    return None


def plan_organise(folder: str, by: str = "type") -> FilePlan:
    """The exact moves (and the folders they need) that organise ``folder``."""
    if by not in BY:
        raise PlanError(f"by must be one of {', '.join(BY)}, not {by!r}")
    root = Path(folder)
    if not root.is_dir():
        raise PlanError(f"{root} is not a folder")
    plan = FilePlan()
    for path in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if left_alone(path) is not None:
            continue
        target_folder = destination_folder(root, path, by)
        _ensure_folder(plan, root, target_folder)
        plan.move(path, _free_name(plan, target_folder, path.name))
    return plan


def _ensure_folder(plan: FilePlan, root: Path, folder: Path) -> None:
    """Plan each missing level from ``root`` down to ``folder``; reuse what exists."""
    for level in reversed([folder, *folder.parents]):
        if level == root or root not in level.parents:
            continue
        if plan.exists(level):
            if not plan.is_dir(level):
                raise PlanError(f"{level} is a file, so it cannot be used as a folder")
            continue
        plan.make_folder(level)


def _free_name(plan: FilePlan, folder: Path, name: str) -> Path:
    """``name`` in ``folder``, or ``name (1)``, ``name (2)``…: never an existing path."""
    candidate = folder / name
    stem, suffix = Path(name).stem, Path(name).suffix
    number = 0
    while plan.exists(candidate):
        number += 1
        candidate = folder / f"{stem} ({number}){suffix}"
    return candidate


def _summary(plan: FilePlan, applied: list, skipped: list) -> dict[str, Any]:
    return {
        "moved": sum(1 for a in applied if a.change.operation == "move"),
        "folders_created": sum(1 for a in applied if a.change.operation == "mkdir"),
    }


organise = FileAction(plan_organise, _summary)
