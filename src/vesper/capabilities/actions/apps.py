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
import contextvars
import os
import re
import subprocess
import threading
from collections.abc import Iterator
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
    executable: Path | None  # None: an app only Start's own list knows (a Store app)
    source: str  # "app_paths" | "start_menu" | "start_apps"
    # A Start Menu shortcut that carries its own arguments (a browser's web app: Google Docs
    # is chrome_proxy.exe with an --app-id) is launched as the shortcut itself, as the Start
    # menu does: its bare executable would open something else (a plain browser window).
    shortcut: Path | None = None
    # Start's own id for it (shell:AppsFolder, 2026-10-25): how Start itself starts it. A Store
    # app (Camera, Calculator) has only this: there is no executable vesper could run alone.
    app_id: str | None = None
    kind: str = "desktop"  # "desktop" | "store" | "web_app" (a browser's web app: the site)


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
                InstalledApp(link.stem, target, "start_menu", link if arguments else None,
                             kind="web_app" if _web_app_shortcut(target, link) else "desktop"),
            )  # fmt: skip
    return found


def _web_app_shortcut(target: Path, link: Path) -> bool:
    """A browser's web app ("Chrome Apps", chrome_proxy.exe): the website itself, not an app."""
    lowered = str(link).lower()
    return target.name.lower() in ("chrome_proxy.exe", "msedge_proxy.exe") or any(
        folder in lowered for folder in ("\\chrome apps\\", "\\edge apps\\")
    )


# Start -> All apps (2026-10-25, the owner's "open camera"): shell:AppsFolder, the list Windows'
# own Start menu shows. Store apps (Camera, Calculator, Settings, Photos, the Store, Clock) are in
# neither App Paths nor the Start Menu's shortcut folders; 95 names here were only in this list.
_APPS_FOLDER = "shell:::{4234d49b-0245-4df3-b780-3893943456e1}"  # FOLDERID_AppsFolder
START_PREFIX = "shell:AppsFolder\\"
_KNOWN_FOLDER = re.compile(r"^\{(?P<guid>[0-9A-Fa-f-]{36})\}\\(?P<rest>.+)$")
_DRIVE_PATH = re.compile(r"^[A-Za-z]:\\")
_LINK = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")  # a web address in Start: a link, not an app
_DOCUMENT = re.compile(r"\.(?:chm|html?|txt|pdf|url|rtf|md|xml|ini|log|lnk|msc|cpl)$", re.I)


def start_address(app_id: str) -> Path:
    """Where Start starts an app it lists: the shell's own address for it, opened with the
    shell's "open" exactly as Start does (``shell:AppsFolder\\<id>``). Not a file: nothing is
    run by path, and an id is only ever one Start listed."""
    return Path(START_PREFIX + app_id)


def is_start_address(target: Path | str) -> bool:
    return str(target).lower().startswith(START_PREFIX.lower())


def _scan_start_apps() -> dict[str, InstalledApp]:
    """Every app Start -> All apps shows, keyed by its normalised name, through the shell's own
    folder interface (pywin32's ``win32com.shell``, the optional ``desktop`` group; skipped,
    never refused, without it). **Measured 2026-10-25, this machine, on battery**: 228 entries
    in about 2.5 s, all of it the shell building its list (each name and id costs ~0.01 ms), so
    it runs only in the catalog's scan, never on a request. COM is initialised for the calling
    thread, which may be the catalog's background refresh."""
    try:
        import pythoncom
        from win32com.shell import shell, shellcon
    except ImportError:
        return {}

    pythoncom.CoInitialize()
    try:
        # In its own frame, so every COM object is released before COM is uninitialised.
        entries = _read_start_apps(shell, shellcon)
    finally:
        pythoncom.CoUninitialize()
    return _start_apps_from(entries, known_folder=_known_folder)


