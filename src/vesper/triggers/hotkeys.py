"""Global hotkeys for HOTKEY triggers (Phase 4, deliverable 8).

**Windows' ``RegisterHotKey``, never a keyboard hook.** A low-level hook (the ``keyboard``
package, AutoHotkey) sees every key the person presses in every program: a keylogger's shape,
whatever it is used for. ``RegisterHotKey`` asks Windows for one combination and receives only
that; vesper never sees another keystroke. A combination another program holds is refused by
Windows, and the refusal is reported, never worked around.

Only ``vesper tray`` registers hotkeys, and only for HOTKEY triggers the owner has enabled
(``vesper triggers enable hotkey.clipboard_prompt``): a global hotkey is an OS hook, so it is the
owner's decision. The registration lives as long as the tray: nothing persists after it exits.

``HotkeyListener`` holds the bindings and calls back on the key; the backend is injected, so the
tests never register a real hotkey. ``Win32Hotkeys`` is the real one: its own thread, its own
message loop, ctypes only (no pywin32).
"""

import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

# Modifier flags and virtual-key codes, as Windows defines them (winuser.h).
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
_MODIFIERS = {"alt": MOD_ALT, "ctrl": MOD_CONTROL, "shift": MOD_SHIFT, "win": MOD_WIN}
_NAMED_KEYS = {"space": 0x20, **{f"f{n}": 0x6F + n for n in range(1, 25)}}
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012


class HotkeyError(ValueError):
    """A key combination vesper does not accept."""


@dataclass(frozen=True, slots=True)
class Keys:
    modifiers: int  # MOD_* flags, MOD_NOREPEAT included: holding the keys fires once
    vk: int  # the Windows virtual-key code
    text: str  # as written, lower-case: "ctrl+alt+space"


def parse(text: str) -> Keys:
    """``"ctrl+alt+space"`` -> modifiers and key. At least one modifier other than shift: a
    plain or shift-only key would steal ordinary typing from every other program."""
    parts = [part.strip() for part in text.lower().split("+")]
    *mods, key = parts
    if not mods or any(mod not in _MODIFIERS for mod in mods) or len(set(mods)) != len(mods):
        raise HotkeyError(f"{text!r}: modifiers are ctrl, alt, shift or win, each at most once")
    if set(mods) == {"shift"}:
        raise HotkeyError(f"{text!r}: shift alone would take ordinary typing; add ctrl or alt")
    if len(key) == 1 and (key.isascii() and key.isalnum()):
        vk = ord(key.upper())
    elif key in _NAMED_KEYS:
        vk = _NAMED_KEYS[key]
    else:
        raise HotkeyError(f"{text!r}: the key is a letter, a digit, space or F1-F24")
    modifiers = MOD_NOREPEAT
    for mod in mods:
        modifiers |= _MODIFIERS[mod]
    return Keys(modifiers, vk, "+".join(parts))


class Backend(Protocol):
    def start(self, keys: list[Keys], on_key: Callable[[int], None]) -> dict[int, str]: ...
    def stop(self) -> None: ...


class HotkeyListener:
    """Bindings first (``add``), then ``start`` registers them all; ``stop`` releases them."""

    def __init__(self, backend: Backend | None = None) -> None:
        self.backend = backend
        self._keys: list[Keys] = []
        self._callbacks: list[Callable[[], None]] = []
        self.refused: dict[str, str] = {}  # keys -> why Windows (or vesper) refused them
        self.last_error: str | None = None  # the last callback that raised, for the tray to show

    def add(self, text: str, callback: Callable[[], None]) -> str | None:
        """Bind ``text`` to ``callback``; a reason when it cannot be, else None."""
        try:
            keys = parse(text)
        except HotkeyError as error:
            return str(error)
        if any(k.modifiers == keys.modifiers and k.vk == keys.vk for k in self._keys):
            return f"{keys.text} is already bound here"
        self._keys.append(keys)
        self._callbacks.append(callback)
        return None

    @property
    def bindings(self) -> list[str]:
        return [keys.text for keys in self._keys]

    def start(self) -> "HotkeyListener":
        if not self._keys:
            return self
        backend = self.backend or Win32Hotkeys()
        self.backend = backend
        self.refused = backend.start(list(self._keys), self._pressed)
        return self

    def _pressed(self, index: int) -> None:
        if 0 <= index < len(self._callbacks):
            try:
                self._callbacks[index]()
            except Exception as error:  # noqa: BLE001 - a callback must never end the key loop
                self.last_error = f"{type(error).__name__}: {error}"

    def stop(self) -> None:
        if self.backend is not None:
            self.backend.stop()


class Win32Hotkeys:
    """``RegisterHotKey`` on a thread with its own message loop (WM_HOTKEY arrives there)."""

    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._ready = threading.Event()
        self._refused: dict[int, str] = {}

    def start(self, keys: list[Keys], on_key: Callable[[int], None]) -> dict[int, str]:
        self._thread = threading.Thread(
            target=self._run, args=(keys, on_key), name="vesper-hotkeys", daemon=True
        )
        self._thread.start()
        self._ready.wait(5.0)
        return {keys[i].text: why for i, why in self._refused.items()}

    def _run(self, keys: list[Keys], on_key: Callable[[int], None]) -> None:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._thread_id = kernel32.GetCurrentThreadId()
        registered = []
        for index, key in enumerate(keys):
            if user32.RegisterHotKey(None, index + 1, key.modifiers, key.vk):
                registered.append(index + 1)
            else:
                error = ctypes.get_last_error()
                self._refused[index] = (
                    "another program already uses it" if error == 1409 else f"Windows error {error}"
                )
        self._ready.set()
        message = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                if message.message == WM_HOTKEY:
                    on_key(int(message.wParam) - 1)
        finally:
            for hotkey_id in registered:
                user32.UnregisterHotKey(None, hotkey_id)

    def stop(self) -> None:
        if self._thread is None or not self._thread_id:
            return
        import ctypes

        ctypes.WinDLL("user32").PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        self._thread.join(2.0)


def describe(listener: HotkeyListener) -> list[str]:
    """What is bound and what was refused, one line each, for the tray and the log."""
    lines = [f"{keys}: registered" for keys in listener.bindings if keys not in listener.refused]
    lines += [f"{keys}: not registered ({why})" for keys, why in listener.refused.items()]
    return lines
