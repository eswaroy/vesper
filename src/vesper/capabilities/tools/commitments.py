"""``commitments.*``: deadlines, effort, prerequisites, people waited on, repeats, realistic
planning and candidates from mail (W07, documents/commitments.md).

Each handler writes only vesper's own store (``memory/commitments.py``, beside the reminders,
encrypted like them), so each is a TOOL run in process and reversible by its opposite, as the
reminders are; ``commitments.plan`` only reads the calendar. Nothing here changes a calendar:
``commitments.book`` (an ACTION, ``capabilities/actions/commitments.py``) does, through the gate.

The words are read by rules (``core/commitmentwords``), never a model. A day the rules would
have to guess, a prerequisite two commitments could be, a person two contacts could be, a
project vesper does not know: each is a question, and nothing is kept.
"""

import json
import time
from datetime import datetime, timedelta
from typing import Any

from vesper.capabilities.errors import PreconditionError

PLAN_HOURS = 6  # a plan older than this is not booked from
TRIAGE_HOURS = 24
LISTED = 8

# Seams for the tests (scratch stores, a recorded calendar, the trace store).
store_factory: Any = None
session_factory: Any = None
trace_store_factory: Any = None
facts_factory: Any = None
projects_factory: Any = None
contacts_factory: Any = None


def _store() -> Any:
    if store_factory is not None:
        return store_factory()
    from vesper.memory.commitments import CommitmentStore, store_key

    return CommitmentStore(key=store_key())


def _store_if_any() -> Any:
    if store_factory is not None:
        return store_factory()
    from vesper.memory.commitments import open_if_any, store_key

    return open_if_any(key=store_key())


def _session() -> Any:
    if session_factory is not None:
        return session_factory()
    from vesper.capabilities.tools.google import Session

    return Session()


def _trace_store() -> Any:
    if trace_store_factory is not None:
        return trace_store_factory()
    from vesper.capabilities.tools.awareness import trace_store

    return trace_store()


def _now() -> datetime:
    from vesper.memory import reminders

    return reminders._clock()  # noqa: SLF001 - one clock for the rules and the handlers


def _gate() -> Any:
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    return EgressGate(Redactor())


def _level(words: str) -> str:
    from vesper.core.enums import Sensitivity

    found = _gate().classify(words)
    if found.level is Sensitivity.CRITICAL:
        raise PreconditionError(
            "vesper never keeps a card number, an ID number or a key "
            f"({', '.join(found.kinds)}); nothing was kept"
        )
    return str(found.level)


def _refused(error: Exception) -> PreconditionError:
    return PreconditionError(str(error))


# ------------------------------------------------------------------ how one is shown
def epoch(iso: str) -> tuple[float | None, bool]:
    """An ISO day or moment the rules wrote, as epoch seconds in this machine's zone."""
    if not iso:
        return None, False
    try:
        moment = datetime.fromisoformat(iso)
    except ValueError:
        raise PreconditionError(f"{iso!r} is not a time vesper wrote") from None
    return moment.timestamp(), "T" in iso


def _zone_label() -> str:
    return datetime.now().astimezone().tzname() or ""


def due_label(commitment: Any) -> str:
    """When it is due, in this machine's zone; with the zone it was set in when that differs
    (a deadline is an instant: it does not move when the owner travels)."""
    if commitment.due_at is None:
        return ""
    moment = datetime.fromtimestamp(commitment.due_at)
    said = f"{moment:%a %d %b %H:%M}" if commitment.due_has_time else f"{moment:%a %d %b}"
    here = _zone_label()
    set_in = commitment.set_zone or ""
    if commitment.due_has_time and set_in and here and set_in not in (here, "local"):
        said += f" here (set in {set_in})"
    return said


def overdue(commitment: Any, now: datetime) -> bool:
    if commitment.due_at is None or not commitment.is_open:
        return False
    moment = datetime.fromtimestamp(commitment.due_at)
    return moment < now if commitment.due_has_time else moment.date() < now.date()