def _read_start_apps(shell: Any, shellcon: Any) -> list[tuple[str, str]]:
    desktop = shell.SHGetDesktopFolder()
    _, pidl, _ = desktop.ParseDisplayName(0, None, _APPS_FOLDER)
    folder = desktop.BindToObject(pidl, None, shell.IID_IShellFolder)
    found = []
    for child in folder.EnumObjects(0, shellcon.SHCONTF_NONFOLDERS | shellcon.SHCONTF_FOLDERS):
        name = folder.GetDisplayNameOf(child, shellcon.SHGDN_NORMAL)
        app_id = folder.GetDisplayNameOf(child, shellcon.SHGDN_FORPARSING | shellcon.SHGDN_INFOLDER)
        found.append((str(name or ""), str(app_id or "")))
    return found


def _known_folder(guid: str) -> Path | None:
    """A known folder's path ("{6D809377-...}" is Program Files), as Start's ids name them."""
    try:
        import pywintypes
        from win32com.shell import shell

        return Path(shell.SHGetKnownFolderPath(pywintypes.IID("{" + guid + "}")))
    except Exception:  # noqa: BLE001 - an unknown folder: the app is still started by its id
        return None


def _start_apps_from(entries: Any, *, known_folder: Any) -> dict[str, InstalledApp]:
    """Start's entries as applications: every one is started by its own id, as Start starts
    it. Left out: a web address (a link Start shows), a document (help files, manuals), an
    uninstaller, an entry without a name. A Store app's id carries "!" (family!application); a
    browser's web app's carries "_crx_" (Chrome and Edge web apps): the website, not an app."""
    found: dict[str, InstalledApp] = {}
    for raw_name, raw_id in entries:
        name, app_id = str(raw_name).strip(), str(raw_id).strip()
        if not name or not app_id or _LINK.match(app_id) or _DOCUMENT.search(app_id):
            continue
        stem = Path(app_id.rsplit("\\", 1)[-1]).stem
        if _is_uninstaller(name, stem):
            continue
        if "_crx_" in app_id.lower():
            kind = "web_app"
        elif "!" in app_id:
            kind = "store"
        else:
            kind = "desktop"
        executable = None if kind == "store" else _start_executable(app_id, known_folder)
        found.setdefault(
            _normalise_name(name),
            InstalledApp(name, executable, "start_apps", app_id=app_id, kind=kind),
        )
    return found


def _start_executable(app_id: str, known_folder: Any) -> Path | None:
    """The program behind a desktop entry, when its id names one ("C:\\...\\app.exe", or a
    known folder and a path in it); None for an id Start alone resolves."""
    named = _KNOWN_FOLDER.match(app_id)
    if named is not None:
        base = known_folder(named.group("guid"))
        path = base / named.group("rest") if base is not None else None
    elif _DRIVE_PATH.match(app_id):
        path = Path(app_id)
    else:
        return None
    return path if path is not None and path.suffix.lower() == ".exe" else None


_CATALOG_CACHE_TTL_S = 300  # 5 minutes: short enough that a fresh install is found soon


def _catalog_cache_path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "apps" / "catalog_cache.json"


# 2: shortcuts with arguments, no uninstallers. 3 (2026-10-25): Start's own list, an app's id and
# kind, and the marks it was made with. A version-2 catalog is served while a refresh brings it up
# to date (it lacks only Start's list); anything older is rebuilt.
_CATALOG_VERSION = 3
_SERVED_VERSIONS = (2, 3)
# path -> (mtime, at, apps, version, marks)
_MEMO: dict[Path, tuple[int, float, dict[str, InstalledApp], int, list[Any]]] = {}
_REFRESHING: dict[Path, threading.Thread] = {}
_CATALOG_LOCK = threading.Lock()
MISS_WAIT_S = 8.0  # at most, for a refresh a name was not found in (a full scan: ~4 s on battery)

