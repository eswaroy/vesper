"""What vesper itself holds, in words (2026-10-10, the owner's request; ``documents/capability-
expansion.md``, its last section): its triggers, the wish list, the jobs, the briefing and the
models.

Each is a thin TOOL over the very function the page's view or the colon command already calls,
so "what triggers do I have" and the Triggers view cannot disagree: ``triggers/listing.rows``,
``cli/gaps.build_report`` (the wish list, grouped by meaning as ``:gaps`` groups it),
``JobStore.recent`` (``vesper jobs``), ``cli/briefing.gather`` and ``render`` (``:briefing``,
which it marks given as the colon command does) and ``model_registry.selectable`` (the page's
picker). In process (they read vesper's own stores), nothing leaves the machine.

**What a listing quotes is stored**: a TOOL's result is its request's ``output_text``. So the
wish list quotes only requests rated NORMAL; one rated HIGH or CRITICAL is counted, never copied
into a row whose retention would outlive it (``vesper gaps`` at a terminal still shows it all).
"""

import time
from typing import Any

from vesper.capabilities.errors import PreconditionError


def trace_store() -> Any:
    """The trace store, with its key when it is encrypted (as the reminders' store is opened)."""
    from vesper.memory import sqlite as db
    from vesper.memory.traces import TraceStore, default_db_path

    path = default_db_path()
    return TraceStore(path, key=db.stored_key() if db.is_encrypted(path) else None)


def list_triggers(request: str = "", asked: str = "") -> dict[str, Any]:
    """``triggers.list``: every trigger, what starts it, and its state on this machine."""
    from vesper.triggers.listing import rows
    from vesper.triggers.spec import load_triggers
    from vesper.triggers.store import TriggerStore

    specs, problems = load_triggers()
    if problems:
        raise PreconditionError("the trigger specs cannot be used: " + "; ".join(problems))
    store = TriggerStore()
    listed = rows(specs, store)
    paused = store.paused()
    counts = {state: sum(1 for r in listed if r["state"] == state)
              for state in ("enabled", "disabled", "planned")}  # fmt: skip
    statements = []
    for row in listed:
        state = row["state"] if row["state"] != "planned" else (
            f"planned, not built ({row['planned_reason']})")  # fmt: skip
        where = f", watching {row['folder']}" if row["folder"] else ""
        last = (f"; last run {row['last']['when']}, {row['last']['outcome']}" if row["last"]
                else "; it has never run")  # fmt: skip
        source = row["source"].lower().replace("_", " ")
        statements.append(f"{row['id']}: {row['description']} ({source}); {state}, "
                          f"{row['autonomy']}{where}{last}")  # fmt: skip
    said = (f"{len(listed)} triggers: {counts['enabled']} enabled, {counts['disabled']} "
            f"disabled, {counts['planned']} planned.")  # fmt: skip
    if paused:
        said += " Every trigger is paused (the kill switch is on): none fires until resumed."
    return {"said": said, "triggers": statements, "count": len(listed),
            "enabled": counts["enabled"], "paused": paused}  # fmt: skip


