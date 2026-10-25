"""Working inside the apps on screen: what is in front, what it shows, and acting on it.

Built 2026-10-03 at the owner's request ("open excel and select a blank workbook"; "vesper
should see the interface it is working in"). The automation ladder (action-safety skill), and
why each tier here:

- **Tier 2, the application's own API (COM)** for Office: a new blank workbook, document or
  presentation is ``Workbooks.Add()`` / ``Documents.Add()`` / ``Presentations.Add()``. Tier 1
  (writing a file) cannot do it: the person wants the *running* application to show a new,
  unsaved document, which only the application can create.
- **Tier 3, the accessibility tree (Windows UI Automation)** for everything else: vesper reads
  the window's real controls (their names and kinds, as Windows exposes them to screen
  readers), finds the one the person named, and invokes it through its own pattern (Invoke,
  Select, Toggle, Expand). That is how vesper "sees" an interface. Tiers 1 and 2 cannot click a
  named button in an arbitrary application; nothing lower exists for it.
- **Tier 4 (screenshots, pixel coordinates) is never used.** When a control has no pattern,
  its own bounding rectangle, read from the accessibility tree, is clicked: the control's
  position as the application reports it, not a guess from an image.

Everything Windows-specific sits behind ``Desktop`` (the real one is ``WindowsDesktop``); tests
inject a fake through ``desktop.backend`` and never touch a real window. COM is initialised
per thread (vesper runs tasks on worker threads) and released in ``finally``.
"""

import contextlib
import difflib
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

# Programs vesper names by a friendly key. Any other program is known by its exe name.
APP_OF_EXE = {
    "excel.exe": "excel", "winword.exe": "word", "powerpnt.exe": "powerpoint",
    "notepad.exe": "notepad", "chrome.exe": "chrome", "msedge.exe": "edge",
    "firefox.exe": "firefox", "explorer.exe": "file explorer", "outlook.exe": "outlook",
    "code.exe": "vs code", "onenote.exe": "onenote", "teams.exe": "teams",
    "ms-teams.exe": "teams", "spotify.exe": "spotify", "calc.exe": "calculator",
    "calculatorapp.exe": "calculator", "mspaint.exe": "paint",
    # Store apps by their own process (2026-10-25); any other is found by its title.
    "windowscamera.exe": "camera", "systemsettings.exe": "settings",
    "winstore.app.exe": "microsoft store",
}  # fmt: skip
# A Store app's top-level window is a frame owned by this process; the app's own window, in its
# own process, is the frame's child (when the app is suspended or minimised, only the frame).
FRAME_HOST = "applicationframehost.exe"
_TITLE_PARTS = re.compile(r"\s+[-–—]\s+")
EXE_OF_APP = {app: exe for exe, app in APP_OF_EXE.items()}
# Windows the person talks to vesper from, never what they work in: ignored as "the app in front".
TERMINALS = frozenset({
    "windowsterminal.exe", "cmd.exe", "powershell.exe", "pwsh.exe", "conhost.exe",
    "openconsole.exe", "python.exe", "pythonw.exe",
})  # fmt: skip
# Windows' own shell surfaces: never "the app the person is working in".
SHELL = frozenset({
    "textinputhost.exe", "shellexperiencehost.exe", "searchhost.exe", "lockapp.exe",
    "startmenuexperiencehost.exe", "searchapp.exe", "systemsettingsbroker.exe",
})  # fmt: skip
OFFICE = {
    "excel": ("Excel.Application", "Blank workbook", "workbook"),
    "word": ("Word.Application", "Blank document", "document"),
    "powerpoint": ("PowerPoint.Application", "Blank Presentation", "presentation"),
}
# Kinds that take a click, not text: keystrokes sent to one would press it or move a menu.
NOT_TYPEABLE = frozenset({
    "Button", "SplitButton", "TabItem", "Tab", "MenuItem", "Menu", "MenuBar", "Hyperlink",
    "CheckBox", "RadioButton", "ListItem", "TreeItem", "ToolBar", "TitleBar", "ScrollBar",
    "Thumb", "Image", "StatusBar", "Header", "HeaderItem",
})  # fmt: skip
WAIT_S = 20.0  # how long a step waits for a window or a control to appear (apps start slowly)
_POLL_S = 0.4


class DesktopError(Exception):
    """A window or a control was not there, or did not respond. Nothing was changed."""


