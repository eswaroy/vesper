"""The on-screen vesper indicator (2026-10-03): is it listening, what is it doing, and where.

A small pill in the bottom-right corner, above the taskbar, always on top. **It never takes the
focus** (Windows' no-activate and tool-window styles): the person's clicks and keystrokes keep
going to their application, and ``ui.click`` / ``ui.type_text`` keep acting on it. It shows:

- grey "Say 'hey vesper'" while asleep; green "Listening" once woken;
- blue "Working: <step> (step n of m)" while tasks run, with how many;
- amber "On hold: ..." when a task is held;
- red "Confirm: <the plan, in a few words>" right as the gate is about to ask "Go ahead?"
  (2026-10-03) — so the plan is readable at a glance, not only in whatever vesper says or
  prints, before saying yes or no;
- the application in front, and a short highlight when the person switches applications, so
  they can see vesper noticed the new interface.

**The orb** (2026-10-19, decision 15 of documents/ui-frontend-decision.md, with the owner's yes
for this window): the pill's words become a capsule beside the orb (``OrbWindow``, the galaxy
glass with the four dots, drawn by ``cli/orbart.py``), which says the same in colour and motion:
waiting for "hey vesper", listening (moving with the voice), working, on hold, a question. The
capsule shows while a question waits or tasks run, for a few seconds after anything changes, and
while the pointer is over the orb. Without the orb (no Pillow, or the window cannot be made) the
pill is as it always was.

``label`` and ``orb_state`` are the pure parts (tested); ``Indicator`` is the Tk window, run on
the main thread; other threads post to it.
"""

import contextlib
import queue
import time
from collections.abc import Callable, Sequence
from types import SimpleNamespace
from typing import Any

COLOURS = {
    "sleeping": "#6b7280",
    "listening": "#15803d",
    "working": "#1d4ed8",
    "paused": "#b45309",
    "confirming": "#b91c1c",
    "flash": "#7c3aed",
}
PLAN_CHARS = 90  # how much of the plan sentence fits the pill
# The orb's frames while it moves: 10 a second, as the pill always updated. 15 measured about 2.8%
# of a core on battery (decision 15's corner budget is 2%); 10, about 2 (handover 4.17). Waiting
# for "vesper" may last for hours and only breathes: 5 a second.
ORB_FRAME_MS = 100
SLOW_FRAME_MS = {"standby": 200}


def frame_ms(state: str) -> int:
    """How long to wait before the orb's next frame in this state."""
    return SLOW_FRAME_MS.get(state, ORB_FRAME_MS)


CAPSULE_S = 3.2  # the words stay out this long after a change, then only the orb says it
OFF_SCREEN = -20000  # where the words wait while only the orb shows


def label(state: str, tasks: Sequence[Any] = (), app: str = "", detail: str = "") -> tuple[
    str, str
]:  # fmt: skip
    """(colour, text) for the pill. ``tasks`` are the conversation's active tasks; ``detail``
    is the plan sentence while ``state == "confirming"``, ignored otherwise."""
    where = f"  ·  {app}" if app else ""
    if state == "confirming" and detail:
        short = detail if len(detail) <= PLAN_CHARS else detail[: PLAN_CHARS - 1] + "…"
        return COLOURS["confirming"], f"vesper  ·  Confirm: {short}"
    active = [t for t in tasks if not getattr(t, "finished", False)]
    held = [t for t in active if getattr(t, "state", "") == "paused"]
    running = [t for t in active if getattr(t, "state", "") == "running"]
    if state == "sleeping" and not active:
        return COLOURS["sleeping"], f"vesper  ·  Say 'hey vesper'{where}"
    if running:
        more = f"  (+{len(active) - 1} more)" if len(active) > 1 else ""
        return COLOURS["working"], f"vesper  ·  Working: {running[0].describe()}{more}{where}"
    if held:
        return COLOURS["paused"], f"vesper  ·  On hold: {held[0].describe()}{where}"
    if active:
        return COLOURS["working"], f"vesper  ·  {len(active)} task(s) waiting{where}"
    return COLOURS["listening"], f"vesper  ·  Listening{where}"