def item(store: Any, commitment: Any, now: datetime) -> dict[str, Any]:
    """One line of the ``commitments`` display."""
    from vesper.core.dayplan import said_minutes

    blockers = store.blocked_by(commitment.id) if commitment.is_open else []
    status = "blocked" if blockers and commitment.status == "open" else commitment.status
    parts = []
    if commitment.effort_minutes:
        parts.append(said_minutes(commitment.effort_minutes))
    if commitment.priority != "normal":
        parts.append(f"{commitment.priority} priority")
    if blockers:
        parts.append("after " + ", ".join(f"#{b.id} {b.text}" for b in blockers[:3]))
    if commitment.status == "waiting":
        since = datetime.fromtimestamp(commitment.waiting_since or commitment.created_at)
        who = commitment.waiting_on or "someone"
        parts.append(f"waiting on {who} since {since:%a %d %b}")
        if commitment.watch_draft:
            parts.append(f"replies to draft {commitment.watch_draft} tracked")
    if commitment.series_id is not None:
        parts.append("repeats")
    if commitment.reminder_id is not None:
        parts.append(f"reminder {commitment.reminder_id}")
    return {
        "id": commitment.id,
        "text": commitment.text,
        "due": due_label(commitment),
        "status": status,
        "overdue": overdue(commitment, now),
        "detail": "; ".join(parts),
    }


def _listing(commitments: list[Any]) -> str:
    if not commitments:
        return "there are none open"
    shown = "; ".join(f"{c.id}. {c.text}" for c in commitments[:LISTED])
    more = f"; and {len(commitments) - LISTED} more" if len(commitments) > LISTED else ""
    return shown + more


def _which(store: Any, which: str) -> Any:
    """The one open commitment ``#3`` or the words name; a question otherwise."""
    reference = " ".join(str(which).split())
    if not reference:
        raise PreconditionError('say which commitment: its number ("commitment 3")')
    if reference.startswith("#") and reference[1:].isdigit():
        found = store.get(int(reference[1:]))
        if found is None:
            raise PreconditionError(f"there is no commitment {reference[1:]} (vesper commitments)")
        return found
    candidates = store.find_open(reference)
    if not candidates:
        raise PreconditionError(
            f"no open commitment matches {reference!r}: {_listing(store.all())}"
        )
    if len(candidates) > 1:
        raise PreconditionError(
            f"more than one open commitment matches {reference!r}; say its "
            f"number: {_listing(candidates)}"
        )
    return candidates[0]


# ------------------------------------------------------------------ resolving the words
def _project(name: str) -> int | None:
    if not name:
        return None
    if projects_factory is not None:
        store = projects_factory()
    else:
        from vesper.memory.projects import open_if_any, store_key

        store = open_if_any(key=store_key())
    if store is None:
        raise PreconditionError(
            f'there is no project called {name!r}: start one first ("start '
            f'a project called {name} in <folder>")'
        )
    with store:
        found = store.find(name)
        known = [p.name for p in store.all()]
    if found is None:
        listed = ", ".join(known[:LISTED]) or "none yet"
        raise PreconditionError(f"there is no project called {name!r} (projects: {listed})")
    return int(found.id)


def _person(who: str) -> tuple[str, str | None]:
    """Who is waited on: their words, and their address when it is written or one exact local
    contact holds it. Two contacts (or addresses) are a question; never a guess."""
    from vesper.core.eventwords import EMAIL

    words = " ".join(who.split())
    if EMAIL.fullmatch(words):
        return words, words.lower()
    if contacts_factory is not None:
        book = contacts_factory()
    else:
        from vesper.memory import contacts

        if not contacts.default_path().is_file():
            return words, None
        book = contacts.ContactStore(key=contacts.store_key())
    with book:
        found = book.matches(words)
    if not found:
        return words, None
    addresses = list(dict.fromkeys(a for c in found for a in c.addresses))
    if len(found) != 1 or len(addresses) != 1:
        raise PreconditionError(
            f"which {words} do you mean: {' or '.join(addresses)}? Say the address"
        )
    return words, addresses[0]


def _needs(store: Any, needs: list[str]) -> tuple[list[int], list[str], list[str]]:
    """Prerequisites: (existing ids, words to make new ones from, what was said about them)."""
    ids, new, said = [], [], []
    for need in needs:
        if need.startswith("#") and need[1:].isdigit():
            found = store.get(int(need[1:]))
            if found is None:
                raise PreconditionError(f"there is no commitment {need[1:]} to wait on")
            ids.append(found.id)
            continue
        candidates = store.find_open(need)
        if len(candidates) > 1:
            raise PreconditionError(
                f"more than one open commitment could be {need!r}; say its "
                f"number: {_listing(candidates)}"
            )
        if candidates:
            ids.append(candidates[0].id)
            said.append(f"after #{candidates[0].id} {candidates[0].text}")
        else:
            new.append(need)
    return ids, new, said


