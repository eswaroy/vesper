"""The page's Memory and Library (2026-11-15, documents/ui-next-level-plan.md section 10, UI4).

Each reads its own store through that store's own code; nothing is recomputed and no store is
made by looking (a store that does not exist yet is said to be empty).

**Memory**: the facts kept (``memory/facts.py``: current ones, with scope, expiry, where they came
from, and whether they ever leave this machine) and the lines about the owner waiting for review
(``memory/profile.py``, P7). A waiting line is accepted, accepted in the owner's own wording, or
rejected from the laptop's page through ``profile.accept`` / ``ProfileStore.reject``, exactly as
``vesper memory review`` does (D6: an inferred line is reviewed before any use), each decision a
content-free trace row (``profile.review``). Forgetting a fact cannot be undone, so it stays the
typed ``vesper memory forget N``; the page shows the command.

**Library**: the sources the owner enrolled (``memory/knowledge/store.py``), each with its state
and why one is held back, the counts, and what the library could not answer. Adding is the
owner's request through the gate ("include <file> in my library"); an upload alone never adds
anything. Removing is typed (``vesper knowledge remove N``).

On the paired phone a fact or a line above NORMAL, and every unanswered question, is withheld,
and the review is the laptop's.
"""

from __future__ import annotations

import time
from typing import Any

WAITING_SHOWN = 20  # a review batch, as `vesper memory review` takes it
GAPS_SHOWN = 8


# ------------------------------------------------------------------ Memory
def memory(*, phone: bool = False, typed: Any = None) -> dict[str, Any]:
    """The Memory page as the board draws it: lines To review, Accepted, Rejected, each with
    the owner's own words it came from (and when they were typed), where it is used and how
    long it is kept, and, for a waiting line, the accepted line it would replace. ``typed`` maps
    a request's id to when it was asked (the trace store's own time); None leaves it unsaid."""
    from vesper.memory import facts as kept
    from vesper.memory import profile

    when = typed or (lambda _trace: None)
    projects = _project_names()
    now = time.time()
    current: list[Any] = []
    if kept.default_path().is_file():
        with kept.FactStore(key=kept.store_key()) as store:
            current = store.current(now=now)
    by_key = {fact.fact_key: fact for fact in current if fact.fact_key}
    waiting: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    from_lines: dict[int, tuple[str, float | None]] = {}  # fact id -> the words it came from
    counts = {"waiting": 0, "accepted": len(current), "rejected": 0}
    if profile.default_path().is_file():
        with profile.ProfileStore(key=kept.store_key()) as store:
            counts["waiting"] = store.waiting_count()
            counts["rejected"] = store.decided_count("rejected")
            for line, fact_id, _added in store.decided("accepted", 500):
                if fact_id is not None:
                    from_lines[fact_id] = (line.evidence, when(line.trace_id))
            if not phone:  # the review is the laptop's
                for line in store.pending(WAITING_SHOWN):
                    replaces = by_key.get(line.key) if line.key else None
                    waiting.append({
                        "number": line.id, "statement": line.statement,
                        "category": line.category, "quote": line.evidence,
                        "typed_at": when(line.trace_id),
                        "used_in": _used_in(None, line.local_only, projects),
                        "kept": "Until you change it",
                        "conflict": None if replaces is None else {
                            "text": replaces.text, "accepted_at": replaces.created_at},
                    })  # fmt: skip
                for line, _fact, _added in store.decided("rejected", WAITING_SHOWN):
                    rejected.append({"number": line.id, "statement": line.statement,
                                     "quote": line.evidence,
                                     "typed_at": when(line.trace_id)})  # fmt: skip
    accepted = []
    for fact in current:
        private = fact.sensitivity != "NORMAL"
        quote, typed_at = from_lines.get(fact.id, (fact.text, fact.created_at))
        accepted.append({
            "number": fact.id,
            "text": "a personal fact" if (phone and private) else fact.text,
            "quote": "" if (phone and private) else quote,
            "typed_at": typed_at,
            "withheld": phone and private,
            "personal": private,
            "used_in": _used_in(fact.project_id, fact.local_only, projects),
            "kept": ("Until " + time.strftime("%d %b %Y", time.localtime(fact.expires_at))
                     if fact.expires_at else "Until you change it"),
            "origin": fact.origin,
            "replaces": fact.replaces,
        })  # fmt: skip
    return {"waiting": waiting, "accepted": accepted, "rejected": rejected, "counts": counts,
            "review_here": not phone}  # fmt: skip