# What changes when an application is installed or removed (2026-10-25): the last-write times of
# App Paths (machine and user) and of the Store's own list of packages, and the times of the Start
# Menu's two Programs folders (a new shortcut or folder there). A catalog made with other marks is
# behind: it is refreshed at once, not five minutes later, and a name not found waits for that.
_MARK_KEYS = (
    ("HKEY_LOCAL_MACHINE", _APP_PATHS),
    ("HKEY_CURRENT_USER", _APP_PATHS),
    ("HKEY_CURRENT_USER", r"Software\Classes\Local Settings\Software\Microsoft\Windows"
                          r"\CurrentVersion\AppModel\Repository\Packages"),
)  # fmt: skip
_MARKS_EVERY_S = 1.0  # read at most once a second: a request reads the catalog several times
_MARKS_MEMO: list[Any] = [0.0, None]


def _marks() -> list[Any]:
    """The marks above, read now (or within the last second). Three registry reads and two
    folder times; an unreadable one is None, which is still compared."""
    import time

    try:
        import winreg
    except ImportError:  # not Windows: no records to watch
        return []
    now = time.monotonic()
    if _MARKS_MEMO[1] is not None and now - _MARKS_MEMO[0] < _MARKS_EVERY_S:
        return list(_MARKS_MEMO[1])
    found: list[Any] = []
    for root, sub in _MARK_KEYS:
        try:
            with winreg.OpenKey(getattr(winreg, root), sub) as key:
                found.append(winreg.QueryInfoKey(key)[2])
        except OSError:
            found.append(None)
    for folder in _start_menu_folders():
        try:
            found.append(folder.stat().st_mtime_ns)
        except OSError:
            found.append(None)
    _MARKS_MEMO[:] = [now, tuple(found)]
    return found


class Catalog(dict):
    """The applications vesper can open by name, keyed by normalised name, as last scanned.

    ``behind``: Windows' records changed since that scan (an application installed or removed),
    or it was made before Start's own list was read. Its refresh is then already running, and
    ``settle`` waits for it: a name not found is looked for again in the refreshed catalog
    ("open zoom" a minute after installing Zoom; "open camera" the first time after this)."""

    def __init__(self, apps: Any = (), *, behind: bool = False, path: Path | None = None,
                 refresh: threading.Thread | None = None) -> None:  # fmt: skip
        super().__init__(apps)
        self.behind = behind
        self._path = path
        self._refresh = refresh

    def settle(self, timeout: float) -> "Catalog":
        if not self.behind or self._path is None:
            return self
        if self._refresh is not None:
            self._refresh.join(timeout)
        cached = _read_catalog(self._path)
        return Catalog(cached[1], path=self._path) if cached is not None else self


def _write_json_atomically(path: Path, data: Any) -> None:
    """Write ``data`` so a reader never sees half a file: a sibling temporary file, then one
    rename over the old one (a crash mid-write leaves the old file whole)."""
    import json

    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    partial.write_text(json.dumps(data), encoding="utf-8")
    partial.replace(path)


def _read_catalog(path: Path) -> tuple[float, dict[str, InstalledApp], int, list[Any]] | None:
    """The cached catalog: when it was made, its applications, its version and the marks it was
    made with; None when missing, damaged or too old to serve. Read from disk only when the file
    changed: a request names applications several times."""
    import json

    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return None
    memo = _MEMO.get(path)
    if memo is not None and memo[0] == mtime:
        return memo[1], memo[2], memo[3], memo[4]
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        version = payload.get("version")
        if version not in _SERVED_VERSIONS:
            return None
        found = {key: _entry_from_json(entry) for key, entry in payload["apps"].items()}
        at = float(payload["at"])
        made_with = list(payload.get("marks") or [])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    _MEMO[path] = (mtime, at, found, int(version), made_with)
    return at, found, int(version), made_with


def _entry_from_json(entry: dict[str, Any]) -> InstalledApp:
    executable = entry.get("executable")
    return InstalledApp(
        entry["label"], Path(executable) if executable else None, entry["source"],
        Path(entry["shortcut"]) if entry.get("shortcut") else None,
        app_id=entry.get("app_id") or None, kind=entry.get("kind") or "desktop",
    )  # fmt: skip


