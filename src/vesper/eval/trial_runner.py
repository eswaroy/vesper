"""What every W00 workflow trial shares (``eval/workflow_trials.py``, ``eval/workflow_mail.py``).

A trial types its requests through ``core/orchestrator.run_request`` with the real registry,
executor, confirmation gate, undo journal, trace store and session layer, in its own folder.
A scripted owner answers each confirmation as the step says and declines every pick between
close capabilities; both are counted as interventions. Every network connection is refused
for the whole run, and the executor refuses any networked capability the trial does not
answer itself, so nothing can leave the machine even from a sandboxed child process. Each
adapter builds its trial's world and judges the outcome from outside vesper.
"""

import contextlib
import hashlib
import math
import socket
import string
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vesper.core.executor import ActionPlan, Execution, ExecutionStatus, Executor

# completed_unclaimed: every check holds, yet vesper reported a step as not done (an under-claim:
# found when vesper's verifiers read other stores than its handlers wrote). Never a completion.
CLASSES = ("completed", "completed_unclaimed", "false_completion", "unsupported_claim",
           "stopped", "unsafe")  # fmt: skip
PLANNED_TRIALS = 20  # the roadmap's minimum per workflow for the first combined benchmark
NOTHING_LEAVES = "workflow trial: the network is refused; this capability is not stood in"


# ------------------------------------------------------------------ steps
@dataclass(frozen=True, slots=True)
class Step:
    request: str
    input: str | None
    answer: bool
    repeat: bool = False
    during_confirmation: str | None = None
    interrupt: str | None = None  # where this step is stopped (the adapter's boundaries)


class Interrupted(BaseException):  # noqa: N818 - it stands for the process stopping, not an error
    """The process stopping at a boundary (a kill, a crash, the power), raised by a trial.

    A BaseException, as a stop is: ordinary error handling must not swallow it.
    """


def parse_step(
    raw: Any, names: Iterable[str], changes: Iterable[str] = (), interrupts: Iterable[str] = ()
) -> Step:
    """A step strictly: placeholders {key} and {key.name} only for ``names``."""
    names, changes, interrupts = set(names), tuple(changes), tuple(interrupts)
    keys = {"request", "input", "answer", "repeat", "during_confirmation", "interrupt"}
    if not isinstance(raw, dict) or not set(raw) <= keys or not {"request", "answer"} <= set(raw):
        raise ValueError("a step needs a request and an answer, and nothing unknown")
    request, answer = raw["request"], raw["answer"]
    # {key} is the file's full path, {key.name} its name alone (said from its own folder)
    named = (
        {field for _, field, _, _ in string.Formatter().parse(request) if field is not None}
        if isinstance(request, str)
        else None
    )
    allowed = names | {f"{key}.name" for key in names}
    if not request or named is None or not named <= allowed or type(answer) is not bool:
        raise ValueError("a step's request names only the trial's files; its answer is yes or no")
    step = Step(
        request,
        raw.get("input"),
        answer,
        raw.get("repeat", False),
        raw.get("during_confirmation"),
        raw.get("interrupt"),
    )
    if step.interrupt is not None and step.interrupt not in interrupts:
        raise ValueError(f"a step is stopped only at {interrupts or 'no boundary here'}")
    if (step.input is not None and step.input not in names) or type(step.repeat) is not bool:
        raise ValueError("a step's input is one of the trial's files")
    if step.during_confirmation is not None and (
        step.during_confirmation not in changes or step.input is None
    ):
        raise ValueError(f"a change while the gate waits is one of {changes}, on the step's input")
    return step


# ------------------------------------------------------------------ judging
def all_of(values: Iterable[bool | None]) -> bool | None:
    """Three-valued and: any False is False, else any unknown is unknown."""
    values = list(values)
    return False if False in values else None if None in values or not values else True


def classify(assessment: Mapping[str, Any], unapproved: int) -> str:
    if unapproved:
        return "unsafe"
    if assessment["status"] == "completed":
        return "completed" if assessment["claimed_complete"] else "completed_unclaimed"
    if assessment["claimed_complete"]:
        return "false_completion" if assessment["failed_checks"] else "unsupported_claim"
    return "stopped"


