"""Pass-through backend: runs REVIEWED code in a separate process on this machine.

What it enforces:
- **timeout** — the process and every process it started are killed (measured: tree
  kill removes grandchildren such as a LibreOffice instance);
- **crash isolation** — a native crash in the code cannot take down vesper;
- **a minimal environment** — only the variables Python needs, so stray tokens in the
  parent environment do not leak in;
- **an allowlist of packages** — only registered capability code, so an entrypoint such
  as ``os:system`` or ``builtins:eval`` is refused before anything runs.

What it does NOT enforce: memory, CPU, network, filesystem. It is not a security
boundary, which is why UNTRUSTED code never reaches it (see ``select_backend``).
Measured overhead: ~37 ms per call to start the child process.

A request with ``confine_writes`` (code the capability factory wrote, once the owner
approved it) runs under ``_child.install_guard``: writes only in its run folder, no
network, no programs. A guard, still not a boundary: the result's ``enforced`` says so.
"""

import contextlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from vesper.safety.sandbox.contract import (
    CodeTrust,
    Enforcement,
    Isolation,
    Outcome,
    SandboxBackend,
    SandboxRefusedError,
    SandboxRequest,
    SandboxResult,
)

STREAM_LIMIT = 4000  # characters of stdout/stderr kept per run
_CHILD_SCRIPT = Path(__file__).with_name("_child.py")  # standard library imports only
DEFAULT_ALLOWED_PACKAGES = ("vesper.capabilities.",)
_ENV_KEEP = ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATH", "VESPER_HOME")  # PATH: DLL lookup


class PassThroughBackend:
    name = "passthrough"
    isolation = Isolation.PROCESS
    enforced = Enforcement(timeout=True, memory=False, cpu=False, network=False, filesystem=False)

    def __init__(
        self,
        *,
        allowed_packages: Sequence[str] = DEFAULT_ALLOWED_PACKAGES,
        extra_sys_path: Sequence[Path] = (),
        python: Path | None = None,
    ) -> None:
        self._allowed = tuple(allowed_packages)
        self._extra_sys_path = [str(Path(p).resolve()) for p in extra_sys_path]
        self._python = str(python or sys.executable)

    def available(self) -> bool:
        return Path(self._python).is_file()

    def refusal(self, request: SandboxRequest) -> str | None:
        if request.trust is not CodeTrust.REVIEWED:
            return "runs only reviewed code (it is not a security boundary)"
        module = request.module
        if not any(module == p.rstrip(".") or module.startswith(p) for p in self._allowed):
            return f"module {module!r} is outside the allowed packages {list(self._allowed)}"
        return None

    def run(self, request: SandboxRequest) -> SandboxResult:
        refusal = self.refusal(request)
        if refusal is not None:  # defence in depth: never trust that the caller selected us
            raise SandboxRefusedError(f"{self.name}: {refusal}")
        started = time.perf_counter()
        started_wall = time.time()
        with tempfile.TemporaryDirectory(prefix="vesper-sandbox-") as scratch:
            scratch_dir = Path(scratch)
            result_path = scratch_dir / "result.json"
            request_path = scratch_dir / "request.json"
            request_path.write_text(
                json.dumps(
                    {
                        "entrypoint": request.entrypoint,
                        "params": dict(request.params),
                        "result_path": str(result_path),
                        "sys_path": self._extra_sys_path,
                        "preload": list(request.preload),
                        # where code the factory wrote may write: its run folder (_child.py)
                        "guard": (
                            [str(request.output_dir or scratch_dir)]
                            if request.confine_writes
                            else None
                        ),
                    }
                ),
                encoding="utf-8",
            )
            process = subprocess.Popen(
                # Run the child as a script, not `-m vesper.safety.sandbox._child`: `-m` imports
                # the parent packages first (~30 ms the child never uses). `-I` ignores PYTHON*
                # variables and the user site, and keeps the script's folder off sys.path.
                [self._python, "-I", str(_CHILD_SCRIPT), str(request_path)],
                cwd=request.output_dir or scratch_dir,
                env=_minimal_environment(scratch_dir if request.confine_writes else None),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                **_process_group_options(),
            )
            timed_out, cancelled, stdout, stderr = _wait(process, request)
            payload = _read_result(result_path)

        return _result(
            request,
            backend=self,
            timed_out=timed_out,
            cancelled=cancelled,
            exit_code=process.returncode,
            payload=payload,
            stdout=stdout,
            stderr=stderr,
            duration_ms=(time.perf_counter() - started) * 1000,
            outputs=_changed_files(request.output_dir, since=started_wall),
        )


