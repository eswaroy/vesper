"""The notification-area icon (Phase 4, deliverable 8): ctypes only, its own thread and loop.

A hidden window receives the icon's clicks; a left click runs the default item, a right click
shows the menu. The menu is rebuilt on every click from ``menu()``, so it always shows the
current state (triggers on or paused, voice on or off). Items run on the icon's thread and must
hand anything slow or UI-bound to the tray's main thread themselves.

Not a hook of any kind: the icon exists while the tray runs and is removed when it stops.
"""

import threading
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Item:
    label: str  # "" is a separator
    action: Callable[[], None] | None = None  # None: shown greyed out
    default: bool = False  # what a left click does


class TrayIcon:
    def __init__(self, tooltip: str, menu: Callable[[], list[Item]]) -> None:
        self.tooltip = tooltip
        self.menu = menu
        self._hwnd = 0
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self.error: str | None = None
        self._api: _Api | None = None

    def start(self) -> "TrayIcon":
        self._thread = threading.Thread(target=self._run, name="vesper-tray-icon", daemon=True)
        self._thread.start()
        self._ready.wait(5.0)
        return self

    def set_tooltip(self, text: str) -> None:
        self.tooltip = text[:127]
        if self._hwnd and self._api is not None:
            self._api.notify(self._hwnd, modify=True, tooltip=self.tooltip)

    def stop(self) -> None:
        if self._hwnd and self._api is not None:
            self._api.user32.PostMessageW(self._hwnd, _WM_CLOSE, 0, 0)
        if self._thread is not None:
            self._thread.join(2.0)

    # ------------------------------------------------------------ the icon's thread
    def _run(self) -> None:
        try:
            api = self._api = _Api()
            self._hwnd = api.create_window(self._handle)
            api.notify(self._hwnd, modify=False, tooltip=self.tooltip)
        except OSError as error:
            self.error = str(error)
            self._ready.set()
            return
        self._ready.set()
        api.loop()

    def _handle(self, hwnd: int, message: int, wparam: int, lparam: int) -> int | None:
        api = self._api
        if api is None:
            return None
        if message == _WM_TRAY:
            event = lparam & 0xFFFF
            if event == _WM_RBUTTONUP:
                self._show_menu(hwnd)
            elif event == _WM_LBUTTONUP:
                default = next((i for i in self.menu() if i.default and i.action), None)
                if default is not None:
                    default.action()
            return 0
        if message == _WM_CLOSE:
            api.remove(hwnd)
            api.user32.DestroyWindow(hwnd)
            return 0
        if message == _WM_DESTROY:
            api.user32.PostQuitMessage(0)
            return 0
        return None

    def _show_menu(self, hwnd: int) -> None:
        api = self._api
        if api is None:
            return
        items = self.menu()
        chosen = api.popup(hwnd, items)
        if 0 < chosen <= len(items):
            action = items[chosen - 1].action
            if action is not None:
                action()


# ------------------------------------------------------------------ Win32, by ctypes
_WM_DESTROY, _WM_CLOSE, _WM_LBUTTONUP, _WM_RBUTTONUP = 0x0002, 0x0010, 0x0202, 0x0205
_WM_TRAY = 0x8000 + 1  # WM_APP + 1: the icon's callback message
_NIM_ADD, _NIM_MODIFY, _NIM_DELETE = 0, 1, 2
_NIF_MESSAGE, _NIF_ICON, _NIF_TIP = 0x1, 0x2, 0x4
_MF_STRING, _MF_GRAYED, _MF_SEPARATOR, _MF_DEFAULT = 0x0, 0x1, 0x800, 0x1000
_TPM_RIGHTBUTTON, _TPM_RETURNCMD = 0x2, 0x100
_IDI_APPLICATION = 32512