# ------------------------------------------------------------------ create
def create(
    text: str,
    due: str = "",
    due_note: str = "",
    effort: int = 0,
    priority: str = "normal",
    needs: list[str] | None = None,
    waiting: str = "",
    project: str = "",
    start: str = "",
    repeat: str = "",
    remind: bool = False,
    *,
    _request_id: str | None = None,
) -> dict[str, Any]:
    from vesper.core import recurrence
    from vesper.memory.commitments import MAX_CHARS, CommitmentError

    words = " ".join(str(text).split())
    if not words:
        raise PreconditionError("say what the commitment is")
    if len(words) > MAX_CHARS:
        raise PreconditionError(f"a commitment is at most {MAX_CHARS} characters")
    if due_note and not due:
        raise PreconditionError(f"when is it due? {due_note}. Nothing was kept")
    if due_note and "both" in due_note:
        raise PreconditionError(f"{due_note}: say one. Nothing was kept")
    level = _level(" ".join(filter(None, (words, waiting, *(needs or [])))))
    now = _now()
    project_id = _project(project)
    due_at, has_time = epoch(due)
    start_at, _ = epoch(start)
    who, address = _person(waiting) if waiting else (None, None)
    with _store() as store:
        if repeat:
            if needs or waiting:
                raise PreconditionError(
                    "a repeating commitment cannot wait on other work or a "
                    "person here: keep them as separate commitments"
                )
            try:
                rule = recurrence.read_rule(repeat)
                series, first, after = store.add_series(
                    words,
                    rule,
                    sensitivity=level,
                    starts=now.date(),
                    remind=bool(remind),
                    effort_minutes=int(effort) or None,
                    priority=priority,
                    project_id=project_id,
                    source_trace_id=_request_id,
                    now=now.timestamp(),
                )
            except (recurrence.RuleError, CommitmentError) as error:
                raise _refused(error) from None
            notes = list(rule.notes) + after.notes
            said = f"Kept a repeating commitment: {words}, {rule.said()}."
            if first is not None:
                said += f" The next is commitment {first.id}, due {due_label(first)}."
            if remind:
                said += " Each one has its reminder, said when due while vesper is open."
            result: dict[str, Any] = {
                "said": " ".join([said, *notes]),
                "commitments": [item(store, first, now)] if first else [],
                "commitment_ids": [first.id] if first else [],
                "series_id": series.id,
                "reminder_ids": [first.reminder_id] if first and first.reminder_id else [],
                "open": store.count_open(),
                "sensitivity": level,
            }
            if first is not None:
                result["commitment_id"] = first.id
            return result
        for existing in store.find_open(words):
            if existing.text.casefold() == words.casefold() and existing.due_at == due_at:
                # No commitment_id: forgetting this request must leave the first one alone.
                return {
                    "said": f"Commitment {existing.id} is kept already, as it is.",
                    "commitments": [item(store, existing, now)],
                    "already": existing.id,
                    "open": store.count_open(),
                    "sensitivity": existing.sensitivity,
                }
        ids, new, about = _needs(store, list(needs or []))
        try:
            made = store.add(
                words,
                sensitivity=level,
                due_at=due_at,
                due_has_time=has_time,
                set_zone=_zone_label() if has_time else "",
                priority=priority,
                effort_minutes=int(effort) or None,
                start_after=start_at,
                project_id=project_id,
                needs=ids,
                new_needs=new,
                waiting_on=who,
                waiting_address=address,
                source_trace_id=_request_id,
            )
        except CommitmentError as error:
            raise _refused(error) from None
        prerequisites = [store.get(n) for n in made.needs if n not in ids]
        shown = [item(store, made, now)] + [item(store, p, now) for p in prerequisites if p]
        count = store.count_open()
    parts = [f"Kept commitment {made.id}: {words}" + (f", due {due_label(made)}" if due else "")]
    if made.effort_minutes:
        from vesper.core.dayplan import said_minutes

        parts.append(f"{said_minutes(made.effort_minutes)} of work")
    parts += about
    for prerequisite in prerequisites:
        if prerequisite is not None:
            parts.append(
                f"waits on #{prerequisite.id} {prerequisite.text}, kept as its own "
                "commitment (say its effort and due day if it has them)"
            )
    if who:
        parts.append(f"waiting on {who}" + (f" ({address})" if address else ""))
    if due_note:
        parts.append(due_note)
    said = (
        "; ".join(parts) + '. Closing a reminder never finishes it: say "commitment '
        f'{made.id} is done".'
    )
    return {
        "said": said,
        "commitments": shown,
        "commitment_id": made.id,
        "commitment_ids": [made.id, *(p.id for p in prerequisites if p)],
        "open": count,
        "sensitivity": level,
    }


