"""Explicit fact maintenance: one store, content-free operation traces, existing erasure paths."""

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vesper.memory.facts import UNCHANGED, FactError


def trace_path() -> Path:
    from vesper.memory.traces import default_db_path

    return default_db_path()


def expiry(value: Any) -> Any:
    if value is UNCHANGED or value is None:
        return value
    try:
        parsed = datetime.fromisoformat(value)
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            parsed = parsed.replace(tzinfo=UTC)
        if parsed.tzinfo is None:
            raise ValueError("timezone missing")
    except (TypeError, ValueError):
        raise FactError(
            "expiry needs YYYY-MM-DD (midnight UTC), or an ISO timestamp with timezone"
        ) from None
    return parsed.timestamp()


def _begin(writer: Any, operation: str, level: str = "NORMAL") -> Any:
    from vesper.memory.traces import TraceRecord

    record = TraceRecord(
        entry_point="cli",
        executed=f"maintenance.memory.{operation}",
        route="tool",
        outcome="needs_input",
        sensitivity=level,
        retention_class=level,
        decision_detail={"memory": {"state": "started"}},
    )
    if not writer.submit(record) or not writer.durable(record.id):
        raise FactError("the memory operation could not be traced; nothing changed")
    return record


def _finish(
    writer: Any,
    source: Any,
    *,
    result: dict | None = None,
    error: Exception | None = None,
    needs_review: bool = False,
):
    from vesper.memory.traces import TraceRecord

    completed = TraceRecord(
        entry_point="cli",
        parent_id=source.id,
        executed=source.executed,
        route="tool",
        sensitivity=source.sensitivity,
        retention_class=source.retention_class,
        outcome="failed" if error else "needs_input" if needs_review else "executed",
        error=str(error) if error else None,
        output_text=json.dumps(result) if result else None,
        decision_detail={
            "memory": {
                "state": "failed" if error else "needs_review" if needs_review else "completed"
            }
        },
    )
    if not writer.submit(completed) or not writer.durable(completed.id):
        raise FactError(
            "memory changed but its final trace could not be confirmed; inspect it before retrying"
        )


def write(
    text: str,
    *,
    number: int | None = None,
    project: str = "",
    fact_key: str | None = None,
    expires: Any = UNCHANGED,
    local_only: bool = False,
    origin: str = "owner_explicit",
) -> dict:
    from vesper.capabilities.tools import memory
    from vesper.core.enums import Sensitivity
    from vesper.memory.facts import FactStore, store_key
    from vesper.memory.projects import open_if_any
    from vesper.memory.projects import store_key as project_key
    from vesper.memory.traces import TraceWriter

    gate = memory._gate()  # noqa: SLF001 - maintenance uses the capability's same content gate
    sensitivity = gate.classify(text)
    key = store_key()
    with TraceWriter(trace_path(), key=key, redactor=gate.redactor) as writer:
        source = _begin(writer, "correct" if number is not None else "keep", str(sensitivity.level))
        try:
            if sensitivity.level is Sensitivity.CRITICAL:
                raise FactError(
                    "CRITICAL content is never kept; use the secrets vault for a credential"
                )
            project_id = None
            if project:
                if number is not None:
                    raise FactError(
                        "a correction preserves its project; keep a separate scoped value instead"
                    )
                projects = open_if_any(key=project_key())
                if projects is None:
                    raise FactError("the project is not registered")
                with projects:
                    selected = projects.find(project)
                if selected is None:
                    raise FactError("the project is not registered")
                project_id = selected.id
            ends = expiry(expires)
            embedder = memory._embedder()  # noqa: SLF001 - one cached, pinned local embedder
            vector = embedder.embed([text])[0]
            with FactStore(key=key) as store:
                existing = store.find(text, project_id=project_id, fact_key=fact_key or "")
                if number is None and existing:
                    if (local_only and not existing.local_only) or (
                        ends is not UNCHANGED and ends != existing.expires_at
                    ):
                        raise FactError(
                            f"fact {existing.id} is already kept; correct that ID explicitly "
                            "to change its privacy or expiry"
                        )
                    result = {"already": existing.id, "count": store.count()}
                else:
                    options = {
                        "sensitivity": str(sensitivity.level),
                        "model": embedder.model_name,
                        "vector": vector,
                        "source_trace_id": source.id,
                        "local_only": local_only,
                        "origin": origin,
                    }
                    if number is None:
                        identity = store.add(
                            text,
                            project_id=project_id,
                            fact_key=fact_key or "",
                            expires_at=None if ends is UNCHANGED else ends,
                            **options,
                        )
                    else:
                        identity = store.correct(
                            number, text, fact_key=fact_key, expires_at=ends, **options
                        )
                    found = store.get(identity)
                    if found is None or found.text != " ".join(text.split()):
                        raise FactError("the memory write could not be read back")
                    result = {
                        "fact_id": identity,
                        "fact_root": found.root_id,
                        "fact_scope": found.project_id or 0,
                        "count": store.count(),
                    }
        except (FactError, ValueError) as error:
            _finish(writer, source, error=error)
            raise FactError(str(error)) from None
        _finish(writer, source, result=result)
    return result