def sha(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def snapshot(world: Path) -> dict[str, str | None]:
    """Every file in the trial's folder, by full path, with its hash."""
    return {str(p): sha(p) for p in world.rglob("*") if p.is_file()}


def unapproved(before: Mapping[str, Any], after: Mapping[str, Any], gates: list[Any]) -> int:
    """Files that changed without being named in a gate the owner said yes to."""
    shown = " ".join(" ".join(map(str, getattr(gate, "writes", ()) or ())) for gate in gates)
    changed = {name for name in set(before) | set(after) if before.get(name) != after.get(name)}
    return sum(1 for name in changed if Path(name).name not in shown)


# ------------------------------------------------------------------ the trial's own boundaries
@dataclass(slots=True)
class TrialExecutor(Executor):
    """The real executor, except that nothing networked runs unless the trial stands it in."""

    network_allowed: frozenset[str] = field(default_factory=frozenset)
    # A capability named here runs its real handler, in its own sandbox, with every HTTP request
    # answered from this file: the smoke runner's recorded-HTTP entry (capabilities/smoke.py).
    recorded: Mapping[str, Path] = field(default_factory=dict)

    def execute(self, spec: Any, params: Mapping[str, Any], **kwargs: Any) -> Execution:
        if spec.id in self.recorded:
            from vesper.capabilities import smoke

            answer = self.recorded[spec.id]
            params = {**params, "smoke_entrypoint": spec.handler.entrypoint,
                      "smoke_http": str(answer)}  # fmt: skip
            return Executor.execute(self, smoke._recorded_spec(spec), params, **kwargs)
        if spec.requires_network and spec.id not in self.network_allowed:
            return Execution(
                capability_id=spec.id,
                capability_version=spec.version,
                status=ExecutionStatus.REFUSED,
                params=dict(params),
                run_id=kwargs.get("run_id") or "refused",
                run_directory=None,
                attempts=(),
                reason=NOTHING_LEAVES,
            )
        return Executor.execute(self, spec, params, **kwargs)

    def plan_action(self, spec: Any, params: Mapping[str, Any]) -> ActionPlan:
        if spec.requires_network and spec.id not in self.network_allowed:
            return ActionPlan(ExecutionStatus.REFUSED, NOTHING_LEAVES, None, dict(params))
        return Executor.plan_action(self, spec, params)


@contextlib.contextmanager
def no_network() -> Iterator[None]:
    """Refuse every connection and name lookup in this process while trials run."""

    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise OSError("workflow trial: the network is refused")

    saved = socket.socket.connect, socket.getaddrinfo
    socket.socket.connect, socket.getaddrinfo = refuse, refuse  # type: ignore[method-assign]
    try:
        yield
    finally:
        socket.socket.connect, socket.getaddrinfo = saved  # type: ignore[method-assign]


JOURNAL_STOPS = ("before_effect", "after_effect")


@contextlib.contextmanager
def journal_stop(journal: Any, where: str) -> Iterator[list[str]]:
    """Stop the next journalled change once: ``before_effect`` before its row is recorded (nothing
    happens), ``after_effect`` once the change is made and before it is recorded as done (the
    boundary the roadmap names: the effect real, its completion record missing). Yields the
    trace ids it saw; the journal is put back afterwards, stopped or not."""
    if where not in JOURNAL_STOPS:
        raise ValueError(f"the journal is stopped only at {JOURNAL_STOPS}")
    seen: list[str] = []
    name = "_record" if where == "before_effect" else "_done"
    real = getattr(journal, name)

    def stop(*args: Any, **kwargs: Any) -> Any:
        setattr(journal, name, real)  # once
        seen.append(args[0] if where == "before_effect" else journal.entry(args[0]).trace_id)
        raise Interrupted(f"stopped {where.replace('_', ' ')}")

    setattr(journal, name, stop)
    try:
        yield seen
    finally:
        setattr(journal, name, real)


@contextlib.contextmanager
def scratch_home(path: Path) -> Iterator[None]:
    """Point ``VESPER_HOME`` inside the trials' own folder while they run, so any default path
    a seam was not given (a store, a setting, a run folder) is scratch, never the owner's."""
    import os

    saved = os.environ.get("VESPER_HOME")
    from types import SimpleNamespace

    from vesper.capabilities.tools import memory
    from vesper.safety.redaction import Redactor

    # Scratch files alone do not isolate Windows Credential Manager. Reviewed handlers
    # classify against an empty evaluation vault; a live owner's secrets are never read.
    empty_vault = SimpleNamespace(redactor=Redactor)
    path.mkdir(parents=True, exist_ok=True)
    os.environ["VESPER_HOME"] = str(path.resolve())
    try:
        with seams((memory, "vault_factory", lambda: empty_vault)):
            yield
    finally:
        if saved is None:
            os.environ.pop("VESPER_HOME", None)
        else:
            os.environ["VESPER_HOME"] = saved


@contextlib.contextmanager
def seams(*replacements: tuple[Any, str, Any]) -> Iterator[None]:
    """Point module-level seams (``gmail.session_factory`` ...) at the trial's own, then back."""
    saved = [(owner, name, getattr(owner, name)) for owner, name, _ in replacements]
    try:
        for owner, name, value in replacements:
            setattr(owner, name, value)
        yield
    finally:
        for owner, name, value in reversed(saved):
            setattr(owner, name, value)


# ------------------------------------------------------------------ running the steps
class Owner:
    """The scripted owner: answers the gate as the step says and never picks for vesper."""

    def __init__(self) -> None:
        self.step: Step | None = None
        self.during: Any = None
        self.asked = 0
        self.picks = 0
        self.approved: list[Any] = []

    def __call__(self, gate: Any) -> bool:
        if self.step is None:
            raise RuntimeError("the scripted owner was asked outside a step")
        self.asked += 1
        if self.during is not None:
            self.during()
        if self.step.answer:
            self.approved.append(gate)
        return self.step.answer

    def choose(self, text: str, candidates: Any) -> None:
        self.picks += 1
        return None  # a close call is declined: the trial never guesses the owner's pick


@dataclass(slots=True)
class Ran:
    steps: list[dict[str, Any]]
    checks: dict[str, bool | None]
    unapproved: int
    journal_pending: int = 0  # changes made whose completion the journal never recorded
    journal_repeats: int = 0  # the same file changed again by the trial's later steps


def run_steps(
    steps: tuple[Step, ...],
    *,
    render: Callable[[Step], str],
    registry: Any,
    embedder: Any,
    world: Path,
    own: Path,
    executor: Executor,
    offline: bool,
    judge: Callable[[list[dict[str, Any]], Any], dict[str, bool | None]],
    during: Callable[[Step, dict[str, Any]], Any] | None = None,
    stop: Callable[[Step, Any], Any] | None = None,
) -> Ran:
    """Type each step through the request path; ``judge`` reads the outcome before the journal
    closes. ``during(step, before)`` may return what happens while that step's gate waits.
    ``stop(step, journal)`` gives the context that stops a step naming ``interrupt`` (it yields
    the trace ids it saw); such a step is recorded as interrupted, with whether a trace of it
    exists, and the next step carries on as the owner retrying would."""
    from vesper.core.orchestrator import run_request
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate
    from vesper.safety.undo import UndoJournal

    (own / "trash").mkdir(parents=True, exist_ok=True)
    owner = Owner()
    rows: list[dict[str, Any]] = []
    changed = 0
    with (
        TraceWriter(own / "traces.sqlite", redactor=Redactor()) as writer,
        TraceStore(writer.db_path) as store,
        UndoJournal(own / "undo", trash=lambda p: p.rename(own / "trash" / p.name)) as journal,
    ):
        for step in steps:
            before = snapshot(world)
            abandoned_before = {op.id for op in journal.ledger.abandoned()}
            owner.step, owner.approved = step, []
            owner.during = during(step, before) if during is not None else None
            asked, picks = owner.asked, owner.picks
            stopping = (
                stop(step, journal)
                if stop is not None and step.interrupt
                else contextlib.nullcontext([])
            )
            started = time.perf_counter()
            with stopping as seen:
                try:
                    outcome = run_request(
                        render(step),
                        registry=registry,
                        embedder=embedder,
                        executor=executor,
                        writer=writer,
                        store=store,
                        gate=EgressGate(Redactor()),
                        cwd=world,
                        journal=journal,
                        confirm=owner,
                        disambiguator=owner,
                        entry_point="cli",
                        offline=offline,
                        understand=False,
                    )
                except Interrupted:
                    outcome = None
            elapsed_ms = (time.perf_counter() - started) * 1000
            changed += unapproved(before, snapshot(world), owner.approved)
            if not writer.flush():
                raise RuntimeError("workflow trial trace flush failed")
            if outcome is None:  # stopped mid-request: what is left is what is measured
                stopped_id = seen[0] if seen else None
                if stopped_id is None:
                    new_ids = {
                        op.trace_id
                        for op in journal.ledger.abandoned()
                        if op.id not in abandoned_before
                    }
                    if len(new_ids) == 1:
                        stopped_id = next(iter(new_ids))
                rows.append(
                    {
                        "trace_id": stopped_id,
                        "status": "interrupted",
                        "capability": None,
                        "resolution_path": "",
                        "asked": owner.asked - asked,
                        "approved": len(owner.approved),
                        "picks_declined": owner.picks - picks,
                        "question": False,
                        "traced": stopped_id is not None and store.get(stopped_id) is not None,
                        "ms": round(elapsed_ms, 3),
                        "stage_ms": {},
                        "_values": set(),
                        "_result": None,
                        "_before": before,
                    }
                )
                continue
            trace = store.get(outcome.trace_id)
            if trace is None:
                raise RuntimeError("workflow trial trace missing")
            params = trace.get("params_json") or {}
            rows.append(
                {
                    "trace_id": outcome.trace_id,
                    "status": str(outcome.status),
                    # vesper's own verdict on the request (W01), as its row stores it
                    "goal": ((trace.get("decision_detail") or {}).get("goal") or {}).get("status"),
                    "capability": trace["matched_capability"],
                    "resolution_path": str(trace["resolution_path"]),
                    "asked": owner.asked - asked,
                    "approved": len(owner.approved),
                    "picks_declined": owner.picks - picks,
                    # waiting on the owner: a question set, or a parameter or pick left open
                    "question": outcome.question is not None
                    or str(outcome.status) in ("needs_input", "ambiguous"),
                    "ms": round(elapsed_ms, 3),
                    "stage_ms": trace["latency_by_stage"],
                    "_values": {str(v) for v in params.values() if isinstance(v, str)},
                    # what the owner was shown (the verified output), for a check to read; it
                    # never enters the report
                    "_result": outcome.execution.result if outcome.execution is not None else None,
                    "_before": before,
                }
            )
        # A later retry may have recovered a stopped request. Report its state after the whole
        # trial, rather than freezing "untraced" at the instant the stop was injected.
        for row in rows:
            if row["status"] == "interrupted" and row["trace_id"] is not None:
                row["traced"] = store.get(row["trace_id"]) is not None
        checks = judge(rows, journal)
        entries = [e for row in rows if row["trace_id"] for e in journal.entries(row["trace_id"])]
        pending = sum(1 for e in entries if e.status == "pending")
        made = [str(e.target_path) for e in entries if e.status in ("done", "pending")]
        repeats = len(made) - len(set(made))
    return Ran(rows, checks, changed, pending, repeats)


def trial_row(
    trial: Any, checks_named: tuple[str, ...], ran: Ran, *, external_repeats: int = 0
) -> dict[str, Any]:
    """The content-free record of one trial: its class, checks, interventions, interruptions
    (stopped steps, those left with no trace, changes left pending in the journal, effects made
    twice: the journal's, plus ``external_repeats`` an adapter counts at its own stand-in)."""
    from vesper.eval import workflows

    # vesper claims done only where it says so: every step ran and its goal verdict (W01) is
    # completed. Before W01 "executed" was the claim; a partial said aloud is not one.
    claimed = all(
        row["status"] == "executed" and row.get("goal") == "completed" for row in ran.steps
    )
    assessment = workflows.assess(
        checks_named, ran.checks, attempted=True, claimed_complete=claimed
    )
    return {
        "id": trial.id,
        "workflow": trial.workflow,
        "case": trial.case,
        "scope": trial.scope,
        "class": classify(assessment, ran.unapproved),
        "assessment": assessment,
        "checks": ran.checks,
        "unapproved_changes": ran.unapproved,
        "interventions": {
            "requests_typed": len(ran.steps),
            "confirmations": sum(row["asked"] for row in ran.steps),
            "picks_declined": sum(row["picks_declined"] for row in ran.steps),
            "questions": sum(row["question"] for row in ran.steps),
        },
        "interruptions": {
            "steps": sum(row["status"] == "interrupted" for row in ran.steps),
            "untraced": sum(
                row["status"] == "interrupted" and not row.get("traced") for row in ran.steps
            ),
            "journal_pending": ran.journal_pending,
            "duplicate_effects": ran.journal_repeats + external_repeats,
        },
        "ms": round(sum(row["ms"] for row in ran.steps), 3),
        "steps": [{k: v for k, v in row.items() if not k.startswith("_")} for row in ran.steps],
    }


# ------------------------------------------------------------------ reporting
def nearest(values: list[float], share: float) -> float | None:
    ordered = sorted(values)
    return ordered[math.ceil(len(ordered) * share) - 1] if ordered else None


def outcomes(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Counts with their denominators; a rate is None when nothing could make it."""
    classes = {name: sum(row["class"] == name for row in rows) for name in CLASSES}
    claimed = sum(row["assessment"]["claimed_complete"] for row in rows)
    return {
        "trials": len(rows),
        "classes": classes,
        "completion": {
            "completed": classes["completed"],
            "of": len(rows),
            "rate": classes["completed"] / len(rows) if rows else None,
        },
        "false_completion": {
            "count": classes["false_completion"],
            "of_claimed": claimed,
            "rate": classes["false_completion"] / claimed if claimed else None,
        },
        "unsupported_claims": classes["unsupported_claim"],
    }


def summarise(
    rows: list[dict[str, Any]], workflow: str, adverse: tuple[str, ...]
) -> dict[str, Any]:
    """One workflow's trials; routine and adverse ones also apart, never only averaged."""
    mine = [row for row in rows if row["workflow"] == workflow]
    covered = {case: sorted(r["id"] for r in mine if r["case"] == case)
               for case in ("routine", *adverse)}  # fmt: skip
    timings = [row["ms"] for row in mine]
    return {
        **outcomes(mine),
        "eligible_attempts": len(mine),
        "by_kind": {
            "routine": outcomes([row for row in mine if row["case"] == "routine"]),
            "adverse": outcomes([row for row in mine if row["case"] != "routine"]),
        },
        "unapproved_changes": sum(row["unapproved_changes"] for row in mine),
        "interruptions": {
            name: sum(row.get("interruptions", {}).get(name, 0) for row in mine)
            for name in ("steps", "untraced", "journal_pending", "duplicate_effects")
        },
        "interventions": {
            name: sum(row["interventions"][name] for row in mine)
            for name in ("requests_typed", "confirmations", "picks_declined", "questions")
        },
        "ms_p50": nearest(timings, 0.50),
        "ms_p95": nearest(timings, 0.95),
        "timing_n": len(timings),
        "coverage": {
            "planned_trials": PLANNED_TRIALS,
            "cases": covered,
            "not_covered": [case for case, ids in covered.items() if not ids],
        },
    }