# ------------------------------------------------------------------ list
WHICH = ("open", "waiting", "blocked", "candidates", "all")


def list_commitments(which: str = "open") -> dict[str, Any]:
    if which not in WHICH:
        raise PreconditionError(f"which must be one of {', '.join(WHICH)}")
    now = _now()
    store = _store_if_any()
    if store is None:
        return {
            "said": "No commitments are kept yet.",
            "commitments": [],
            "count": 0,
            "which": which,
        }
    with store:
        if which == "candidates":
            found = store.candidates()
            lines = [
                {
                    "id": c.id,
                    "text": c.text,
                    "status": "candidate",
                    "overdue": False,
                    "due": f"{datetime.fromtimestamp(c.due_at):%a %d %b}" if c.due_at else "",
                    "detail": f"from {c.source}; accept candidate {c.id} or reject "
                    f"candidate {c.id}",
                }
                for c in found
            ]
            said = (
                f"{len(lines)} candidate{'s' if len(lines) != 1 else ''} from your mail, not "
                "yet commitments."
                if lines
                else "No candidates waiting."
            )
            return {"said": said, "commitments": lines, "count": len(lines), "which": which}
        everything = store.all(include_closed=which == "all")
        chosen = [c for c in everything if _shown(store, c, which)]
        chosen.sort(key=lambda c: (not c.is_open, c.due_at is None, c.due_at or 0.0, c.id))
        lines = [item(store, c, now) for c in chosen]
    said = {
        "open": f"{len(lines)} open commitment{'s' if len(lines) != 1 else ''}.",
        "waiting": f"Waiting on someone for {len(lines)}.",
        "blocked": f"{len(lines)} blocked by work not yet done.",
        "all": f"{len(lines)} commitment{'s' if len(lines) != 1 else ''}, closed ones included.",
    }[which]
    return {"said": said, "commitments": lines, "count": len(lines), "which": which}


def _shown(store: Any, commitment: Any, which: str) -> bool:
    if which == "all":
        return True
    if not commitment.is_open:
        return False
    if which == "waiting":
        return commitment.status == "waiting"
    if which == "blocked":
        return commitment.status == "open" and bool(store.blocked_by(commitment.id))
    return True