def orb_state(state: str, tasks: Sequence[Any] = (), detail: str = "") -> str:
    """The orb's state for what ``label`` says: a question, working, on hold (amber, still),
    waiting for "hey vesper", or listening."""
    colour = label(state, tasks, "", detail)[0]
    states = {COLOURS["confirming"]: "question", COLOURS["working"]: "working",
              COLOURS["paused"]: "failed", COLOURS["sleeping"]: "standby"}  # fmt: skip
    return states.get(colour, "listening")


class Indicator:
    """The pill. Build and ``run`` it on the main thread; call the rest from anywhere."""

    def __init__(self) -> None:
        import tkinter as tk

        self._inbox: queue.Queue[Callable[[], None]] = queue.Queue()
        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        with contextlib.suppress(tk.TclError):
            self.root.attributes("-alpha", 0.92)
        self.text = tk.Label(self.root, text="vesper", fg="white", bg=COLOURS["sleeping"],
                             font=("Segoe UI", 10, "bold"), padx=14, pady=6)  # fmt: skip
        self.text.pack()
        self.state, self.tasks, self.app, self.detail = "sleeping", [], "", ""
        self.orb = make_orb(on_hover=self._hover)  # None: the pill as it always was
        self._level: float | None = None
        self._hovering = False
        self._shown_until = 0.0
        self._capsule_shown = False
        self._animating = False
        self.root.update_idletasks()
        self._no_focus()
        self._place()
        self._redraw()
        self.root.after(60, self._pump)

    # -- from any thread
    def post(self, function: Callable[[], None]) -> None:
        self._inbox.put(function)

    def set_state(self, state: str, detail: str = "") -> None:
        self.post(lambda: self._set(state=state, detail=detail))

    def set_tasks(self, tasks: Sequence[Any]) -> None:
        snapshot = list(tasks)
        self.post(lambda: self._set(tasks=snapshot))

    def set_app(self, app: str) -> None:
        self.post(lambda: self._switched(app))

    def set_level(self, level: float | None) -> None:
        """How loud the person is (0-1), while vesper listens: the orb's dots move with it."""
        self._level = level  # read by the Tk thread's next frame; a float is set atomically

    def close(self) -> None:
        self.post(self.root.quit)

    # -- on the Tk thread
    def run(self) -> None:
        self.root.mainloop()
        orb = getattr(self, "orb", None)
        if orb is not None:
            orb.close()
        with contextlib.suppress(Exception):
            self.root.destroy()

    def _set(
        self, *, state: str | None = None, tasks: Sequence[Any] | None = None, detail: str = ""
    ) -> None:
        if state is not None:
            self.state, self.detail = state, detail
        if tasks is not None:
            self.tasks = list(tasks)
            self.detail = ""  # a task update supersedes any pending "confirm" plan text
        self._redraw()

    def _switched(self, app: str) -> None:
        if app == self.app:
            return
        self.app = app
        self._redraw()
        self.text.configure(bg=COLOURS["flash"])  # the person sees vesper noticed the change
        self.root.after(900, self._redraw)

    def _redraw(self) -> None:
        colour, words = label(self.state, self.tasks, self.app, self.detail)
        self.text.configure(text=words[:110], bg=colour)
        orb = getattr(self, "orb", None)
        if orb is not None:
            now = orb_state(self.state, self.tasks, self.detail)
            if now != orb.state:
                self._shown_until = time.monotonic() + CAPSULE_S
            orb.set(now)
            self._capsule()
            self._animate()
        self.root.update_idletasks()
        self._place()

    # -- the orb and its capsule of words
    def _hover(self, inside: bool) -> None:
        self._hovering = inside
        self._capsule()

    def _capsule(self) -> None:
        """The words beside the orb: while a question waits or tasks run, a few seconds after a
        change, and while the pointer is on the orb. Shown and hidden by where it is placed, never
        by showing the window, which could take the keyboard from the person's application."""
        orb = getattr(self, "orb", None)
        if orb is None:
            return
        busy = orb.state in ("question", "working", "failed")
        shown = busy or self._hovering or time.monotonic() < self._shown_until
        if shown != self._capsule_shown:
            self._capsule_shown = shown
            self._place()
        if shown and not busy and not self._hovering:
            self.root.after(int(CAPSULE_S * 1000) + 50, self._capsule)

    def _animate(self) -> None:
        if self._animating or self.orb is None:
            return
        self._animating = True
        self.root.after(frame_ms(self.orb.state), self._frame)

    def _frame(self) -> None:
        orb = self.orb
        orb.level(self._level if orb.state == "listening" else None)
        if orb.tick():
            self.root.after(frame_ms(self.orb.state), self._frame)
        else:
            self._animating = False  # still: no frames until the state changes

    def _place(self) -> None:
        width, height = self.root.winfo_reqwidth(), self.root.winfo_reqheight()
        orb = getattr(self, "orb", None)
        if orb is not None and not self._capsule_shown:
            x, y = OFF_SCREEN, OFF_SCREEN  # the orb alone says it
        elif orb is not None:  # the words to the left of the orb, level with its middle
            left, top, _, bottom = orb.bounds()
            x, y = left - width - 6, (top + bottom) // 2 - height // 2
        else:
            x = self.root.winfo_screenwidth() - width - 16
            y = self.root.winfo_screenheight() - height - 64  # above the taskbar
        self.root.geometry(f"+{x}+{y}")

    def _no_focus(self) -> None:
        """Windows: never activate, no taskbar button, always on top."""
        import ctypes

        user32 = ctypes.windll.user32
        handle = user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
        style = user32.GetWindowLongW(handle, -20)  # GWL_EXSTYLE
        user32.SetWindowLongW(handle, -20, style | 0x08000000 | 0x00000080 | 0x00000008)

    def _pump(self) -> None:
        while True:
            try:
                function = self._inbox.get_nowait()
            except queue.Empty:
                break
            with contextlib.suppress(Exception):
                function()
        self.root.after(60, self._pump)


