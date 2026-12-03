"""Running a COMPOSITE: validate the whole plan, then execute step by step, resumably.

A COMPOSITE is a named chain of capabilities (orchestration skill section 7). Two
rules from that skill decide the shape of this module:

- **A plan that fails validation is never partially executed.** Every check — the
  capabilities exist and can run in this phase, every ``$ref`` resolves to an earlier
  output of the right type, the chain has no cycle, required parameters are present,
  the declared side effects are not understated — runs before the first step.
- **On failure, resume; never restart.** The workspace is checkpointed after every
  step. Running the same task again skips steps whose outputs are still intact and
  reruns only from the failed step. Re-running a step that already succeeded wastes
  time and, once steps have side effects, does damage.

Steps run one at a time in dependency order. Parallel branches wait for a real
composite that needs them; the plan format already allows it.
"""

import contextlib
import json
import math
import re
import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from pathlib import Path
from typing import Any

from vesper.capabilities.registry import Registry
from vesper.capabilities.spec import (
    CapabilityClass,
    CapabilitySpec,
    Confirmation,
    Status,
    Step,
)
from vesper.core import flow
from vesper.core.enums import Sensitivity, SideEffectLevel, Tier
from vesper.core.executor import Execution, Executor, ParameterError, validate_params
from vesper.core.paths import data_dir
from vesper.core.task_contract import TaskContract, TaskContractError, for_composite
from vesper.core.workspace import (
    CHECKPOINT_FILE,
    ArtifactType,
    Workspace,
    WorkspaceError,
    accepts,
    artifact_type_for,
    raise_sensitivity,
    references_in,
)
from vesper.memory.traces import TraceRecord
from vesper.verify import verify

INPUT = "input"  # produced_by for a composite's own parameters
# What a step may be. MODEL from Phase 3 (deck.compose). ACTION from Phase 3 too
# (project.scaffold_docs): its changes exist only once the steps before it have run, so the
# runner plans it read-only, asks `confirm_step` with the exact changes, and applies exactly
# that plan through the undo journal under the request's trace id. No journal, no ACTION.
STEP_CLASSES = frozenset({CapabilityClass.TOOL, CapabilityClass.MODEL, CapabilityClass.ACTION})
_EFFECT_ORDER = tuple(SideEffectLevel)  # the enum is declared lowest to highest