# ------------------------------------------------------------------ update
def update(
    which: str, operation: str, value: str = "", note: str = "", *, _request_id: str | None = None
) -> dict[str, Any]:
    from vesper.memory.commitments import CommitmentError

    now = _now()
    with _store() as store:
        target = _which(store, which)
        consequences: dict[str, Any] = {}
        said = ""
        try:
            if operation in ("done", "cancel", "skip"):
                if operation == "skip" and target.series_id is None:
                    raise PreconditionError(
                        f"commitment {target.id} does not repeat: cancel it instead"
                    )
                evidence = {
                    "kind": "skipped" if operation == "skip" else "owner_said",
                    "request": _request_id,
                }
                closer = store.complete if operation == "done" else store.cancel
                changed, after = closer(target.id, evidence=evidence, now=now.timestamp())
                consequences = after.as_dict()
                said = _closed_said(store, changed, operation, after)
            elif operation == "stop":
                if target.series_id is None:
                    raise PreconditionError(f"commitment {target.id} does not repeat")
                cancelled = store.stop_series(target.series_id)
                changed = store.get(target.id)
                said = (
                    f"The repeat of '{target.text}' is stopped; "
                    f"{len(cancelled)} open occurrence cancelled with its reminder."
                )
                consequences = {"cancelled": cancelled}
            elif operation == "waiting":
                who, address = _person(value)
                changed = store.set_waiting(target.id, who, address=address)
                said = f"Commitment {target.id} now waits on {who}" + (
                    f" ({address})." if address else "."
                )
            elif operation == "watch":
                changed = _watch(store, target, int(value.lstrip("#")))
                said = (
                    f"Commitment {target.id} follows the replies to draft "
                    f'{changed.watch_draft}: "check replies to draft {changed.watch_draft}" '
                    "looks; a reply is shown to you, never taken as the work done."
                )
            elif operation == "not_waiting":
                changed = store.end_waiting(
                    target.id, evidence={"kind": "owner_said", "request": _request_id}
                )
                said = f"Commitment {target.id} is no longer waiting: it is open to work on."
            elif operation in ("needs", "unneeds"):
                other = int(value.lstrip("#"))
                if operation == "needs":
                    changed = store.add_dependency(target.id, other)
                    said = f"Commitment {target.id} now waits on commitment {other}."
                else:
                    changed = store.remove_dependency(target.id, other)
                    said = f"Commitment {target.id} no longer waits on commitment {other}."
            elif operation == "priority":
                changed = store.update(target.id, priority=value)
                said = f"Commitment {target.id} is {value} priority."
            elif operation == "effort":
                changed = store.update(target.id, effort_minutes=int(value))
                from vesper.core.dayplan import said_minutes

                said = f"Commitment {target.id} takes {said_minutes(int(value))}."
            elif operation == "due":
                if not value:
                    raise PreconditionError(f"when is it due? {note or 'say a day'}")
                due_at, has_time = epoch(value)
                changed = store.update(
                    target.id,
                    due_at=due_at,
                    due_has_time=has_time,
                    set_zone=_zone_label() if has_time else "",
                )
                said = f"Commitment {target.id} is due {due_label(changed)}."
            elif operation == "remind":
                if not value:
                    raise PreconditionError(f"when should it remind you? {note or 'say a day'}")
                due_at, has_time = epoch(value)
                number = store.link_reminder(target.id, due_at, has_time)
                changed = store.get(target.id)
                consequences = {"reminder": {"id": number, "status": "open"}}
                said = (
                    f"Reminder {number} is set for commitment {target.id}. Marking the "
                    "reminder done will not finish the commitment."
                )
                count = store.count_open()
                return {
                    "said": said,
                    "commitments": [item(store, changed, now)],
                    "commitment": target.id,
                    "operation": operation,
                    "consequences": consequences,
                    "reminder_id": number,
                    "open": count,
                }
            else:
                raise PreconditionError(f"{operation!r} is not a change vesper makes")
        except CommitmentError as error:
            raise _refused(error) from None
        shown = [item(store, changed, now)]
        for number in consequences.get("unblocked", []) + consequences.get("orphaned", []):
            other = store.get(number)
            if other is not None:
                shown.append(item(store, other, now))
        if consequences.get("next_occurrence"):
            nxt = store.get(consequences["next_occurrence"])
            if nxt is not None:
                shown.append(item(store, nxt, now))
        count = store.count_open()
    return {
        "said": said,
        "commitments": shown,
        "commitment": target.id,
        "operation": operation,
        "consequences": consequences,
        "open": count,
    }


def _closed_said(store: Any, changed: Any, operation: str, after: Any) -> str:
    verb = {"done": "is done", "cancel": "is cancelled", "skip": "is skipped this time"}[operation]
    parts = [f"Commitment {changed.id} ({changed.text}) {verb}"]
    if after.reminder:
        parts.append(f"its reminder {after.reminder['id']} is {after.reminder['status']} too")
    if after.unblocked:
        parts.append(
            "now free to start: " + ", ".join(f"#{n} {store.get(n).text}" for n in after.unblocked)
        )
    if after.still_blocked:
        parts.append(
            "still waiting on other work: " + ", ".join(f"#{n}" for n in after.still_blocked)
        )
    if after.orphaned:
        parts.append(
            ", ".join(f"#{n}" for n in after.orphaned) + " waited on it and now waits "
            "on a cancelled commitment: remove that dependency or cancel them"
        )
    if after.next_occurrence:
        nxt = store.get(after.next_occurrence)
        parts.append(f"the next is #{nxt.id}, due {due_label(nxt)}")
    if after.missed:
        parts.append(
            f"{after.missed} occurrence{'s' if after.missed != 1 else ''} passed "
            "meanwhile and were not kept"
        )
    if after.series_ended:
        parts.append("its repeat has ended")
    parts += after.notes
    return "; ".join(parts) + "."


