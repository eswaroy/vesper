"""Long-running local services capabilities depend on, started on demand.

A capability declares ``service_available: <name>`` as a precondition. The executor
checks it **in vesper's own process, before the handler runs**, and starting the
service when it is down is part of the check.

Services are owned here and never by a handler, for two measured reasons:

- A sandboxed handler's output is piped to its parent. A service it started would
  inherit those pipes and hold them open, so the call would never return.
- On timeout the sandbox kills the handler's whole process tree, which would take a
  shared service down with one slow conversion.

A service outlives the command that started it and is reused by the next one. Stop
it with ``vesper office stop``.
"""

import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from vesper.core.binaries import BinaryUnavailableError, resolve_binary
from vesper.core.paths import tools_dir

OFFICE_PIPE = "vesper_office"
OFFICE_START_TIMEOUT_S = 60.0
_CLIENT = Path(__file__).with_name("office_client.py")


class ServiceUnavailableError(RuntimeError):
    """The service is not running and could not be started."""


def office_profile_url(*, cold: bool = False) -> str:
    """An isolated LibreOffice profile, so vesper never touches a personal one.

    A cold one-off conversion gets **its own** profile. On the listener's profile,
    ``soffice --convert-to`` hands the job to the running listener and then tells it
    to exit — measured 2026-09-17: the listener was gone after one cold conversion,
    so every later conversion silently fell back to a ~4 s cold start.
    """
    name = "libreoffice-profile-cold" if cold else "libreoffice-profile"
    return (tools_dir() / name).resolve().as_uri()


def office_client(*arguments: str, timeout_s: float = 30.0) -> subprocess.CompletedProcess:
    """Run the UNO client under LibreOffice's Python. Never raises for a failed command."""
    python = resolve_binary("office_python")
    return subprocess.run(
        [str(python), str(_CLIENT), *arguments],
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
        stdin=subprocess.DEVNULL,
    )


def office_running() -> bool:
    try:
        return office_client("ping", OFFICE_PIPE, timeout_s=15).returncode == 0
    except (BinaryUnavailableError, subprocess.TimeoutExpired):
        return False


def ensure_office(start_timeout_s: float = OFFICE_START_TIMEOUT_S) -> str:
    """Make sure the listener is up. Returns "running" or "started"."""
    if office_running():
        return "running"
    try:
        soffice = resolve_binary("soffice_service")
    except BinaryUnavailableError as error:
        raise ServiceUnavailableError(str(error)) from None

    flags = 0
    if sys.platform == "win32":
        # Its own process group, no console, and no handles to our pipes.
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    subprocess.Popen(  # noqa: S603  absolute path from KNOWN_BINARIES, argument list
        [
            str(soffice),
            f"-env:UserInstallation={office_profile_url()}",
            "--headless",
            "--invisible",
            "--nologo",
            "--nodefault",
            "--norestore",
            f"--accept=pipe,name={OFFICE_PIPE};urp;",
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=flags,
        cwd=os.fspath(tools_dir()),
    )
    deadline = time.monotonic() + start_timeout_s
    while time.monotonic() < deadline:
        if office_running():
            return "started"
        time.sleep(0.5)
    raise ServiceUnavailableError(
        f"LibreOffice did not start listening within {start_timeout_s:g} s"
    )


def stop_office() -> bool:
    """Ask the listener to exit. True if one was running."""
    if not office_running():
        return False
    office_client("stop", OFFICE_PIPE, timeout_s=30)
    return True


SERVICES: dict[str, Callable[[], str]] = {"office": ensure_office}


def ensure_service(name: str) -> str:
    start = SERVICES.get(name)
    if start is None:
        raise ServiceUnavailableError(
            f"{name!r} is not a known service (known: {', '.join(sorted(SERVICES))})"
        )
    return start()