def _project_names() -> dict[int, str]:
    from vesper.memory.projects import open_if_any, store_key

    store = open_if_any(key=store_key())
    if store is None:
        return {}
    with store:
        return {p.id: p.name for p in store.all()}


def _used_in(project_id: int | None, local_only: bool, projects: dict[int, str]) -> str:
    where = ("Every conversation" if project_id is None
             else f"Project: {projects.get(project_id, f'#{project_id}')} only")  # fmt: skip
    return where + ("; on this machine only, never sent to a hosted model" if local_only else "")


def review(body: dict[str, Any], *, record: Any) -> tuple[int, dict[str, Any]]:
    """One decision on one line: accept, edit (accept in the owner's wording) or reject a
    waiting line, or reopen a rejected one ("Take back this answer").

    ``record(decision, line, fact)`` writes the content-free trace row once the store has it."""
    from vesper.memory import facts as kept
    from vesper.memory import profile

    number, decision = body.get("number"), body.get("decision")
    if not isinstance(number, int) or isinstance(number, bool) or number < 1:
        return 400, {"error": "a line is given by its number"}
    if decision not in ("accept", "edit", "reject", "reopen"):
        return 400, {"error": "a decision is accept, edit, reject or reopen"}
    words = str(body.get("text") or "").strip()
    if decision == "edit" and not words:
        return 400, {"error": "an edit keeps your own wording: write it first"}
    if not profile.default_path().is_file():
        return 404, {"error": "nothing is waiting for review"}
    with profile.ProfileStore(key=kept.store_key()) as store:
        row = store.conn.execute("SELECT status FROM candidates WHERE id = ?", (number,)).fetchone()
        if decision == "reopen":
            if row is None or row["status"] != "rejected" or not store.reopen(number):
                return 409, {"error": f"line {number} is not a rejected line"}
            left = store.waiting_count()
            record(decision, number, None)
            return 200, {"said": "Waiting for you again.", "fact": None, "waiting_count": left}
        if row is None or row["status"] != "waiting":
            return 409, {"error": f"line {number} is no longer waiting: it was decided already"}
        fact = None
        try:
            if decision == "reject":
                store.reject(number)
            else:
                fact = profile.accept(store, number, text=words if decision == "edit" else None)
        except kept.FactError as error:
            return 400, {"error": f"Not kept: {error}"}
        left = store.waiting_count()
    record(decision, number, fact)
    said = ("Rejected: never used." if decision == "reject"
            else f"Accepted: used from now on (fact {fact}).")  # fmt: skip
    return 200, {"said": said, "fact": fact, "waiting_count": left}


# ------------------------------------------------------------------ the rail's notes (2026-11-15)
def rail_notes() -> dict[str, str]:
    """The short notes the workbench board puts beside each destination ("231 sources", "4 to
    review", "home move", "1 running", "6 followed", "5 on"), each read from its own store and
    left out when there is nothing to say, or when it cannot be read (never guessed)."""
    import contextlib

    notes: dict[str, str] = {}
    with contextlib.suppress(Exception):
        from vesper.memory.knowledge import store as knowledge

        if knowledge.default_path().is_file():
            with knowledge.KnowledgeStore(key=knowledge.store_key()) as store:
                count = store.counts()["sources"]
            if count:
                notes["library"] = f"{count} source{'s' if count != 1 else ''}"
    with contextlib.suppress(Exception):
        from vesper.memory import facts as kept
        from vesper.memory import profile

        if profile.default_path().is_file():
            with profile.ProfileStore(key=kept.store_key()) as store:
                waiting = store.waiting_count()
            if waiting:
                notes["memory"] = f"{waiting} to review"
    with contextlib.suppress(Exception):
        active = projects()["active"]
        if active:
            notes["projects"] = active
    with contextlib.suppress(Exception):
        from vesper.api import githubview

        counted = githubview.cached_counts()  # the tab's last read: GitHub is never read here
        if counted and counted["needs"]:
            notes["github"] = f"{counted['needs']} need{'s' if counted['needs'] == 1 else ''} you"
    with contextlib.suppress(Exception):
        running = [b for b in builds()["builds"] if not b["ended_at"]]
        if running:
            notes["builds"] = f"{len(running)} running"
    with contextlib.suppress(Exception):
        followed = len(research()["following"])
        if followed:
            notes["research"] = f"{followed} followed"
    with contextlib.suppress(Exception):
        from vesper.triggers.listing import rows as listed
        from vesper.triggers.spec import load_triggers
        from vesper.triggers.store import TriggerStore

        specs, _problems = load_triggers()
        on = sum(1 for row in listed(specs, TriggerStore()) if row["state"] == "enabled")
        if on:
            notes["automation"] = f"{on} on"
    return notes