def _watch(store: Any, target: Any, draft: int) -> Any:
    """Follow a W06 reply watch: the draft must be sent and tracked already (mail.track_reply)."""
    from vesper.capabilities.tools.gmail import open_drafts

    with open_drafts() as drafts:
        found = drafts.get(draft)
        watching = drafts.waiting(draft) if found is not None else None
    if found is None:
        raise PreconditionError(f"there is no draft {draft}")
    if found.status != "sent" or not watching or watching.get("state") != "waiting":
        raise PreconditionError(
            f'draft {draft} is not a sent message being tracked: "track '
            f'replies to draft {draft}" first, after sending it'
        )
    people = json.loads(watching.get("people_json") or "[]")
    who = ", ".join(people) or (target.waiting_on or "its recipients")
    store.set_waiting(target.id, who, address=people[0] if len(people) == 1 else None,
                      watch_draft=draft)  # fmt: skip
    return store.get(target.id)


# ------------------------------------------------------------------ plan
def _preferences(project_id: int | None) -> Any:
    from vesper.core import dayplan

    try:
        if facts_factory is not None:
            facts = facts_factory()
        else:
            from vesper.memory import facts as module

            facts = module.open_if_any(key=module.store_key())
        if facts is None:
            return dayplan.preferences({})
        with facts:
            current = facts.current(project_id=project_id)
    except Exception:  # noqa: BLE001 - preferences that cannot be read: the defaults, said
        prefs = dayplan.preferences({})
        return dayplan.Preferences(
            prefs.work,
            prefs.focus,
            prefs.workdays,
            prefs.min_block,
            prefs.max_block,
            ("your planning preferences could not be read, so the defaults are used",),
        )
    values = {f.fact_key: f.text for f in current if f.fact_key in dayplan.KEYS}
    return dayplan.preferences(values)


def plan(which: str = "", scope: str = "week") -> dict[str, Any]:
    """commitments.plan's handler: blocks proposed in real free time, what cannot fit and why,
    booked blocks a later event overlaps, and the risks. Reads the calendar; changes nothing."""
    from vesper.capabilities.tools import gcalfree
    from vesper.core import dayplan

    now = _now()
    store = _store_if_any()
    if store is None:
        return {
            "said": "No commitments are kept yet, so there is nothing to plan.",
            "proposals": [],
            "commitments": [],
            "conflicts": [],
            "risks": [],
        }
    with store:
        everything = store.all()
        focus = _which(store, which) if which else None
        chosen = everything
        if focus is not None:
            keep = {focus.id} | _all_prerequisites(store, focus.id)
            chosen = [c for c in everything if c.id in keep]
        work = [
            dayplan.Work(
                c.id,
                c.text,
                datetime.fromtimestamp(c.due_at) if c.due_at is not None else None,
                c.due_has_time,
                c.effort_minutes,
                c.priority,
                datetime.fromtimestamp(c.start_after) if c.start_after else None,
                tuple(b.id for b in store.blocked_by(c.id) if b.is_open),
                c.status == "waiting",
                c.created_at,
            )
            for c in chosen
        ]
        late = {c.id: [b.id for b in store.blocked_by(c.id) if overdue(b, now)] for c in chosen}
        prefs = _preferences(focus.project_id if focus is not None else None)
        deadlines = [d for w in work if (d := dayplan.deadline_of(w, prefs)) is not None]
        last = min(
            max(deadlines, default=now + timedelta(days=1)), now + timedelta(days=dayplan.MAX_DAYS)
        )
        last_day = datetime.combine(last.date(), datetime.max.time())
        busy = gcalfree.busy_between(_session(), now, last_day)
        seen = {b.event_id: b for b in busy if b.event_id}
        booked, gone = [], []
        open_ids = {c.id for c in everything}
        for block in store.blocks():
            start, end = datetime.fromtimestamp(block.start), datetime.fromtimestamp(block.end)
            if end <= now or start >= last_day:
                continue
            event = seen.get(block.event_id)
            if event is None:
                gone.append(block.event_id)  # deleted (or undone) in the calendar since
                continue
            if (event.start, event.end) != (start, end):
                store.move_block(block.event_id, event.start.timestamp(), event.end.timestamp())
                start, end = event.start, event.end
            if block.commitment_id in open_ids:
                booked.append(dayplan.Booked(block.commitment_id, block.event_id, start, end))
        if gone:
            store.drop_blocks(gone)
        own = {b.event_id for b in store.blocks()}
        others = [(b.start, b.end) for b in busy if b.event_id not in own]
        result = dayplan.plan(now, work, others, booked, prefs, prerequisites_late=late)
        texts = {c.id: c.text for c in everything}
        lines = [_outcome_item(store, texts, o, now) for o in result.outcomes.values()]
    proposals = result.proposals
    if scope == "day":
        proposals = [p for p in proposals if p.start.date() == now.date()]
    shown = [p.as_dict() | {"text": texts.get(p.commitment_id, "")} for p in proposals]
    said = _plan_said(proposals, result, texts, prefs, scope, gone)
    return {
        "said": said,
        "proposals": shown,
        "commitments": lines,
        "conflicts": result.conflicts,
        "risks": result.risks,
        "free_minutes": result.free_minutes,
        "preferences": prefs.said(),
        "scope": scope,
        "planned_at": now.isoformat(timespec="minutes"),
    }


