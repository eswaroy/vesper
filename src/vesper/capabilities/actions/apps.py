"""``app.open`` — open a file or a folder, or start Excel, Word, PowerPoint or Notepad.

Added on the owner's written decision of 2026-09-25 (``documents/capability-expansion.md``);
the owner approved flipping the golden entry ``neg-14`` ("open this document in word",
which expected no capability while ``app.open`` was swapped out of the starter twelve).

Tier 1 of the automation ladder, the smallest thing that works: the shell's own "open"
(``os.startfile``) for a file or folder with its default program, and one explicit
executable with the file as its argument (never a shell string) to open a file *with* a
named application. Nothing is clicked, typed or driven inside an application: what happens
after it opens is the person's, or another capability's (tier 1: the file itself).

What it will open, and what it will not, is fixed in code:

- **A folder** (File Explorer), or **a file of a document, image, audio or video type** in
  ``OPENABLE``. Programs and scripts, macro-enabled Office files (``.docm``, ``.xlsm``),
  web pages, shortcuts, installers and every type not listed are refused: an allowlist,
  because a denylist of what Windows can run is never complete.
- **Applications by name only**: Excel, Word, PowerPoint and Notepad, each located from the
  registry's App Paths (an absolute path), never found on ``PATH`` and never typed by the
  person. An application is never asked to open a file it does not handle.
- **Local paths only**: a network share or a web address can pull in remote content, so
  ``\\\\server\\...`` and ``http://...`` are refused.

Opening changes nothing on disk and cannot be taken back by ``vesper undo``; the gate says
so. It plans, asks (``CONFIRM``, always: an APP_STATE capability may never be AUTO), and the
plan is checked again at the moment of opening, because the disk can change between the
person's "y" and the launch.
"""

import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vesper.capabilities.actions.filesystem import Change, PlanError

NONE = "none"


@dataclass(frozen=True, slots=True)
class Application:
    label: str
    executable: str | None  # the App Paths entry; None for a program in System32
    handles: frozenset[str]  # file types it is asked to open


APPLICATIONS: dict[str, Application] = {
    "excel": Application(
        "Excel", "excel.exe", frozenset({".xlsx", ".xls", ".csv", ".tsv", ".ods"})
    ),
    "word": Application(
        "Word", "winword.exe", frozenset({".docx", ".doc", ".rtf", ".odt", ".txt", ".md"})
    ),
    "powerpoint": Application("PowerPoint", "powerpnt.exe", frozenset({".pptx", ".ppt", ".odp"})),
    "notepad": Application(
        "Notepad",
        None,
        frozenset({".txt", ".md", ".log", ".csv", ".json", ".xml", ".yaml", ".yml"}),
    ),
}
CHOICES = (NONE, *APPLICATIONS)

# Files that open in their default program. Anything else is refused by name. No .svg or
# .html: they open in a browser, and both can carry script.
OPENABLE = frozenset({
    ".docx", ".doc", ".rtf", ".odt", ".txt", ".md", ".pdf", ".log",
    ".xlsx", ".xls", ".csv", ".tsv", ".ods",
    ".pptx", ".ppt", ".odp",
    ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tif", ".tiff", ".heic",
    ".mp3", ".wav", ".flac", ".m4a", ".ogg", ".mp4", ".mkv", ".mov", ".avi", ".webm",
    ".json", ".xml", ".yaml", ".yml", ".zip",
})  # fmt: skip
# Named only to give a useful reason: these are refused because they are not in OPENABLE.
_MACRO_TYPES = frozenset({".docm", ".xlsm", ".pptm", ".dotm", ".xlam", ".xltm", ".potm"})
_RUNS = frozenset({
    ".exe", ".com", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".jse", ".wsf", ".msi", ".scr",
    ".lnk", ".url", ".reg", ".dll", ".jar", ".hta", ".cpl", ".msc", ".py", ".pyw", ".sh",
})  # fmt: skip

_APP_PATHS = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"


def application_path(key: str) -> Path | None:
    """Where the application is installed, from the registry's App Paths; None if it is not.

    An absolute path Windows itself recorded when the program was installed: the request
    never supplies one, and ``PATH`` is never searched.
    """
    app = APPLICATIONS[key]
    if app.executable is None:  # Notepad ships with Windows
        system_root = os.environ.get("SYSTEMROOT", r"C:\Windows")
        path = Path(system_root) / "System32" / "notepad.exe"
        return path if path.is_file() else None
    import winreg

    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(root, rf"{_APP_PATHS}\{app.executable}") as handle:
                value, _ = winreg.QueryValueEx(handle, "")
        except OSError:
            continue
        path = Path(str(value).strip().strip('"'))
        if path.is_file() and path.suffix.lower() == ".exe":
            return path
    return None