# ------------------------------------------------------------------ Library
def library(*, phone: bool = False) -> dict[str, Any]:
    from vesper.memory.knowledge import selftest
    from vesper.memory.knowledge import store as knowledge

    if not knowledge.default_path().is_file():
        return {"sources": [], "counts": {}, "gaps": [], "gap_count": 0, "empty": True,
                "tested": [], "flagged": 0}  # fmt: skip
    with knowledge.KnowledgeStore(key=knowledge.store_key()) as store:
        counts = store.counts()
        # S9: each chapter's score on vesper's own test questions, flagged first; running the
        # questions is the owner's typed command or the night shift, never the page
        scores = selftest.scores(store)
        tested = [s.as_dict() for s in sorted(scores, key=lambda s: not s.flags)]
        sources = [
            {"number": s.id, "title": s.title, "kind": s.kind, "authors": s.authors,
             "year": s.year, "status": s.status, "reason": s.reason, "origin": s.origin,
             "licence": s.licence_class, "added_at": s.added_at,
             "edition_of": s.edition_of}
            for s in store.sources()
        ]  # fmt: skip
        gaps = store.gaps(200)
    asked = [
        {"asked_at": g["asked_at"], "question": g["reason"]}
        for g in gaps[:GAPS_SHOWN]
        if g["reason"] != "a private question"
    ]
    return {
        "sources": sources,
        "counts": counts,
        "gaps": [] if phone else asked,  # the owner's words, read on the laptop only
        "gap_count": len(gaps),
        "empty": not sources,
        "tested": tested,
        "flagged": sum(1 for s in scores if s.flags),
    }


# ------------------------------------------------------------------ Projects, Learning, Research
DECISIONS_SHOWN = 10


def projects(*, phone: bool = False) -> dict[str, Any]:
    """Every project kept, which is active, and the active one's latest decisions
    (``memory/projects.py``). A decision above NORMAL is withheld on the phone."""
    from vesper.memory.projects import open_if_any, store_key

    store = open_if_any(key=store_key())
    if store is None:
        return {"projects": [], "active": "", "decisions": [], "decision_count": 0}
    with store:
        active = store.active()
        kept = [
            {
                "name": p.name,
                "folder": p.root,
                "decisions": len(store.decisions(p.id)),
                "active": active is not None and p.id == active.id,
            }
            for p in store.all()
        ]
        found = store.decisions(active.id) if active is not None else []
    shown = []
    for decision in found[:DECISIONS_SHOWN]:
        private = phone and decision.sensitivity != "NORMAL"
        shown.append(
            {
                "at": decision.decided_at,
                "withheld": private,
                "text": "a private decision" if private else decision.text,
            }
        )
    return {"projects": kept, "active": active.name if active is not None else "",
            "decisions": shown, "decision_count": len(found)}  # fmt: skip


def learning(*, phone: bool = False) -> dict[str, Any]:
    """Each active learning goal, where every skill of its level stands on checked answers
    only, and the changes waiting for the owner (``memory/learning.py``, ``core/progress.py``).
    Read only: the tool's own progress() also stores the rules' new proposals, so this calls
    the pure ``goal_report`` and lists only what is already proposed."""
    from vesper.core import practice as rules
    from vesper.core.progress import goal_report
    from vesper.memory import learning as kept

    if not kept.default_path().is_file():
        return {"goals": []}
    goals = []
    with kept.LearningStore(key=kept.store_key()) as store:
        for goal in store.goals():
            ladder = rules.skills(goal.track, goal.level)
            report = goal_report(ladder, store.evidence(goal.id))
            waiting = [{"number": c.id, "reason": c.reason,
                        "change": (f"move to {c.level}" if c.kind in ("level_up", "level_down")
                                   else f"practise {c.minutes_week} minutes a week")}
                       for c in store.proposals(goal.id)]  # fmt: skip
            goals.append({
                "topic": "a private goal" if (phone and goal.sensitivity != "NORMAL")
                         else goal.topic,
                "level": goal.level, "minutes_week": goal.minutes_week,
                "skills": [{"skill": s, "state": state.name, "why": state.why}
                           for s, state in report["skills"].items()],
                "next": report["next"], "level_shown": report["checkpoint"],
                "waiting": waiting,
            })  # fmt: skip
    return {"goals": goals}


