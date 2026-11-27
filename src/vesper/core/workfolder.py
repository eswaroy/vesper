"""The folder in front (2026-11-27, documents/github-expert.md section 3).

A git or GitHub request that names no repository ("commit my changes", "open a pull request")
means the repository the person is working in, when vesper can know it for sure:

- a request typed at a terminal (``cli``, ``shell``): the folder the terminal is in;
- a request from VS Code (``vscode``): the workspace folder the extension sends.

Every other front door (the page, voice, the phone, a trigger, MCP) has no folder in front: its
process's working folder says nothing about what the person is looking at. Then the words must
name the repository, or the active project is used (``memory/projects.py``), and otherwise the
capability asks. Never a guess.

``in_front()`` is read by the handlers through ``capabilities/tools/github.repo_of`` and the git
capabilities; ``applied`` wraps ``run_request``, as ``core/modes.applied`` does.
"""

import functools
from collections.abc import Callable
from contextvars import ContextVar
from pathlib import Path
from typing import Any

FRONT_DOORS = frozenset({"cli", "shell", "vscode"})
_IN_FRONT: ContextVar[Path | None] = ContextVar("vesper_folder_in_front", default=None)


def in_front() -> Path | None:
    """The folder the request came from, when its front door knows it; else None."""
    return _IN_FRONT.get()


def _usable(cwd: Any) -> Path | None:
    if cwd is None:
        return None
    folder = Path(cwd)
    return folder if folder.is_absolute() and folder.is_dir() else None


def applied(run: Callable[..., Any]) -> Callable[..., Any]:
    """``run_request``'s wrapper: the request's folder in front, while it runs."""

    @functools.wraps(run)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        door = str(kwargs.get("entry_point") or "cli")
        folder = _usable(kwargs.get("cwd")) if door in FRONT_DOORS else None
        token = _IN_FRONT.set(folder)
        try:
            return run(*args, **kwargs)
        finally:
            _IN_FRONT.reset(token)

    return wrapper