def make_orb(**callbacks: Any) -> "OrbWindow | None":
    """The orb's window, or None where it cannot be made (no Pillow, not Windows, a failure):
    the caller then shows its words as it always did."""
    try:
        return OrbWindow(**callbacks)
    except Exception:  # noqa: BLE001 - the words still say everything the orb would
        return None


# ------------------------------------------------------------------ the orb's own window
# Decision 15 (2026-10-19): the orb in the corner is a window of its own, with per-pixel alpha
# (Windows' layered windows, updated with UpdateLayeredWindow: Tk's -alpha sets the attributes
# that call cannot use), made aware of the screen's scale for itself, so the orb is drawn at the
# screen's own pixels while vesper's Tk windows keep Windows' scaling. It is never activated and
# has no taskbar button, like the pills before it. Its messages arrive through Tk's own message
# loop (one thread: the Tk thread), so its callbacks may touch Tk.
WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x00080000
WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP = 0x0200, 0x0201, 0x0202
WM_MOUSELEAVE, WM_MOUSEACTIVATE, WM_SETCURSOR = 0x02A3, 0x0021, 0x0020
MA_NOACTIVATE, TME_LEAVE, IDC_HAND = 3, 0x00000002, 32649
SW_SHOWNOACTIVATE, SW_HIDE = 4, 0
ULW_ALPHA, AC_SRC_OVER, AC_SRC_ALPHA = 0x2, 0x0, 0x1
SPI_GETWORKAREA = 0x0030
PER_MONITOR_AWARE_V2 = -4  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
_CLASS = "vesperOrb"


