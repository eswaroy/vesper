"""What setup needs to know about this machine (documents/first-run-plan.md, section 3.2).

Windows calls only, nothing sent: the Windows build, total memory, free disk on vesper's drive,
the NVIDIA card (``nvidia-smi`` from System32, as ``local_llm`` reads it) and the CUDA version its
driver supports, and whether vesper's folder is synced by a cloud client (a live SQLite file in a
synced folder is corrupted mid-write). ``read`` never raises: what it cannot read is None.
"""

import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
_SYNCED = ("onedrive", "google drive", "my drive", "dropbox", "icloud")


@dataclass(frozen=True, slots=True)
class Machine:
    windows_build: int | None
    ram_mb: int | None  # total physical memory
    disk_free_mb: int | None
    gpu_mib: int | None  # the NVIDIA card's memory; None: no card, or no answer
    cuda: tuple[int, int] | None  # the newest CUDA its driver supports
    synced: str | None  # the synced folder vesper's home sits in, by name


def read(home: Path) -> Machine:
    gpu_mib, cuda = _nvidia()
    return Machine(_windows_build(), _total_ram_mb(), _disk_free_mb(home), gpu_mib, cuda,
                   synced_folder(home))  # fmt: skip


def synced_folder(path: Path) -> str | None:
    """The part of ``path`` a cloud client syncs (OneDrive, Google Drive, Dropbox, iCloud)."""
    for part in path.resolve().parts:
        if any(marker in part.lower() for marker in _SYNCED):
            return part
    return None


def _windows_build() -> int | None:
    try:
        return int(sys.getwindowsversion().build)  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        return None


def _total_ram_mb() -> int | None:
    if sys.platform != "win32":
        return None
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong),  # noqa: RUF012
                    ("total", ctypes.c_ulonglong), ("available", ctypes.c_ulonglong),
                    ("total_page", ctypes.c_ulonglong), ("free_page", ctypes.c_ulonglong),
                    ("total_virtual", ctypes.c_ulonglong), ("free_virtual", ctypes.c_ulonglong),
                    ("free_extended", ctypes.c_ulonglong)]  # fmt: skip

    status = Status()
    status.length = ctypes.sizeof(Status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    return int(status.total // 2**20)


def _disk_free_mb(home: Path) -> int | None:
    probe = home
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    try:
        return int(shutil.disk_usage(probe).free // 2**20)
    except OSError:
        return None


def _nvidia(timeout_s: float = 10.0) -> tuple[int | None, tuple[int, int] | None]:
    """The card's memory and its driver's CUDA version, from ``nvidia-smi``'s own report."""
    from vesper.core.binaries import BinaryUnavailableError, resolve_binary

    try:
        smi = resolve_binary("nvidia_smi")
        report = subprocess.run(  # noqa: S603 - a fixed program from System32, no arguments
            [str(smi)], capture_output=True, text=True, timeout=timeout_s, check=False,
            creationflags=_NO_WINDOW,
        ).stdout  # fmt: skip
        memory = subprocess.run(  # noqa: S603 - a fixed program and fixed arguments
            [str(smi), "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=timeout_s, check=False,
            creationflags=_NO_WINDOW,
        ).stdout  # fmt: skip
    except (BinaryUnavailableError, OSError, subprocess.SubprocessError):
        return None, None
    return parse_nvidia(report, memory)


def parse_nvidia(report: str, memory: str) -> tuple[int | None, tuple[int, int] | None]:
    found = re.search(r"CUDA Version:\s*(\d+)\.(\d+)", report)
    cuda = (int(found.group(1)), int(found.group(2))) if found else None
    try:
        gpu_mib = int(memory.strip().splitlines()[0].strip())
    except (IndexError, ValueError):
        gpu_mib = None
    return gpu_mib, cuda
