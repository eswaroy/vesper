"""Stores derived from requests, which ``vesper forget`` and ``vesper purge`` must reach
(2026-10-16, with the engineer features).

Before this, each new store took one more parameter of ``safety/retention.forget`` and
``purge`` (facts, reminders, drafts). A store a request writes to now registers here instead: its
name (how the report says it), where it lives, and how to remove what the deleted requests made,
found from those requests' own results (``output_text``: a ``run_id``, a ``decision_id``). Each
one is read with the trace store's key when it is encrypted, as the others are.

``forget`` and ``purge`` call ``remove_all`` with what they deleted and how to send a folder to
the Recycle Bin (``trash``: a store whose rows own folders, as the coding agents' copies, sends
those too); a store that cannot be read is reported as not reached, never skipped silently.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class DerivedStore:
    name: str  # how the report names what was removed: "Kaggle runs it started"
    path: Callable[[], Path]
    # (path, deleted outputs, key, trash or None) -> rows removed
    remove: Callable[[Path, list[Any], Any, Callable[[str], None] | None], int]


def stores() -> list[DerivedStore]:
    """Every store a request may have written to, beyond the facts, reminders and drafts."""
    return [
        DerivedStore("Kaggle runs it started", _kaggle_path, _remove_kaggle_runs),
        DerivedStore("coding work it handed over", _agents_path, _remove_agent_runs),
        DerivedStore("research topics it followed", _research_path, _remove_research_follows),
        DerivedStore("CI runs it watched", _ciwatch_path, _remove_ci_watches),
        DerivedStore("projects and decisions it made", _projects_path, _remove_projects),
        DerivedStore("eval runs it made", _evals_path, _remove_eval_runs),
    ]


def _key_for(path: Path, key: Any) -> Any:
    from vesper.memory import sqlite as db

    return key if db.is_encrypted(path) else None


def _kaggle_path() -> Path:
    from vesper.memory.kaggleruns import default_path

    return default_path()


def _remove_kaggle_runs(path: Path, outputs: list[Any], key: Any, trash: Any = None) -> int:
    from vesper.memory.kaggleruns import RunStore, run_ids_in

    ids = run_ids_in(outputs)
    if not ids or not path.is_file():
        return 0
    with RunStore(path, key=_key_for(path, key)) as store:
        return store.remove(ids)


def _agents_path() -> Path:
    from vesper.memory.agentruns import default_path

    return default_path()


def _remove_agent_runs(path: Path, outputs: list[Any], key: Any, trash: Any = None) -> int:
    """The rows, and each one's copy and patch (to the Recycle Bin) when ``trash`` is given."""
    from vesper.memory.agentruns import AgentStore, run_ids_in

    ids = run_ids_in(outputs)
    if not ids or not path.is_file():
        return 0
    with AgentStore(path, key=_key_for(path, key)) as store:
        folders = store.folders(ids) if trash is not None else []
        removed = store.remove(ids)
    for folder in folders:
        trash(str(folder))
    return removed


def _research_path() -> Path:
    from vesper.memory.research import default_path

    return default_path()


def _remove_research_follows(path: Path, outputs: list[Any], key: Any, trash: Any = None) -> int:
    from vesper.memory.research import ResearchStore, follow_ids_in

    ids = follow_ids_in(outputs)
    if not ids or not path.is_file():
        return 0
    with ResearchStore(path, key=_key_for(path, key)) as store:
        return store.remove(ids)


def _ciwatch_path() -> Path:
    from vesper.memory.ciwatch import default_path

    return default_path()


def _remove_ci_watches(path: Path, outputs: list[Any], key: Any, trash: Any = None) -> int:
    from vesper.memory.ciwatch import WatchStore, watch_ids_in

    ids = watch_ids_in(outputs)
    if not ids or not path.is_file():
        return 0
    with WatchStore(path, key=_key_for(path, key)) as store:
        return store.remove(ids)


def _projects_path() -> Path:
    from vesper.memory.projects import default_path

    return default_path()


def _remove_projects(path: Path, outputs: list[Any], key: Any, trash: Any = None) -> int:
    """A decision it logged; a project it started, with every decision logged for it."""
    from vesper.memory.projects import ProjectStore, ids_in

    projects, decisions = ids_in(outputs, "project_id"), ids_in(outputs, "decision_id")
    if not (projects or decisions) or not path.is_file():
        return 0
    with ProjectStore(path, key=_key_for(path, key)) as store:
        return store.remove(projects=projects, decisions=decisions)


def _evals_path() -> Path:
    from vesper.memory.appevals import default_path

    return default_path()


def _remove_eval_runs(path: Path, outputs: list[Any], key: Any, trash: Any = None) -> int:
    """The runs a ``vesper evals run`` made, and every case's answer in them."""
    from vesper.memory.appevals import EvalStore, run_ids_in

    ids = run_ids_in(outputs)
    if not ids or not path.is_file():
        return 0
    with EvalStore(path, key=_key_for(path, key)) as store:
        return store.remove(ids)


def remove_all(
    derived: Iterable[DerivedStore], outputs: list[Any], key: Any,
    trash: Callable[[str], None] | None = None,
) -> dict[str, int]:  # fmt: skip
    """What each store lost: {name: rows}, ``-1`` for a store that could not be read."""
    removed: dict[str, int] = {}
    for store in derived:
        try:
            count = store.remove(store.path(), outputs, key, trash)
        except Exception:  # noqa: BLE001 - reported, never silent: the owner can look
            count = -1
        if count:
            removed[store.name] = count
    return removed