@dataclass(frozen=True, slots=True)
class Window:
    handle: int
    title: str
    exe: str  # lower-case file name, e.g. "excel.exe"
    pid: int

    @property
    def app(self) -> str:
        return APP_OF_EXE.get(self.exe, self.exe.removesuffix(".exe"))

    def describe(self) -> str:
        title = f" ({self.title[:60]})" if self.title else ""
        return f"{self.app.title() if self.app.islower() else self.app}{title}"


@dataclass(frozen=True, slots=True)
class Control:
    name: str
    kind: str  # "Button", "ListItem", "MenuItem", ...
    handle: Any = field(default=None, compare=False)  # the backend's own object


class Desktop(Protocol):
    def foreground(self) -> Window | None: ...
    def windows(self) -> list[Window]: ...
    def controls(self, window: Window, limit: int) -> list[Control]: ...
    def invoke(self, window: Window, control: Control) -> str: ...
    def type_text(self, window: Window, text: str) -> str | None: ...
    def activate(self, window: Window) -> None: ...
    def press_key(self, window: Window, keys: str) -> None: ...
    def office_new(self, app: str) -> str: ...

    # Optional (2026-10-16, browser.read_page): a browser page's text and its address.
    # def page_text(self, window: Window, limit: int) -> tuple[str, str]: ...


backend: Desktop | None = None  # tests inject a fake here


def get() -> Desktop:
    global backend
    if backend is None:
        backend = WindowsDesktop()
    return backend


# ------------------------------------------------------------------ which window
def app_key(name: str) -> str:
    """ "Excel", "microsoft excel", "excel.exe" -> "excel"."""
    words = name.lower().replace("microsoft ", "").replace("ms ", "").strip()
    return APP_OF_EXE.get(words, words.removesuffix(".exe"))


def working_window(app: str = "", desk: Desktop | None = None) -> Window | None:
    """The window a step acts on: the newest window of the named app, else the app in front
    (never a terminal: that is where the person talks to vesper)."""
    desk = desk or get()
    if app:
        key = app_key(app)
        windows = desk.windows()
        found = [w for w in windows if w.app == key or w.exe == EXE_OF_APP.get(key)]
        if not found:  # a Store app vesper knows no process name for: its window's title
            found = [w for w in windows
                     if w.exe not in TERMINALS | SHELL and _titled(w.title, app)]  # fmt: skip
        return found[0] if found else None
    front = desk.foreground()
    if front is not None and front.exe not in TERMINALS | SHELL:
        return front
    skip = TERMINALS | SHELL
    others = [w for w in desk.windows()
              if w.exe not in skip and w.title and w.title != "Program Manager"]  # fmt: skip
    return others[0] if others else None


def _titled(title: str, app: str) -> bool:
    """The window's title names the app: the whole of it ("Calculator"), or its last part, as
    Windows titles a document's window ("Untitled - Paint"). Never its first part: "camera -
    Word" is a Word document named camera."""
    wanted = _norm(app)
    if not wanted:
        return False
    parts = [part for part in _TITLE_PARTS.split(title) if part.strip()]
    return _norm(title) == wanted or (len(parts) > 1 and _norm(parts[-1]) == wanted)


def wait_for_window(app: str, desk: Desktop | None = None, timeout: float | None = None,
                    should_stop: Callable[[], bool] = lambda: False) -> Window:  # fmt: skip
    deadline = time.monotonic() + (WAIT_S if timeout is None else timeout)
    while True:
        window = working_window(app, desk)
        if window is not None:
            return window
        if time.monotonic() >= deadline or should_stop():
            what = f"no {app} window is open" if app else "no application window is in front"
            raise DesktopError(what)
        time.sleep(_POLL_S)


# ------------------------------------------------------------------ which control
_NOISE = re.compile(r"[^a-z0-9 ]+")


def _norm(text: str) -> str:
    return " ".join(_NOISE.sub(" ", text.lower()).split())


def match_score(wanted: str, name: str) -> float:
    """How well a control's name answers to the words: 1.0 exact, then prefix, containment,
    then a fuzzy ratio. Below 0.75 is no match."""
    a, b = _norm(wanted), _norm(name)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if b.startswith(a) or a.startswith(b):
        return 0.92 if min(len(a), len(b)) >= 3 else 0.0
    if f" {a} " in f" {b} ":
        return 0.85
    ratio = difflib.SequenceMatcher(None, a, b).ratio()
    return ratio if ratio >= 0.75 else 0.0