@dataclass(slots=True)
class OpenPlan:
    """What will be opened, exactly, and how. Nothing has been opened."""

    changes: list[Change] = field(default_factory=list)
    launches: list[tuple[Path, Path | None]] = field(default_factory=list)  # (target, exe)
    params: dict[str, str] = field(default_factory=dict)


def plan_open(path: str = "", application: str = NONE) -> OpenPlan:
    """The one thing that will be opened; refused, with the reason, if it must not be."""
    if application not in CHOICES:
        raise PlanError(f"vesper opens {', '.join(APPLICATIONS)}, not {application!r}")
    if not path and application == NONE:
        raise PlanError("say what to open: a file, a folder, or Excel, Word, PowerPoint or Notepad")

    target: Path | None = None
    if path:
        text = str(path)
        if "://" in text or text.startswith(("\\\\", "//")):
            raise PlanError(
                f"{text} is a web address or a network location; vesper opens local files"
            )
        target = Path(text)
        if not target.is_absolute():
            raise PlanError(f"{text} is not a full path; vesper never guesses where a file is")
        if not target.exists():
            raise PlanError(f"{target} does not exist")
        if target.is_file():
            _refuse_type(target)
        elif application != NONE:
            label = APPLICATIONS[application].label
            raise PlanError(f"{label} opens files, not the folder {target}")

    exe: Path | None = None
    label: str | None = None
    if application != NONE:
        app = APPLICATIONS[application]
        label = app.label
        if target is not None and target.suffix.lower() not in app.handles:
            raise PlanError(f"{app.label} is not asked to open {target.suffix or 'this'} files")
        exe = application_path(application)
        if exe is None:
            raise PlanError(f"{app.label} is not installed on this machine (no registered path)")

    plan = OpenPlan(params={"path": str(path or ""), "application": application})
    if target is not None:
        plan.changes.append(Change("open", target, via=label))
        plan.launches.append((target, exe))
    elif exe is not None:  # no path, so an application was named (checked at the top)
        plan.changes.append(Change("open", exe, via=label))
        plan.launches.append((exe, None))
    return plan


def _refuse_type(target: Path) -> None:
    suffix = target.suffix.lower()
    if suffix in _RUNS:
        raise PlanError(
            f"{target.name} is a program or script; vesper opens documents, not things that run"
        )
    if suffix in _MACRO_TYPES:
        raise PlanError(f"{target.name} can carry macros; vesper does not open macro-enabled files")
    if suffix not in OPENABLE:
        kind = suffix or "files without a type"
        raise PlanError(
            f"{target.name}: vesper opens documents, images, audio and video, not {kind}"
        )


def _launch(target: Path, exe: Path | None, *, opens_file: bool) -> None:
    """Start it. One explicit program with the file as an argument, or the shell's own open."""
    if exe is not None and opens_file:
        subprocess.Popen([str(exe), str(target)])  # noqa: S603  an absolute App Paths program; an argument list, never a shell string
    elif exe is not None:
        os.startfile(str(exe))  # noqa: S606  the application itself, from App Paths
    else:
        os.startfile(str(target))  # noqa: S606  the shell's own "open", for an allowlisted type


class OpenAction:
    """An ACTION handler for opening things. Calling it plans; ``apply`` opens that plan."""

    def __call__(self, **params: Any) -> OpenPlan:
        return self.plan(**params)

    def plan(self, **params: Any) -> OpenPlan:
        return plan_open(**params)

    def apply(self, plan: OpenPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        """Open exactly the plan, after checking it still holds. Nothing is journalled:
        nothing on disk changes, and an application cannot be un-opened by vesper."""
        opened: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        try:
            plan_open(**plan.params)  # the disk may have changed since the person said yes
            problem = None
        except PlanError as error:
            problem = str(error)
        for change, (target, exe) in zip(plan.changes, plan.launches, strict=True):
            if problem is not None:
                skipped.append({**change.as_dict(), "reason": problem})
                continue
            try:
                _launch(target, exe, opens_file=bool(plan.params["path"]))
            except OSError as error:
                reason = f"Windows would not open it: {error}"
                skipped.append({**change.as_dict(), "reason": reason})
                continue
            opened.append(change.as_dict())
        return {"planned": len(plan.changes), "opened": opened, "skipped": skipped}


open_app = OpenAction()
