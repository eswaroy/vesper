"""Hand-written demo 'capabilities' that exercise every sandbox outcome. Tests only."""

import os
import subprocess
import sys
import time
from pathlib import Path


def add(a, b):
    return {"sum": a + b}


def write_report(name, text):
    Path(name).write_text(text, encoding="utf-8")  # the working directory is output_dir
    return {"written": name}


def boom():
    raise ValueError("the tool failed on purpose")


def sleepy(seconds):
    time.sleep(seconds)
    return {"slept": seconds}


def spawn_and_sleep(pid_file):
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    Path(pid_file).write_text(str(child.pid), encoding="utf-8")
    time.sleep(60)


def hard_crash():
    os._exit(7)


def returns_object():
    return object()


def noisy():
    print("x" * 10_000)
    print("warning on stderr", file=sys.stderr)
    return {"ok": True}


def environment_keys():
    return sorted(os.environ)


def working_directory():
    return str(Path.cwd())


# The factory's guard (_child.install_guard, 2026-10-18): what code it wrote may and may not do.
def write_to(path):
    Path(path).write_text("written", encoding="utf-8")
    return {"written": str(path)}


def connect_out():
    import socket

    socket.create_connection(("192.0.2.1", 80), timeout=1)  # TEST-NET-1: never answers
    return {"connected": True}


def start_a_program():
    subprocess.run([sys.executable, "-c", "pass"], check=False)
    return {"started": True}


def remove_file(path):
    Path(path).unlink()  # the audit event is os.remove's
    return {"removed": str(path)}


def move_out(source, destination):
    Path(source).replace(destination)  # the audit event is os.rename's
    return {"moved": str(destination)}


def already_imported(name):
    return {"imported": name in sys.modules}


def load_native():
    import ctypes

    ctypes.CDLL("kernel32" if sys.platform == "win32" else "libc.so.6")
    return {"loaded": True}
