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
    # (path, deleted trace ids, key, trash or None) -> rows removed: for a store built from
    # requests' words rather than their results (the factory's wish-list groups, 2026-10-18)
    by_ids: Callable[[Path, list[str], Any, Callable[[str], None] | None], int] | None = None


def stores() -> list[DerivedStore]:
    """Every store a request may have written to, beyond the facts, reminders and drafts."""
    return [
        DerivedStore(
            "notification evidence and selected dataset watches",
            _attention_path,
            _remove_nothing,
            by_ids=_remove_attention,
        ),
        DerivedStore("queued work", _jobs_path, _remove_nothing, by_ids=_remove_jobs),
        DerivedStore(
            "task checkpoints and artifacts",
            _tasks_path,
            _remove_nothing,
            by_ids=_remove_tasks,
        ),
        DerivedStore("Kaggle runs it started", _kaggle_path, _remove_kaggle_runs),
        DerivedStore(
            "things captured on the phone or noted from your voice",
            _inbox_path,
            _remove_kept_ideas,
            by_ids=_remove_captures,
        ),
        DerivedStore(
            "learning goals, questions and answers",
            _learning_path,
            _remove_nothing,
            by_ids=_remove_learning,
        ),
        DerivedStore(
            "experiment records and evidence",
            _experiments_path,
            _remove_nothing,
            by_ids=_remove_experiments,
        ),
        DerivedStore(
            "books and papers it added", _knowledge_path, _remove_nothing, by_ids=_remove_knowledge
        ),
        DerivedStore("coding work it handed over", _agents_path, _remove_agent_runs),
        DerivedStore("builds it started", _builds_path, _remove_nothing, by_ids=_remove_builds),
        DerivedStore(
            "lines proposed about the owner", _profile_path, _remove_nothing, by_ids=_remove_profile
        ),
        DerivedStore("research topics it followed", _research_path, _remove_research_follows),
        DerivedStore("CI runs it watched", _ciwatch_path, _remove_ci_watches),
        DerivedStore("projects and decisions it made", _projects_path, _remove_projects),
        DerivedStore("eval runs it made", _evals_path, _remove_eval_runs),
        DerivedStore("routines it kept", _routines_path, _remove_routines),
        DerivedStore(
            "pages browsing memory kept", _browsing_path, _remove_nothing, by_ids=_remove_pages
        ),
        DerivedStore("pages it watched", _pagewatch_path, _remove_watches),
        DerivedStore("sets of tabs it saved", _tabsets_path, _remove_tabsets),
        DerivedStore("standing orders it kept", _orders_path, _remove_orders),
        DerivedStore(
            "commitments, repeats, candidates and work blocks it kept",
            _commitments_path,
            _remove_nothing,
            by_ids=_remove_commitments,
        ),  # fmt: skip
        DerivedStore(
            "files handed to the page", _uploads_path, _remove_nothing, by_ids=_remove_uploads
        ),
        DerivedStore(
            "wish-list groups and tools proposed from them",
            _factory_path,
            _remove_factory_proposals,
            by_ids=_remove_factory_groups,
        ),  # fmt: skip
    ]


def _uploads_path() -> Path:
    from vesper.memory import uploads

    return uploads.default_dir()


def _remove_uploads(path: Path, trace_ids: list[str], key: Any, trash: Any = None) -> int:
    """The batches of files the deleted requests were handed (memory/uploads.py)."""
    from vesper.memory import uploads

    return uploads.forget(path, trace_ids, key, trash) if trash is not None else 0


def _remove_nothing(path: Path, outputs: list[Any], key: Any, trash: Any = None) -> int:
    return 0


def _experiments_path():
    from vesper.memory.experiments import default_path

    return default_path()


def _remove_experiments(path, trace_ids, key, trash=None):
    from vesper.memory.experiments import ExperimentStore

    if not path.is_file():
        return 0
    with ExperimentStore(path, key=_key_for(path, key)) as store:
        return store.forget(trace_ids)


def _attention_path() -> Path:
    from vesper.memory.attention import default_path

    return default_path()


def _remove_attention(path: Path, trace_ids: list[str], key: Any, trash: Any = None) -> int:
    from vesper.memory.attention import AttentionStore

    if not path.is_file():
        return 0
    with AttentionStore(path, key=_key_for(path, key)) as store:
        return store.forget(trace_ids)