def _all_prerequisites(store: Any, commitment_id: int) -> set[int]:
    seen: set[int] = set()
    todo = [commitment_id]
    while todo:
        for blocker in store.blocked_by(todo.pop()):
            if blocker.id not in seen:
                seen.add(blocker.id)
                todo.append(blocker.id)
    return seen


def _outcome_item(store: Any, texts: dict[int, str], outcome: Any, now: datetime) -> dict:
    found = store.get(outcome.commitment_id)
    line = item(store, found, now)
    line["status"] = outcome.state
    line["detail"] = outcome.reason + (f"; {line['detail']}" if line["detail"] else "")
    return line


def _plan_said(
    proposals: list[Any],
    result: Any,
    texts: dict[int, str],
    prefs: Any,
    scope: str,
    gone: list[str],
) -> str:
    parts = []
    if proposals:
        lines = [
            f"{p.number}. {p.start:%a %H:%M}-{p.end:%H:%M} "
            + ("move the block for " if p.operation == "move" else "")
            + f"{texts.get(p.commitment_id, '')}"
            + (f" ({p.tentative})" if p.tentative else "")
            for p in proposals[:LISTED]
        ]
        parts.append(
            "Proposed: "
            + "; ".join(lines)
            + (f"; and {len(proposals) - LISTED} more" if len(proposals) > LISTED else "")
        )
        parts.append(
            'Nothing is in your calendar yet: "book the suggested blocks" (or "book '
            'block 2") asks before each one'
        )
    else:
        parts.append("No blocks to propose " + ("today" if scope == "day" else "now"))
    cannot = [o for o in result.outcomes.values() if o.state in ("cannot_fit", "partly")]
    for outcome in cannot:
        parts.append(
            f"#{outcome.commitment_id} {texts.get(outcome.commitment_id, '')} does not "
            f"fit: {outcome.reason}"
        )
    for conflict in result.conflicts:
        parts.append(
            f"the block for #{conflict['commitment']} at {conflict['start'][11:]} on "
            f"{conflict['start'][:10]} now overlaps another event"
            + (
                f": proposal {conflict['proposal']} moves it"
                if conflict.get("proposal")
                else f" ({conflict.get('reason')})"
            )
        )
    if gone:
        parts.append(
            f"{len(gone)} booked block{'s' if len(gone) != 1 else ''} no longer in the "
            "calendar, forgotten here"
        )
    parts.append(f"Used: {prefs.said()}")
    parts += list(prefs.notes)
    return ". ".join(parts) + "."


def plan_egress(**_: object) -> list[tuple[str, str]]:
    """What leaves: the planning window's times, to read the calendar's busy events."""
    return [("the times of the days planned, to read your calendar's events", "www.googleapis.com")]


