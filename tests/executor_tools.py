"""Hand-written demo handlers that exercise every executor outcome. Tests only.

Sandboxed handlers run with the attempt directory as their working directory, so a
relative file name lands inside the run, exactly as a real tool's would.
"""

import shutil
import time
from pathlib import Path

from vesper.capabilities.errors import PreconditionError


def write_text(source_path, text="converted"):
    Path("out.txt").write_text(text, encoding="utf-8")
    return {"artifact": "out.txt"}


def write_empty(source_path, text="converted"):
    Path("out.txt").touch()  # soffice's favourite failure: exit 0, zero bytes
    return {"artifact": "out.txt"}


def empty_once(source_path, text="converted"):
    """Writes nothing useful on the first attempt only (the run directory remembers)."""
    marker = Path("..") / "tried-once"
    if marker.exists():
        Path("out.txt").write_text(text, encoding="utf-8")
    else:
        marker.touch()
        Path("out.txt").touch()
    return {"artifact": "out.txt"}


def copy_source(source_path, text="converted"):
    shutil.copyfile(source_path, "out.txt")
    return {"artifact": "out.txt"}


def escape(source_path, text="converted"):
    return {"artifact": source_path}  # claims the input file as its output


def cannot_run(source_path, text="converted"):
    raise PreconditionError("the source file is password-protected")


def explode(source_path, text="converted"):
    raise ValueError("bad arithmetic inside the tool")


def slow(source_path, text="converted"):
    time.sleep(30)
    return {"artifact": "out.txt"}


def not_a_mapping(source_path, text="converted"):
    return ["out.txt"]


# ------------------------------------------------------------------ in-process handlers
def facts(query):
    return {"answer": f"facts about {query}"}


def facts_slow(query):
    time.sleep(5)
    return {"answer": "too late"}


def facts_cannot(query):
    raise PreconditionError("no interpreter is active")


# ------------------------------------------------------------------ composite steps
def extract(source_path):
    Path("text.txt").write_text(
        Path(source_path).read_text(encoding="utf-8").upper(), encoding="utf-8"
    )
    return {"artifact": "text.txt"}


def count_words(text_path):
    return {"words": len(Path(text_path).read_text(encoding="utf-8").split())}


def count_words_after_marker(text_path, marker_path):
    """Fails until the marker file exists: lets a test fail a run, fix it, and resume."""
    if not Path(marker_path).exists():
        from vesper.capabilities.errors import CapabilityError

        raise CapabilityError("the marker is not there yet")
    return {"words": len(Path(text_path).read_text(encoding="utf-8").split())}