def _jobs_path() -> Path:
    from vesper.jobs.queue import default_jobs_dir

    return default_jobs_dir() / "jobs.sqlite"


def _remove_jobs(path: Path, trace_ids: list[str], key: Any, trash: Any = None) -> int:
    if not path.is_file():
        return 0
    from vesper.jobs.queue import JobStore

    return JobStore(path.parent).remove_traces(trace_ids)


def _tasks_path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "tasks"


def _remove_tasks(path: Path, trace_ids: list[str], key: Any, trash: Any = None) -> int:
    if trash is None or not path.is_dir():
        return 0
    removed = 0
    for trace_id in trace_ids:
        if Path(trace_id).name != trace_id or trace_id in (".", ".."):
            continue
        task = path / trace_id
        if task.is_dir() and task.resolve().is_relative_to(path.resolve()):
            trash(str(task))
            removed += 1
    return removed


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


def _builds_path() -> Path:
    from vesper.memory.builds import default_path

    return default_path()


def _remove_builds(path: Path, trace_ids: list[str], key: Any, trash: Any = None) -> int:
    """Each build a deleted request started, its units, and its workspace to the Recycle Bin."""
    from vesper.memory.builds import BuildStore

    if not trace_ids or not path.is_file():
        return 0
    with BuildStore(path, key=_key_for(path, key)) as store:
        rows = store.by_trace(trace_ids)
        for row in rows:
            store.remove(int(row["id"]))
            if trash is not None and row["workspace"] and Path(row["workspace"]).exists():
                trash(row["workspace"])
    return len(rows)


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


def _routines_path() -> Path:
    from vesper.memory.routines import default_path

    return default_path()


def _remove_routines(path: Path, outputs: list[Any], key: Any, trash: Any = None) -> int:
    from vesper.memory.routines import RoutineStore, routine_ids_in

    ids = routine_ids_in(outputs)
    if not ids or not path.is_file():
        return 0
    with RoutineStore(path, key=_key_for(path, key)) as store:
        return store.remove(ids)


def _commitments_path() -> Path:
    from vesper.memory.commitments import default_path

    return default_path()


def _remove_commitments(path: Path, trace_ids: list[str], key: Any, trash: Any = None) -> int:
    """W07: what the forgotten requests made (by their trace ids, kept on every row), with the
    reminders linked to those commitments. A calendar event booked is the owner's calendar's:
    its row here goes, the event stays (``vesper undo`` takes an event back)."""
    from vesper.memory.commitments import CommitmentStore

    if not path.is_file():
        return 0
    with CommitmentStore(path, key=_key_for(path, key)) as store:
        return store.remove_traces(trace_ids)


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


def _learning_path() -> Path:
    from vesper.memory import learning

    return learning.default_path()


def _remove_learning(path: Path, trace_ids: list[str], key: Any, trash: Any = None) -> int:
    """W16: what the forgotten requests made, by the trace id on every row: a goal with its
    whole history, else the questions, answers and materials those requests made."""
    from vesper.memory import learning

    if not path.is_file():
        return 0
    with learning.LearningStore(path, key=_key_for(path, key)) as store:
        return store.forget_traces(trace_ids)


def _browsing_path() -> Path:
    from vesper.memory import browsing

    return browsing.default_path()


def _remove_pages(path: Path, trace_ids: list[str], key: Any, trash: Any = None) -> int:
    """A page browsing memory kept: its own content-free row is the one forgotten."""
    from vesper.memory import browsing

    with browsing.BrowsingStore(path, key=key) as store:
        return store.forget_traces(trace_ids)


def _pagewatch_path() -> Path:
    from vesper.memory import pagewatch

    return pagewatch.default_path()


def _remove_watches(path: Path, outputs: list[Any], key: Any, trash: Any = None) -> int:
    """A watch the request made (web.watch): its result names it (``watch_id``)."""
    from vesper.memory import pagewatch
    from vesper.memory.projects import ids_in

    ids = ids_in(outputs, "watch_id")
    if not ids or not path.is_file():
        return 0
    with pagewatch.WatchStore(path, key=_key_for(path, key)) as store:
        return store.forget_ids(ids)


def _tabsets_path() -> Path:
    from vesper.memory import tabsets

    return tabsets.default_path()


def _orders_path() -> Path:
    from vesper.memory import orders

    return orders.default_path()