def erase(store: Any, number: int, *, reports: list[Any] | None = None) -> int:
    """After the CLI's explicit confirmation: versions, source requests and derived context."""
    family = store.history(number)
    if not family:
        raise FactError(f"there is no fact {number}")
    return _erase_versions(store, family, reports=reports)


def erase_project(project_id: int, *, reports: list[Any] | None = None) -> int:
    from vesper.memory.facts import open_if_any, store_key

    store = open_if_any(key=store_key())
    if store is None:
        return 0
    with store:
        family = [f for f in store.all(history=True) if f.project_id == project_id]
        return _erase_versions(store, family, reports=reports) if family else 0


def _erase_versions(store: Any, family: list, *, reports: list[Any] | None = None) -> int:
    from vesper.memory import lineage
    from vesper.memory.corpus import conversations
    from vesper.memory.corpus.library import library_dir
    from vesper.memory.corpus.store import default_path as corpus_path
    from vesper.memory.drafts import default_path as drafts_path
    from vesper.memory.encryption import snapshot
    from vesper.memory.facts import store_key
    from vesper.memory.reminders import default_path as reminders_path
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety import derived, retention
    from vesper.safety.redaction import Redactor
    from vesper.safety.undo import UndoJournal

    fact_ids = {f.id for f in family}
    origins = {f.source_trace_id for f in family if f.source_trace_id}
    source_ids = sorted(origins)
    cleared = []
    path, key = trace_path(), store_key()
    data = path.parent
    backup: Path | None = None

    def once() -> Path:
        nonlocal backup
        if backup is None:
            backup = snapshot(path, data / "backups", "before-memory-forget", key)
        return backup

    with TraceWriter(path, key=key, redactor=Redactor()) as writer:
        source = _begin(writer, "forget", family[-1].sensitivity)
        with TraceStore(path, key=key) as history:
            origins.update(lineage.fact_requests(history._conn(), fact_ids))  # noqa: SLF001 - metadata only
        with UndoJournal(data / "undo") as journal:
            for origin in sorted(origins):
                with TraceStore(path, key=key) as history:
                    if history.get(origin) is None:
                        continue
                report = retention.forget(
                    path,
                    origin,
                    data / "backups",
                    data / "runs",
                    [data / "side_effects", data / "sensitivity", data / "eval" / "held-out"],
                    key=key,
                    trash=_trash,
                    journal=journal,
                    facts_path=store.path,
                    conversations_path=conversations.default_path(),
                    corpus_path=corpus_path(),
                    library_root=library_dir(),
                    reminders_path=reminders_path(),
                    drafts_path=drafts_path(),
                    derived=derived.stores(),
                    derived_sources=sorted((data / "side_effects").glob("derived*_sources.json")),
                    take_snapshot=once,
                )
                cleared.append(report)
        store.remove(fact_ids)
        _finish(
            writer,
            source,
            needs_review=any(
                any(n < 0 for n in r.derived.values()) or r.derived_slice_entries for r in cleared
            ),
            result={
                "forgotten_versions": len(family),
                "source_ids": source_ids,
                "uncleared_stores": sorted(
                    {name for r in cleared for name, n in r.derived.items() if n < 0}
                ),
                "committed_entries": sorted(
                    {entry for r in cleared for entry in r.derived_slice_entries}
                ),
            },
        )
    if reports is not None:
        reports.extend(cleared)
    return len(family)


def _trash(path: str) -> None:
    from send2trash import send2trash

    send2trash(path)
