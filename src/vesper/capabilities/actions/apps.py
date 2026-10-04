"""``app.open`` — open a file or a folder, or start an installed application.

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
- **Any installed application, by the name a person would actually say** (2026-10-03, the
  owner's "it should be able to open every single application" request) — never ``PATH``,
  never a name the person's words alone would make up. ``installed_applications`` reads two
  records Windows itself keeps, the same way the Start menu and the "Run" box do: the
  registry's **App Paths** (``HKLM``/``HKCU``, every subkey, not only Excel/Word/PowerPoint/
  Notepad) and the **Start Menu's own shortcuts** (``.lnk`` files, resolved to their target
  through the ``WScript.Shell`` COM object when ``pywin32`` is installed; skipped, not
  refused, otherwise). Reading it again is how a newly installed application becomes
  openable: there is nothing to separately "add," and nothing trusts an executable that
  is not one of these two records. The Start Menu scan is too slow to read fresh on every
  request (measured, not guessed: 1.2 s for 130 shortcuts, almost all of it COM), so the
  merged result is cached to disk for five minutes (``_CATALOG_CACHE_TTL_S``) — a newly
  installed application is found within that window, not instantly. Excel, Word, PowerPoint
  and Notepad keep their own
  curated entry (``APPLICATIONS``), which also says which file types each is asked to open;
  an application found only through the live catalog has no such list, so a file named
  alongside it is opened with it on the person's own explicit word, after the same
  dangerous-type refusal every other open goes through.
- **"Forget about" an application** (``app.forget``, a separate ACTION) and its reverse
  (``app.allow``): a small, explicit, reversible denylist (``forgotten_apps``,
  ``data/apps/forgotten.json``) checked before anything else opens by name. Nothing about
  the application itself changes either way.
- **Local paths only**: a network share or a web address can pull in remote content, so
  ``\\\\server\\...`` and ``http://...`` are refused.

Opening changes nothing on disk and cannot be taken back by ``vesper undo``; the gate says
so. It plans, asks (``CONFIRM``, always: an APP_STATE capability may never be AUTO), and the
plan is checked again at the moment of opening, because the disk can change between the
person's "y" and the launch.
"""

import contextlib
import os
import re
import subprocess
import threading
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


def _curated_application_path(key: str) -> Path | None:
    """Where one of the four curated applications (``APPLICATIONS``) is installed, from the
    registry's App Paths; None if it is not. An absolute path Windows itself recorded when
    the program was installed: the request never supplies one, and ``PATH`` is never
    searched."""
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


# ------------------------------------------------------------------ every installed application
@dataclass(frozen=True, slots=True)
class InstalledApp:
    """One application found live, not curated: its label as a person would see it, its
    executable, and which record named it (for the trace; never a security claim)."""

    label: str
    executable: Path
    source: str  # "app_paths" | "start_menu"
    # A Start Menu shortcut that carries its own arguments (a browser's web app: Google Docs
    # is chrome_proxy.exe with an --app-id) is launched as the shortcut itself, as the Start
    # menu does: its bare executable would open something else (a plain browser window).
    shortcut: Path | None = None


# An uninstaller is not an application to open by name ("open uninstall python" must not
# start one): its own shortcut name, or the conventional unins000.exe of an installer.
_UNINSTALLER = re.compile(r"(?:^|[\s_-])un-?install|^unins\d*$", re.IGNORECASE)


def _is_uninstaller(*names: str) -> bool:
    return any(_UNINSTALLER.search(name) for name in names)


def _normalise_name(text: str) -> str:
    """A name, folded for matching: a trailing ".exe" dropped, then letters and digits only,
    lowercase. "Visual Studio Code" and "visual-studio-code.exe" compare equal; nothing else
    does — there is no fuzzy or partial match anywhere in this module, because a near-miss
    here starts a program."""
    if text.lower().endswith(".exe"):
        text = text[:-4]
    return "".join(ch for ch in text.lower() if ch.isalnum())


def _scan_app_paths() -> dict[str, InstalledApp]:
    """Every program the registry's App Paths names (``HKLM`` then ``HKCU``), keyed by its
    own file name. The same record Excel and Word were already found through, read for
    every subkey instead of four named ones."""
    import winreg

    found: dict[str, InstalledApp] = {}
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            app_paths = winreg.OpenKey(root, _APP_PATHS)
        except OSError:
            continue
        with app_paths:
            index = 0
            while True:
                try:
                    name = winreg.EnumKey(app_paths, index)
                except OSError:
                    break
                index += 1
                try:
                    with winreg.OpenKey(app_paths, name) as entry:
                        value, _ = winreg.QueryValueEx(entry, "")
                except OSError:
                    continue
                path = Path(str(value).strip().strip('"'))
                if not (path.is_file() and path.suffix.lower() == ".exe"):
                    continue
                if _is_uninstaller(path.stem):
                    continue
                label = path.stem.replace("_", " ").replace("-", " ").strip().title()
                found.setdefault(_normalise_name(path.stem), InstalledApp(label, path, "app_paths"))
    return found


