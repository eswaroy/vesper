"""``commitments.book``: the work blocks a plan proposed, put in the owner's Google Calendar
(W07, documents/commitments.md).

**A deadline never authorizes a calendar change**: nothing is booked until the owner asks for
the blocks of the newest plan (``commitments.plan``, within six hours) and says yes at the gate,
which shows every event exactly. An ACTION in two phases, like ``gcal.*``:

- **the plan** reads the calendar again for each block: one the calendar has filled since the
  plan proposed it is refused ("the calendar changed since the plan"), never booked over; a
  block already booked for the same commitment at the same time is left out (asking twice
  books once); a move reads the booked event first and changes only that version;
- **apply** makes each event once through the undo journal's ``remote`` primitive (gcal's own
  apply, ``If-Match`` on a move), events nobody else is on, shown as busy, and keeps each
  block beside its commitment. ``vesper undo`` deletes a booked block or moves it back
  (gcal's reverser); the next plan sees it gone and forgets it here.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from urllib.parse import quote

from vesper.capabilities.actions.filesystem import PlanError

TITLE = "Work on: {text}"
MAX_BLOCKS = 12


@dataclass(slots=True)
class BookPlan:
    changes: list[Any] = field(default_factory=list)  # gcal EventChange, one per event
    parts: list[tuple[dict[str, Any], Any]] = field(default_factory=list)  # (proposal, plan)
    skipped: list[str] = field(default_factory=list)
    plan_trace: str = ""

    @property
    def notifies(self) -> int:
        return 0  # a work block has nobody else on it

    def as_trace_detail(self) -> dict[str, Any]:
        """For ``plan_json``: which proposals and how many events; never a commitment's words."""
        return {
            "commitments_book": {
                "plan_trace": self.plan_trace or None,
                "proposals": [p["number"] for p, _ in self.parts],
                "operations": [p["operation"] for p, _ in self.parts],
                "skipped": len(self.skipped),
            }
        }


def book_egress(**_: object) -> list[tuple[str, str]]:
    from vesper.capabilities.actions.gcal import HOST

    return [("each block's time and its commitment's words, to put it in your calendar", HOST)]


def _chosen(found: dict[str, Any], proposals: str) -> list[dict[str, Any]]:
    offered = {int(p["number"]): p for p in found["proposals"]}
    if not offered:
        raise PlanError("the last plan proposed no blocks: nothing to book")
    if proposals in ("", "all"):
        return [offered[n] for n in sorted(offered)][:MAX_BLOCKS]
    numbers = [int(n) for n in proposals.split(",") if n.strip().isdigit()]
    missing = [n for n in numbers if n not in offered]
    if missing:
        raise PlanError(
            f"the last plan has no proposal {', '.join(map(str, missing))}: it has "
            f"{', '.join(map(str, sorted(offered)))}"
        )
    return [offered[n] for n in numbers][:MAX_BLOCKS]


