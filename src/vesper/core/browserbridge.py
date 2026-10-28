"""vesper's side of the browser bridge (2026-10-24, stage 2 of the task runner;
documents/task-runner.md): find the browser's native host, ask it one thing, and set the bridge
up or take it away.

The host (``api/browserhost.py``) is started by the browser for vesper's extension and lists
itself in ``data/browser/hosts/<pid>.json``. ``connect`` picks a live one, preferring the browser
whose window is in front, and opens its pipe with the bridge key from the vault (a host refuses
any client without it). ``Bridge.ask`` sends one command and waits for the page's answer.

``setup`` (``vesper browser setup``, the owner's decision delegated 2026-10-24) writes the key to
the vault, the host's launcher and manifest to ``data/browser/``, and the registry values Chrome,
Edge, Comet, Brave and Chromium read to find a native host (``HKCU\\Software\\<vendor>\\
NativeMessagingHosts\\com.vesper.bridge``: per user, no administrator). ``remove`` takes all of
it away. Loading the extension itself is the owner's click in the browser (Chrome allows nothing
else for an unpacked extension); ``status`` says what is missing.
"""

import contextlib
import ctypes
import json
import re
import secrets
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.api import browserhost
from vesper.api.browserhost import EXTENSION_ID, HOST_NAME, KEY_NAME

EXTENSION_DIR = Path(browserhost.__file__).resolve().parent / "browser_extension"
REGISTRY_ROOTS = {
    "Chrome": r"Software\Google\Chrome\NativeMessagingHosts",
    "Edge": r"Software\Microsoft\Edge\NativeMessagingHosts",
    "Comet": r"Software\Perplexity\Comet\NativeMessagingHosts",
    "Brave": r"Software\BraveSoftware\Brave-Browser\NativeMessagingHosts",
    "Chromium": r"Software\Chromium\NativeMessagingHosts",
}
FRONT_PROGRAMS = {"chrome.exe": "chrome", "msedge.exe": "edge", "comet.exe": "comet",
                  "brave.exe": "brave"}  # fmt: skip
PIPE_PREFIX = "\\\\.\\pipe\\vesper-browser-"


class BridgeError(Exception):
    """The bridge cannot answer: not set up, no browser connected, or the page refused."""


# A page the browser lets no extension script (2026-10-25: the owner's task stopped on the Chrome
# Web Store, "The extensions gallery cannot be scripted."): Chrome's and Edge's extension
# galleries, the browser's own pages, files without the permission. Chrome's words, and the
# extension's own for a page it already knows it may not read.
_UNREADABLE = re.compile(
    r"cannot be scripted|cannot access (?:a |contents of |the )|extensions gallery"
    r"|does not let extensions read",
    re.IGNORECASE,
)


def unreadable(error: BaseException | str) -> bool:
    """The browser would not let the extension read the page (the bridge itself is fine)."""
    return _UNREADABLE.search(str(error)) is not None


def refusal(error: BaseException | str, where: str) -> str:
    """The bridge's refusal in words: a page no extension may read is named as one."""
    if unreadable(error):
        return (f"{where} is a page browsers let no extension read (an extensions gallery, or "
                "the browser's own pages): open the page you mean, then ask again")  # fmt: skip
    return str(error)


def expectation(element: dict[str, Any]) -> dict[str, Any]:
    """What vesper saw of an element, sent with every step on it (W02): its role, its name and a
    link's address. The page script compares them in the same moment as the step and refuses an
    element relabelled or retargeted since ("Read help" now "Buy now"), so a step acts only on
    the element as it was read, and, in `browser.act`, as the gate showed it."""
    seen = {"role": element.get("role"), "name": element.get("name")}
    if element.get("url"):
        seen["url"] = element["url"]
    return seen


@dataclass(frozen=True, slots=True)
class Host:
    pid: int
    pipe: str
    browser: str
    started: float


def _alive(pid: int) -> bool:
    """Whether a process is still running (Windows' own answer; never a signal sent)."""
    kernel32 = ctypes.windll.kernel32
    process = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not process:
        return False
    try:
        code = ctypes.c_ulong()
        kernel32.GetExitCodeProcess(process, ctypes.byref(code))
        return code.value == 259  # STILL_ACTIVE
    finally:
        kernel32.CloseHandle(process)


def hosts(folder: Path | None = None, alive: Callable[[int], bool] = _alive) -> list[Host]:
    """The running hosts, newest first. A record whose process has gone is ignored (a browser
    that crashed leaves one behind; the next host of that pid replaces it)."""
    found: list[Host] = []
    try:
        records = sorted((folder or browserhost.hosts_dir()).glob("*.json"))
    except OSError:
        return found
    for path in records:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            host = Host(int(data["pid"]), str(data["pipe"]), str(data.get("browser") or "chrome"),
                        float(data.get("started") or 0))  # fmt: skip
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if host.pipe.startswith(PIPE_PREFIX) and alive(host.pid):
            found.append(host)
    return sorted(found, key=lambda h: h.started, reverse=True)


def front_browser() -> str | None:
    """Which browser's window is in front, if one is (the foreground window's program)."""
    try:
        from vesper.capabilities.actions import desktop

        window = desktop.WindowsDesktop().foreground()
        return FRONT_PROGRAMS.get(str(getattr(window, "exe", "") or "").lower())
    except Exception:  # noqa: BLE001 - no desktop to ask: the newest host is used
        return None