_PREFERRED = ("Button", "ListItem", "MenuItem", "TabItem", "Hyperlink", "TreeItem",
              "CheckBox", "RadioButton", "SplitButton", "ComboBox", "DataItem", "Edit")  # fmt: skip


def find_control(window: Window, wanted: str, desk: Desktop | None = None,
                 timeout: float | None = None, should_stop: Callable[[], bool] = lambda: False,
                 limit: int = 4000) -> tuple[Control, list[str]]:  # fmt: skip
    """The control the words name, waiting for it to appear. Returns it and the names seen.

    Interactive kinds win ties; an exact name beats a close one. A plain text label is a last
    resort (clicking it rarely does anything)."""
    desk = desk or get()
    deadline = time.monotonic() + (WAIT_S if timeout is None else timeout)
    seen: list[str] = []
    while True:
        controls = desk.controls(window, limit)
        seen = [c.name for c in controls if c.name]
        ranked = sorted(
            ((match_score(wanted, c.name), _rank(c.kind), c) for c in controls),
            key=lambda t: (-t[0], t[1]),
        )
        if ranked and ranked[0][0] > 0:
            return ranked[0][2], seen
        if time.monotonic() >= deadline or should_stop():
            close = difflib.get_close_matches(wanted, list(dict.fromkeys(seen)), n=5, cutoff=0.4)
            hint = f"; nearest: {', '.join(close)}" if close else ""
            raise DesktopError(f"nothing named '{wanted}' in {window.describe()}{hint}")
        time.sleep(_POLL_S)


def _rank(kind: str) -> int:
    return _PREFERRED.index(kind) if kind in _PREFERRED else len(_PREFERRED) + (kind == "Text")


