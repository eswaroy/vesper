"""W03: an ACTION that stopped mid-way, read back and settled before anything is done again.

A stop (a crash, a kill, the power, a Ctrl+C) can come anywhere: before a change, after it and
before the journal recorded it, after the handler returned and before the request's trace row was
written. The operation ledger (``safety/operations.py``) says where the ACTION was; the journal's
rows, read back from the disk (``UndoJournal.settle_pending``), say what was made. From the two,
one verdict, by rule:

- **complete**: every change it planned is confirmed made (or the handler had returned, having
  said what it skipped). Nothing runs again; the retry says so (status ``recovered``). If the
  change has gone since (the owner removed it, or ran ``vesper undo``), the retry runs as asked.
- **not_started**: every planned change goes through the journal and none was made. The retry
  runs as asked, through the gate as always.
- **partly**: some made, some not. Nothing more runs until the owner decides: ``vesper undo``
  takes back what was made, ``vesper recover settle N`` says it is as they want it.
- **unclear**: something cannot be read back (a service call that was out, an ACTION acting
  outside the journal, a file there with other content). Nothing runs until the owner has
  checked and settled it.

The stopped request gets its trace row here (outcome ``interrupted``, the verdict in
``decision_detail.recovery``: ids and counts only), so no stopped request is left without one.

Recovery runs at the retry (``before_retry``: the same capability with the same parameters,
before planning, because the earlier change may make a fresh plan refuse), in ``run_job`` before a
queued ACTION is applied again, and on ``vesper recover`` (``check_all``).
"""

import importlib
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from vesper.safety import operations

VERDICTS = ("complete", "not_started", "partly", "unclear")
GRAVEST_FIRST = ("unclear", "partly", "complete", "not_started")
# the ledger's state once recovered: done with, or waiting for the owner
STATE_AFTER = {"complete": "recovered", "not_started": "settled", "partly": "interrupted",
               "unclear": "interrupted"}  # fmt: skip
# A service whose confirmed change vesper also records in a store of its own: recovery finishes
# that record, once (each finisher adds nothing when the record is already there).
FINISHERS = {"kaggle": "vesper.capabilities.actions.kaggle:record_recovered"}


def verdict_of(op: operations.Op, found: Mapping[str, int]) -> str:
    """The verdict from the ledger's state and what the journal's rows hold (``happened``,
    ``not``, ``unclear``: ``UndoJournal.settle_pending``'s counts)."""
    happened, unclear = found["happened"], found["unclear"]
    if unclear:
        return "unclear"
    if op.state in ("applied", "verified"):
        return "complete"  # the handler returned: what it skipped, it said
    if not op.journaled:
        return "unclear"  # stopped while acting outside the journal: nothing to read back
    if op.state == "failed":  # its checks failed, then it stopped before its trace row
        return "not_started" if happened == 0 else "unclear"
    if happened == 0:
        return "not_started"  # every change journalled first, and none was reached
    return "complete" if happened >= op.planned else "partly"