def research() -> dict[str, Any]:
    """What is followed and when the last digest was given (``memory/research.py``)."""
    from vesper.memory.research import open_if_any, store_key

    store = open_if_any(key=store_key())
    if store is None:
        return {"following": [], "last_digest": None}
    with store:
        follows = store.follows()
        last = store.state("last_digest_at")
    return {
        "following": [
            {"kind": f.kind, "value": f.value, "said": f.said(), "since": f.added_at}
            for f in follows
        ],  # fmt: skip
        "last_digest": last if isinstance(last, int | float) else None,
    }


# ------------------------------------------------------------------ Builds, Automation, Accounts
BUILDS_SHOWN = 20


def builds() -> dict[str, Any]:
    """The builds on record (P10's flight recorder, memory/builds.py): each build's stage,
    state, estimated and actual spend, and the proposals waiting in the inbox. Read only: a
    build's every stage is approved in words through the gate ("approve build 3")."""
    import json

    from vesper.cli.store import store_key
    from vesper.memory import builds as kept
    from vesper.memory.traces import default_db_path

    if not kept.default_path().is_file():
        return {"builds": [], "proposals": []}
    with kept.BuildStore(key=store_key(default_db_path())) as store:
        rows = store.builds(BUILDS_SHOWN)
        listed = []
        for row in rows:
            budget = json.loads(row["budget"] or "{}")
            listed.append({
                "number": row["id"], "title": row["title"], "state": row["stop"] or row["state"],
                "stage": row["stage"], "spent_usd": row["spent_usd"],
                "budget_usd": budget.get("usd") or budget.get("dollars"),
                "units": len(store.children(row["id"])),
                "iterations": len(store.iterations(row["id"])),
                "started_at": row["started_at"], "ended_at": row["ended_at"],
                "note": row["note"],
            })  # fmt: skip
        proposals = [{"number": r["id"], "goal": r["goal"], "at": r["created_at"]}
                     for r in store.proposals()]  # fmt: skip
    return {"builds": listed, "proposals": proposals}


def automation() -> dict[str, Any]:
    """Triggers (the bus's own listing and kill switch), routines (memory/routines.py) and the
    factory's groups and proposals (factory/store.py), each with the typed command that changes
    it: the page never enables, promotes or approves (the established typed paths)."""
    from vesper.memory import routines as kept_routines

    routines: list[dict[str, Any]] = []
    if kept_routines.default_path().is_file():
        with kept_routines.RoutineStore(key=kept_routines.store_key()) as store:
            routines = [
                {"number": r.id, "name": r.name, "steps": len(r.steps), "approved": r.approved,
                 "runs": r.runs, "source": r.source,
                 "command": None if r.approved else f"vesper routines approve {r.id}"}
                for r in store.all()
            ]  # fmt: skip
    from vesper.factory import store as factory

    groups: list[dict[str, Any]] = []
    proposals: list[dict[str, Any]] = []
    kept = factory.open_if_any(key=factory.store_key())
    if kept is not None:
        with kept:
            groups = [{"number": g.id, "suggested": g.suggested, "requests": g.requests,
                       "status": g.status} for g in kept.groups()]  # fmt: skip
            proposals = [{"number": p.id, "capability": p.capability_id or "", "status": p.status,
                          "command": f"vesper factory show {p.id}"}
                         for p in kept.proposals()]  # fmt: skip
    return {"routines": routines, "groups": groups, "proposals": proposals}


def accounts(registry: Any = None, *, vault_factory: Any = None) -> dict[str, Any]:
    """Every connected account, by name only (core/connectors.py: the vault's names, Google's
    grant record, MCP servers, the browser extension's manifest): whether it is there, what it
    allows, who uses it, and the verdict. Nothing is activated or sent; signing in is typed."""
    from vesper.core import connectors

    if registry is None:
        from vesper.capabilities.registry import Registry

        registry = Registry.load()
    found = connectors.review(connectors.read(vault_factory=vault_factory), registry)
    return {"connectors": [c.as_dict() for c in found]}


# ------------------------------------------------------------------ Today (2026-11-15)
CALENDAR_WAIT_S = 4.0  # the calendar is read from Google; a slow answer leaves it out, said


