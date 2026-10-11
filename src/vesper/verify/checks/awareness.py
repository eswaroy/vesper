"""Checks for the views in words (2026-10-10): ``gaps.list``, ``jobs.list``, ``briefing.give``,
``models.list``. Each reads its own store again and compares, never trusting the handler's word;
the wish list's check also proves that nothing it quotes came from a request rated above NORMAL.
"""

from collections.abc import Mapping
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check


@check("wishes_listing_holds")
def wishes_listing_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """The counts are the trace store's own, and every quoted request is a NORMAL one."""
    from vesper.capabilities.tools.awareness import trace_store

    with trace_store() as store:
        rows = store.unmet_requests(0.0)
    normal = [row for row in rows if str(row.get("sensitivity") or "NORMAL") == "NORMAL"]
    if result.get("requests") != len(normal):
        return CheckResult.failed(f"says {result.get('requests')} requests; the store has "
                                  f"{len(normal)} rated NORMAL")  # fmt: skip
    if result.get("withheld") != len(rows) - len(normal):
        return CheckResult.failed("the requests withheld are not the store's own count")
    quotable = {str(row["raw_text"]).strip() for row in normal}
    for line in result.get("wishes") or []:
        quoted = str(line).split('"', 2)
        if len(quoted) < 3 or quoted[1] not in quotable:
            return CheckResult.failed("a quoted request is not a NORMAL request of the store")
    return CheckResult.ok(f"{len(normal)} requests quoted from NORMAL rows only")


@check("jobs_listing_holds")
def jobs_listing_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """Every job listed is in the queue, and the count is the list's length."""
    from vesper.jobs.queue import JobStore

    listed = result.get("jobs")
    if not isinstance(listed, list) or result.get("count") != len(listed):
        return CheckResult.failed("the count is not the list's length")
    known = {job.id[:8] for job in JobStore().recent(limit=200)}
    missing = [line for line in listed if str(line)[:8] not in known]
    if missing:
        return CheckResult.failed(f"{len(missing)} listed job(s) are not in the queue")
    return CheckResult.ok(f"{len(listed)} job(s), each in the queue")


@check("briefing_was_given")
def briefing_was_given(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """It was marked given (the next one starts here), and what is said is counts, not words."""
    from vesper.cli import briefing as briefing_cli

    given = briefing_cli.last_briefing()
    since = result.get("since")
    if given is None or not isinstance(since, int | float) or given < since:
        return CheckResult.failed("the briefing was not marked given after the period it covers")
    if not str(result.get("said") or "").strip():
        return CheckResult.failed("the briefing says nothing")
    return CheckResult.ok("given, and marked so")


@check("models_listing_holds")
def models_listing_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """One line per selectable model, in the registry's own order and words."""
    from vesper.core import network
    from vesper.core.model_registry import selectable

    listed = result.get("models")
    choices = selectable(has_secret=lambda name: False, offline=network.offline_now())
    if not isinstance(listed, list) or len(listed) != len(choices):
        return CheckResult.failed(f"lists {len(listed or [])} of {len(choices)} models")
    for line, choice in zip(listed, choices, strict=True):
        if not str(line).startswith(f"{choice['label']} ("):
            return CheckResult.failed(f"{choice['label']} is not listed in its place")
    if result.get("count") != len(choices):
        return CheckResult.failed("the count is not the registry's")
    return CheckResult.ok(f"{len(choices)} models, as the registry lists them")