@dataclass(frozen=True, slots=True)
class Found:
    """What recovery found for one stopped operation. Ids and counts only."""

    op_id: int
    earlier: str  # the stopped request's trace id
    capability: str
    version: str
    state: str  # where the operation was when it stopped
    verdict: str
    planned: int
    journaled: bool
    happened: int
    not_made: int
    unclear: int
    in_place: bool = True  # what it made is still there now
    services: tuple[str, ...] = ()  # where a call was out when it stopped
    entry_point: str | None = None

    @property
    def stops(self) -> bool:
        """Nothing runs until the owner has looked."""
        return self.verdict in ("partly", "unclear")

    @property
    def complete(self) -> bool:
        """Made, and still in place: the retry runs nothing again."""
        return self.verdict == "complete" and self.in_place

    @property
    def said(self) -> str:
        what = f"Your earlier request ({self.capability}) was interrupted"
        settle = f"`vesper recover settle {self.op_id}`"
        if self.verdict == "complete":
            made = (f"after its changes were made ({self.happened} of {self.planned} confirmed)"
                    if self.journaled else "after it had finished")  # fmt: skip
            if not self.in_place:
                return f"{what} {made}; they are not all in place now, so it runs again."
            return f"{what} {made}; nothing was done again."
        if self.verdict == "not_started":
            return f"{what} before it changed anything."
        if self.verdict == "partly":
            return (f"{what} part way: {self.happened} of its {self.planned} changes were made. "
                    "Nothing more is done until you decide: `vesper undo --trace "
                    f"{self.earlier}` takes back what was made; once it is as you want it, "
                    f"{settle}.")  # fmt: skip
        if self.services:
            from vesper.safety.undo import SERVICE_NAMES

            names = " and ".join(SERVICE_NAMES.get(s, s) for s in self.services)
            return (f"{what} while its call to your {names} was out: vesper cannot tell whether "
                    f"it was made. Check there before asking again; then {settle}.")  # fmt: skip
        if self.state == "failed":
            return (f"{what} after its checks failed, and vesper cannot tell what it left. Check "
                    f"what it changed (`vesper recover` lists it); then {settle}.")  # fmt: skip
        if not self.journaled:
            return (f"{what} while it was acting outside vesper's journal: vesper cannot tell "
                    f"whether it was done. Check, then {settle}.")  # fmt: skip
        return (f"{what} mid-change, and what is on the disk is not what it recorded: vesper "
                f"cannot tell whether that change was made. Check what it changed (`vesper "
                f"recover` lists it); then {settle}.")  # fmt: skip

    @property
    def noted(self) -> str:
        """What a check found (a session opening, ``vesper recover check``): nothing was asked
        again, so nothing was or was not done again."""
        what = f"Your earlier request ({self.capability}) was interrupted"
        if self.verdict == "complete":
            made = (f"after its changes were made ({self.happened} of {self.planned} confirmed)"
                    if self.journaled else "after it had finished")  # fmt: skip
            gone = "; they are not all in place now" if not self.in_place else ""
            return f"{what} {made}{gone}; it is recorded now."
        if self.verdict == "not_started":
            return f"{what} before it changed anything; nothing was made."
        return self.said

    def as_detail(self) -> dict[str, Any]:
        """For ``decision_detail.recovery`` and the ledger's verdict: ids, counts, names."""
        return {
            "earlier": self.earlier, "op": self.op_id, "capability": self.capability,
            "version": self.version, "state": self.state, "verdict": self.verdict,
            "planned": self.planned, "journaled": self.journaled, "happened": self.happened,
            "not": self.not_made, "unclear": self.unclear, "in_place": self.in_place,
            "services": list(self.services), "entry_point": self.entry_point,
        }  # fmt: skip

    @classmethod
    def from_op(cls, op: operations.Op) -> "Found":
        """A waiting operation, from the verdict stored when it was found."""
        d = op.verdict or {}
        return cls(op.id, op.trace_id, op.capability, op.version, str(d.get("state", op.state)),
                   str(d.get("verdict", "unclear")), op.planned, op.journaled,
                   int(d.get("happened", 0)), int(d.get("not", 0)), int(d.get("unclear", 0)),
                   bool(d.get("in_place", True)), tuple(d.get("services") or ()),
                   op.entry_point)  # fmt: skip


def before_retry(
    spec: Any, params: Mapping[str, Any], journal: Any, writer: Any, store: Any = None, *,
    jobs: Any = None,
) -> Found | None:  # fmt: skip
    """Before an ACTION is planned: an earlier, stopped run of the same operation (the same
    capability and parameters), settled now. A waiting one (partly made or unclear, not yet
    settled by the owner) is found again until it is. A queued job's own stopped attempt is left
    to the job (``jobs``: the queue). None when there is nothing to recover."""
    ledger = getattr(journal, "ledger", None)
    if ledger is None:
        return None
    key = operations.key(spec.id, params)
    waiting = ledger.waiting(key)
    if waiting:
        return Found.from_op(waiting[0])
    ours = _not_queued(jobs)
    return _gravest(_settle(journal, op, writer, store)
                    for op in ledger.abandoned(key) if ours(op))  # fmt: skip


def of_request(journal: Any, writer: Any, trace_id: str) -> Found | None:
    """A request's own stopped operation: a queued job applied again after its worker stopped.
    No separate row is written for it: the caller writes the request's own."""
    ledger = getattr(journal, "ledger", None)
    if ledger is None:
        return None
    waiting = [op for op in ledger.waiting() if op.trace_id == trace_id]
    if waiting:
        return Found.from_op(waiting[0])
    mine = [op for op in ledger.abandoned() if op.trace_id == trace_id]
    return _gravest(_settle(journal, op, writer, own=True) for op in mine)


def _gravest(found: Any) -> Found | None:
    settled = [one for one in found if one is not None]
    for verdict in GRAVEST_FIRST:
        for one in settled:
            if one.verdict == verdict:
                return one
    return None