def list_wishes(request: str = "", asked: str = "") -> dict[str, Any]:
    """``gaps.list``: what was asked for that vesper cannot do, grouped as ``:gaps`` groups it."""
    from vesper.cli import gaps as gaps_cli
    from vesper.memory import gaps

    with trace_store() as store:
        rows = store.unmet_requests(0.0)
        outcomes = store.capability_outcomes(0.0)
    quotable = [row for row in rows if str(row.get("sensitivity") or "NORMAL") == "NORMAL"]
    withheld = len(rows) - len(quotable)
    report = gaps_cli.build_report(quotable, outcomes)
    titles = {gaps.DO: "to do", gaps.ASK: "asked", gaps.BLOCKED: "blocked here"}
    statements = []
    for wish in report.wishes:
        when = time.strftime("%Y-%m-%d", time.localtime(wish.latest.ts))
        times = f"{wish.count} times" if wish.count > 1 else "once"
        near = (f"; closest capability {wish.closest[0]} ({wish.closest[1]:.2f})"
                if wish.near_miss and wish.closest[0] else "")  # fmt: skip
        statements.append(f'{titles.get(wish.kind, wish.kind)}: "{wish.latest.text}" '
                          f"(asked {times}, last {when}{near})")  # fmt: skip
    total = sum(wish.count for wish in report.wishes)
    said = (f"Your wish list has {total} request(s) in {len(report.wishes)} group(s)."
            if report.wishes else "Your wish list is empty.")  # fmt: skip
    if withheld:
        said += (f" {withheld} more, rated personal or sensitive, are counted and not quoted here "
                 "(vesper gaps shows them at a terminal).")  # fmt: skip
    if report.struggles:
        said += f" {len(report.struggles)} capability(ies) stumbled (vesper gaps lists them)."
    return {"said": said, "wishes": statements, "groups": len(report.wishes), "requests": total,
            "withheld": withheld}  # fmt: skip


def list_jobs(request: str = "") -> dict[str, Any]:
    """``jobs.list``: the job queue, as ``vesper jobs`` lists it: newest first."""
    from vesper.jobs.queue import JobStore

    jobs = JobStore().recent(limit=20)
    now = time.time()
    statements = []
    for job in jobs:
        state = str(job.state).lower()
        progress = f", {job.progress_pct:.0f}%" if job.progress_pct is not None else ""
        note = job.error or job.progress_msg or ""
        minutes = max(0, round((now - job.created_at) / 60))
        statements.append(f"{job.id[:8]} {job.capability}: {state}{progress}, started {minutes} "
                          f"min ago" + (f"; {note[:80]}" if note else ""))  # fmt: skip
    active = sum(1 for job in jobs if str(job.state).upper() in ("PENDING", "RUNNING"))
    if not jobs:
        said = "No jobs yet: long work (downloads, clones, indexing) is queued here."
    else:
        said = f"{len(jobs)} recent job(s), {active} still running or waiting."
    return {"said": said, "jobs": statements, "count": len(jobs), "active": active}


def give_briefing(request: str = "", asked: str = "") -> dict[str, Any]:
    """``briefing.give``: what happened since the last briefing (counts only, never a request's
    words), and it is marked given, exactly as ``:briefing`` does."""
    from vesper.cli import briefing as briefing_cli

    since = briefing_cli.last_briefing() or (time.time() - briefing_cli.DEFAULT_LOOKBACK_S)
    report = briefing_cli.gather(since)
    briefing_cli.mark_given()
    lines = [line.strip() for line in briefing_cli.render(report).splitlines()[1:] if line.strip()]
    return {"said": briefing_cli.render(report, spoken=True), "lines": lines,
            "quiet": bool(report.quiet), "since": since}  # fmt: skip


def list_models(request: str = "", about: str = "") -> dict[str, Any]:
    """``models.list``: the models vesper may use, as the page's picker lists them
    (``model_registry.selectable``: no network, no model loaded), each available or why not.
    Which keys are stored is read by name, never a value."""
    from vesper.cli import secrets as secrets_cli
    from vesper.core import network
    from vesper.core.model_registry import selectable

    try:
        vault = secrets_cli.vault_factory()
        has = vault.has
    except Exception:  # noqa: BLE001 - no vault here: every key reads as missing, said so
        has = lambda name: False  # noqa: E731 - the vault's own signature
    choices = selectable(has_secret=has, offline=network.offline_now())
    statements = [
        f"{choice['label']} ({choice['where']}, {choice['status']}): "
        + ("available" if choice["available"] else f"not available, {choice['why_unavailable']}")
        for choice in choices
    ]
    available = sum(1 for choice in choices if choice["available"])
    said = (f"{len(choices)} models: {available} available now. Automatic answers try them in "
            "order; on the page you can pick one.")  # fmt: skip
    return {"said": said, "models": statements, "count": len(choices), "available": available}