def _win32() -> Any:
    """user32 and gdi32 with the signatures the orb's window uses (64-bit safe)."""
    import ctypes
    from ctypes import wintypes as w

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    lresult = ctypes.c_ssize_t
    proc = ctypes.WINFUNCTYPE(lresult, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

    class WNDCLASSEXW(ctypes.Structure):
        _fields_ = [("cbSize", w.UINT), ("style", w.UINT), ("lpfnWndProc", proc),
                    ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                    ("hInstance", w.HINSTANCE), ("hIcon", w.HICON), ("hCursor", w.HANDLE),
                    ("hbrBackground", w.HBRUSH), ("lpszMenuName", w.LPCWSTR),
                    ("lpszClassName", w.LPCWSTR), ("hIconSm", w.HICON)]  # fmt: skip

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", w.DWORD), ("biWidth", w.LONG), ("biHeight", w.LONG),
                    ("biPlanes", w.WORD), ("biBitCount", w.WORD), ("biCompression", w.DWORD),
                    ("biSizeImage", w.DWORD), ("biXPelsPerMeter", w.LONG),
                    ("biYPelsPerMeter", w.LONG), ("biClrUsed", w.DWORD),
                    ("biClrImportant", w.DWORD)]  # fmt: skip

    class BLENDFUNCTION(ctypes.Structure):
        _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                    ("SourceConstantAlpha", ctypes.c_ubyte),
                    ("AlphaFormat", ctypes.c_ubyte)]  # fmt: skip

    class TRACKMOUSEEVENT(ctypes.Structure):
        _fields_ = [("cbSize", w.DWORD), ("dwFlags", w.DWORD), ("hwndTrack", w.HWND),
                    ("dwHoverTime", w.DWORD)]  # fmt: skip

    signatures = {
        (user32, "RegisterClassExW"): ([ctypes.POINTER(WNDCLASSEXW)], w.ATOM),
        (user32, "CreateWindowExW"): ([w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int,
                                       ctypes.c_int, ctypes.c_int, ctypes.c_int, w.HWND, w.HMENU,
                                       w.HINSTANCE, w.LPVOID], w.HWND),
        (user32, "DefWindowProcW"): ([w.HWND, w.UINT, w.WPARAM, w.LPARAM], lresult),
        (user32, "DestroyWindow"): ([w.HWND], w.BOOL),
        (user32, "ShowWindow"): ([w.HWND, ctypes.c_int], w.BOOL),
        (user32, "UpdateLayeredWindow"): ([w.HWND, w.HDC, ctypes.POINTER(w.POINT),
                                           ctypes.POINTER(w.SIZE), w.HDC, ctypes.POINTER(w.POINT),
                                           w.COLORREF, ctypes.POINTER(BLENDFUNCTION), w.DWORD],
                                          w.BOOL),
        (user32, "GetDC"): ([w.HWND], w.HDC),
        (user32, "ReleaseDC"): ([w.HWND, w.HDC], ctypes.c_int),
        (user32, "TrackMouseEvent"): ([ctypes.POINTER(TRACKMOUSEEVENT)], w.BOOL),
        (user32, "SetCapture"): ([w.HWND], w.HWND),
        (user32, "ReleaseCapture"): ([], w.BOOL),
        (user32, "GetCursorPos"): ([ctypes.POINTER(w.POINT)], w.BOOL),
        (user32, "LoadCursorW"): ([w.HINSTANCE, w.LPVOID], w.HANDLE),
        (user32, "SetCursor"): ([w.HANDLE], w.HANDLE),
        (user32, "SystemParametersInfoW"): ([w.UINT, w.UINT, w.LPVOID, w.UINT], w.BOOL),
        (user32, "SetThreadDpiAwarenessContext"): ([ctypes.c_void_p], ctypes.c_void_p),
        (user32, "GetDpiForWindow"): ([w.HWND], w.UINT),
        (gdi32, "CreateCompatibleDC"): ([w.HDC], w.HDC),
        (gdi32, "CreateDIBSection"): ([w.HDC, ctypes.POINTER(BITMAPINFOHEADER), w.UINT,
                                       ctypes.POINTER(ctypes.c_void_p), w.HANDLE, w.DWORD],
                                      w.HBITMAP),
        (gdi32, "SelectObject"): ([w.HDC, w.HGDIOBJ], w.HGDIOBJ),
        (gdi32, "DeleteObject"): ([w.HGDIOBJ], w.BOOL),
        (gdi32, "DeleteDC"): ([w.HDC], w.BOOL),
        (kernel32, "GetModuleHandleW"): ([w.LPCWSTR], w.HMODULE),
        (user32, "UnregisterClassW"): ([w.LPCWSTR, w.HINSTANCE], w.BOOL),
    }  # fmt: skip
    for (dll, name), (args, result) in signatures.items():
        function = getattr(dll, name)
        function.argtypes, function.restype = args, result
    return SimpleNamespace(
        user32=user32, gdi32=gdi32, kernel32=kernel32, proc=proc, w=w, ctypes=ctypes,
        WNDCLASSEXW=WNDCLASSEXW, BITMAPINFOHEADER=BITMAPINFOHEADER, BLENDFUNCTION=BLENDFUNCTION,
        TRACKMOUSEEVENT=TRACKMOUSEEVENT,
    )  # fmt: skip