def check_all(journal: Any, writer: Any, store: Any = None, *, jobs: Any = None) -> list[Found]:
    """Every abandoned operation, whatever it was, settled now (a session opening, ``vesper
    recover check``), except a queued job's (``jobs``), which its own retry reads back."""
    ledger = getattr(journal, "ledger", None)
    if ledger is None:
        return []
    ours = _not_queued(jobs)
    found = [_settle(journal, op, writer, store) for op in ledger.abandoned() if ours(op)]
    return [one for one in found if one is not None]


def _not_queued(jobs: Any) -> Any:
    """Whether an operation is not a queued job's, waiting or running (asked once, only when
    there is an operation to ask about)."""
    active: set[str] | None = None

    def ours(op: operations.Op) -> bool:
        nonlocal active
        if jobs is None:
            return True
        if active is None:
            active = set(jobs.active_traces())
        return op.trace_id not in active

    return ours


def waiting(journal: Any) -> list[Found]:
    """Operations recovery could not settle: the owner's to look at (``vesper recover``)."""
    ledger = getattr(journal, "ledger", None)
    return [Found.from_op(op) for op in ledger.waiting()] if ledger is not None else []


def settle_by_owner(journal: Any, op_id: int) -> bool:
    """The owner has looked at a waiting operation and it is as they want it. False when there
    is no such operation waiting."""
    op = journal.ledger.get(op_id)
    if op is None or op.state != "interrupted":
        return False
    journal.ledger.settle(op_id, "settled", {**(op.verdict or {}), "settled_by": "owner"})
    return True


# ------------------------------------------------------------------ settling one
def _settle(journal: Any, op: operations.Op, writer: Any, store: Any = None, *,
            own: bool = False) -> Found | None:  # fmt: skip
    """Read one abandoned operation back, write its request's row, mark the ledger. None when
    its trace row turns out to be there already (only the ledger's mark was lost)."""
    if (
        store is not None
        and not own
        and store.get(op.trace_id) is not None
        and writer.durable(op.trace_id)
    ):
        journal.ledger.traced(op.trace_id)
        return None
    counts = journal.settle_pending(op.trace_id)
    remote = journal.remote_entries(op.trace_id)
    out = tuple(sorted({entry.service for entry in remote if entry.status == "pending"}))
    verdict = verdict_of(op, counts)
    found = Found(op.id, op.trace_id, op.capability, op.version, op.state, verdict, op.planned,
                  op.journaled, counts["happened"], counts["not"], counts["unclear"],
                  verdict != "complete" or journal.in_place(op.trace_id), out,
                  op.entry_point)  # fmt: skip
    finished = _finish(remote, op.trace_id)
    detail = found.as_detail() | ({"finished": finished} if finished else {})
    if not own:
        submitted = writer.submit(_row(op, found, detail))
        if not submitted or not writer.durable(op.trace_id):
            return found  # not yet durable: left abandoned, so the next look writes it
    journal.ledger.settle(op.id, STATE_AFTER[verdict], detail, traced=not own)
    return found


def _finish(remote: list[Any], trace_id: str) -> dict[str, str]:
    """Each confirmed change on a service with a record of its own, recorded once."""
    finished: dict[str, str] = {}
    for entry in remote:
        target = FINISHERS.get(entry.service)
        if entry.status != "done" or target is None:
            continue
        module, _, name = target.partition(":")
        try:
            done = getattr(importlib.import_module(module), name)(entry, trace_id)
        except Exception:  # noqa: BLE001 - recorded, never fatal to recovery
            finished[entry.service] = "failed"
            continue
        finished[entry.service] = "recorded" if done else "already recorded"
    return finished


def _row(op: operations.Op, found: Found, detail: Mapping[str, Any]) -> Any:
    """The stopped request's own trace row: no words (the request's text was never kept for it),
    the capability, how it ended and what recovery found."""
    from vesper.core.enums import Outcome, Tier, validate_entry_point
    from vesper.memory.traces import TraceRecord

    try:
        entry_point = validate_entry_point(op.entry_point or "")
    except ValueError:
        entry_point = "api"  # not from a front door that said where (a direct executor call)
    return TraceRecord(
        id=op.trace_id, entry_point=entry_point, ts=op.ts, matched_capability=op.capability,
        executed=f"{op.capability}@{op.version}", tier=Tier.ACTION,
        outcome=Outcome.INTERRUPTED, outcome_reason=found.said,
        decision_detail={"recovery": dict(detail)},
    )  # fmt: skip
