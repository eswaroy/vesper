"""W04: durable task intent, before broad planning or delegation.

The contract preserves the owner's request, W01 goal requirements, selected workspace input
names, required outputs, checks, sensitivity, authority boundary, bounds and open questions.
It is data, never a new workflow language or a remembered approval. Execution still belongs to
the registered capabilities, their gates, verifiers and the existing composite runner.

Full documents belong only in the W03 workspace, protected according to task sensitivity.
Traces get identifiers, hashes and counts. Inputs name existing workspace artifacts rather
than making another ungoverned copy of their values. Bounds are explicit declarations for the
subsequent W04 planner; this slice enforces the static step bound and estimated cost before
execution. It does not claim a new wall-clock deadline or cumulative actual-spend governor.
"""

import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field, fields
from typing import Any

from vesper.capabilities.spec import CapabilitySpec
from vesper.core.enums import Sensitivity, SideEffectLevel
from vesper.core.governor import BUDGET
from vesper.verify.goal import GoalContract, Kind, Requirement

VERSION = 1
_CAPABILITY = re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+@\d+\.\d+\.\d+")


class TaskContractError(ValueError):
    """A task contract is malformed or cannot be used safely."""


@dataclass(frozen=True, slots=True)
class TaskBounds:
    max_steps: int = 32
    max_seconds: float = 1800.0
    max_cost_usd: float = BUDGET.per_request_usd_cap

    def __post_init__(self) -> None:
        if type(self.max_steps) is not int or self.max_steps <= 0:
            raise TaskContractError("a task step bound must be a positive integer")
        for name, value, zero in (
            ("time", self.max_seconds, False),
            ("cost", self.max_cost_usd, True),
        ):
            if (
                isinstance(value, bool)
                or not isinstance(value, int | float)
                or not math.isfinite(value)
                or (value < 0 if zero else value <= 0)
            ):
                raise TaskContractError(f"a task {name} bound must be finite and non-negative")

    def tightest(self, other: "TaskBounds") -> "TaskBounds":
        """Field by field, the stricter of two ceilings.

        A resumed task keeps the bounds it was started with unless the policy now in force is
        stricter: lowering a cap tightens work already under way, raising one never widens it,
        and a changed policy alone never makes a task refuse to resume.
        """
        return TaskBounds(
            max_steps=min(self.max_steps, other.max_steps),
            max_seconds=min(self.max_seconds, other.max_seconds),
            max_cost_usd=min(self.max_cost_usd, other.max_cost_usd),
        )


@dataclass(frozen=True, slots=True)
class TaskAuthority:
    capabilities: tuple[str, ...]
    side_effects: SideEffectLevel
    approval: str = "per_effect"

    def __post_init__(self) -> None:
        if (
            not isinstance(self.capabilities, tuple)
            or not self.capabilities
            or any(
                not isinstance(c, str) or not _CAPABILITY.fullmatch(c) for c in self.capabilities
            )
        ):
            raise TaskContractError("task authority needs versioned registered capabilities")
        if self.approval != "per_effect":
            raise TaskContractError("task approval must remain per_effect, never remembered")
        object.__setattr__(self, "side_effects", SideEffectLevel(self.side_effects))


@dataclass(frozen=True, slots=True)
class RequiredOutput:
    name: str
    type: str

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not re.fullmatch(r"[a-z_][a-z0-9_]*", self.name):
            raise TaskContractError("a task output needs a workspace artifact name")
        if self.type not in {"file", "string", "integer", "number", "boolean", "array", "object"}:
            raise TaskContractError("a task output needs a registered schema type")


