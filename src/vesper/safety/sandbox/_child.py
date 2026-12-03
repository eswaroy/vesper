"""Child-process entry point for sandboxed calls. Never import this from vesper code.

Protocol: ``python -I <path to this file> <request.json>``. The request names the
entrypoint, its keyword arguments and where to write the result. The result goes to a
file, not stdout, so anything the code prints cannot corrupt it.

Keep this file standard-library only: it runs as a plain script so that starting a
sandboxed call does not import vesper's packages (measured: ~30 ms saved per call). The
Docker backend mounts this same file into its container (``docker.py``).

A request may carry ``guard``: the folders the code may write in. ``install_guard`` then
refuses, before the code is imported, writing anywhere else, the network, starting or
signalling programs and loading native code (2026-10-18, for code the capability factory
wrote). It is an audit hook (PEP 578): a guard against a tool that does what it should not,
never a boundary against code written to escape it.
"""

import importlib
import json
import os
import sys
import tempfile
import traceback
from pathlib import Path

EXIT_OK = 0
EXIT_RAISED = 3

# Audit events refused outright under the guard: every way to reach the network, start or
# signal a program, load native code or change the registry (the CPython audit events table).
REFUSED_EVENTS = frozenset(
    {
        "socket.__new__", "socket.bind", "socket.connect", "socket.getaddrinfo",
        "socket.gethostbyaddr", "socket.gethostbyname", "socket.gethostname",
        "socket.getnameinfo", "socket.getservbyname", "socket.getservbyport",
        "socket.sendmsg", "socket.sendto", "socket.sethostname",
        "urllib.Request", "http.client.connect", "ftplib.connect", "smtplib.connect",
        "poplib.connect", "imaplib.open", "nntplib.connect", "telnetlib.Telnet.open",
        "webbrowser.open",
        "subprocess.Popen", "os.system", "os.exec", "os.spawn", "os.posix_spawn",
        "os.startfile", "os.fork", "os.forkpty", "os.kill", "os.killpg", "pty.spawn",
        "_winapi.CreateProcess", "_winapi.TerminateProcess",
        "ctypes.dlopen", "ctypes.dlsym", "ctypes.cdata", "ctypes.call_function",
        "ctypes.addressof", "ctypes.string_at", "ctypes.wstring_at",
        "os.add_dll_directory", "sys.setprofile", "sys.settrace",
        "os.chown", "os.lchown", "shutil.chown", "os.symlink", "os.link",
    }
)  # fmt: skip
# Not refused: os.putenv (pytest sets PYTEST_VERSION at start; a process's own environment
# reaches only its children, and starting one is refused).
# Events whose first argument is a path they change: allowed only inside the folders the code
# may write in (sqlite3 opens its file in C, so its own event is the only place to see it).
PATH_EVENTS = frozenset(
    {
        "os.remove", "os.rmdir", "os.mkdir", "os.truncate", "os.utime", "os.chmod",
        "os.lchmod", "os.chflags", "os.lchflags", "shutil.rmtree", "sqlite3.connect",
    }
)  # fmt: skip
# Events whose second argument is where something is written: copies and unpacking.
DESTINATION_EVENTS = frozenset(
    {"shutil.copyfile", "shutil.copymode", "shutil.copystat", "shutil.copytree",
     "shutil.unpack_archive"}
)  # fmt: skip
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC
_DEVNULL = os.path.normcase(os.path.abspath(os.devnull))  # noqa: PTH100 - a device, not a file


def _within(path: object, roots: tuple[str, ...]) -> bool:
    if isinstance(path, int):  # an open descriptor: what opened it was checked then
        return True
    try:
        text = os.fsdecode(path)  # str, bytes or a path-like object
    except TypeError:
        return False
    # The null device: writing there goes nowhere (pytest's logging opens it as abspath("nul"),
    # which Windows spells \\.\nul; pathlib knows no device names, hence os.path).
    if os.path.normcase(os.path.abspath(text)) == _DEVNULL:  # noqa: PTH100 - see above
        return True
    full = os.path.normcase(str(Path(text).resolve()))
    return any(full == root or full.startswith(root + os.sep) for root in roots)