def _remove_orders(path: Path, outputs: list[Any], key: Any, trash: Any = None) -> int:
    """A standing order the request kept (orders.propose): its result names it."""
    from vesper.memory import orders
    from vesper.memory.projects import ids_in

    ids = ids_in(outputs, "order_id")
    if not ids or not path.is_file():
        return 0
    with orders.OrderStore(path, key=_key_for(path, key)) as store:
        return store.forget_ids(ids)


def _remove_tabsets(path: Path, outputs: list[Any], key: Any, trash: Any = None) -> int:
    """A set of tabs the request saved (browser.tabs_save): its result names it."""
    from vesper.memory import tabsets
    from vesper.memory.projects import ids_in

    ids = ids_in(outputs, "tabset_id")
    if not ids or not path.is_file():
        return 0
    with tabsets.TabSetStore(path, key=_key_for(path, key)) as store:
        return store.forget_ids(ids)


def _inbox_path() -> Path:
    from vesper.memory import inbox

    return inbox.default_path()


def _knowledge_path() -> Path:
    from vesper.memory.knowledge import store

    return store.default_path()


def _profile_path() -> Path:
    from vesper.memory.profile import default_path

    return default_path()


def _remove_profile(path: Path, trace_ids: list[str], key: Any, trash: Any = None) -> int:
    from vesper.memory.profile import ProfileStore

    with ProfileStore(path, key=key) as store:
        return store.remove_traces(trace_ids)


def _remove_knowledge(path: Path, trace_ids: list[str], key: Any, trash: Any = None) -> int:
    from vesper.memory.knowledge import store

    with store.KnowledgeStore(path, key=key) as library:
        return library.remove_by_traces(trace_ids)


def _remove_kept_ideas(path: Path, outputs: list[Any], key: Any, trash: Any = None) -> int:
    """What ``inbox.add`` kept: the request's own result names it."""
    from vesper.memory import inbox
    from vesper.memory.projects import ids_in

    with inbox.InboxStore(path, key=key) as store:
        return store.forget_ids(ids_in(outputs, "capture_id"))


def _remove_captures(path: Path, trace_ids: list[str], key: Any, trash: Any = None) -> int:
    from vesper.memory import inbox

    with inbox.InboxStore(path, key=key) as store:
        return store.forget_traces(trace_ids)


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
    trash: Callable[[str], None] | None = None, *, ids: Iterable[str] = (),
) -> dict[str, int]:  # fmt: skip
    """What each store lost: {name: rows}, ``-1`` for a store that could not be read.
    ``ids`` are the deleted requests' own trace ids, for a store that keeps those."""
    removed: dict[str, int] = {}
    deleted = list(ids)
    for store in derived:
        try:
            count = store.remove(store.path(), outputs, key, trash)
            if store.by_ids is not None and deleted:
                count += store.by_ids(store.path(), deleted, key, trash)
        except Exception:  # noqa: BLE001 - reported, never silent: the owner can look
            count = -1
        if count:
            removed[store.name] = count
    return removed


def _factory_path() -> Path:
    from vesper.factory.store import default_path

    return default_path()


def _remove_factory_proposals(path: Path, outputs: list[Any], key: Any, trash: Any = None) -> int:
    """Proposals a forgotten ``vesper factory propose`` made, with their quarantine folders."""
    from vesper.factory.store import FactoryStore, proposal_ids_in

    ids = proposal_ids_in(outputs)
    if not ids or not path.is_file():
        return 0
    with FactoryStore(path, key=_key_for(path, key)) as store:
        folders = store.forget_proposals(ids)
    _send_folders(folders, trash)
    return len(folders)


def _remove_factory_groups(path: Path, trace_ids: list[str], key: Any, trash: Any = None) -> int:
    """Groups holding a forgotten wish-list request (their keywords are its words), and their
    proposals not yet approved, with their folders. An approved tool is the owner's code."""
    from vesper.factory.store import FactoryStore

    if not path.is_file():
        return 0
    with FactoryStore(path, key=_key_for(path, key)) as store:
        groups, folders = store.forget_traces(trace_ids)
    _send_folders(folders, trash)
    return groups + len(folders)


def _send_folders(folders: list[str], trash: Any) -> None:
    for folder in folders:
        if trash is not None and Path(folder).exists():
            trash(folder)