class CompositeStatus(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"  # a step did not succeed; running the task again resumes there
    INVALID = "invalid"  # the plan or the call is wrong; nothing ran
    REFUSED = "refused"  # a resume that would be unsafe; nothing ran
    DECLINED = "declined"  # an ACTION step was shown and the person said no; resumable
    CANCELLED = "cancelled"  # stopped between/inside steps; verified progress is resumable
    WAITING = "waiting"  # a remote effect is unclear; owner must inspect before resume
    EXHAUSTED = "exhausted"  # a task bound was reached between steps; nothing more ran (W04)


@dataclass(frozen=True, slots=True)
class Progress:
    """One confirmed fact about a task's step, as it happens (W04 item 7): never a guess.

    ``state``: "running" (started), "done" (finished and its checks passed), "reused" (done in an
    earlier run, kept), "waiting" (asking the owner before it changes anything, or an effect to
    settle), "failed", or "stopped" (a stop, a bound or a no ended the task before it ran)."""

    step_id: str
    capability: str
    number: int  # 1-based place in the run order
    of: int  # steps in the plan
    state: str


@dataclass(frozen=True, slots=True)
class PlannedStep:
    step: Step
    spec: CapabilitySpec
    depends_on: tuple[str, ...]  # step ids
    bindings: Mapping[str, str]  # artifact name -> output field it binds


@dataclass(frozen=True, slots=True)
class Plan:
    composite: CapabilitySpec
    steps: tuple[PlannedStep, ...]  # dependency order
    aggregate_side_effects: SideEffectLevel


@dataclass(frozen=True, slots=True)
class StepRun:
    step_id: str
    capability_id: str
    reused: bool  # completed in an earlier run of this task and still intact
    execution: Execution | None = None

    @property
    def succeeded(self) -> bool:
        return self.reused or (self.execution is not None and self.execution.succeeded)


@dataclass(frozen=True, slots=True)
class CompositeRun:
    capability_id: str
    capability_version: str
    task_id: str
    status: CompositeStatus
    reason: str
    steps: tuple[StepRun, ...] = ()
    result: Mapping[str, Any] | None = None
    inputs: Mapping[str, Any] | None = None
    aggregate_side_effects: SideEffectLevel | None = None
    task_directory: Path | None = None
    duration_ms: float = 0.0
    checkpoint_protected: bool = False
    task_contract: TaskContract | None = field(default=None, repr=False)
    # W04's actual accounting: money spent on the task over all its runs, this run's compute
    # time (the owner's wait at a question left out), and the steps executed in this run.
    spent_usd: float = 0.0
    run_ms: float = 0.0
    step_runs: int = 0
    revision: int = 0  # how many times the task's plan was revised after a failed step (W04)

    @property
    def succeeded(self) -> bool:
        return self.status is CompositeStatus.SUCCEEDED

    def as_trace_fields(self) -> dict[str, Any]:
        executed = [run for run in self.steps if run.execution is not None]
        fields: dict[str, Any] = {
            "executed": f"{self.capability_id}@{self.capability_version}",
            # The highest tier any step ran at: a composite with a model step is a model's cost.
            "tier": _highest_tier(executed),
            "params_json": dict(self.inputs or {}),
            "plan_json": {
                "task_id": self.task_id,
                "status": str(self.status),
                "checkpoint_protected": self.checkpoint_protected,
                "task_contract": self.task_contract.as_trace_detail()
                if self.task_contract
                else None,
                "revision": self.revision,
                "budget": {
                    "spent_usd": round(self.spent_usd, 6),
                    "run_ms": int(self.run_ms),
                    "step_runs": self.step_runs,
                },
                "aggregate_side_effects": (
                    str(self.aggregate_side_effects) if self.aggregate_side_effects else None
                ),
                "steps": [
                    {
                        "id": run.step_id,
                        "capability": run.capability_id,
                        "reused": run.reused,
                        "status": ("reused" if run.reused else str(run.execution.status)),
                    }
                    for run in self.steps
                ],
            },
            "latency_ms_total": int(self.duration_ms),
            # A model step repairs and escalates inside its cascade (Execution.model), not by
            # retrying attempts: both count, or the request row says a repair never happened.
            "repaired": any(
                len(run.execution.attempts) > 1 or bool(_model(run).get("repaired"))
                for run in executed
            ),
            "escalated": any(bool(_model(run).get("escalated")) for run in executed),
            # A no at a mid-chain confirmation is a designed outcome, not a failure: `error`
            # holds real failures only (schema migration 4), the request's outcome says declined.
            "error": (
                None if self.succeeded or self.status is CompositeStatus.DECLINED else self.reason
            ),
        }
        from vesper.core.result_privacy import result_level

        level = raise_sensitivity(*(result_level(r.execution.result) for r in executed))
        if level is not Sensitivity.NORMAL:
            fields["sensitivity"] = fields["retention_class"] = str(level)
        reasons = [
            f"step {run.step_id}: {reason}"
            for run in executed
            if (reason := _model(run).get("escalation_reason"))
        ]
        if reasons:
            fields["escalation_reason"] = "; ".join(reasons)
        if self.result is not None:
            encoded = json.dumps(self.result, ensure_ascii=False, sort_keys=True, default=str)
            fields["output_text"] = encoded
            fields["output_preview"] = encoded[:500]
        return fields

    def attempt_records(self, parent: TraceRecord) -> list[TraceRecord]:
        """The same name an Execution uses, so the request path treats both alike."""
        return self.step_records(parent)

    def step_records(self, parent: TraceRecord) -> list[TraceRecord]:
        """A child row per step executed in this run, each with its attempts beneath.

        Reused steps get no rows: they were traced by the run that executed them.
        """
        records: list[TraceRecord] = []
        for run in self.steps:
            if run.execution is None:
                continue
            from vesper.core.result_privacy import trace_fields

            step_record = TraceRecord(
                entry_point=parent.entry_point,
                parent_id=parent.id,
                session_id=parent.session_id,
                **(
                    {"sensitivity": parent.sensitivity, "retention_class": parent.retention_class}
                    | trace_fields(parent, run.execution)
                ),
            )
            records.append(step_record)
            records.extend(run.execution.attempt_records(step_record))
        return records


def _model(run: Any) -> Mapping[str, Any]:
    """A step's model call record (Execution.model); empty for a tool or an action."""
    return run.execution.model or {}


def _highest_tier(runs: Any) -> Tier:
    order = (Tier.TOOL, Tier.ACTION, Tier.LOCAL, Tier.HOSTED, Tier.SPECIALIST, Tier.FRONTIER)
    tiers = [run.execution.tier for run in runs if run.execution is not None]
    return max(tiers, key=order.index) if tiers else Tier.TOOL


def composite_egress(
    composite: CapabilitySpec, registry: Registry, params: Mapping[str, Any]
) -> list[tuple[str, str, Any]]:
    """What the composite's steps will send, and where, before anything runs.

    A COMPOSITE has no ``egress`` of its own (spec rule): each networked step declares its
    own. A step parameter that is a composite input (``$topic``) is filled in; one produced by
    an earlier step is described, not guessed. Returns (what, where, the step's ceiling).
    """
    from vesper.capabilities.loader import resolve_egress

    found: list[tuple[str, str, Any]] = []
    for step in composite.steps:
        spec = registry.by_id.get(step.capability)
        function = resolve_egress(spec) if spec is not None else None
        if function is None:
            continue
        values: dict[str, Any] = {}
        for name, value in step.params.items():
            refs = references_in(value)
            if refs and refs[0] in params and isinstance(value, str) and value == f"${refs[0]}":
                values[name] = params[refs[0]]
            elif refs:
                values[name] = f"<what step {step.id}'s inputs produce>"
            else:
                values[name] = value
        for what, where in function(**values):
            found.append((f"{what} (step {step.id}, {spec.id})", where, spec.max_sensitivity))
    return found


# ---------------------------------------------------------------------- validation
def plan_composite(
    composite: CapabilitySpec,
    registry: Registry,
    *,
    sensitivity: Sensitivity = Sensitivity.NORMAL,
) -> tuple[Plan | None, list[str]]:
    """Check a COMPOSITE completely. Returns (plan, []) or (None, every problem)."""
    problems: list[str] = []
    if composite.capability_class is not CapabilityClass.COMPOSITE:
        return None, [f"{composite.id} is a {composite.capability_class}, not a COMPOSITE"]
    if composite.status is not Status.ACTIVE:
        return None, [f"{composite.id} is {composite.status} and is not run"]

    input_types = {
        name: input_artifact_type(prop)
        for name, prop in composite.input_schema.get("properties", {}).items()
    }
    artifact_types: dict[str, ArtifactType] = dict(input_types)
    producer: dict[str, str] = {}  # artifact name -> step id
    specs: dict[str, CapabilitySpec] = {}
    bindings: dict[str, dict[str, str]] = {}

    # Pass 1: every step's capability, and what each step binds.
    for step in composite.steps:
        spec = registry.by_id.get(step.capability)
        if spec is None:
            problems.append(f"step {step.id}: no capability {step.capability}")
            continue
        specs[step.id] = spec
        if spec.status is not Status.ACTIVE:
            problems.append(f"step {step.id}: {spec.id} is {spec.status}")
        if spec.capability_class not in STEP_CLASSES:
            problems.append(
                f"step {step.id}: {spec.id} is a {spec.capability_class}; composites run TOOL, "
                "MODEL and ACTION steps"
            )
        if not spec.allows(sensitivity):
            problems.append(
                f"step {step.id}: {spec.id} may not see {sensitivity} content "
                f"(its ceiling is {spec.max_sensitivity})"
            )

        outputs: Mapping[str, Any] = spec.output_schema.get("properties", {})
        bound: dict[str, str] = {}
        if len(outputs) == 1 and len(step.produces) == 1:
            ((field_name, _),) = outputs.items()
            bound[step.produces[0]] = field_name
        else:
            for entry in step.produces:
                # "name=field" binds an output under another name: two steps may both call
                # their file `artifact` (notes.compose: the fetched paper, then the document).
                name, _, field_name = entry.partition("=")
                name, field_name = name.strip(), (field_name or name).strip()
                if not name.isidentifier():
                    problems.append(f"step {step.id}: produces {entry!r}, not a usable name")
                elif field_name in outputs:
                    bound[name] = field_name
                else:
                    problems.append(
                        f"step {step.id}: produces {field_name!r}, which is not an output of "
                        f"{spec.id} ({', '.join(outputs) or 'none'})"
                    )
        for name, field_name in bound.items():
            if name in input_types:
                problems.append(f"step {step.id}: ${name} would shadow a composite input")
            elif name in producer:
                problems.append(
                    f"step {step.id}: ${name} is also produced by step {producer[name]}"
                )
            else:
                producer[name] = step.id
                artifact_types[name] = artifact_type_for(outputs[field_name].get("type"))
        bindings[step.id] = bound

    # Pass 2: references, types, required parameters, dependencies.
    depends: dict[str, set[str]] = {}
    for step in composite.steps:
        spec = specs.get(step.id)
        if spec is None:
            continue
        properties: Mapping[str, Any] = spec.input_schema.get("properties", {})
        depends[step.id] = set()
        for parameter, value in step.params.items():
            if parameter not in properties:
                problems.append(f"step {step.id}: {spec.id} has no parameter {parameter}")
                continue
            for name in references_in(value):
                if name not in artifact_types:
                    problems.append(f"step {step.id}: ${name} is produced by nothing")
                    continue
                if name in producer:
                    if producer[name] == step.id:
                        problems.append(f"step {step.id}: ${name} refers to its own output")
                        continue
                    depends[step.id].add(producer[name])
                whole = isinstance(value, str) and references_in(value) == [name]
                expected = properties[parameter].get("type") if whole else None
                if expected is not None and not accepts(expected, artifact_types[name]):
                    problems.append(
                        f"step {step.id}: {parameter} expects {expected} but ${name} "
                        f"is {artifact_types[name]}"
                    )
        for required in spec.input_schema.get("required", ()):
            if required not in step.params and "default" not in properties.get(required, {}):
                problems.append(f"step {step.id}: {spec.id} needs {required}, which is not given")

    for output in composite.output_schema.get("properties", {}):
        if output not in artifact_types:
            problems.append(f"output {output!r} is not produced by any step or given as input")

    order = _dependency_order([s.id for s in composite.steps if s.id in specs], depends, problems)

    aggregate = SideEffectLevel.NONE
    for spec in specs.values():
        if _EFFECT_ORDER.index(spec.side_effects) > _EFFECT_ORDER.index(aggregate):
            aggregate = spec.side_effects
    if _EFFECT_ORDER.index(composite.side_effects) < _EFFECT_ORDER.index(aggregate):
        problems.append(
            f"{composite.id} declares side_effects {composite.side_effects}, but its steps "
            f"reach {aggregate}; a composite may not understate what it does"
        )

    if problems:
        return None, problems
    by_id = {step.id: step for step in composite.steps}
    planned = tuple(
        PlannedStep(by_id[i], specs[i], tuple(sorted(depends[i])), bindings[i]) for i in order
    )
    return Plan(composite, planned, aggregate), []


def _dependency_order(
    ids: list[str], depends: Mapping[str, set[str]], problems: list[str]
) -> list[str]:
    """Declared order where possible, dependencies first; a cycle is a problem."""
    ordered: list[str] = []
    state: dict[str, str] = {}

    def visit(step_id: str, trail: tuple[str, ...]) -> None:
        if state.get(step_id) == "done":
            return
        if state.get(step_id) == "visiting":
            cycle = " -> ".join((*trail[trail.index(step_id) :], step_id))
            problems.append(f"steps form a cycle: {cycle}")
            return
        state[step_id] = "visiting"
        for dependency in sorted(depends.get(step_id, ())):
            visit(dependency, (*trail, step_id))
        state[step_id] = "done"
        ordered.append(step_id)

    for step_id in ids:
        visit(step_id, ())
    return ordered


# ---------------------------------------------------------------------- execution
@dataclass(slots=True)
class CompositeRunner:
    executor: Executor
    registry: Registry
    tasks_root: Path | None = None  # default: data/tasks
    checkpoint_key: Any = None  # trace-store key; required for HIGH/CRITICAL persisted state
    clock: Any = time.perf_counter  # seconds; a test's clock, so the time bound needs no sleep

    def run(
        self,
        composite: CapabilitySpec,
        params: Mapping[str, Any],
        *,
        task_id: str | None = None,
        sensitivity: Sensitivity = Sensitivity.NORMAL,
        journal: Any = None,
        trace_id: str | None = None,
        confirm_step: Any = None,
        entry_point: str | None = None,
        should_stop: Any = None,
        request_text: str = "",
        task: TaskContract | None = None,
        revision: bool = False,
        progress: Any = None,
    ) -> CompositeRun:
        """Run ``composite``. An ACTION step needs ``journal`` and ``trace_id`` (every change
        journalled under the request) and ``confirm_step(spec, params, action_plan) -> bool``,
        which shows the exact changes and asks; without an answer of yes nothing is changed.
        ``entry_point`` goes on an ACTION step's operation row (W03). ``revision``: this
        plan revises the task's earlier plan after a failed step (W04, ``core/planner.py``):
        the same request, words and inputs, both plans made for it; a finished step is reused
        only when its wiring is unchanged. ``progress(Progress)`` hears each step's confirmed
        state as it happens (W04 item 7); a listener that raises is ignored."""
        started = self.clock()
        sensitivity = Sensitivity(sensitivity)
        task_id = task_id or uuid.uuid4().hex
        # Money spent on this task in every run so far (read from its checkpoint), seconds this
        # run spent waiting for the owner at a question, and steps executed in this run.
        ledger = {"spent": 0.0, "waited": 0.0, "step_runs": 0, "revision": 0}

        def working_s() -> float:
            return self.clock() - started - ledger["waited"]

        def finish(status: CompositeStatus, reason: str, **extra: Any) -> CompositeRun:
            now = self.clock()
            return CompositeRun(
                capability_id=composite.id,
                capability_version=composite.version,
                task_id=task_id,
                status=status,
                reason=reason,
                duration_ms=(now - started) * 1000,
                checkpoint_protected=extra.pop(
                    "checkpoint_protected", sensitivity is not Sensitivity.NORMAL
                ),
                task_contract=task,
                spent_usd=ledger["spent"],
                run_ms=(now - started - ledger["waited"]) * 1000,
                step_runs=int(ledger["step_runs"]),
                revision=int(ledger["revision"]),
                **extra,
            )

        if not isinstance(task_id, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", task_id
        ):
            return finish(
                CompositeStatus.REFUSED, "a task id must be a plain identifier, not a path"
            )

        plan, problems = plan_composite(composite, self.registry, sensitivity=sensitivity)
        if plan is None:
            return finish(
                CompositeStatus.INVALID, f"{composite.id} cannot run: " + "; ".join(problems)
            )
        try:
            inputs = validate_params(composite, params)
        except ParameterError as error:
            return finish(
                CompositeStatus.INVALID,
                f"{composite.id} was called with parameters it cannot use: {error}",
                aggregate_side_effects=plan.aggregate_side_effects,
            )

        expected_task = for_composite(
            composite,
            tuple(p.spec for p in plan.steps),
            input_names=tuple(inputs),
            original_request=request_text or (task.original_request if task else ""),
            sensitivity=sensitivity,
            bounds=task.bounds if task else None,
        )
        if task is None:
            task = expected_task
        elif any(
            getattr(task, name) != getattr(expected_task, name)
            for name in (
                "capability",
                "original_request",
                "selected_inputs",
                "required_outputs",
                "completion_checks",
                "sensitivity",
                "authority",
                "plan_sha256",
            )
        ):
            return finish(
                CompositeStatus.REFUSED,
                "task contract does not match the validated registered composite; nothing ran",
            )
        if beyond := _beyond_bounds(plan, task):
            return finish(CompositeStatus.REFUSED, beyond)

        task_directory = (self.tasks_root or data_dir() / "tasks") / task_id
        common = {
            "inputs": inputs,
            "aggregate_side_effects": plan.aggregate_side_effects,
            "task_directory": task_directory,
        }

        workspace, refusal, task = self._open_workspace(
            plan, inputs, task_directory, task_id, sensitivity, task, revision=revision
        )
        if workspace is None:
            return finish(CompositeStatus.REFUSED, refusal, **common)
        if beyond := _beyond_bounds(plan, task):  # a resume's saved bounds may be stricter
            return finish(CompositeStatus.REFUSED, beyond, **common)
        if task.unresolved_questions or task.constraints or task.goal != expected_task.goal:
            return finish(
                CompositeStatus.WAITING,
                "task contract has unresolved questions or requirements needing completion "
                "checks; nothing ran",
                **common,
            )

        executor = replace(self.executor, runs_root=task_directory / "runs")
        ledger["spent"] = float(workspace.metadata.get("spent_usd") or 0.0)
        ledger["revision"] = int(workspace.metadata.get("revisions") or 0)
        runs: list[StepRun] = []
        for number, planned in enumerate(plan.steps, start=1):
            step = planned.step

            def say(state: str, planned: PlannedStep = planned, number: int = number) -> None:
                if progress is None:
                    return
                # A listener that raises (a page gone away) never stops the task's work.
                with contextlib.suppress(Exception):
                    progress(Progress(planned.step.id, planned.spec.id, number, len(plan.steps),
                                      state))  # fmt: skip

            if step.id in workspace.completed:
                runs.append(StepRun(step.id, planned.spec.id, reused=True))
                say("reused")
                continue
            if should_stop is not None and should_stop():
                say("stopped")
                workspace.step_states[step.id] = "waiting"
                workspace.checkpoint()
                complete = ", ".join(workspace.completed) or "none"
                return finish(
                    CompositeStatus.CANCELLED,
                    f"stopped after {len(workspace.completed)} of {len(plan.steps)} steps; "
                    f"completed: {complete}. Running task {task_id} again resumes here.",
                    steps=tuple(runs),
                    **common,
                )
            # The task's actual bounds, checked before each step starts (W04): never in the
            # middle of one, so a bound reached leaves no half-made effect behind.
            exhausted = ""
            price = planned.spec.cost_model.money_usd
            if working_s() > task.bounds.max_seconds:
                exhausted = (
                    f"the task's time bound ({task.bounds.max_seconds:g} s of work in one run) "
                    f"was reached; running task {task_id} again continues from here"
                )
            elif ledger["spent"] + price > task.bounds.max_cost_usd:
                exhausted = (
                    f"the task's cost bound (USD {task.bounds.max_cost_usd:.2f}) would be "
                    f"passed: USD {ledger['spent']:.4f} is spent already and step {step.id} is "
                    f"estimated at USD {price:.4f}; start a new task to go on"
                )
            if exhausted:
                say("stopped")
                workspace.step_states[step.id] = "waiting"
                workspace.checkpoint()
                complete = ", ".join(workspace.completed) or "none"
                return finish(
                    CompositeStatus.EXHAUSTED,
                    f"stopped after {len(workspace.completed)} of {len(plan.steps)} steps "
                    f"(completed: {complete}): {exhausted}. Nothing else ran.",
                    steps=tuple(runs),
                    **common,
                )
            try:
                resolved = workspace.resolve(step.params, planned.spec.input_schema)
            except WorkspaceError as error:
                say("failed")
                return finish(
                    CompositeStatus.FAILED,
                    f"step {step.id} ({planned.spec.id}) could not read its inputs: {error}",
                    steps=tuple(runs), **common,
                )  # fmt: skip

            consumed = [n for v in step.params.values() for n in references_in(v)]
            inherited = raise_sensitivity(sensitivity, workspace.sensitivity_of(consumed))
            if not planned.spec.allows(inherited):
                workspace.step_states[step.id] = "waiting"
                workspace.checkpoint()
                return finish(
                    CompositeStatus.REFUSED,
                    f"step {step.id} cannot receive {inherited} source data; nothing was sent",
                    steps=tuple(runs),
                    **common,
                )
            # D1 (core/flow.py): a value an earlier step read from outside the request never
            # steers a step that sends, keeps or changes something unless the gate names it.
            untrusted = flow.untrusted_params(step.params, workspace.artifacts, references_in)
            acting = flow.acts(planned.spec) if untrusted else ""
            if acting:
                workspace.metadata.setdefault("untrusted_steps", {})[step.id] = {
                    name: list(sources) for name, sources in untrusted.items()
                }
            if not _is_plan(str(plan.composite.id)) and (
                planned.spec.capability_class is not CapabilityClass.ACTION
            ):
                # A reviewed composite's wiring was a person's decision: recorded, not asked.
                acting = ""
            # D2: a TOOL or MODEL step whose own spec asks (code.run_analysis) is asked here,
            # once what it will run exists, in a reviewed composite too.
            gated = planned.spec.capability_class is not CapabilityClass.ACTION and (
                planned.spec.confirmation is not Confirmation.AUTO
            )
            if gated and not acting and confirm_step is None:
                workspace.step_states[step.id] = "waiting"
                workspace.checkpoint()
                return finish(
                    CompositeStatus.REFUSED,
                    f"step {step.id} ({planned.spec.id}) asks before it runs, and nobody can be "
                    "asked here; it did not run",
                    steps=tuple(runs), **common,
                )  # fmt: skip
            if acting and confirm_step is None:
                workspace.step_states[step.id] = "waiting"
                workspace.checkpoint()
                named = "; ".join(f"{k} (from {', '.join(v)})" for k, v in untrusted.items())
                return finish(
                    CompositeStatus.REFUSED,
                    f"step {step.id} ({planned.spec.id}) would use what an earlier step read from "
                    f"outside your request to {acting}: {named}. Nobody can be asked here, so "
                    "nothing was sent, kept or changed",
                    steps=tuple(runs), **common,
                )  # fmt: skip
            workspace.step_states[step.id] = "running"
            workspace.checkpoint()
            if (acting or gated) and planned.spec.capability_class is not CapabilityClass.ACTION:
                workspace.step_states[step.id] = "waiting"
                workspace.checkpoint()
                say("waiting")
                asked_at = self.clock()
                approved = (
                    confirm_step(planned.spec, resolved, None, untrusted=untrusted)
                    if acting
                    else confirm_step(planned.spec, resolved, None)
                )
                ledger["waited"] += self.clock() - asked_at
                if not approved:
                    say("stopped")
                    workspace.checkpoint()
                    shown = "with what came from outside your request " if acting else ""
                    return finish(
                        CompositeStatus.DECLINED,
                        f"step {step.id} ({planned.spec.id}) was shown {shown}and not approved; "
                        f"it did not run. Running task {task_id} again resumes here.",
                        steps=tuple(runs), **common,
                    )  # fmt: skip
                workspace.step_states[step.id] = "approved"
                workspace.checkpoint()
            if planned.spec.capability_class is CapabilityClass.ACTION:
                if journal is None or trace_id is None or confirm_step is None:
                    return finish(
                        CompositeStatus.REFUSED,
                        f"step {step.id} ({planned.spec.id}) changes files and needs the undo "
                        "journal and a confirmation; nothing was changed",
                        steps=tuple(runs), **common,
                    )  # fmt: skip
                action_plan = executor.plan_action(planned.spec, resolved)
                if not action_plan.planned:
                    say("failed")
                    workspace.step_states[step.id] = "failed"
                    workspace.checkpoint()
                    return finish(
                        CompositeStatus.FAILED,
                        f"step {step.id} ({planned.spec.id}) cannot be planned: "
                        f"{action_plan.reason}",
                        steps=tuple(runs), **common,
                    )  # fmt: skip
                workspace.step_states[step.id] = "waiting"
                workspace.checkpoint()
                say("waiting")
                asked_at = self.clock()
                approved = (
                    confirm_step(planned.spec, resolved, action_plan, untrusted=untrusted)
                    if acting
                    else confirm_step(planned.spec, resolved, action_plan)
                )
                ledger["waited"] += self.clock() - asked_at  # the owner's time, not the task's
                if not approved:
                    say("stopped")
                    workspace.checkpoint()
                    return finish(
                        CompositeStatus.DECLINED,
                        f"step {step.id} ({planned.spec.id}) was shown and not approved; "
                        f"nothing was changed. Running task {task_id} again resumes here.",
                        steps=tuple(runs), **common,
                    )  # fmt: skip
                workspace.step_states[step.id] = "approved"
                workspace.metadata.setdefault("attempted_actions", []).append(step.id)
                workspace.checkpoint()
                say("running")
                execution = executor.execute(
                    planned.spec, resolved, journal=journal, trace_id=trace_id,
                    plan=action_plan.plan, entry_point=entry_point, should_stop=should_stop,
                )  # fmt: skip
            else:
                say("running")
                step_executor = executor
                private_source = any(
                    workspace.artifacts[n].produced_by != INPUT
                    and workspace.artifacts[n].sensitivity is not Sensitivity.NORMAL
                    for n in consumed
                )
                if private_source and executor.models is not None:
                    # Source labels survive even when the text itself looks innocuous. A
                    # private source may only be interpreted by the local model, never hosted.
                    local = [p for p in executor.models.ladder if p.tier is Tier.LOCAL]
                    step_executor = replace(executor, models=replace(executor.models, ladder=local))
                execution = step_executor.execute(
                    planned.spec,
                    resolved,
                    run_id=f"{step.id}-{uuid.uuid4().hex[:12]}",
                    trace_id=trace_id,
                    should_stop=should_stop,
                )
            runs.append(StepRun(step.id, planned.spec.id, reused=False, execution=execution))
            # What the step cost, whatever its outcome (a billed call that failed still costs):
            # a model's metered spend, else the capability's own declared price.
            metered = (execution.model or {}).get("cost_usd")
            ledger["spent"] += float(
                metered if metered is not None else planned.spec.cost_model.money_usd
            )
            ledger["step_runs"] += 1
            workspace.metadata["spent_usd"] = ledger["spent"]
            if str(execution.status) == "cancelled":
                say("stopped")
                workspace.step_states[step.id] = "waiting"
                workspace.checkpoint()
                complete = ", ".join(workspace.completed) or "none"
                return finish(
                    CompositeStatus.CANCELLED,
                    f"stopped during step {step.id} after {len(workspace.completed)} of "
                    f"{len(plan.steps)} steps; completed: {complete}. Running task {task_id} "
                    "again resumes here.",
                    steps=tuple(runs),
                    **common,
                )
            if str(execution.status) == "effect_unclear":
                say("waiting")
                workspace.step_states[step.id] = "waiting"
                workspace.checkpoint()
                return finish(
                    CompositeStatus.WAITING,
                    f"step {step.id} stopped because its remote effect is unclear: "
                    f"{execution.reason}. Inspect and settle it before resuming task {task_id}.",
                    steps=tuple(runs),
                    **common,
                )
            if not execution.succeeded:
                say("failed")
                workspace.step_states[step.id] = "failed"
                workspace.checkpoint()
                return finish(
                    CompositeStatus.FAILED,
                    f"step {step.id} ({planned.spec.id}) did not succeed: {execution.reason}. "
                    f"Running task {task_id} again resumes from this step.",
                    steps=tuple(runs), **common,
                )  # fmt: skip

            workspace.step_states[step.id] = "effect_observed"
            workspace.checkpoint()
            consumed = [name for value in step.params.values() for name in references_in(value)]
            from vesper.core.result_privacy import result_level

            derived = raise_sensitivity(
                sensitivity, workspace.sensitivity_of(consumed), result_level(execution.result)
            )
            if derived is not Sensitivity.NORMAL and self.checkpoint_key is None:
                workspace.step_states[step.id] = "waiting"
                workspace.checkpoint()
                return finish(
                    CompositeStatus.REFUSED,
                    "private source data needs the protected checkpoint key; no private "
                    "artifact was written or passed to another step",
                    steps=tuple(runs),
                    **common,
                )
            if derived is not Sensitivity.NORMAL:
                common["checkpoint_protected"] = True
            outputs = planned.spec.output_schema.get("properties", {})
            try:
                for name, field_name in planned.bindings.items():
                    if field_name not in execution.result:
                        raise WorkspaceError([f"its result has no {field_name} for ${name}"])
                    workspace.bind(
                        name,
                        execution.result[field_name],
                        artifact_type=artifact_type_for(outputs[field_name].get("type")),
                        produced_by=planned.spec.id,
                        step_id=step.id,
                        sensitivity=derived,
                        outside=flow.labels(
                            planned.spec, (workspace.artifacts[n].outside for n in consumed)
                        ),
                    )
            except WorkspaceError as error:
                say("failed")
                workspace.discard_step(step.id)  # never keep half of a step's outputs
                workspace.checkpoint()
                return finish(
                    CompositeStatus.FAILED,
                    f"step {step.id} ({planned.spec.id}) succeeded but its output could not "
                    f"be used: {error}",
                    steps=tuple(runs), **common,
                )  # fmt: skip
            workspace.completed.append(step.id)
            workspace.step_states[step.id] = "completed"
            workspace.checkpoint()
            say("done")

        result = {
            name: workspace.artifacts[name].value
            for name in composite.output_schema.get("properties", {})
        }
        # Every step passed its own checks; the composite's promise is checked too
        # (invariant 2). No repair here: the steps already had theirs.
        verification = verify(composite, result, inputs)
        if not verification.passed:
            return finish(
                CompositeStatus.FAILED,
                verification.diagnosis(),
                steps=tuple(runs), **common,
            )  # fmt: skip
        reused = sum(run.reused for run in runs)
        note = f" ({reused} step(s) reused from an earlier run)" if reused else ""
        return finish(
            CompositeStatus.SUCCEEDED,
            f"{composite.id} succeeded{note}",
            steps=tuple(runs), result=result, **common,
        )  # fmt: skip

    def _open_workspace(
        self,
        plan: Plan,
        inputs: Mapping[str, Any],
        task_directory: Path,
        task_id: str,
        sensitivity: Sensitivity,
        task: TaskContract,
        *,
        revision: bool = False,
    ) -> tuple[Workspace | None, str, TaskContract]:
        """A fresh workspace, or a verified resume of an earlier one, and the task in force.

        On resume the task keeps the stricter of its saved bounds and the ones asked for now.
        """
        if sensitivity is not Sensitivity.NORMAL and self.checkpoint_key is None:
            return (
                None,
                ("sensitive task state needs the protected checkpoint key; nothing was written"),
                task,
            )
        if not (task_directory / CHECKPOINT_FILE).exists():
            if revision:
                return None, f"task {task_id} has no earlier plan to revise; nothing ran", task
            workspace = Workspace(task_id, task_directory, key=self.checkpoint_key)
            workspace.inputs = dict(inputs)
            workspace.metadata = _resume_metadata(plan, sensitivity)
            workspace.metadata["task_contract"] = task.as_document()
            workspace.step_states = {planned.step.id: "planned" for planned in plan.steps}
            properties = plan.composite.input_schema.get("properties", {})
            for name, value in inputs.items():
                workspace.bind(
                    name,
                    value,
                    artifact_type=input_artifact_type(properties[name]),
                    produced_by=INPUT,
                    step_id=None,
                    sensitivity=sensitivity,
                )
            workspace.checkpoint()
            return workspace, "", task

        try:
            workspace = Workspace.load(task_directory, key=self.checkpoint_key)
        except (OSError, ValueError, WorkspaceError) as error:
            return None, f"task {task_id}'s checkpoint could not be opened safely: {error}", task
        if workspace.task_id != task_id:
            return (
                None,
                (f"task {task_id}'s checkpoint belongs to another task; start a new task instead"),
                task,
            )
        expected = _resume_metadata(plan, sensitivity)
        saved = workspace.metadata
        if revision and not (_is_plan(saved.get("composite")) and _is_plan(expected["composite"])):
            return None, (f"only a plan is revised; task {task_id} is not one"), task
        if saved.get("composite") != expected["composite"] and not revision:
            return (
                None,
                (f"task {task_id}'s composite version changed; start a new task instead"),
                task,
            )
        if saved.get("sensitivity") != expected["sensitivity"]:
            return None, (f"task {task_id}'s sensitivity changed; start a new task instead"), task
        saved_task = saved.get("task_contract")
        if saved_task is None:
            return (
                None,
                (
                    f"task {task_id}'s legacy checkpoint has no task contract; its original "
                    "intent cannot be verified. Start a new task instead"
                ),
                task,
            )
        try:
            original_task = TaskContract.from_document(saved_task)
        except TaskContractError:
            return None, f"task {task_id}'s task contract cannot be opened safely", task
        if original_task.intent_sha256 != task.intent_sha256 and not (
            revision and _same_request(original_task, task)
        ):
            return (
                None,
                (
                    f"task {task_id}'s task contract changed; its earlier work cannot be "
                    "silently reused. Start a new task instead"
                ),
                task,
            )
        if workspace.inputs != dict(inputs):
            return (
                None,
                (
                    f"task {task_id} was started with different inputs; resuming it would mix "
                    "two tasks' results. Start a new task instead"
                ),
                task,
            )
        attempted = set(saved.get("attempted_actions") or ())
        unsafe_action = next(
            (
                planned.step.id
                for planned in plan.steps
                if planned.spec.capability_class is CapabilityClass.ACTION
                and planned.step.id not in workspace.completed
                and planned.step.id in attempted
            ),
            None,
        )
        if unsafe_action is not None:
            return (
                None,
                (
                    f"task {task_id}'s ACTION step {unsafe_action} may already have changed "
                    "something before its completion checkpoint. Run vesper recover check and "
                    "review its effects; no ACTION is applied again by this resume. Start a new "
                    "task only after deciding what remains to do"
                ),
                task,
            )
        stale = set(workspace.stale())
        changed_inputs = sorted(
            name for name in stale if workspace.artifacts[name].produced_by == INPUT
        )
        if changed_inputs:
            return (
                None,
                (
                    f"task {task_id}: input file(s) {', '.join(changed_inputs)} changed since the "
                    "task started, so its earlier results no longer apply. Start a new task instead"
                ),
                task,
            )

        saved_steps = saved.get("steps") or {}
        changed_versions = {
            planned.step.id
            for planned in plan.steps
            if saved_steps.get(planned.step.id) != expected["steps"][planned.step.id]
        }
        if revision:
            # A revised plan reuses a finished step only when its wiring (capability,
            # parameters, what it binds) is exactly the earlier plan's; any other finished step
            # is the earlier plan's work alone, and its outputs are let go.
            saved_wiring = saved.get("wiring") or {}
            changed_versions |= {
                planned.step.id
                for planned in plan.steps
                if saved_wiring.get(planned.step.id) != expected["wiring"][planned.step.id]
            }
            ours = {planned.step.id for planned in plan.steps}
            for step_id in [s for s in workspace.completed if s not in ours]:
                workspace.discard_step(step_id)
                workspace.step_states.pop(step_id, None)
        changed_action = next(
            (
                planned
                for planned in plan.steps
                if planned.step.id in changed_versions
                and planned.step.id in workspace.completed
                and planned.spec.capability_class is CapabilityClass.ACTION
            ),
            None,
        )
        if changed_action is not None:
            return (
                None,
                (
                    f"task {task_id}'s completed ACTION step {changed_action.step.id} changed "
                    "version; its earlier effect is not run again. Start a new task after "
                    "reviewing it"
                ),
                task,
            )

        # A step whose version/output changed or vanished runs again, and so does everything
        # downstream of it: their inputs are about to change.
        invalid: set[str] = set()
        for planned in plan.steps:
            produced_stale = any(name in stale for name in planned.bindings)
            upstream_invalid = any(dep in invalid for dep in planned.depends_on)
            if (
                planned.step.id not in workspace.completed
                or planned.step.id in changed_versions
                or produced_stale
                or upstream_invalid
            ):
                invalid.add(planned.step.id)
        for step_id in invalid:
            planned = next(p for p in plan.steps if p.step.id == step_id)
            if (
                planned.spec.capability_class is CapabilityClass.ACTION
                and step_id in workspace.completed
            ):
                return (
                    None,
                    (
                        f"task {task_id}'s completed ACTION step {step_id} depends on invalidated "
                        "work; review its earlier effect before starting a new task. It is not "
                        "applied again"
                    ),
                    task,
                )
        for step_id in invalid:
            workspace.discard_step(step_id)
            workspace.step_states[step_id] = "planned"
        task = replace(task, bounds=original_task.bounds.tightest(task.bounds))
        workspace.metadata = expected | {
            "attempted_actions": sorted(attempted),
            "task_contract": task.as_document(),
            "spent_usd": float(saved.get("spent_usd") or 0.0),  # money spent stays spent
            "revisions": int(saved.get("revisions") or 0) + (1 if revision else 0),
        }
        workspace.checkpoint()
        return workspace, "", task


def _beyond_bounds(plan: Plan, task: TaskContract) -> str:
    """The static preflight: why this plan does not fit the task's bounds, or ""."""
    if len(plan.steps) > task.bounds.max_steps:
        return "the plan exceeds the task step bound; nothing ran"
    estimated_cost = sum(p.spec.cost_model.money_usd for p in plan.steps)
    if not math.isfinite(estimated_cost) or estimated_cost > task.bounds.max_cost_usd:
        return "the plan exceeds the task estimated-cost bound; nothing ran"
    return ""


def _is_plan(composite: Any) -> bool:
    return isinstance(composite, str) and composite.startswith("planned.")


def _same_request(saved: TaskContract, asked: TaskContract) -> bool:
    """Two plans for one request: its words, inputs and sensitivity (a revision's test)."""
    return (
        _is_plan(saved.capability)
        and _is_plan(asked.capability)
        and saved.original_request == asked.original_request
        and saved.selected_inputs == asked.selected_inputs
        and saved.sensitivity == asked.sensitivity
    )


def _wiring(planned: PlannedStep) -> str:
    """A step's exact wiring, as a digest: what a revision compares before reusing it."""
    import hashlib

    step = planned.step
    data = {"capability": f"{planned.spec.id}@{planned.spec.version}",
            "params": dict(step.params), "produces": list(step.produces)}  # fmt: skip
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


def _resume_metadata(plan: Plan, sensitivity: Sensitivity) -> dict[str, Any]:
    """Content-free guards that decide whether a checkpoint may be reused."""
    return {
        "wiring": {planned.step.id: _wiring(planned) for planned in plan.steps},
        "composite": f"{plan.composite.id}@{plan.composite.version}",
        "sensitivity": str(sensitivity),
        "steps": {
            planned.step.id: (
                f"{planned.spec.id}@{planned.spec.version}:{planned.spec.capability_class}"
            )
            for planned in plan.steps
        },
    }


def input_artifact_type(prop: Mapping[str, Any]) -> ArtifactType:
    """A composite input that names an existing file is a FILE artifact.

    Binding it as text would skip hashing, and a resumed task could not tell that the
    file it started from has since changed.
    """
    if prop.get("format") == "file-path" and prop.get("must_exist"):
        return ArtifactType.FILE
    return artifact_type_for(prop.get("type"))