class Bridge:
    """One open pipe to one browser's host."""

    def __init__(self, connection: Any, host: Host) -> None:
        self._connection = connection
        self.host = host

    def ask(self, name: str, /, timeout: float = 15.0, **args: Any) -> Any:
        """The extension's result for one command; BridgeError with its words when it fails.
        ``name`` is positional only: ``act`` has an argument called ``command`` of its own."""
        try:
            self._connection.send({"command": name, "args": args, "timeout": timeout})
            if not self._connection.poll(timeout + 2.0):
                raise BridgeError(f"the browser did not answer in {timeout:g} s")
            reply = self._connection.recv()
        except (EOFError, OSError) as error:
            raise BridgeError(f"the browser's bridge closed ({type(error).__name__})") from None
        if not isinstance(reply, dict) or not reply.get("ok"):
            words = reply.get("error") if isinstance(reply, dict) else "no answer"
            raise BridgeError(str(words or "the browser refused"))
        return reply.get("result")

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self._connection.close()

    def __enter__(self) -> "Bridge":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()


def connect(prefer: str | None = None, *, key: bytes | None = None,
            found: list[Host] | None = None) -> Bridge:  # fmt: skip
    """A bridge to a connected browser, the one in front when it has a host; BridgeError when
    vesper's extension is not connected anywhere (with what to do)."""
    from multiprocessing.connection import Client

    key = key if key is not None else browserhost.bridge_key()
    if key is None:
        raise BridgeError("the browser bridge is not set up: run `vesper browser setup`")
    found = hosts() if found is None else found
    if not found:
        raise BridgeError("vesper's browser extension is not connected: is it loaded in your "
                          "browser? (`vesper browser status` says what is missing)")  # fmt: skip
    wanted = prefer or front_browser()
    ordered = sorted(found, key=lambda h: h.browser != wanted) if wanted else found
    last = "none"
    for host in ordered:
        try:
            return Bridge(Client(host.pipe, family="AF_PIPE", authkey=key), host)
        except Exception as error:  # noqa: BLE001 - a host that went away: try the next one
            last = type(error).__name__
    raise BridgeError(f"no browser's bridge answered ({last})")


def available() -> bool:
    """Whether a connected browser's host is running (one directory read, a few pid checks)."""
    return bool(hosts())


# ------------------------------------------------------------------ setting it up
def data_dir() -> Path:
    return browserhost.hosts_dir().parent


def files(folder: Path | None = None) -> tuple[Path, Path]:
    folder = folder or data_dir()
    return folder / "vesper-browser-host.bat", folder / f"{HOST_NAME}.json"


def setup(vault: Any, *, folder: Path | None = None, registry: Any = None,
          python: Path | None = None) -> dict[str, Any]:  # fmt: skip
    """The key, the launcher, the manifest and the registry values; idempotent (a working key
    is kept, so a browser already connected keeps working)."""
    folder = folder or data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    if browserhost.bridge_key(vault) is None:
        vault.set(KEY_NAME, secrets.token_hex(32))
    launcher, manifest = files(folder)
    # -I: the folder Chrome starts it in is never on the module path, nor PYTHON* settings.
    launcher.write_text(
        "@echo off\r\n"
        f'"{python or Path(sys.executable)}" -I -m vesper.api.browserhost %*\r\n',
        encoding="utf-8", newline="",
    )  # fmt: skip
    manifest.write_text(json.dumps({
        "name": HOST_NAME, "description": "vesper's browser bridge (this computer only)",
        "path": str(launcher), "type": "stdio",
        "allowed_origins": [f"chrome-extension://{EXTENSION_ID}/"],
    }, indent=1) + "\n", encoding="utf-8")  # fmt: skip
    registry = registry or _WindowsRegistry()
    for root in REGISTRY_ROOTS.values():
        registry.set(rf"{root}\{HOST_NAME}", str(manifest))
    return status(vault, folder=folder, registry=registry)


def remove(vault: Any, *, folder: Path | None = None, registry: Any = None) -> None:
    """Take the bridge away: the registry values, the launcher and manifest, the key. A browser
    still connected keeps its host until it closes, but no vesper process can open it again."""
    registry = registry or _WindowsRegistry()
    for root in REGISTRY_ROOTS.values():
        registry.delete(rf"{root}\{HOST_NAME}")
    for path in files(folder):
        path.unlink(missing_ok=True)  # two files setup wrote into vesper's own folder
    if vault.has(KEY_NAME):
        vault.remove(KEY_NAME)


def status(vault: Any, *, folder: Path | None = None, registry: Any = None) -> dict[str, Any]:
    """What is set up and which browsers are connected now; never a key's value."""
    folder = folder or data_dir()
    launcher, manifest = files(folder)
    return {
        "key": browserhost.bridge_key(vault) is not None,
        "files": launcher.exists() and manifest.exists(),
        "registered": registered(folder, registry),
        "connected": sorted({host.browser for host in hosts(folder / "hosts")}),
        "extension_id": EXTENSION_ID,
        "extension_folder": str(EXTENSION_DIR),
    }


def registered(folder: Path | None = None, registry: Any = None) -> list[str]:
    """The browsers whose native-messaging entry names this vesper's host (per user; a read)."""
    _, manifest = files(folder or data_dir())
    registry = registry or _WindowsRegistry()
    return [name for name, root in REGISTRY_ROOTS.items()
            if registry.get(rf"{root}\{HOST_NAME}") == str(manifest)]  # fmt: skip


class _WindowsRegistry:
    """HKEY_CURRENT_USER only: per user, no administrator."""

    def set(self, path: str, value: str) -> None:
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, value)

    def get(self, path: str) -> str | None:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
                return str(winreg.QueryValueEx(key, "")[0])
        except OSError:
            return None

    def delete(self, path: str) -> None:
        import winreg

        with contextlib.suppress(OSError):  # not there: nothing to take away
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)


__all__ = ["Bridge", "BridgeError", "EXTENSION_DIR", "Host", "available", "connect", "hosts",
           "remove", "setup", "status"]  # fmt: skip
