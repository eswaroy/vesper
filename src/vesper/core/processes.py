"""Other programs vesper starts and must be able to end (2026-10-17, moved here from
``capabilities/actions/codeagent.py`` and ``clone.py`` when the MCP client needed them too).

- ``contain(pid)``: a Windows job object that ends the program, and whatever it starts, when
  vesper ends (KILL_ON_JOB_CLOSE; nothing else is capped: unlike the local model's job in
  ``core/local_llm.py``, which also caps committed memory);
- ``release(job)``: closing the job ends anything still in it;
- ``kill_tree(process)``: the program and what it started, now (Windows' own taskkill).
"""

import os
import subprocess
from pathlib import Path
from typing import Any

_CREATE_NO_WINDOW = 0x08000000


def contain(pid: int) -> Any:
    """The job holding ``pid``; None off Windows or when Windows refuses."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [("user_time", ctypes.c_int64), ("job_time", ctypes.c_int64),  # noqa: RUF012
                    ("flags", wintypes.DWORD), ("min_ws", ctypes.c_size_t),
                    ("max_ws", ctypes.c_size_t), ("processes", wintypes.DWORD),
                    ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
                    ("scheduling", wintypes.DWORD)]  # fmt: skip

    class Extended(ctypes.Structure):
        _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6),  # noqa: RUF012
                    ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t),
                    ("peak_process", ctypes.c_size_t), ("peak_job", ctypes.c_size_t)]  # fmt: skip

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                                 wintypes.DWORD]  # fmt: skip
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        return None
    info = Extended()
    info.basic.flags = 0x2000  # KILL_ON_JOB_CLOSE
    kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
    process = kernel32.OpenProcess(0x0100 | 0x0001, False, pid)  # SET_QUOTA | TERMINATE
    if process:
        kernel32.AssignProcessToJobObject(job, process)
        kernel32.CloseHandle(process)
    return job


def release(job: Any) -> None:
    """Closing the job ends anything still in it."""
    if job and os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle(job)


def kill_tree(process: subprocess.Popen) -> None:
    """The program and everything it started, ended now."""
    taskkill = Path(os.environ.get("SYSTEMROOT", "C:/Windows")) / "System32" / "taskkill.exe"
    subprocess.run(  # noqa: S603 - a fixed system program
        [str(taskkill), "/T", "/F", "/PID", str(process.pid)], capture_output=True, check=False,
        creationflags=_CREATE_NO_WINDOW,
    )  # fmt: skip
    process.wait(10)