class OrbWindow:
    """The orb, drawn by ``cli/orbart.OrbArt``, in a window of its own in the bottom-right
    corner. ``set(state)``, ``level(value)``, ``tick()`` (the Tk thread's timer calls it; True
    while it moves), ``move_to``, ``bounds()``, ``close()``. Mouse callbacks get the screen point in
    Tk's units (Windows' scaled pixels, as ``winfo_pointerxy`` gives them)."""

    def __init__(self, *, size: int = 52, above: int = 8,
                 on_press: Callable[[int, int], None] | None = None,
                 on_drag: Callable[[int, int], None] | None = None,
                 on_release: Callable[[], None] | None = None,
                 on_hover: Callable[[bool], None] | None = None) -> None:  # fmt: skip
        from vesper.cli.orbart import OrbArt

        self.api = api = _win32()
        self.on_press, self.on_drag = on_press, on_drag
        self.on_release, self.on_hover = on_release, on_hover
        self.state, self._level = "ready", None
        self._tracking = False
        self._pressed = False
        self.hidden = False
        with self._aware():
            self.scale = self._system_scale()
            self.art = OrbArt(max(8, round(size * self.scale)))
            self.side = self.art.side
            self._proc = api.proc(self._message)  # kept: the window calls it for its life
            self._instance = instance = api.kernel32.GetModuleHandleW(None)
            self._class = f"{_CLASS}{id(self)}"  # its own class: its messages reach this handler
            klass = api.WNDCLASSEXW(
                cbSize=api.ctypes.sizeof(api.WNDCLASSEXW), lpfnWndProc=self._proc,
                hInstance=instance, lpszClassName=self._class,
            )  # fmt: skip
            if not api.user32.RegisterClassExW(api.ctypes.byref(klass)):
                raise OSError("the orb's window class could not be registered")
            ex = WS_EX_LAYERED | 0x08000000 | 0x00000080 | 0x00000008  # never activated, tool, top
            self.hwnd = api.user32.CreateWindowExW(
                ex, self._class, "vesper", WS_POPUP, 0, 0, self.side, self.side, None, None,
                instance, None,
            )  # fmt: skip
            if not self.hwnd:
                raise OSError("the orb's window could not be made")
            self.scale = api.user32.GetDpiForWindow(self.hwnd) / 96 or self.scale
            screen = api.user32.GetDC(None)
            self._dc = api.gdi32.CreateCompatibleDC(screen)
            api.user32.ReleaseDC(None, screen)
            header = api.BITMAPINFOHEADER(  # 32-bit, its top row first
                biSize=api.ctypes.sizeof(api.BITMAPINFOHEADER), biWidth=self.side,
                biHeight=-self.side, biPlanes=1, biBitCount=32, biCompression=0,
            )  # fmt: skip
            self._bits = api.ctypes.c_void_p()
            self._bitmap = api.gdi32.CreateDIBSection(
                self._dc, api.ctypes.byref(header), 0, api.ctypes.byref(self._bits), None, 0
            )
            self._old = api.gdi32.SelectObject(self._dc, self._bitmap)
            area = api.w.RECT()
            api.user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, api.ctypes.byref(area), 0)
            margin = round(16 * self.scale)
            self.x = area.right - self.side - margin
            self.y = area.bottom - self.side - round(above * self.scale)
        self._drawn_at = time.monotonic()
        self.show(self.art.frame(self.state, 0.0, 0.0))
        api.user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)

    # -- the scale: the window's pixels are the screen's own; Tk's are Windows' scaled ones
    @contextlib.contextmanager
    def _aware(self) -> Any:
        previous = self.api.user32.SetThreadDpiAwarenessContext(PER_MONITOR_AWARE_V2)
        try:
            yield
        finally:
            if previous:
                self.api.user32.SetThreadDpiAwarenessContext(previous)

    def _system_scale(self) -> float:
        try:
            return self.api.user32.GetDpiForSystem() / 96  # type: ignore[no-any-return]
        except AttributeError:
            return 1.0

    def to_tk(self, x: float, y: float) -> tuple[int, int]:
        """A point of the screen's own pixels in Tk's units."""
        return round(x / self.scale), round(y / self.scale)

    def bounds(self) -> tuple[int, int, int, int]:
        """(left, top, right, bottom) of the orb's window, in Tk's units."""
        left, top = self.to_tk(self.x, self.y)
        right, bottom = self.to_tk(self.x + self.side, self.y + self.side)
        return left, top, right, bottom

    # -- drawing
    def show(self, bgra: bytes) -> None:
        api = self.api
        api.ctypes.memmove(self._bits, bgra, len(bgra))
        blend = api.BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
        with self._aware():
            api.user32.UpdateLayeredWindow(
                self.hwnd, None, api.ctypes.byref(api.w.POINT(self.x, self.y)),
                api.ctypes.byref(api.w.SIZE(self.side, self.side)), self._dc,
                api.ctypes.byref(api.w.POINT(0, 0)), 0, api.ctypes.byref(blend), ULW_ALPHA,
            )  # fmt: skip

    def set(self, state: str) -> None:
        if state != self.state:
            self.state = state
            self.tick(force=True)

    def level(self, value: float | None) -> None:
        self._level = value

    def tick(self, *, force: bool = False) -> bool:
        """Draw the frame for now; True while the state moves (the caller keeps its timer)."""
        from vesper.cli.orbart import still

        now = time.monotonic()
        dt = min(0.2, now - self._drawn_at)
        self._drawn_at = now
        if force or not still(self.state):
            self.show(self.art.frame(self.state, now, dt, self._level))
        return not still(self.state)

    def hide(self, hidden: bool) -> None:
        """Out of sight, or back (never activated: the keyboard stays where it is)."""
        if hidden == self.hidden:
            return
        self.hidden = hidden
        with contextlib.suppress(Exception):
            self.api.user32.ShowWindow(self.hwnd, SW_HIDE if hidden else SW_SHOWNOACTIVATE)
        if not hidden:
            self.tick(force=True)

    def move_to(self, x: int, y: int) -> None:
        """Place the orb's top-left at this point of the screen's own pixels."""
        self.x, self.y = x, y
        self.tick(force=True)

    # -- the mouse
    def _message(self, hwnd: Any, message: int, wparam: Any, lparam: Any) -> int:
        api = self.api
        try:
            if message == WM_MOUSEACTIVATE:
                return MA_NOACTIVATE  # a click never takes the keyboard from the person's app
            if message == WM_SETCURSOR:
                api.user32.SetCursor(api.user32.LoadCursorW(None, IDC_HAND))
                return 1
            if message in (WM_LBUTTONDOWN, WM_MOUSEMOVE, WM_LBUTTONUP):
                point = api.w.POINT()
                api.user32.GetCursorPos(api.ctypes.byref(point))
                x, y = self.to_tk(point.x, point.y)
                if message == WM_LBUTTONDOWN:
                    self._pressed = True
                    api.user32.SetCapture(hwnd)
                    if self.on_press is not None:
                        self.on_press(x, y)
                elif message == WM_LBUTTONUP:
                    self._pressed = False
                    api.user32.ReleaseCapture()
                    if self.on_release is not None:
                        self.on_release()
                else:
                    if not self._tracking:
                        self._tracking = True
                        track = api.TRACKMOUSEEVENT(api.ctypes.sizeof(api.TRACKMOUSEEVENT),
                                                    TME_LEAVE, hwnd, 0)  # fmt: skip
                        api.user32.TrackMouseEvent(api.ctypes.byref(track))
                        if self.on_hover is not None:
                            self.on_hover(True)
                    if self._pressed and self.on_drag is not None:
                        self.on_drag(x, y)
                return 0
            if message == WM_MOUSELEAVE:
                self._tracking = False
                if self.on_hover is not None:
                    self.on_hover(False)
                return 0
        except Exception:  # noqa: BLE001 - a callback failing must never take the window down
            return 0
        return api.user32.DefWindowProcW(hwnd, message, wparam, lparam)  # type: ignore[no-any-return]

    def close(self) -> None:
        api = self.api
        with contextlib.suppress(Exception):
            api.user32.ShowWindow(self.hwnd, SW_HIDE)
            api.gdi32.SelectObject(self._dc, self._old)
            api.gdi32.DeleteObject(self._bitmap)
            api.gdi32.DeleteDC(self._dc)
            api.user32.DestroyWindow(self.hwnd)
            api.user32.UnregisterClassW(self._class, self._instance)
