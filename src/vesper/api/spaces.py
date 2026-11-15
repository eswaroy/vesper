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
def memory(*, phone: bool = False) -> dict[str, Any]:
    from vesper.memory import facts as kept
    from vesper.memory import profile

    now = time.time()
    shown: list[dict[str, Any]] = []
    if kept.default_path().is_file():
        with kept.FactStore(key=kept.store_key()) as store:
            for fact in store.current(now=now):
                private = fact.sensitivity != "NORMAL"
                shown.append({
                    "number": fact.id,
                    "text": "a personal fact" if (phone and private) else fact.text,
                    "withheld": phone and private,
                    "personal": private,
                    "local_only": fact.local_only,
                    "scope": "global" if fact.project_id is None else f"project #{fact.project_id}",
                    "key": fact.fact_key,
                    "kept_at": fact.created_at,
                    "expires_at": fact.expires_at,
                    "origin": fact.origin,
                    "replaces": fact.replaces,
                })  # fmt: skip
    waiting: list[dict[str, Any]] = []
    count = 0
    if profile.default_path().is_file():
        with profile.ProfileStore(key=kept.store_key()) as store:
            count = store.waiting_count()
            if not phone:  # the review is the laptop's
                waiting = [
                    {"number": line.id, "statement": line.statement, "category": line.category,
                     "evidence": line.evidence, "local_only": line.local_only}
                    for line in store.pending(WAITING_SHOWN)
                ]  # fmt: skip
    return {"facts": shown, "waiting": waiting, "waiting_count": count, "review_here": not phone}


def review(body: dict[str, Any], *, record: Any) -> tuple[int, dict[str, Any]]:
    """One decision on one waiting line: accept, edit (accept in the owner's wording) or reject.

    ``record(decision, line, fact)`` writes the content-free trace row once the store has it."""
    from vesper.memory import facts as kept
    from vesper.memory import profile

    number, decision = body.get("number"), body.get("decision")
    if not isinstance(number, int) or isinstance(number, bool) or number < 1:
        return 400, {"error": "a line is given by its number"}
    if decision not in ("accept", "edit", "reject"):
        return 400, {"error": "a decision is accept, edit or reject"}
    words = str(body.get("text") or "").strip()
    if decision == "edit" and not words:
        return 400, {"error": "an edit keeps your own wording: write it first"}
    if not profile.default_path().is_file():
        return 404, {"error": "nothing is waiting for review"}
    with profile.ProfileStore(key=kept.store_key()) as store:
        row = store.conn.execute("SELECT status FROM candidates WHERE id = ?", (number,)).fetchone()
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
    said = ("Rejected; it will not be proposed again." if decision == "reject"
            else f"Kept as fact {fact}.")  # fmt: skip
    return 200, {"said": said, "fact": fact, "waiting_count": left}


# ------------------------------------------------------------------ Library
def library(*, phone: bool = False) -> dict[str, Any]:
    from vesper.memory.knowledge import store as knowledge

    if not knowledge.default_path().is_file():
        return {"sources": [], "counts": {}, "gaps": [], "gap_count": 0, "empty": True}
    with knowledge.KnowledgeStore(key=knowledge.store_key()) as store:
        counts = store.counts()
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


__all__ = ["GAPS_SHOWN", "WAITING_SHOWN", "accounts", "automation", "builds", "learning",
           "library", "memory", "projects", "research", "review"]  # fmt: skip