def install_guard(write_roots: list[str]) -> None:
    """From now on in this process: writes only inside ``write_roots`` (and the temporary
    folder); no network, no programs, no native code. Refusals are ``PermissionError``, an
    ``OSError``, so code that handles a failed write handles this one too, and Python's own
    bytecode cache (which ignores an ``OSError``) is simply not written."""
    roots = tuple(
        os.path.normcase(str(Path(root).resolve()))
        for root in [*write_roots, tempfile.gettempdir()]
    )
    sys.dont_write_bytecode = True

    def hook(event: str, args: tuple) -> None:
        if event in REFUSED_EVENTS:
            raise PermissionError(f"vesper's guard refuses {event} for this tool")
        if event == "open" and args:
            path, mode, flags = (list(args) + [None, None, None])[:3]
            writing = (
                any(letter in mode for letter in "wax+")
                if isinstance(mode, str)
                else bool((flags or 0) & _WRITE_FLAGS)
            )
            if writing and not _within(path, roots):
                raise PermissionError(
                    "vesper's guard refuses writing outside the tool's own folder"
                )
        elif event in {"os.rename", "shutil.move"} and len(args) >= 2:
            if not (_within(args[0], roots) and _within(args[1], roots)):
                raise PermissionError("vesper's guard refuses moving a file outside its folder")
        elif event in PATH_EVENTS and args:
            if event == "sqlite3.connect" and args[0] in (":memory:", b":memory:", ""):
                return
            if not _within(args[0], roots):
                raise PermissionError(f"vesper's guard refuses {event} outside the tool's folder")
        elif event in DESTINATION_EVENTS and len(args) >= 2 and not _within(args[1], roots):
            raise PermissionError(f"vesper's guard refuses {event} outside the tool's folder")
        elif event == "shutil.make_archive" and args and not _within(args[0], roots):
            raise PermissionError("vesper's guard refuses writing an archive outside its folder")
        elif event.startswith("winreg.") and event not in {
            "winreg.ConnectRegistry", "winreg.OpenKey", "winreg.OpenKey/result",
            "winreg.QueryValue", "winreg.QueryInfoKey", "winreg.EnumKey", "winreg.EnumValue",
            "winreg.PyHKEY.Detach",
        }:  # fmt: skip
            raise PermissionError("vesper's guard refuses changing the registry")

    sys.addaudithook(hook)


def main(request_path: str) -> int:
    request = json.loads(Path(request_path).read_text(encoding="utf-8"))
    result_path = Path(request["result_path"])
    for entry in reversed(request.get("sys_path", [])):
        sys.path.insert(0, entry)
    for name in request.get("preload") or ():  # reviewed libraries, before the guard (D2)
        importlib.import_module(name)
    if request.get("guard"):
        install_guard(list(request["guard"]) + [str(result_path.parent)])
    try:
        module_name, function_name = request["entrypoint"].split(":", 1)
        function = getattr(importlib.import_module(module_name), function_name)
        value = function(**request["params"])
        try:
            payload = {"ok": True, "value": value}
            encoded = json.dumps(payload, ensure_ascii=False)
        except (TypeError, ValueError) as exc:
            raise TypeError(f"return value is not JSON-serialisable: {exc}") from None
    except BaseException as exc:  # the parent needs every failure, including SystemExit
        encoded = json.dumps(
            {
                "ok": False,
                "error_type": type(exc).__name__,
                "error_message": str(exc)[:2000],
                "traceback": traceback.format_exc()[-4000:],
            },
            ensure_ascii=False,
        )
        result_path.write_text(encoded, encoding="utf-8")
        return EXIT_RAISED
    result_path.write_text(encoded, encoding="utf-8")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