def _start_menu_folders() -> list[Path]:
    folders = []
    for variable in ("PROGRAMDATA", "APPDATA"):
        base = os.environ.get(variable)
        if base:
            folders.append(Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    return folders


def _scan_start_menu() -> dict[str, InstalledApp]:
    """Every shortcut the Start Menu itself shows (the shared one, then the person's own),
    resolved to its target — the friendliest source of names, because the shortcut's own
    file name is what a person would actually say. Needs ``pywin32`` (the optional
    ``desktop`` group, already used for Office COM); skipped, never refused, without it.
    COM is initialised for the calling thread, which may be the catalog's background refresh.
    Uninstallers are left out; a shortcut with its own arguments is kept as the shortcut."""
    try:
        import pythoncom
        import win32com.client
    except ImportError:
        return {}

    pythoncom.CoInitialize()
    try:
        # In its own frame, so every COM object is released before COM is uninitialised.
        return _read_start_menu(win32com.client.Dispatch)
    finally:
        pythoncom.CoUninitialize()


def _read_start_menu(dispatch: Any) -> dict[str, InstalledApp]:
    shell = dispatch("WScript.Shell")
    found: dict[str, InstalledApp] = {}
    for folder in _start_menu_folders():
        if not folder.is_dir():
            continue
        for link in folder.rglob("*.lnk"):
            try:
                shortcut = shell.CreateShortCut(str(link))
                target = Path(shortcut.TargetPath)
                arguments = str(shortcut.Arguments or "").strip()
                del shortcut
            except Exception:  # noqa: BLE001, S112 - an unreadable shortcut is skipped, not fatal
                continue
            if not (target.is_file() and target.suffix.lower() == ".exe"):
                continue
            if _is_uninstaller(link.stem, target.stem):
                continue
            found.setdefault(
                _normalise_name(link.stem),
                InstalledApp(link.stem, target, "start_menu", link if arguments else None),
            )
    return found


_CATALOG_CACHE_TTL_S = 300  # 5 minutes: short enough that a fresh install is found soon


def _catalog_cache_path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "apps" / "catalog_cache.json"


_CATALOG_VERSION = 2  # 2: shortcuts with arguments, no uninstallers (an older cache is rebuilt)
_MEMO: dict[Path, tuple[int, float, dict[str, InstalledApp]]] = {}  # path -> (mtime, at, apps)
_REFRESHING: set[Path] = set()
_CATALOG_LOCK = threading.Lock()


def _write_json_atomically(path: Path, data: Any) -> None:
    """Write ``data`` so a reader never sees half a file: a sibling temporary file, then one
    rename over the old one (a crash mid-write leaves the old file whole)."""
    import json

    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    partial.write_text(json.dumps(data), encoding="utf-8")
    partial.replace(path)


def _read_catalog(path: Path) -> tuple[float, dict[str, InstalledApp]] | None:
    """The cached catalog and when it was made, or None (missing, damaged, an old version).
    Read from disk only when the file changed: a request names applications several times."""
    import json

    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return None
    memo = _MEMO.get(path)
    if memo is not None and memo[0] == mtime:
        return memo[1], memo[2]
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("version") != _CATALOG_VERSION:
            return None
        found = {
            key: InstalledApp(entry["label"], Path(entry["executable"]), entry["source"],
                              Path(entry["shortcut"]) if entry.get("shortcut") else None)
            for key, entry in payload["apps"].items()
        }  # fmt: skip
        at = float(payload["at"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    _MEMO[path] = (mtime, at, found)
    return at, found


def _scan_and_store(path: Path, app_paths: Any, start_menu: Any) -> dict[str, InstalledApp]:
    import time

    found = dict(app_paths())
    found.update(start_menu())
    with contextlib.suppress(OSError):  # a catalog that cannot be saved is rescanned next time
        _write_json_atomically(path, {
            "version": _CATALOG_VERSION,
            "at": time.time(),
            "apps": {
                key: {"label": app.label, "executable": str(app.executable),
                      "source": app.source,
                      "shortcut": str(app.shortcut) if app.shortcut else None}
                for key, app in found.items()
            },
        })  # fmt: skip
    return found


def _start_refresh(path: Path, app_paths: Any, start_menu: Any) -> None:
    """Rescan in the background, at most one at a time per cache file; the request that
    noticed the catalog was old is answered from it meanwhile (tests replace this)."""
    with _CATALOG_LOCK:
        if path in _REFRESHING:
            return
        _REFRESHING.add(path)

    def refresh() -> None:
        try:
            _scan_and_store(path, app_paths, start_menu)
        except Exception:  # noqa: BLE001, S110 - a failed rescan keeps the catalog it had
            pass
        finally:
            with _CATALOG_LOCK:
                _REFRESHING.discard(path)

    threading.Thread(target=refresh, name="vesper-app-catalog", daemon=True).start()


def installed_applications(
    *,
    app_paths: Any = _scan_app_paths,
    start_menu: Any = _scan_start_menu,
    cache_path: Path | None = None,
    max_age_s: float = _CATALOG_CACHE_TTL_S,
    wait: bool = False,
) -> dict[str, InstalledApp]:
    """Every application vesper can open by name, keyed by its normalised name.

    **Measured 2026-10-03, this machine**: App Paths alone is fast (15.7 ms, 42 entries);
    the Start Menu's shortcuts, resolved one COM call at a time, are not (1,191.5 ms, 130
    entries) — the first docstring here claimed "under 150 ms" without having measured it,
    which was wrong by almost an order of magnitude. So the merged result is cached to disk
    for ``max_age_s`` (five minutes), and **a scan never runs on a request** once a catalog
    exists (Phase 5 review, 2026-10-04: the resolver reads ``intent.needs`` on every request,
    and the first request after the five minutes paid the whole scan, 252 ms measured, on
    the always-run path): an older catalog is answered at once and rescanned in the
    background, so a newly installed application is found within about five minutes. Only
    the very first use, with no catalog at all, scans while it waits (``wait`` forces that,
    for tests). Start Menu shortcuts win the label where both records name the same program,
    because that is the name a person would say.
    """
    import time

    path = cache_path or _catalog_cache_path()
    cached = None if wait else _read_catalog(path)
    if cached is not None:
        at, found = cached
        if time.time() - at >= max_age_s:
            _start_refresh(path, app_paths, start_menu)
        return found
    return _scan_and_store(path, app_paths, start_menu)


def resolve_application_name(name: str) -> str | None:
    """The catalog key for ``name`` — one of the four curated keys, or a live one — or
    ``None`` when nothing by that exact name (folded for case and punctuation only) can be
    found. No partial or fuzzy match: "code" never silently becomes "visual studio code"."""
    normalised = _normalise_name(name)
    if not normalised:
        return None
    for key in APPLICATIONS:
        if _normalise_name(key) == normalised:
            return key
    for key, app in installed_applications().items():
        if key == normalised or _normalise_name(app.label) == normalised:
            return key
    return None


def application_path(key: str) -> Path | None:
    """Where the application is installed: the curated lookup for one of the four, else a
    live look in the installed-applications catalog. ``None`` if it cannot be found by
    either — never ``PATH``, never a guess."""
    if key in APPLICATIONS:
        return _curated_application_path(key)
    found = installed_applications().get(key)
    return found.executable if found else None


def application_shortcut(key: str) -> Path | None:
    """The Start Menu shortcut to launch instead of the bare executable, when the shortcut
    carries its own arguments (a browser's web app); None for every other application."""
    if key in APPLICATIONS:
        return None
    found = installed_applications().get(key)
    return found.shortcut if found is not None else None


def application_label_and_handles(key: str) -> tuple[str, frozenset[str] | None]:
    """The name to show, and (for the curated four only) the file types it is asked to
    open. ``None`` handles means no restriction is known: a file named alongside a live-
    catalog application is opened with it on the person's own explicit word, after the same
    dangerous-type refusal (``_refuse_type``) every open already goes through."""
    if key in APPLICATIONS:
        app = APPLICATIONS[key]
        return app.label, app.handles
    found = installed_applications().get(key)
    return (found.label, None) if found is not None else (key, None)


# ------------------------------------------------------------------ "forget about" an application
def _forgotten_path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "apps" / "forgotten.json"


def forgotten_apps(path: Path | None = None) -> set[str]:
    """Catalog keys of applications the person said to forget. Checked before anything else
    opens by name; forgetting changes nothing about the application itself, and is reversed
    by asking to open it (or add it back) again."""
    import json

    found = path or _forgotten_path()
    if not found.is_file():
        return set()
    try:
        return set(json.loads(found.read_text(encoding="utf-8")))
    except (ValueError, OSError):
        return set()


def forget_application(key: str, path: Path | None = None) -> None:
    # Atomically: a list half-written by a crash would read as empty, and every forgotten
    # application would silently become openable again.
    found = path or _forgotten_path()
    _write_json_atomically(found, sorted(forgotten_apps(found) | {key}))


def unforget_application(key: str, path: Path | None = None) -> None:
    found = path or _forgotten_path()
    _write_json_atomically(found, sorted(forgotten_apps(found) - {key}))


@dataclass(slots=True)
class ForgetPlan:
    """What will change in the "forget about an application" list. Nothing has changed yet."""

    application: str = ""
    label: str = ""
    restore: bool = False
    already: bool = False  # already forgotten, or already not forgotten: nothing to do


def plan_forget(application: str = NONE, restore: bool = False) -> ForgetPlan:
    """Add or remove one catalog key from the "forget about" list. ``application`` is
    already a catalog key (``resolve_application_name`` has checked it exists); this
    never invents one, and it changes nothing about the application itself — only
    whether ``app.open`` will refuse it by name."""
    if application == NONE or not application:
        raise PlanError("say which application to forget, or to stop forgetting")
    label, _ = application_label_and_handles(application)
    currently = application in forgotten_apps()
    if restore and not currently:
        return ForgetPlan(application, label, restore=True, already=True)
    if not restore and currently:
        return ForgetPlan(application, label, restore=False, already=True)
    return ForgetPlan(application, label, restore=restore, already=False)


class ForgetAction:
    """An ACTION handler for the "forget about an application" list. Calling it plans;
    ``apply`` writes the change. Nothing on the person's own files, and nothing about the
    application itself — only vesper's own small record of what to leave alone."""

    def __call__(self, **params: Any) -> ForgetPlan:
        return self.plan(**params)

    def plan(self, **params: Any) -> ForgetPlan:
        return plan_forget(**params)

    def apply(self, plan: ForgetPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        if not plan.already:
            if plan.restore:
                unforget_application(plan.application)
            else:
                forget_application(plan.application)
        return {
            "application": plan.application,
            "label": plan.label,
            "restored": plan.restore,
            "already": plan.already,
        }


forget_app = ForgetAction()


class AllowAction(ForgetAction):
    """``app.allow``: the same denylist, always restoring. A separate capability, not a
    parameter, because a boolean read from the words ("forget" vs. "add back") is exactly
    the kind of guess this module does not make elsewhere."""

    def plan(self, **params: Any) -> ForgetPlan:
        return plan_forget(application=params.get("application", NONE), restore=True)


allow_app = AllowAction()


@dataclass(slots=True)
class OpenPlan:
    """What will be opened, exactly, and how. Nothing has been opened."""

    changes: list[Change] = field(default_factory=list)
    launches: list[tuple[Path, Path | None]] = field(default_factory=list)  # (target, exe)
    params: dict[str, str] = field(default_factory=dict)


def plan_open(path: str = "", application: str = NONE) -> OpenPlan:
    """The one thing that will be opened; refused, with the reason, if it must not be.

    ``application`` is a catalog key (``resolve_application_name`` has already turned the
    person's words into one, or refused if nothing matched) — never raw, untrusted text.
    """
    if not path and application == NONE:
        raise PlanError("say what to open: a file, a folder, or a named application")
    if application != NONE and application in forgotten_apps():
        label, _ = application_label_and_handles(application)
        raise PlanError(f"you asked me to forget {label}; say to add it back to undo that")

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
            label, _ = application_label_and_handles(application)
            raise PlanError(f"{label} opens files, not the folder {target}")

    exe: Path | None = None
    label: str | None = None
    if application != NONE:
        label, handles = application_label_and_handles(application)
        if handles is not None and target is not None and target.suffix.lower() not in handles:
            raise PlanError(f"{label} is not asked to open {target.suffix or 'this'} files")
        exe = application_path(application)
        if exe is None:
            raise PlanError(f"{label} is not installed on this machine (no registered path)")
        shortcut = application_shortcut(application)
        if shortcut is not None:
            if target is not None:
                raise PlanError(f"{label} is a shortcut that opens {label} itself, not files")
            exe = shortcut  # launched as the Start menu launches it, with its own arguments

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
        os.startfile(str(exe))  # noqa: S606  the application itself, from App Paths or its own Start Menu shortcut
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