def last_plan() -> dict[str, Any]:
    """The newest commitments.plan result, within ``PLAN_HOURS``: what booking books."""
    with _trace_store() as store:
        row = store.latest_result("commitments.plan", since=time.time() - PLAN_HOURS * 3600)
    if row is None or not row.get("output_text"):
        raise PreconditionError('plan first ("plan my week"): booking books what a plan proposed')
    try:
        found = json.loads(row["output_text"])
    except ValueError:
        found = None
    if not isinstance(found, dict) or not isinstance(found.get("proposals"), list):
        raise PreconditionError("the last plan holds no proposals to book")
    return found | {"trace_id": row.get("id")}


# ------------------------------------------------------------------ candidates from mail
def capture(source: str = "mail", *, _request_id: str | None = None) -> dict[str, Any]:
    """The last inbox triage's action items, kept as candidates: never obligations until the
    owner accepts one. Once each (the triage request and the item's number)."""
    from vesper.memory.reminders import read_due

    with _trace_store() as traces:
        row = traces.latest_result("gmail.triage", since=time.time() - TRIAGE_HOURS * 3600)
    if row is None or not row.get("output_text"):
        raise PreconditionError(
            'sort your inbox first ("sort my email"): its action items are what becomes candidates'
        )
    try:
        items = json.loads(row["output_text"]).get("items")
    except (ValueError, AttributeError):
        items = None
    if not isinstance(items, list) or not items:
        raise PreconditionError("the last inbox triage found nothing asked of you")
    chosen = []
    for number, found in enumerate(items, start=1):
        if not isinstance(found, dict) or not found.get("action"):
            continue
        words = " ".join(str(found["action"]).split())[:300]
        try:
            level = _level(words)
        except PreconditionError:
            continue  # a CRITICAL action item is never kept
        due = read_due(str(found.get("due") or ""), _now()).due if found.get("due") else None
        chosen.append(
            {
                "text": words,
                "ref": f"{row['id']}#{found.get('item') or number}",
                "sensitivity": level,
                "due_at": due.at.timestamp() if due else None,
                "due_has_time": bool(due and due.has_time),
            }
        )
    with _store() as store:
        made, already = store.add_candidates(chosen, source=source, source_trace_id=_request_id)
    lines = [
        {
            "id": c.id,
            "text": c.text,
            "status": "candidate",
            "overdue": False,
            "due": f"{datetime.fromtimestamp(c.due_at):%a %d %b}" if c.due_at else "",
            "detail": f"accept candidate {c.id} or reject candidate {c.id}",
        }
        for c in made
    ]
    said = (
        f"{len(made)} candidate{'s' if len(made) != 1 else ''} from your mail. None is a "
        "commitment until you accept it."
    )
    if already:
        said += f" {already} already kept as candidates, left as they are."
    return {
        "said": said,
        "commitments": lines,
        "candidate_ids": [c.id for c in made],
        "already": already,
    }


def decide(number: int, accept: bool, *, _request_id: str | None = None) -> dict[str, Any]:
    from vesper.memory.commitments import CommitmentError

    now = _now()
    with _store() as store:
        try:
            candidate, made = store.decide_candidate(
                int(number), bool(accept), source_trace_id=_request_id
            )
        except CommitmentError as error:
            raise _refused(error) from None
        shown = [item(store, store.get(made), now)] if made else []
    if made:
        said = (
            f"Candidate {number} is now commitment {made}: {candidate.text}. Say its effort "
            "and due day if they are not right."
        )
        return {
            "said": said,
            "commitments": shown,
            "candidate": int(number),
            "accepted": True,
            "commitment_id": made,
            "commitment_ids": [made],
        }
    return {
        "said": f"Candidate {number} is rejected: it was never a commitment.",
        "commitments": [],
        "candidate": int(number),
        "accepted": False,
    }


for _handler in (create, update, capture, decide):
    _handler.accepts_request_id = True  # type: ignore[attr-defined]  # runtime metadata, never a parameter


def ids_in(outputs: Any, key: str) -> list[int]:
    """The ``commitment_ids`` (or other id lists) results hold."""
    found: list[int] = []
    for output in outputs:
        if not output or key not in output:
            continue
        try:
            value = json.loads(output).get(key)
        except (ValueError, AttributeError):
            continue
        if isinstance(value, list):
            found.extend(v for v in value if isinstance(v, int))
    return found
