"""Checks for the knowledge library (P2). Reads the store, never the handler's own report."""

from collections.abc import Mapping
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check


def _open() -> Any:
    from vesper.memory.knowledge import store as library

    return library.KnowledgeStore(key=library.store_key())


@check("knowledge_source_held")
def knowledge_source_held(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """A source said to be added is in the store, searchable; one held back has a reason there."""
    status = result.get("status")
    if status in ("refused", "duplicate") or result.get("waiting_for_yes"):
        return CheckResult.ok("nothing was added, as said")
    number = result.get("source_id")
    with _open() as store:
        if number is None:  # a folder: the cards are the report
            ready = sum(1 for card in result.get("cards", ()) if card.get("status") == "ready")
            have = store.counts()["ready"]
            if have < ready:
                return CheckResult.failed(f"{ready} said ready, {have} in the library")
            return CheckResult.ok(f"{ready} files ready")
        source = store.source(int(number))
        if source is None:
            return CheckResult.failed(f"source {number} is not in the library")
        if status == "ready" and (source.status != "ready" or not store.chunks_of(source.id)):
            return CheckResult.failed(f"source {number} is {source.status}, or holds no passages")
        if status == "quarantined" and not source.reason:
            return CheckResult.failed(f"source {number} is held back with no reason")
    return CheckResult.ok(f"source {number}: {status}")