def _scan_and_store(path: Path, app_paths: Any, start_menu: Any, start_apps: Any,
                    marks: Any) -> dict[str, InstalledApp]:  # fmt: skip
    import time

    made_with = list(marks())  # read first: a change during the scan is seen the next time
    # Start's own list first, then the two records that name an executable: where both know
    # an app, its executable (and its shortcut's label) win, so a file can be opened with it.
    found = dict(start_apps())
    found.update(app_paths())
    found.update(start_menu())
    with contextlib.suppress(OSError):  # a catalog that cannot be saved is rescanned next time
        _write_json_atomically(path, {
            "version": _CATALOG_VERSION,
            "at": time.time(),
            "marks": made_with,
            "apps": {
                key: {"label": app.label,
                      "executable": str(app.executable) if app.executable else None,
                      "source": app.source,
                      "shortcut": str(app.shortcut) if app.shortcut else None,
                      "app_id": app.app_id, "kind": app.kind}
                for key, app in found.items()
            },
        })  # fmt: skip
    return found


def _start_refresh(path: Path, app_paths: Any, start_menu: Any, start_apps: Any,
                   marks: Any) -> threading.Thread | None:  # fmt: skip
    """Rescan in the background, at most one at a time per cache file; the request that
    noticed the catalog was old or behind is answered from it meanwhile (tests replace this).
    The running refresh is returned, so a name not found can wait for it."""
    with _CATALOG_LOCK:
        running = _REFRESHING.get(path)
        if running is not None and running.is_alive():
            return running

        def refresh() -> None:
            try:
                _scan_and_store(path, app_paths, start_menu, start_apps, marks)
            except Exception:  # noqa: BLE001, S110 - a failed rescan keeps the catalog it had
                pass
            finally:
                with _CATALOG_LOCK:
                    if _REFRESHING.get(path) is threading.current_thread():
                        del _REFRESHING[path]

        thread = threading.Thread(target=refresh, name="vesper-app-catalog", daemon=True)
        _REFRESHING[path] = thread
    thread.start()
    return thread


def installed_applications(
    *,
    app_paths: Any = _scan_app_paths,
    start_menu: Any = _scan_start_menu,
    start_apps: Any = _scan_start_apps,
    marks: Any = _marks,
    cache_path: Path | None = None,
    max_age_s: float = _CATALOG_CACHE_TTL_S,
    wait: bool = False,
) -> Catalog:
    """Every application vesper can open by name, keyed by its normalised name.

    **Measured 2026-10-03, this machine**: App Paths alone is fast (15.7 ms, 42 entries);
    the Start Menu's shortcuts, resolved one COM call at a time, are not (1,191.5 ms, 130
    entries) — the first docstring here claimed "under 150 ms" without having measured it,
    which was wrong by almost an order of magnitude. So the merged result is cached to disk
    for ``max_age_s`` (five minutes), and **a scan never runs on a request** once a catalog
    exists (Phase 5 review, 2026-10-04: the resolver reads ``intent.needs`` on every request,
    and the first request after the five minutes paid the whole scan, 252 ms measured, on
    the always-run path): an older catalog is answered at once and rescanned in the
    background. Only the very first use, with no catalog at all, scans while it waits
    (``wait`` forces that, for tests). Start Menu shortcuts win the label where both records
    name the same program, because that is the name a person would say.

    **Start's own list** (2026-10-25: ``start_apps``, 228 entries here, about 2.5 s more per
    scan) adds every Store app. **An install is noticed at once**: ``marks`` (about 0.2 ms,
    at most once a second) differ from the catalog's, so it is ``behind`` and refreshed now.
    """
    import time

    path = cache_path or _catalog_cache_path()
    cached = None if wait else _read_catalog(path)
    if cached is not None:
        at, found, version, made_with = cached
        behind = version < _CATALOG_VERSION or list(marks()) != made_with
        refresh = None
        if behind or time.time() - at >= max_age_s:
            refresh = _start_refresh(path, app_paths, start_menu, start_apps, marks)
        return Catalog(found, behind=behind, path=path, refresh=refresh)
    return Catalog(_scan_and_store(path, app_paths, start_menu, start_apps, marks), path=path)