@dataclass(frozen=True, slots=True)
class TaskContract:
    capability: str
    original_request: str = field(repr=False)
    goal: GoalContract = field(repr=False)
    selected_inputs: tuple[str, ...]
    required_outputs: tuple[RequiredOutput, ...]
    completion_checks: tuple[str, ...]
    sensitivity: Sensitivity
    authority: TaskAuthority
    plan_sha256: str
    bounds: TaskBounds = field(default_factory=TaskBounds)
    constraints: tuple[Requirement, ...] = field(default=(), repr=False)
    unresolved_questions: tuple[str, ...] = field(default=(), repr=False)
    version: int = VERSION

    def __post_init__(self) -> None:
        if type(self.version) is not int or self.version != VERSION:
            raise TaskContractError("unsupported task contract version")
        if not isinstance(self.capability, str) or not _CAPABILITY.fullmatch(self.capability):
            raise TaskContractError("a task must bind a registered capability version")
        if not isinstance(self.original_request, str):
            raise TaskContractError("a task request must be text")
        if not isinstance(self.goal, GoalContract) or not self.goal.requirements:
            raise TaskContractError("a task needs a non-empty W01 goal contract")
        for name in ("selected_inputs", "completion_checks", "unresolved_questions"):
            values = getattr(self, name)
            if not isinstance(values, tuple) or any(
                not isinstance(v, str) or not v.strip() for v in values
            ):
                raise TaskContractError(f"task {name} must be a tuple of non-empty strings")
            if len(set(values)) != len(values):
                raise TaskContractError(f"task {name} contains duplicates")
        if not self.completion_checks:
            raise TaskContractError("a task needs completion checks")
        if (
            not isinstance(self.required_outputs, tuple)
            or any(not isinstance(o, RequiredOutput) for o in self.required_outputs)
            or len({o.name for o in self.required_outputs}) != len(self.required_outputs)
        ):
            raise TaskContractError("a task needs distinct typed required outputs")
        if not isinstance(self.authority, TaskAuthority) or not isinstance(self.bounds, TaskBounds):
            raise TaskContractError("a task needs typed authority and bounds")
        if not isinstance(self.constraints, tuple) or any(
            not isinstance(c, Requirement) or c.kind is not Kind.CONSTRAINT
            for c in self.constraints
        ):
            raise TaskContractError("task constraints must be W01 constraint requirements")
        GoalContract((*self.goal.requirements, *self.constraints))
        if not isinstance(self.plan_sha256, str) or not re.fullmatch(
            r"[0-9a-f]{64}", self.plan_sha256
        ):
            raise TaskContractError("a task needs the validated static plan hash")
        object.__setattr__(self, "sensitivity", Sensitivity(self.sensitivity))

    def as_document(self) -> dict[str, Any]:
        """Sensitive content: persist only through the protected workspace contract."""
        return json.loads(_canonical(asdict(self)))

    @property
    def sha256(self) -> str:
        return _digest(self.as_document())

    @property
    def intent_sha256(self) -> str:
        document = self.as_document()
        # W03 already checks each capability version and invalidates affected TOOL/MODEL work.
        # A new step version alone does not rewrite the owner's request or static data flow.
        document["authority"].pop("capabilities")
        # Bounds are a ceiling on the work, not what was asked: on resume the stricter of the
        # saved and the current bounds applies (TaskBounds.tightest), never a refusal.
        document.pop("bounds")
        return _digest(document)

    def as_trace_detail(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "sha256": self.sha256,
            "intent_sha256": self.intent_sha256,
            "capability": self.capability,
            "selected_inputs": len(self.selected_inputs),
            "required_outputs": len(self.required_outputs),
            "completion_checks": len(self.completion_checks),
            "constraints": len(self.constraints),
            "unresolved_questions": len(self.unresolved_questions),
            "sensitivity": str(self.sensitivity),
            "approval": self.authority.approval,
            "bounds": asdict(self.bounds),
        }

    @classmethod
    def from_document(cls, document: Mapping[str, Any]) -> "TaskContract":
        """Trust no serialized contract: unknown fields, versions and invalid values refuse."""
        if not isinstance(document, Mapping) or set(document) != {f.name for f in fields(cls)}:
            raise TaskContractError("task contract has missing or unknown fields")
        if type(document["version"]) is not int or document["version"] != VERSION:
            raise TaskContractError("unsupported task contract version")

        def strings(name: str) -> tuple[str, ...]:
            value = document[name]
            if not isinstance(value, list):
                raise TaskContractError(f"task {name} must be a list")
            return tuple(value)

        def requirement(value: Mapping[str, Any]) -> Requirement:
            if not isinstance(value, Mapping) or set(value) != {"id", "label", "kind"}:
                raise TaskContractError("invalid task requirement fields")
            return Requirement(value["id"], value["label"], Kind(value["kind"]))

        try:
            goal = document["goal"]
            if set(goal) != {"requirements"}:
                raise TaskContractError("invalid goal contract")
            if not isinstance(goal["requirements"], list) or any(
                not isinstance(document[name], list) for name in ("required_outputs", "constraints")
            ):
                raise TaskContractError("task requirements and outputs must be lists")
            authority = dict(document["authority"])
            if not isinstance(authority["capabilities"], list):
                raise TaskContractError("invalid task capabilities")
            authority["capabilities"] = tuple(authority["capabilities"])
            return cls(
                capability=document["capability"],
                original_request=document["original_request"],
                goal=GoalContract(tuple(requirement(v) for v in goal["requirements"])),
                selected_inputs=strings("selected_inputs"),
                required_outputs=tuple(RequiredOutput(**v) for v in document["required_outputs"]),
                completion_checks=strings("completion_checks"),
                sensitivity=Sensitivity(document["sensitivity"]),
                authority=TaskAuthority(**authority),
                plan_sha256=document["plan_sha256"],
                bounds=TaskBounds(**document["bounds"]),
                constraints=tuple(requirement(v) for v in document["constraints"]),
                unresolved_questions=strings("unresolved_questions"),
                version=document["version"],
            )
        except TaskContractError:
            raise
        except (TypeError, ValueError, KeyError, AttributeError):
            raise TaskContractError("invalid task contract document") from None


def for_composite(
    spec: CapabilitySpec,
    steps: Sequence[CapabilitySpec],
    *,
    input_names: Sequence[str],
    original_request: str,
    sensitivity: Sensitivity,
    bounds: TaskBounds | None = None,
) -> TaskContract:
    """Describe an already validated registered composite; never generate steps or inputs."""
    from vesper.core.goals import requirement_of

    wiring = [
        {
            "id": s.id,
            "capability": s.capability,
            "params": dict(s.params),
            "produces": list(s.produces),
        }
        for s in spec.steps
    ]
    return TaskContract(
        capability=f"{spec.id}@{spec.version}",
        original_request=original_request,
        goal=GoalContract((requirement_of(spec),)),
        selected_inputs=tuple(sorted(input_names)),
        required_outputs=tuple(
            RequiredOutput(name, prop["type"])
            for name, prop in spec.output_schema.get("properties", {}).items()
        ),
        completion_checks=tuple(spec.verifier),
        sensitivity=Sensitivity(sensitivity),
        authority=TaskAuthority(tuple(f"{s.id}@{s.version}" for s in steps), spec.side_effects),
        plan_sha256=_digest(wiring),
        bounds=bounds or TaskBounds(),
    )


def _canonical(value: Any) -> str:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()