class _Api:
    """The handful of user32/shell32 calls the icon needs, with their 64-bit-safe types."""

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        self.ctypes, self.wintypes = ctypes, wintypes
        self.user32 = user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        lresult = ctypes.c_ssize_t
        self.WNDPROC = ctypes.WINFUNCTYPE(
            lresult, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
        )
        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM,
                                          wintypes.LPARAM]  # fmt: skip
        user32.DefWindowProcW.restype = lresult
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.CreateWindowExW.argtypes = [
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU,
            wintypes.HINSTANCE, wintypes.LPVOID,
        ]  # fmt: skip
        user32.LoadIconW.restype = wintypes.HICON
        user32.LoadIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPVOID]
        user32.CreatePopupMenu.restype = wintypes.HMENU
        user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t,
                                       wintypes.LPCWSTR]  # fmt: skip
        user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int,
                                          ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                          wintypes.LPVOID]  # fmt: skip
        user32.DestroyMenu.argtypes = [wintypes.HMENU]
        user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM,
                                        wintypes.LPARAM]  # fmt: skip
        user32.DestroyWindow.argtypes = [wintypes.HWND]
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE
        self.instance = kernel32.GetModuleHandleW(None)

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [
                ("style", wintypes.UINT), ("lpfnWndProc", self.WNDPROC),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR),
            ]  # fmt: skip

        class NOTIFYICONDATAW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
                ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT),
                ("hIcon", wintypes.HICON), ("szTip", wintypes.WCHAR * 128),
                ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
                ("szInfo", wintypes.WCHAR * 256), ("uVersion", wintypes.UINT),
                ("szInfoTitle", wintypes.WCHAR * 64), ("dwInfoFlags", wintypes.DWORD),
                ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", wintypes.HICON),
            ]  # fmt: skip

        user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
        self.shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD,
                                                   ctypes.POINTER(NOTIFYICONDATAW)]  # fmt: skip
        self.WNDCLASSW, self.NOTIFYICONDATAW = WNDCLASSW, NOTIFYICONDATAW
        self._proc = None  # kept alive: Windows calls it for as long as the window exists

    def create_window(self, handler: Callable[[int, int, int, int], int | None]) -> int:
        ctypes, user32 = self.ctypes, self.user32

        def proc(hwnd: int, message: int, wparam: int, lparam: int) -> int:
            result = handler(hwnd, message, wparam, lparam)
            if result is None:
                return user32.DefWindowProcW(hwnd, message, wparam, lparam)
            return result

        self._proc = self.WNDPROC(proc)
        name = f"vesper-tray-{threading.get_ident()}"
        window_class = self.WNDCLASSW(lpfnWndProc=self._proc, hInstance=self.instance,
                                      lpszClassName=name)  # fmt: skip
        if not user32.RegisterClassW(ctypes.byref(window_class)):
            raise OSError(f"RegisterClassW failed ({ctypes.get_last_error()})")
        hwnd = user32.CreateWindowExW(0, name, "vesper", 0, 0, 0, 0, 0, None, None,
                                      self.instance, None)  # fmt: skip
        if not hwnd:
            raise OSError(f"CreateWindowExW failed ({ctypes.get_last_error()})")
        return hwnd

    def _data(self, hwnd: int, tooltip: str = "") -> object:
        data = self.NOTIFYICONDATAW()
        data.cbSize = self.ctypes.sizeof(self.NOTIFYICONDATAW)
        data.hWnd = hwnd
        data.uID = 1
        data.uFlags = _NIF_MESSAGE | _NIF_ICON | _NIF_TIP
        data.uCallbackMessage = _WM_TRAY
        data.hIcon = self.user32.LoadIconW(None, self.ctypes.c_void_p(_IDI_APPLICATION))
        data.szTip = tooltip[:127]
        return data

    def notify(self, hwnd: int, *, modify: bool, tooltip: str) -> None:
        data = self._data(hwnd, tooltip)
        if not self.shell32.Shell_NotifyIconW(_NIM_MODIFY if modify else _NIM_ADD,
                                              self.ctypes.byref(data)):  # fmt: skip
            raise OSError("the notification area refused the icon")

    def remove(self, hwnd: int) -> None:
        data = self._data(hwnd)
        self.shell32.Shell_NotifyIconW(_NIM_DELETE, self.ctypes.byref(data))

    def popup(self, hwnd: int, items: list[Item]) -> int:
        ctypes, user32, wintypes = self.ctypes, self.user32, self.wintypes
        menu = user32.CreatePopupMenu()
        for number, item in enumerate(items, start=1):
            if not item.label:
                user32.AppendMenuW(menu, _MF_SEPARATOR, 0, None)
                continue
            flags = _MF_STRING | (_MF_GRAYED if item.action is None else 0)
            flags |= _MF_DEFAULT if item.default else 0
            user32.AppendMenuW(menu, flags, number, item.label)
        point = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(point))
        user32.SetForegroundWindow(hwnd)  # or the menu will not close when clicked away
        chosen = user32.TrackPopupMenu(menu, _TPM_RIGHTBUTTON | _TPM_RETURNCMD, point.x,
                                       point.y, 0, hwnd, None)  # fmt: skip
        user32.DestroyMenu(menu)
        return int(chosen)

    def loop(self) -> None:
        message = self.wintypes.MSG()
        while self.user32.GetMessageW(self.ctypes.byref(message), None, 0, 0) > 0:
            self.user32.TranslateMessage(self.ctypes.byref(message))
            self.user32.DispatchMessageW(self.ctypes.byref(message))