_LIVE_CATALOG: contextvars.ContextVar[bool] = contextvars.ContextVar("live_apps", default=True)


@contextlib.contextmanager
def curated_only() -> Iterator[None]:
    """Within it, an application is known by name only if it is one of the curated four, never
    one installed on this machine: for checks whose answer must not depend on the machine (the
    registry's trigger collision check, 2026-10-25)."""
    token = _LIVE_CATALOG.set(False)
    try:
        yield
    finally:
        _LIVE_CATALOG.reset(token)


def _named(catalog: dict[str, InstalledApp], normalised: str) -> str | None:
    for key, app in catalog.items():
        if key == normalised or _normalise_name(app.label) == normalised:
            return key
    return None


def resolve_application_name(name: str) -> str | None:
    """The catalog key for ``name`` — one of the four curated keys, or a live one — or
    ``None`` when nothing by that exact name (folded for case and punctuation only) can be
    found. No partial or fuzzy match: "code" never silently becomes "visual studio code".
    A name not found while the catalog is behind (something was installed or removed since
    it was made) is looked for again once its refresh is done, up to ``MISS_WAIT_S``."""
    normalised = _normalise_name(name)
    if not normalised:
        return None
    for key in APPLICATIONS:
        if _normalise_name(key) == normalised:
            return key
    if not _LIVE_CATALOG.get():
        return None  # within curated_only(): nothing this machine has installed
    catalog = installed_applications()
    found = _named(catalog, normalised)
    if found is None and getattr(catalog, "behind", False):
        found = _named(catalog.settle(MISS_WAIT_S), normalised)
    return found


def _catalog_key(name: str) -> str:
    """``name`` as a catalog key: already one, or the person's word for one (the model reading
    "open camera" passes "camera" as said), else unchanged, for the plan to refuse by name."""
    if name in APPLICATIONS or name in installed_applications():
        return name
    return resolve_application_name(name) or name


def application_path(key: str) -> Path | None:
    """Where the application is installed: the curated lookup for one of the four, else a
    live look in the installed-applications catalog. ``None`` if it cannot be found by
    either — never ``PATH``, never a guess."""
    if key in APPLICATIONS:
        return _curated_application_path(key)
    found = installed_applications().get(key)
    return found.executable if found else None


def application_start_address(key: str) -> Path | None:
    """The address Start starts an app by, for an app only Start's own list knows (a Store app
    such as Camera); None for the curated four and for apps found through App Paths or a
    shortcut, which start from their own executable as before."""
    if key in APPLICATIONS:
        return None
    found = installed_applications().get(key)
    if found is None or found.source != "start_apps" or not found.app_id:
        return None
    return start_address(found.app_id)


def listed_in_start(target: Path | str) -> bool:
    """Whether the app at a Start address is still in the catalog (not uninstalled since)."""
    app_id = str(target)[len(START_PREFIX) :]
    return any(app.app_id == app_id for app in installed_applications().values())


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
    if application != NONE:
        application = _catalog_key(application)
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
        start = application_start_address(application)
        if start is not None:  # only Start lists it (a Store app): started as Start starts it
            exe = start
            if target is not None:  # a file goes only to a program on disk, never to an id
                exe = application_path(application)
                if exe is None or not exe.is_file():
                    raise PlanError(
                        f"{label} is a Store app, which vesper starts the way Start does but "
                        "cannot hand a file; open the file itself and Windows chooses its app"
                    )
        else:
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