def today(*, phone: bool = False, calendar: Any = None) -> dict[str, Any]:
    """What the Today board shows beyond the questions, running requests and reminders the page
    already reads: lines about the owner waiting for review, Kaggle runs and builds in progress,
    the day's calendar (from Google, when signed in and online, never waited on for long), the
    open commitments due within a week, and whether today's briefing was opened. Each part read
    from its own store; one that cannot be read is said, never guessed. ``calendar`` replaces
    the Google read in tests."""
    import contextlib
    from datetime import datetime

    found: dict[str, Any] = {"memory": None, "runs": [], "builds": [], "events": [],
                             "calendar": "", "commitments": [], "briefing": None}  # fmt: skip
    with contextlib.suppress(Exception):
        from vesper.memory import facts as kept
        from vesper.memory import profile

        if profile.default_path().is_file():
            with profile.ProfileStore(key=kept.store_key()) as store:
                waiting = store.pending(1)
                count = store.waiting_count()
                since = store.added_at(waiting[0].id) if waiting else None
            if count:
                found["memory"] = {"count": count, "since": since}
    with contextlib.suppress(Exception):
        from vesper.memory import kaggleruns

        runs = kaggleruns.open_if_any(key=kaggleruns.store_key())
        if runs is not None:
            with runs:
                found["runs"] = [
                    {"title": r.title, "status": r.status or "starting",
                     "updated_at": r.status_at or r.started_at, "url": r.url}
                    for r in runs.active()
                ]  # fmt: skip
    with contextlib.suppress(Exception):
        found["builds"] = [b for b in builds()["builds"] if not b["ended_at"]]
    with contextlib.suppress(Exception):
        from vesper.memory import commitments as kept_commitments

        store = kept_commitments.open_if_any(key=kept_commitments.store_key())
        if store is not None:
            horizon = time.time() + 7 * 86400
            with store:
                for item in store.all():
                    if not item.is_open or item.due_at is None or item.due_at > horizon:
                        continue
                    private = phone and item.sensitivity != "NORMAL"
                    found["commitments"].append({
                        "number": item.id, "due_at": item.due_at, "has_time": item.due_has_time,
                        "text": "a private commitment" if private else item.text,
                        "private": private,
                    })  # fmt: skip
            found["commitments"].sort(key=lambda c: c["due_at"])
    with contextlib.suppress(Exception):
        from vesper.cli.briefing import last_briefing

        last = last_briefing()
        midnight = datetime.combine(datetime.now().date(), datetime.min.time()).timestamp()
        found["briefing"] = {"opened_today": bool(last and last >= midnight), "last": last}
    found["events"], found["calendar"] = _calendar_today(calendar)
    return found


def _calendar_today(read: Any = None) -> tuple[list[dict[str, Any]], str]:
    """Today's events from the owner's Google Calendar, through the morning briefing's own
    reader; ([], why) when not signed in, offline, or slower than ``CALENDAR_WAIT_S``."""
    import threading
    from datetime import datetime

    from vesper.capabilities.tools import google
    from vesper.core import network

    if read is None:
        if google.read_grant() is None:
            return [], "Google Calendar is not connected (vesper google auth, at a terminal)"
        if network.offline_now():
            return [], "offline: the calendar was not read"

        def read() -> list[Any]:
            from vesper.core import morning
            from vesper.safety.redaction import Redactor
            from vesper.safety.sensitivity import EgressGate

            session = morning._google_session()  # noqa: SLF001 - the briefing's own sign-in
            try:
                return morning.calendar_today(session, datetime.now().date(),
                                              EgressGate(Redactor()))  # fmt: skip
            finally:
                close = getattr(session, "close", None)
                if close is not None:
                    close()

    box: dict[str, Any] = {}

    def run() -> None:
        try:
            box["events"] = read()
        except Exception as error:  # noqa: BLE001 - said in a sentence
            box["error"] = str(error) or type(error).__name__

    worker = threading.Thread(target=run, name="today-calendar", daemon=True)
    worker.start()
    worker.join(CALENDAR_WAIT_S)
    if worker.is_alive():
        return [], "the calendar did not answer in time"
    if "error" in box:
        return [], f"the calendar could not be read: {box['error'][:120]}"
    events = [{"start": e.start.timestamp() if e.start else None,
               "title": e.title or "a private event"} for e in box.get("events", [])]  # fmt: skip
    return events, ""


__all__ = ["GAPS_SHOWN", "WAITING_SHOWN", "accounts", "automation", "builds", "learning",
           "library", "memory", "projects", "rail_notes", "research", "review",
           "today"]  # fmt: skip