# ------------------------------------------------------------------ the real Windows
class WindowsDesktop:
    """Win32 for windows, UI Automation for controls, COM for Office. Per-thread COM."""

    def __init__(self) -> None:
        self._local = threading.local()

    def _com(self) -> None:
        if not getattr(self._local, "ready", False):
            import pythoncom

            pythoncom.CoInitialize()  # released when the thread ends; one per thread
            self._local.ready = True

    def foreground(self) -> Window | None:
        """The top-level window in front. A pop-up (a ribbon's drop-down, a tooltip, a menu)
        is the foreground for a moment; its root owner is the application's real window
        (found 2026-10-03: typing went to an untitled Excel pop-up and reached no cell)."""
        import ctypes

        user32 = ctypes.windll.user32
        handle = user32.GetForegroundWindow()
        if not handle:
            return None
        root = user32.GetAncestor(handle, 3) or handle  # GA_ROOTOWNER
        window = self._window(root)
        return window if window is not None and window.title else None

    def windows(self) -> list[Window]:
        """Visible top-level windows with a title, front to back."""
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        found: list[Window] = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def each(handle: int, _: int) -> bool:
            if user32.IsWindowVisible(handle) and not user32.GetWindow(handle, 4):  # no owner
                window = self._window(handle)
                if window is not None and window.title:
                    found.append(window)
            return True

        user32.EnumWindows(each, 0)
        return found

    def _window(self, handle: int) -> Window | None:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        length = user32.GetWindowTextLengthW(handle)
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(handle, buffer, length + 1)
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(handle, ctypes.byref(pid))
        exe, owner = self._exe_of(pid.value), int(pid.value)
        if exe == FRAME_HOST:  # a Store app's frame: the app is the child in its own process
            child = user32.FindWindowExW(handle, None, "Windows.UI.Core.CoreWindow", None)
            hosted = wintypes.DWORD()
            if child and user32.GetWindowThreadProcessId(child, ctypes.byref(hosted)):
                exe, owner = self._exe_of(hosted.value) or exe, int(hosted.value)
        return Window(int(handle), buffer.value, exe, owner)

    @staticmethod
    def _exe_of(pid: int) -> str:
        """A process's program file name, lower-case ("excel.exe"); "" when it cannot be read."""
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        process = kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
        exe = ""
        if process:
            try:
                size = wintypes.DWORD(1024)
                path = ctypes.create_unicode_buffer(1024)
                if kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size)):
                    exe = path.value.rsplit("\\", 1)[-1].lower()
            finally:
                kernel32.CloseHandle(process)
        return exe

    def capture(self, window: Window) -> bytes:
        """The window's image as PNG bytes, for reading its text only (``core/ocr.py``: the
        screen fallback when UI Automation finds no named control). Never used to act: nothing
        here returns a position, and nothing that presses or types reads this."""
        import ctypes
        from ctypes import wintypes

        import numpy as np
        import pymupdf

        # Private library objects with declared types: the shared ``windll`` functions return a
        # 32-bit int by default, which could cut a 64-bit handle short.
        user32, gdi32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        user32.GetWindowDC.argtypes = [wintypes.HWND]
        user32.GetWindowDC.restype = wintypes.HDC
        user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
        gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
        gdi32.CreateCompatibleDC.restype = wintypes.HDC
        gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
        gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
        gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        gdi32.SelectObject.restype = wintypes.HGDIOBJ
        gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                                    ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]  # fmt: skip
        gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        gdi32.DeleteDC.argtypes = [wintypes.HDC]
        rect = wintypes.RECT()
        if not user32.GetWindowRect(window.handle, ctypes.byref(rect)):
            raise DesktopError(f"{window.describe()} has no size to read")
        width, height = rect.right - rect.left, rect.bottom - rect.top
        if width <= 0 or height <= 0 or width * height > 16_000_000:
            raise DesktopError(f"{window.describe()} cannot be read as an image")

        class BitmapInfoHeader(ctypes.Structure):
            _fields_ = [  # noqa: RUF012  ctypes reads this class attribute by design
                ("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long),
                ("biHeight", ctypes.c_long), ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", ctypes.c_long),
                ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]  # fmt: skip

        window_dc = user32.GetWindowDC(window.handle)
        if not window_dc:
            raise DesktopError(f"{window.describe()} cannot be read as an image")
        memory_dc = gdi32.CreateCompatibleDC(window_dc)
        bitmap = gdi32.CreateCompatibleBitmap(window_dc, width, height)
        try:
            if not memory_dc or not bitmap:
                raise DesktopError(f"{window.describe()} cannot be read as an image")
            gdi32.SelectObject(memory_dc, bitmap)
            user32.PrintWindow(window.handle, memory_dc, 2)  # PW_RENDERFULLCONTENT
            header = BitmapInfoHeader(ctypes.sizeof(BitmapInfoHeader), width, -height, 1, 32, 0)
            pixels = ctypes.create_string_buffer(width * height * 4)
            if not gdi32.GetDIBits(memory_dc, bitmap, 0, height, pixels, ctypes.byref(header), 0):
                raise DesktopError(f"{window.describe()} cannot be read as an image")
        finally:
            if bitmap:
                gdi32.DeleteObject(bitmap)
            if memory_dc:
                gdi32.DeleteDC(memory_dc)
            user32.ReleaseDC(window.handle, window_dc)
        rgb = np.frombuffer(pixels.raw, np.uint8).reshape(height, width, 4)[:, :, 2::-1]
        return pymupdf.Pixmap(pymupdf.csRGB, width, height, rgb.tobytes(), 0).tobytes("png")

    def controls(self, window: Window, limit: int, budget_s: float = 4.0) -> list[Control]:
        """The window's named controls, depth first. Applications add and remove controls
        while they are read (a browser does it constantly), so an element that vanishes is
        skipped, never fatal; the walk stops at ``limit`` controls or ``budget_s`` seconds."""
        import uiautomation as auto

        self._com()
        root = auto.ControlFromHandle(window.handle)
        if root is None:
            raise DesktopError(f"{window.describe()} has closed")
        found: list[Control] = []
        deadline = time.monotonic() + budget_s
        stack: list[tuple[Any, int]] = [(root, 0)]
        while stack and len(found) < limit and time.monotonic() < deadline:
            control, depth = stack.pop()
            try:
                name = (control.Name or "").strip()
                kind = control.ControlTypeName.removesuffix("Control")
            except Exception:  # noqa: BLE001, S112 - it vanished while being read
                continue
            if name:
                found.append(Control(name, kind, control))
            if depth >= 25:
                continue
            children: list[Any] = []
            # The rest of this branch may change underneath; what was read is kept.
            with contextlib.suppress(Exception):
                child = control.GetFirstChildControl()
                while child is not None:
                    children.append(child)
                    child = child.GetNextSiblingControl()
            stack.extend((c, depth + 1) for c in reversed(children))
        return found

    def minimized(self, window: Window) -> bool:
        import ctypes

        return bool(ctypes.windll.user32.IsIconic(window.handle))

    def invoke(self, window: Window, control: Control) -> str:
        """Press it the way the control itself supports; how it was done is returned."""
        self._com()
        target = control.handle
        for getter, action, how in (
            ("GetInvokePattern", "Invoke", "invoked"),
            ("GetSelectionItemPattern", "Select", "selected"),
            ("GetTogglePattern", "Toggle", "toggled"),
            ("GetExpandCollapsePattern", "Expand", "expanded"),
        ):
            try:
                pattern = getattr(target, getter)()
            except Exception:  # noqa: BLE001 - the control does not support this pattern
                pattern = None
            if pattern:
                try:
                    getattr(pattern, action)()
                    return how
                except Exception:  # noqa: BLE001, S112 - try the next way the control supports
                    continue
        # No pattern: its own reported rectangle, from the accessibility tree (never pixels).
        target.Click(simulateMove=False)
        return "clicked"

    def activate(self, window: Window) -> None:
        """Bring it to the front (restoring it when minimized), as the person would."""
        import uiautomation as auto

        self._com()
        control = auto.ControlFromHandle(window.handle)
        if control is not None:
            control.SetActive()
            with contextlib.suppress(Exception):  # some windows refuse focus; active is enough
                control.SetFocus()
            time.sleep(0.3)  # a restored window lays its controls out

    def _in_front(self, window: Window) -> None:
        """Bring ``window`` forward only when it is not already: re-activating moves the
        keyboard back to the app's default place, away from a field just clicked."""
        import ctypes

        user32 = ctypes.windll.user32
        front = user32.GetForegroundWindow()
        if not front or (user32.GetAncestor(front, 3) or front) != window.handle:
            self.activate(window)

    def _typing_target(self, window: Window) -> Any:
        """Where the keystrokes will go, checked: inside ``window`` and a place that takes
        text. Typing onto a button, tab or menu would press it (found 2026-10-03: after a tab
        was selected Excel's keyboard sat on the ribbon's PivotTable button)."""
        import uiautomation as auto

        focused = auto.GetFocusedControl()
        if focused is None:
            raise DesktopError(f"nothing in {window.describe()} has the keyboard")
        import ctypes

        owner = 0
        with contextlib.suppress(Exception):  # an element that vanished: judged by kind alone
            top = focused.GetTopLevelControl()
            handle = top.NativeWindowHandle if top is not None else 0
            # A dialog is a top-level window of its own, owned by the app's: compare owners.
            owner = (ctypes.windll.user32.GetAncestor(handle, 3) or handle) if handle else 0
        if owner not in (0, window.handle):
            raise DesktopError(f"the keyboard is in another window, not {window.describe()}")
        kind = focused.ControlTypeName.removesuffix("Control")
        if kind in NOT_TYPEABLE:
            raise DesktopError(
                f"the cursor is on '{focused.Name}' ({kind.lower()}), not in a place that takes "
                "text: click where the text should go first"
            )
        return focused

    def type_text(self, window: Window, text: str) -> str:
        import uiautomation as auto

        self._com()
        self._in_front(window)
        time.sleep(0.15)
        target = self._typing_target(window)
        # SendKeys reads {Key} as a key name; braces in the text are typed as themselves.
        escaped = text.replace("{", "{{}").replace("}", "{}}").replace("{{{}}", "{{}")
        auto.SendKeys(escaped, interval=0.005, waitTime=0.05)
        time.sleep(0.2)
        with contextlib.suppress(Exception):  # read back where the control lets it be read
            pattern = target.GetPattern(auto.PatternId.ValuePattern)
            if pattern is not None and text.strip() in (pattern.Value or ""):
                return "typed and read back"
        return "typed"

    def press_key(self, window: Window, keys: str) -> None:
        """One key from ``core/screen.KEYS`` (already in SendKeys' form, e.g. ``{Enter}``)."""
        import uiautomation as auto

        self._com()
        self._in_front(window)
        auto.SendKeys(keys, waitTime=0.05)

    def page_text(self, window: Window, limit: int) -> tuple[str, str]:
        """The page a browser window shows, as its own accessibility tree gives it: the text of
        its document (UI Automation's TextPattern, up to ``limit`` characters) and its address
        bar's value ("" when it cannot be read). Read-only: nothing is focused or pressed."""
        import uiautomation as auto

        self._com()
        root = auto.ControlFromHandle(window.handle)
        if root is None:
            raise DesktopError(f"{window.describe()} has closed")
        # A browser window holds several documents (measured 2026-10-16: six in Chrome, one per
        # tab or frame); only the page in front has its text. They are collected without
        # walking into them (a page's own tree is large), then the one named in the window's
        # title is read first.
        documents: list[Any] = []
        deadline = time.monotonic() + 4.0
        stack: list[tuple[Any, int]] = [(root, 0)]
        while stack and time.monotonic() < deadline:
            control, depth = stack.pop()
            try:
                kind = control.ControlTypeName
            except Exception:  # noqa: BLE001, S112 - it vanished while being read
                continue
            if kind == "DocumentControl":
                documents.append(control)
                continue
            if depth >= 30:
                continue
            children: list[Any] = []
            with contextlib.suppress(Exception):
                child = control.GetFirstChildControl()
                while child is not None:
                    children.append(child)
                    child = child.GetNextSiblingControl()
            stack.extend((c, depth + 1) for c in reversed(children))
        if not documents:
            raise DesktopError(f"no page is showing in {window.describe()}")

        def in_title(document: Any) -> int:
            with contextlib.suppress(Exception):
                name = (document.Name or "").strip()
                return 0 if name and name in window.title else 1
            return 1

        text = ""
        for document in sorted(documents, key=in_title):
            with contextlib.suppress(Exception):  # a document without a text pattern is skipped
                pattern = document.GetPattern(auto.PatternId.TextPattern)
                found = pattern.DocumentRange.GetText(limit) if pattern is not None else ""
                if found and found.strip():
                    text = found
                    break
        address = ""
        with contextlib.suppress(Exception):  # the address bar is a convenience, never needed
            bar = root.EditControl(searchDepth=16, RegexName=r"(?i)address|search with|location")
            if bar.Exists(maxSearchSeconds=0.5, searchIntervalSeconds=0.1):
                value = bar.GetValuePattern().Value or ""
                if re.match(r"(?i)^(?:https?://)?[\w.-]+\.[a-z]{2,}(?:[/?#:]|$)", value):
                    address = value if "://" in value else f"https://{value}"
        return text, address

    def office_new(self, app: str) -> str:
        """A new blank document in the running Office app (its start screen's Blank item when it
        shows one, else the app's own COM ``Add``); the app is started if it is not running."""
        progid, blank, _ = OFFICE[app]
        self._com()
        window = working_window(app, self)
        if window is not None:
            try:  # the start screen: press its own "Blank ..." item, as the person would
                control, _ = find_control(window, blank, self, timeout=1.5)
                if match_score(blank, control.name) >= 0.92:
                    self.invoke(window, control)
                    return f"pressed '{control.name}' in {window.describe()}"
            except DesktopError:
                pass
        import pythoncom
        import win32com.client

        try:
            office = win32com.client.GetActiveObject(progid)
        except pythoncom.com_error:
            office = win32com.client.Dispatch(progid)
        try:
            office.Visible = True
            if app == "excel":
                office.Workbooks.Add()
            elif app == "word":
                office.Documents.Add()
            else:
                office.Presentations.Add()
        finally:
            del office  # release the COM reference; the application stays open for the person
        return f"added a new {OFFICE[app][2]} through {app.title()}'s own interface"


# ------------------------------------------------------------------ watching what is in front
class ForegroundWatcher:
    """Polls the window in front (0.4 s) and reports each change of app; terminals ignored.

    Read-only: it never touches a window. The voice indicator uses it to show which app is in
    front (with a terminal in front, ``working_window`` takes the next window behind it)."""

    def __init__(self, on_change: Callable[[Window], None], desk: Desktop | None = None,
                 interval: float = _POLL_S) -> None:  # fmt: skip
        self.on_change = on_change
        self.desk = desk
        self.interval = interval
        self.current: Window | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def poll(self) -> Window | None:
        window = (self.desk or get()).foreground()
        if window is None or window.exe in TERMINALS | SHELL:
            return None
        if self.current is None or window.handle != self.current.handle:
            self.current = window
            self.on_change(window)
        return window

    def start(self) -> "ForegroundWatcher":
        def run() -> None:
            while not self._stop.wait(self.interval):
                try:
                    self.poll()
                except Exception:  # noqa: BLE001, S112 - a closing window between two calls
                    continue

        self._thread = threading.Thread(target=run, name="vesper-foreground", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
