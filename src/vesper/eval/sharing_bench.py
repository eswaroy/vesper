"""Two vesper processes asking the local model at once: one server, or two? (top-tier B3)

``vesper eval --model-sharing``. Two child processes (as the page and ``vesper voice`` would be)
each build their own ``core/local_llm.LocalModel`` and, at the same moment, ask it one short
NORMAL question through ``providers.stream_chat``, as the cascade's local rung does. Run twice:
without the lease (each process alone, as before B3) and with it (``core/llmlease``, in a
temporary folder). Counted: llama-server processes started, their memory (working set, just
after answering), where each answer came from, each process's time to its first word, and the
card's memory while both are up. Numbers only; the question is fixed and nothing leaves the
machine. It uses the GPU: run it on AC with nothing else holding the local model.
"""

import contextlib
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

QUESTION = "In one sentence, what is a hash table?"
MAX_TOKENS = 48
DELAY_S = 12.0  # time for both children to import vesper before asking together


def summarise(results: list[dict[str, Any]], gpu_used_mib: int | None) -> dict[str, Any]:
    """Two children's results as the bench reports them."""
    owned = [r for r in results if r.get("server_pid")]
    return {
        "servers": len({r["server_pid"] for r in owned}),
        "server_ram_mb": sum(r.get("server_mb", 0) for r in owned),
        "devices": sorted(r.get("device", "?") for r in results),
        "borrowed": sum(1 for r in results if r.get("borrowed_from")),
        "first_word_ms": sorted(r.get("first_word_ms", -1) for r in results),
        "total_ms": sorted(r.get("total_ms", -1) for r in results),
        "failed": [r["error"] for r in results if r.get("error")],
        "gpu_used_mib": gpu_used_mib,
    }


def measure(*, shared: bool, delay_s: float = DELAY_S) -> dict[str, Any]:
    """One run: two children asking together, with or without the lease."""
    import subprocess

    from vesper.core import local_llm

    with tempfile.TemporaryDirectory(prefix="vesper-sharing-") as folder:
        start_at = time.time() + delay_s
        children = [
            subprocess.Popen(  # noqa: S603 - this interpreter, this module, fixed arguments
                [
                    sys.executable,
                    "-m",
                    "vesper.eval.sharing_bench",
                    "--child",
                    folder if shared else "-",
                    repr(start_at),
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
            )  # fmt: skip
            for _ in range(2)
        ]
        try:
            results = []
            for child in children:
                line = child.stdout.readline() if child.stdout else ""
                results.append(json.loads(line) if line.strip() else {"error": "no answer"})
            gpu = local_llm.read_gpu()
        finally:
            for child in children:
                with contextlib.suppress(OSError, ValueError):
                    if child.stdin:
                        child.stdin.write("\n")
                        child.stdin.flush()
            for child in children:
                try:
                    child.wait(60)
                except subprocess.TimeoutExpired:
                    child.kill()
    return summarise(results, gpu.used_mib if gpu is not None else None)


def _child(lease_dir: str, start_at: float) -> dict[str, Any]:
    """One process's ask, timed; its own server is kept until the parent says to stop."""
    from dataclasses import replace

    import httpx

    from vesper.core import local_llm
    from vesper.core.cascade import _one_system_message
    from vesper.core.llmlease import Lease
    from vesper.core.provider_config import LOCAL
    from vesper.core.providers import stream_chat
    from vesper.safety.redaction import Redactor
    from vesper.safety.secrets import SecretValue
    from vesper.safety.sensitivity import EgressGate

    lease = Lease(Path(lease_dir)) if lease_dir != "-" else None
    model = local_llm.LocalModel(lease=lease)
    gate, messages = EgressGate(Redactor()), [{"role": "user", "content": QUESTION}]
    while time.time() < start_at:
        time.sleep(0.01)
    began = time.monotonic()
    first: list[float] = []
    result: dict[str, Any] = {}
    try:
        with httpx.Client() as client, model.serving(LOCAL.model) as served:
            config = replace(LOCAL, base_url=served.base_url)
            stream_chat(config, _one_system_message(messages), api_key=SecretValue("local"),
                        gate=gate, client=client,
                        on_text=lambda piece: first or first.append(time.monotonic()),
                        extra={"max_tokens": MAX_TOKENS, "temperature": 0})  # fmt: skip
            result["device"] = served.choice.device
        result["first_word_ms"] = round(((first[0] if first else time.monotonic()) - began) * 1e3)
        result["total_ms"] = round((time.monotonic() - began) * 1e3)
        status = model.status()
        result["borrowed_from"] = status.get("borrowed_from")
        process = model._state.process
        if process is not None and process.poll() is None:
            result["server_pid"] = process.pid
            result["server_mb"] = _working_set_mb(process.pid)
    except Exception as error:  # noqa: BLE001 - reported by kind, the other child goes on
        result["error"] = type(error).__name__
        if isinstance(error, local_llm.LocalModelUnavailable):
            result["error"] += f": {str(error)[:200]}"  # vesper's own reason, never a request
    return {"result": result, "model": model}


def _working_set_mb(pid: int) -> int:
    """A process's working set in MB (Windows' own count), 0 when it cannot be read."""
    if sys.platform != "win32":
        return 0
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD),
                    ("peak_ws", ctypes.c_size_t), ("ws", ctypes.c_size_t),
                    ("a", ctypes.c_size_t), ("b", ctypes.c_size_t), ("c", ctypes.c_size_t),
                    ("d", ctypes.c_size_t), ("pagefile", ctypes.c_size_t),
                    ("peak_pagefile", ctypes.c_size_t)]  # fmt: skip

    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return 0
    try:
        counters = Counters()
        counters.cb = ctypes.sizeof(Counters)
        psapi = ctypes.WinDLL("psapi")
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
        if not psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
            return 0
        return round(counters.ws / (1024 * 1024))
    finally:
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle(handle)


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[0] != "--child":
        return 2
    done = _child(argv[1], float(argv[2]))
    sys.stdout.write(json.dumps(done["result"]) + "\n")
    sys.stdout.flush()
    sys.stdin.readline()  # the parent has read both answers
    done["model"].stop("bench over")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