class Book:
    """``commitments.book``'s handler: calling plans; ``apply`` books exactly that plan, once."""

    def __call__(self, **params: Any) -> BookPlan:
        return self.plan(**params)

    def plan(self, proposals: str = "all") -> BookPlan:
        from vesper.capabilities.actions import gcal
        from vesper.capabilities.tools import commitments, gcalfree

        found = commitments.last_plan()
        chosen = _chosen(found, proposals)
        session = gcal._session()  # noqa: SLF001 - the calendar's own seam
        now = gcal._now()  # noqa: SLF001 - one clock for the calendar
        result = BookPlan(plan_trace=str(found.get("trace_id") or ""))
        with commitments._store() as store:  # noqa: SLF001 - the commitments' own store
            booked = {(b.commitment_id, int(b.start), int(b.end)) for b in store.blocks()}
            for proposal in chosen:
                start = datetime.fromisoformat(proposal["start"])
                end = datetime.fromisoformat(proposal["end"])
                work = store.get(int(proposal["commitment"]))
                if work is None or not work.is_open:
                    raise PlanError(
                        f"proposal {proposal['number']}'s commitment is no longer open: plan again"
                    )
                if start <= now:
                    raise PlanError(
                        f"proposal {proposal['number']} ({start:%a %H:%M}) has "
                        "already started: plan again"
                    )
                key = (work.id, int(start.timestamp()), int(end.timestamp()))
                if proposal["operation"] == "create" and key in booked:
                    result.skipped.append(f"proposal {proposal['number']} is booked already")
                    continue
                busy = gcalfree.busy_between(session, start, end)
                clash = [
                    b
                    for b in busy
                    if b.event_id != proposal.get("event") and b.start < end and start < b.end
                ]
                if clash:
                    said = ", ".join(gcalfree.said_title(b.title) for b in clash[:3])
                    raise PlanError(
                        f"the calendar changed since the plan: {start:%a %H:%M}-"
                        f"{end:%H:%M} now overlaps {said}. Plan again"
                    )
                if proposal["operation"] == "move":
                    event_plan = _plan_move(session, proposal, start, end, work)
                else:
                    minutes = int((end - start).total_seconds() // 60)
                    event_plan = gcal.plan_create(
                        TITLE.format(text=work.text), start.isoformat(timespec="minutes"), minutes
                    )
                    event_plan.body["transparency"] = "opaque"
                    event_plan.body["description"] = (
                        f"Work block for vesper commitment {work.id}, booked on request."
                    )
                    from dataclasses import replace

                    change = event_plan.changes[0]
                    event_plan.changes[0] = replace(change, note=f"for commitment {work.id}")
                result.parts.append((proposal, event_plan))
                result.changes.extend(event_plan.changes)
        if not result.parts:
            raise PlanError("; ".join(result.skipped) or "nothing to book")
        return result

    def apply(self, plan: BookPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        from vesper.capabilities.actions import gcal
        from vesper.capabilities.tools import commitments

        changed: list[dict[str, Any]] = []
        for proposal, event_plan in plan.parts:
            out = gcal.EventAction().apply(event_plan, journal=journal, trace_id=trace_id)
            entry = out["changed"][0] | {
                "journal": out["journal"],
                "commitment": int(proposal["commitment"]),
                "proposal": int(proposal["number"]),
            }
            confirmed = entry.get("confirmed") or {}
            start = gcal._start_of(confirmed.get("start") or event_plan.body["start"])  # noqa: SLF001
            end = gcal._start_of(confirmed.get("end") or event_plan.body["end"])  # noqa: SLF001
            with commitments._store() as store:  # noqa: SLF001 - the commitments' own store
                if proposal["operation"] == "move":
                    store.move_block(str(entry["event"]), start.timestamp(), end.timestamp())
                else:
                    store.add_block(
                        int(proposal["commitment"]),
                        str(entry["event"]),
                        start.timestamp(),
                        end.timestamp(),
                        source_trace_id=trace_id,
                    )
            changed.append(entry)
        made = sum(1 for p, _ in plan.parts if p["operation"] == "create")
        moved = len(plan.parts) - made
        said = []
        if made:
            said.append(f"Booked {made} work block{'s' if made != 1 else ''}")
        if moved:
            said.append(f"moved {moved} block{'s' if moved != 1 else ''}")
        done = ", ".join(said) + " in your Google Calendar. vesper undo takes them back."
        if plan.skipped:
            done += " " + "; ".join(plan.skipped) + "."
        return {
            "done": done[0].upper() + done[1:],
            "changed": changed,
            "journal": changed[-1]["journal"] if changed else {},
        }


def _plan_move(
    session: Any, proposal: dict[str, Any], start: datetime, end: datetime, work: Any
) -> Any:
    """A booked block, read as Google holds it, moved to the proposal's time."""
    from vesper.capabilities.actions import gcal

    event_id = str(proposal.get("event") or "")
    url = f"{gcal.API}/calendars/{gcal.CALENDAR}/events/{quote(event_id, safe='')}"
    found = session.call("GET", url)
    if gcal._others(found):  # noqa: SLF001 - who else Google tells
        raise PlanError("that block has other people on it now: move it in Google Calendar")
    before_start, before_end = gcal._start_of(found["start"]), gcal._start_of(found["end"])  # noqa: SLF001
    title = str(found.get("summary") or TITLE.format(text=work.text))
    change = gcal.EventChange(
        "move",
        title,
        gcal._when(start, end),  # noqa: SLF001
        before=gcal._when(before_start, before_end),  # noqa: SLF001
        note=f"for commitment {work.id}",
    )
    body = {"start": gcal._value(start, found["start"]), "end": gcal._value(end, found["end"])}  # noqa: SLF001
    return gcal.EventPlan(
        "move",
        [change],
        body,
        event_id,
        str(found.get("etag") or ""),
        {"start": found["start"], "end": found["end"]},
        f"event '{title}', moved from {change.before}",
    )


book = Book()
