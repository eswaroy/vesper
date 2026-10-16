"""Stores derived from requests, which ``vesper forget`` and ``vesper purge`` must reach
(2026-10-16, with the engineer features).

Before this, each new store took one more parameter of ``safety/retention.forget`` and
``purge`` (facts, reminders, drafts). A store a request writes to now registers here instead: its
name (how the report says it), where it lives, and how to remove what the deleted requests made,
found from those requests' own results (``output_text``: a ``run_id``, a ``decision_id``). Each
one is read with the trace store's key when it is encrypted, as the others are.

``forget`` and ``purge`` call ``remove_all`` with what they deleted; a store that cannot be read
is reported as not reached, never skipped silently.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class DerivedStore:
    name: str  # how the report names what was removed: "Kaggle runs it started"
    path: Callable[[], Path]
    remove: Callable[[Path, list[Any], Any], int]  # (path, deleted outputs, key) -> removed


def stores() -> list[DerivedStore]:
    """Every store a request may have written to, beyond the facts, reminders and drafts."""
    return [DerivedStore("Kaggle runs it started", _kaggle_path, _remove_kaggle_runs)]


def _key_for(path: Path, key: Any) -> Any:
    from vesper.memory import sqlite as db

    return key if db.is_encrypted(path) else None


def _kaggle_path() -> Path:
    from vesper.memory.kaggleruns import default_path

    return default_path()


def _remove_kaggle_runs(path: Path, outputs: list[Any], key: Any) -> int:
    from vesper.memory.kaggleruns import RunStore, run_ids_in

    ids = run_ids_in(outputs)
    if not ids or not path.is_file():
        return 0
    with RunStore(path, key=_key_for(path, key)) as store:
        return store.remove(ids)


def remove_all(derived: Iterable[DerivedStore], outputs: list[Any], key: Any) -> dict[str, int]:
    """What each store lost: {name: rows}, ``-1`` for a store that could not be read."""
    removed: dict[str, int] = {}
    for store in derived:
        try:
            count = store.remove(store.path(), outputs, key)
        except Exception:  # noqa: BLE001 - reported, never silent: the owner can look
            count = -1
        if count:
            removed[store.name] = count
    return removed