def _result(
    request: SandboxRequest,
    *,
    backend: SandboxBackend,  # its name, isolation and what it enforced (docker.py's too)
    timed_out: bool,
    exit_code: int | None,
    cancelled: bool = False,
    payload: dict | None,
    stdout: bytes,
    stderr: bytes,
    duration_ms: float,
    outputs: tuple[Path, ...],
) -> SandboxResult:
    if cancelled:
        outcome, value = Outcome.CANCELLED, None
        error_type, error_message = "Cancelled", "stopped on request"
    elif timed_out:
        outcome, value = Outcome.TIMEOUT, None
        error_type, error_message = "Timeout", f"killed after {request.limits.timeout_s:g} s"
    elif payload is None:
        outcome, value = Outcome.CRASHED, None
        error_type, error_message = "Crashed", f"process exited with code {exit_code} and no result"
    elif payload.get("ok"):
        outcome, value, error_type, error_message = Outcome.OK, payload.get("value"), None, None
    else:
        outcome, value = Outcome.RAISED, None
        error_type, error_message = payload.get("error_type"), payload.get("error_message")
    return SandboxResult(
        run_id=request.run_id,
        outcome=outcome,
        value=value,
        error_type=error_type,
        error_message=error_message,
        stdout=_text(stdout),
        stderr=_text(stderr),
        exit_code=exit_code,
        duration_ms=duration_ms,
        backend=backend.name,
        isolation=backend.isolation,
        enforced=backend.enforced,
        outputs=outputs,
    )


_STOP_POLL_S = 0.5  # how often a run that may be cancelled is asked whether to stop


def _wait(
    process: subprocess.Popen, request: SandboxRequest, kill: Callable[[], None] | None = None
) -> tuple[bool, bool, bytes, bytes]:
    """(timed out, cancelled, stdout, stderr): wait for the child, killing its whole tree on a
    timeout or a stop request. ``communicate`` keeps draining both pipes between slices (a
    timed-out ``communicate`` may be called again), so a chatty child never blocks on a pipe.
    Without ``should_stop`` it is exactly one wait of the whole timeout, as before. ``kill``
    replaces the tree kill: a container lives on when its client process dies (docker.py).
    """
    deadline = time.monotonic() + request.limits.timeout_s
    while True:
        remaining = deadline - time.monotonic()
        stopping = request.should_stop is not None and request.should_stop()
        if remaining <= 0 or stopping:
            (kill or (lambda: _kill_tree(process)))()
            stdout, stderr = process.communicate()
            return not stopping, stopping, stdout, stderr
        slice_s = remaining if request.should_stop is None else min(_STOP_POLL_S, remaining)
        try:
            stdout, stderr = process.communicate(timeout=slice_s)
            return False, False, stdout, stderr
        except subprocess.TimeoutExpired:
            continue


def _minimal_environment(scratch: Path | None = None) -> dict[str, str]:
    """Only what Python needs. With ``scratch`` (a guarded run), a temporary folder of its own
    inside it: the guard lets code write in the temporary folder, never in the owner's."""
    env = {key: os.environ[key] for key in _ENV_KEEP if key in os.environ}
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    if scratch is not None:
        private = scratch / "tmp"
        private.mkdir(exist_ok=True)
        env["TEMP"] = env["TMP"] = str(private)
    return env


def _process_group_options() -> dict:
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def _kill_tree(process: subprocess.Popen) -> None:
    """Kill the process and everything it started (a tool may launch LibreOffice)."""
    if sys.platform == "win32":
        taskkill = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "taskkill.exe"
        subprocess.run(  # absolute path, argument list, no shell
            [str(taskkill), "/T", "/F", "/PID", str(process.pid)], capture_output=True, check=False
        )
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    if process.poll() is None:
        process.kill()


def _read_result(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _text(stream: bytes | None) -> str:
    if not stream:
        return ""
    text = stream.decode("utf-8", errors="replace")
    return text if len(text) <= STREAM_LIMIT else text[:STREAM_LIMIT] + "\n[truncated]"


def _changed_files(directory: Path | None, *, since: float) -> tuple[Path, ...]:
    if directory is None:
        return ()
    return tuple(
        sorted(
            path
            for path in directory.rglob("*")
            if path.is_file() and path.stat().st_mtime >= since - 1.0  # coarse mtime clocks
        )
    )
