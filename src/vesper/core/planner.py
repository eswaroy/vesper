"""W04: a bounded plan across registered capabilities, for a request no one capability does.

The rules found nothing that does the whole request, and its words ask for several things in
turn ("extract the text from report.pdf and then compare it with notes.txt"). One verified
model call (the technology table's "planning" row; the free hosted ladder, NORMAL requests only)
proposes which offered capabilities run, in which order, and how each one's outputs feed the
next. **The model decides nothing that runs.** Its answer is a proposal that rules check in full
before anything happens, and any one problem refuses the whole plan:

- only capabilities it was offered (``eligible``: ACTIVE, healthy, available here, a TOOL, a
  MODEL or an ACTION that changes files through the journal; never one that cannot be taken
  back, always asks, acts inside an application, sends a message, or is itself a composite);
- only their own parameters, every required one given;
- a reference names an earlier step's real output (``$s1.artifact``) or a path the person's
  words named (``$path_1``): **the model never writes a path**, and the paths it is shown are
  named by their input and file name, never their folder;
- every other value is the person's own words, or an allowed choice the words name;
- 2 to ``MAX_STEPS`` steps, distinct ids in order;
- then the composite runner's own validation (``plan_composite``: types, cycles, the side
  effects declared at least the steps' maximum).

A plan that passes becomes an in-memory COMPOSITE (``planned.p<hash>``) dispatched exactly as a
capability a model's reading chose: the gate always asks first, showing every step and saying
a model chose it (W02), each ACTION step is asked about again with its exact change, the task
contract records the request (W04 slice 1), the runner checkpoints and bounds it, and the goal
verdict judges it (W01). It is never queued: a worker rebuilds a job's capability from the
registry by its id, and a plan is not there. Nothing about a plan is cached or remembered: the
next request plans again (promoting a repeated plan is a reviewed COMPOSITE, never automatic).
"""

import hashlib
import json
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.capabilities.spec import CapabilityClass, CapabilitySpec, Status
from vesper.core.enums import SideEffectLevel

PROMPT_VERSION = "plan-1"
PREFIX = "planned."
MAX_STEPS = 6  # a bounded plan: more than this is not one request's work
OFFERED = 12  # capabilities shown to the planner, nearest to the request first
MAX_TOKENS = 600
# Why a planned composite never goes to the job queue (orchestrator.run_request).
NEVER_QUEUED = "a plan is not in the registry, where a job's worker finds its capability"

# The enum's own order, as the runner's check reads it (core/composite.py): this list once put
# NETWORK below FILESYSTEM_READ, and every plan that read a file and then sent was refused.
_EFFECT_ORDER = tuple(str(level) for level in SideEffectLevel)
_STEP_ID = re.compile(r"^s([1-9][0-9]?)$")
_REFERENCE = re.compile(r"^\$(?:path_(?P<path>[1-9][0-9]?)|(?P<step>s[1-9][0-9]?)\.(?P<field>"
                        r"[a-z_][a-z0-9_]*))$")  # fmt: skip
_PATH_FORMATS = frozenset({"file-path", "dir-path", "url", "glob"})


# Operations capabilities do that a spoken task rarely opens with: a connector before one of
# these, as before multitask.VERBS, starts another part of the request (planning only).
PLAN_VERBS = frozenset({
    "count", "total", "sum", "calculate", "inspect", "split", "outline", "bundle", "diagnose",
    "index", "attach", "export", "analyse", "analyze", "review", "estimate", "transcribe",
    "rewrite", "revise", "edit", "build", "prepare", "compose", "catalogue", "catalog", "turn",
})  # fmt: skip


class PlanRefused(ValueError):
    """The model's plan cannot be used: ``code`` names the rule it broke (traced, no words)."""

    def __init__(self, code: str, why: str) -> None:
        super().__init__(why)
        self.code = code


@dataclass(frozen=True, slots=True)
class Planned:
    spec: CapabilitySpec  # the in-memory COMPOSITE
    params: dict[str, str]  # its inputs: the paths the person's words named
    capabilities: tuple[str, ...]  # the steps' capability ids, in order


@dataclass(frozen=True, slots=True)
class Proposal:
    """One planning call: what was proposed, and the call itself for its trace rows."""

    planned: Planned | None
    outcome: str  # "planned", "none" (the model said no plan fits), or "refused:<code>"
    offered: int
    call: Any = None
    duration_ms: float = 0.0

    def as_trace_detail(self) -> dict[str, Any]:
        detail: dict[str, Any] = {
            "prompt": PROMPT_VERSION,
            "offered": self.offered,
            "outcome": self.outcome,
            "steps": list(self.planned.capabilities) if self.planned else [],
        }
        if self.planned is not None:  # W04 item 8: the chain, without the person's words
            found = shape(self.planned.spec)
            detail |= {"shape": found, "shape_sha256": shape_digest(found)}
        return detail


def shape(spec: CapabilitySpec) -> dict[str, Any]:
    """A plan's wiring without the person's words (W04 item 8): its inputs by kind, each step's
    capability and parameters as references (``$path_1``, ``$s1.artifact``), and ``<words>``
    wherever the person's own words were. The same chain said with other words is the same
    shape; ``memory/chains.py`` counts how often one ran and completed."""
    inputs = {
        name: prop.get("format", prop.get("type"))
        for name, prop in spec.input_schema.get("properties", {}).items()
    }
    steps = [
        {"capability": step.capability,
         "params": {name: _as_written(value) if isinstance(value, str) and value.startswith("$")
                    else "<words>" for name, value in step.params.items()}}
        for step in spec.steps
    ]  # fmt: skip
    return {"inputs": inputs, "steps": steps}


def shape_digest(found: Mapping[str, Any]) -> str:
    return hashlib.sha256(json.dumps(found, sort_keys=True).encode("utf-8")).hexdigest()


def is_planned(spec: Any) -> bool:
    return str(getattr(spec, "id", "")).startswith(PREFIX)


def wants_a_plan(text: str) -> bool:
    """The words ask for more than one thing in turn (core/multitask's rule split, with the verbs
    of the operations capabilities do as well as the spoken ones)."""
    from vesper.core.multitask import VERBS, split_rules
    from vesper.core.parameters import courteous

    return len(split_rules(courteous(text), VERBS | PLAN_VERBS)) >= 2


def eligible(spec: CapabilitySpec) -> bool:
    """A capability a model's plan may chain, each step still gated and checked as ever."""
    if spec.status is not Status.ACTIVE or getattr(spec.handler, "local_only", False):
        return False
    if spec.capability_class is CapabilityClass.ACTION:
        return (
            str(spec.side_effects) == "FILESYSTEM_WRITE"
            and bool(spec.reversible)
            and str(spec.confirmation) != "ALWAYS_CONFIRM"
        )
    if spec.capability_class not in (CapabilityClass.TOOL, CapabilityClass.MODEL):
        return False
    if not spec.reversible:  # it sends something of the owner's (telegram.send_file)
        return False
    return str(spec.side_effects) != "IRREVERSIBLE" and str(spec.confirmation) != "ALWAYS_CONFIRM"


def offered(
    registry: Any,
    vector: Any,
    *,
    sensitivity: Any,
    offline: bool,
    secrets_present: Any,
    embedder: Any = None,
) -> list[CapabilitySpec]:
    """The eligible capabilities available here, nearest to the request first, at most OFFERED."""
    available = registry.available(
        offline=offline, sensitivity=sensitivity, secrets_present=secrets_present
    )
    allowed = [spec for spec in available if eligible(spec)]
    if not allowed:
        return []
    ranked = registry.index(embedder).rank(vector, limit=OFFERED, among=[s.id for s in allowed])
    by_id = {spec.id: spec for spec in allowed}
    return [by_id[match.spec.id] for match in ranked if match.spec.id in by_id]


# ------------------------------------------------------------------ the model's part
_INSTRUCTIONS = """You plan one request as a short chain of the capabilities listed below.
Reply with JSON only: {"steps": [{"id": "s1", "capability": "<id>", "params": {...}}, ...]}.
Use 2 to 6 steps, ids s1, s2, ... in the order they run. A parameter's value is either:
- "$path_N" for a file or folder the request names (listed as inputs below; never write a path);
- "$sK.<output>" for an output of an earlier step sK (only outputs listed for its capability);
- words copied exactly from the request, or one of a parameter's listed choices.
Never add a task the request did not ask for. If no chain of these capabilities does the whole
request, reply {"steps": []}."""


def messages(text: str, specs: Sequence[CapabilitySpec], paths: Sequence[Path]) -> list[dict]:
    """The planning prompt: stable instructions first, then the catalogue, then the request.
    Paths appear as their input name and file name only; their folders never leave."""
    catalogue = [_describe(spec) for spec in specs]
    inputs = [{"input": f"path_{n}", "name": path.name, "kind": "folder" if path.is_dir()
               else "file"} for n, path in enumerate(paths, start=1)]  # fmt: skip
    return [
        {"role": "system", "content": _INSTRUCTIONS},
        {"role": "system", "content": "Capabilities:\n" + json.dumps(catalogue, sort_keys=True)},
        {"role": "user", "content": json.dumps({"request": text, "inputs": inputs})},
    ]


def _describe(spec: CapabilitySpec) -> dict[str, Any]:
    params = {}
    for name, prop in spec.input_schema.get("properties", {}).items():
        shown = {"type": prop.get("type")}
        if prop.get("format") in _PATH_FORMATS:
            shown["path"] = prop["format"]
        if "enum" in prop:
            shown["choices"] = list(prop["enum"])
        if name in spec.input_schema.get("required", ()):
            shown["required"] = True
        params[name] = shown
    outputs = {n: p.get("type") for n, p in spec.output_schema.get("properties", {}).items()}
    return {"id": spec.id, "does": spec.intent.description, "params": params,
            "outputs": outputs}  # fmt: skip


def propose(
    runtime: Any, text: str, specs: Sequence[CapabilitySpec], paths: Sequence[Path],
    registry: Any, *, revising: "Planned | None" = None, failed: str = "",
) -> Proposal:  # fmt: skip
    """One verified call (a repair at the same rung, one rung up): a usable plan, or why not.

    ``revising``/``failed``: the plan that ran and the id of its step that did not succeed: the
    one revision a request gets (W04), the steps before ``failed`` kept exactly
    (``check_revision``)."""
    from vesper.core.cascade import Check

    refusals: list[str] = []

    def check(answer: str) -> Check:
        try:
            planned = build(answer, text=text, offered=specs, paths=paths, registry=registry)
            if planned is not None and revising is not None:
                check_revision(revising, planned, failed=failed)
        except PlanRefused as refused:
            refusals.append(refused.code)
            return Check(False, f"not a usable plan: {refused}", repairable=True)
        return Check(True, "planned" if planned else "no plan fits", value=planned)

    sent = (
        revision_messages(text, specs, paths, revising, failed=failed)
        if revising is not None
        else messages(text, specs, paths)
    )
    started = time.perf_counter()
    try:
        call = runtime.complete(sent, check, max_tokens=MAX_TOKENS)
    except Exception:  # noqa: BLE001 - no model, no network, a refusal: the request goes on
        return Proposal(None, "refused:no_model", len(specs))
    duration = (time.perf_counter() - started) * 1000
    result = call.result
    if result is None or not result.succeeded:
        code = refusals[-1] if refusals else "no_answer"
        return Proposal(None, f"refused:{code}", len(specs), call, duration)
    planned = result.value
    return Proposal(planned, "planned" if planned else "none", len(specs), call, duration)


_REVISION = """The plan below was run for this request. Its step {failed} ({capability}) did
not succeed; the steps before it did. Reply with a revised plan in the same JSON form: every step
before {failed} kept exactly as it is (same id, capability and params), and {failed} or the steps
after it changed, using only the capabilities listed. If no other plan does the request, reply
{{"steps": []}}."""


def revision_messages(
    text: str, specs: Sequence[CapabilitySpec], paths: Sequence[Path], earlier: "Planned",
    *, failed: str,
) -> list[dict]:  # fmt: skip
    """The planning prompt again, with the plan that ran and which of its steps failed: never
    why (a failure's text can name a folder or a file's contents), only the step and its id."""
    shown = [
        {"id": step.id, "capability": step.capability,
         "params": {name: _as_written(value) for name, value in step.params.items()}}
        for step in earlier.spec.steps
    ]  # fmt: skip
    capability = next((s.capability for s in earlier.spec.steps if s.id == failed), "")
    note = _REVISION.format(failed=failed, capability=capability)
    return [
        *messages(text, specs, paths)[:2],
        {"role": "system", "content": note + "\nPlan that ran: " + json.dumps(shown)},
        messages(text, specs, paths)[2],
    ]


def _as_written(value: Any) -> Any:
    """A step reference as the model wrote it: "$s1_artifact" back to "$s1.artifact"."""
    if isinstance(value, str):
        found = re.fullmatch(r"\$(s[1-9][0-9]?)_([a-z_][a-z0-9_]*)", value)
        if found:
            return f"${found[1]}.{found[2]}"
    return value


def check_revision(earlier: Planned, revised: Planned, *, failed: str) -> None:
    """A revision keeps every step before the failed one exactly, changes the failed one, and
    works on the same files; else refused (the runner reuses only what is kept)."""
    before = [step.id for step in earlier.spec.steps]
    if failed not in before:
        raise PlanRefused("bad_revision", f"the earlier plan has no step {failed}")
    kept = before.index(failed)

    def shape(step: Any) -> tuple[str, str, Any]:
        return step.id, step.capability, json.dumps(dict(step.params), sort_keys=True)

    old, new = list(earlier.spec.steps), list(revised.spec.steps)
    if [shape(s) for s in old] == [shape(s) for s in new]:
        raise PlanRefused("same_plan", "the revised plan is the plan that failed")
    if len(new) <= kept or [shape(s) for s in new[:kept]] != [shape(s) for s in old[:kept]]:
        raise PlanRefused("kept_steps_changed", f"the steps before {failed} must stay as they ran")
    if shape(new[kept]) == shape(old[kept]):
        raise PlanRefused("failed_step_kept", f"step {failed} would run again exactly as it failed")
    if revised.params != earlier.params:
        raise PlanRefused("inputs_changed", "a revision works on the files the request named")


# ------------------------------------------------------------------ the rules' part
def build(
    answer: str, *, text: str, offered: Sequence[CapabilitySpec], paths: Sequence[Path],
    registry: Any,
) -> Planned | None:  # fmt: skip
    """The model's answer as a validated plan; None when it says no plan fits; else refused."""
    from vesper.core.composite import plan_composite
    from vesper.core.parameters import courteous

    data = _json(answer)
    if (
        not isinstance(data, Mapping)
        or set(data) != {"steps"}
        or not isinstance(data["steps"], list)
    ):
        raise PlanRefused("not_a_plan", 'reply with {"steps": [...]}')
    steps = data["steps"]
    if not steps:
        return None
    if len(steps) < 2:
        raise PlanRefused("too_few_steps", "a plan has at least two steps")
    if len(steps) > MAX_STEPS:
        raise PlanRefused("too_many_steps", f"a plan has at most {MAX_STEPS} steps")
    by_id = {spec.id: spec for spec in offered}
    said = " ".join(courteous(text).lower().split())
    used_paths: dict[str, Path] = {}
    built: list[dict[str, Any]] = []
    specs: list[CapabilitySpec] = []
    outputs_of: dict[str, Mapping[str, Any]] = {}
    referenced: dict[str, set[str]] = {}
    for position, step in enumerate(steps, start=1):
        if not isinstance(step, Mapping) or set(step) - {"id", "capability", "params"}:
            raise PlanRefused("not_a_plan", "each step has an id, a capability and params")
        step_id = step.get("id")
        if step_id != f"s{position}":
            raise PlanRefused("bad_step_id", f"step {position} must be s{position}")
        spec = by_id.get(step.get("capability"))
        if spec is None:
            raise PlanRefused("not_offered", f"step {step_id} uses a capability not offered")
        params = step.get("params") or {}
        if not isinstance(params, Mapping):
            raise PlanRefused("not_a_plan", f"step {step_id}'s params must be an object")
        properties = spec.input_schema.get("properties", {})
        unknown = sorted(set(params) - set(properties))
        if unknown:
            raise PlanRefused("unknown_parameter", f"{spec.id} has no parameter {unknown[0]}")
        missing = [
            name for name in spec.input_schema.get("required", ())
            if name not in params and "default" not in properties.get(name, {})
        ]  # fmt: skip
        if missing:
            raise PlanRefused("missing_parameter", f"{spec.id} needs {missing[0]}")
        values: dict[str, Any] = {}
        for name, value in params.items():
            values[name] = _value(name, value, properties[name], step_id, said, paths,
                                  used_paths, outputs_of, referenced)  # fmt: skip
        built.append({"id": step_id, "capability": spec.id, "params": values})
        specs.append(spec)
        outputs_of[step_id] = spec.output_schema
    # Each step binds what later steps refer to, and the last step all it always returns.
    last = built[-1]["id"]
    last_schema = outputs_of[last]
    finals = list(last_schema.get("required", last_schema.get("properties", {})))
    referenced.setdefault(last, set()).update(finals)
    for step, spec in zip(built, specs, strict=True):
        names = sorted(referenced.get(step["id"], ()))
        fields = spec.output_schema.get("properties", {})
        if len(fields) == 1 and len(names) == 1:
            step["produces"] = [f"{step['id']}_{names[0]}"]
        else:
            step["produces"] = [f"{step['id']}_{name}={name}" for name in names]
    spec = _composite(built, specs, used_paths, finals)
    checked, problems = plan_composite(spec, registry)
    if checked is None:
        raise PlanRefused("invalid_plan", "; ".join(problems))
    return Planned(spec, {name: str(path) for name, path in used_paths.items()},
                   tuple(s.id for s in specs))  # fmt: skip


def _value(
    name: str, value: Any, prop: Mapping[str, Any], step_id: str, said: str,
    paths: Sequence[Path], used_paths: dict[str, Path], outputs_of: Mapping[str, Any],
    referenced: dict[str, set[str]],
) -> Any:  # fmt: skip
    """One parameter's value: a checked reference, or the person's own words; else refused."""
    if isinstance(value, str) and value.startswith("$"):
        found = _REFERENCE.match(value)
        if found is None:
            raise PlanRefused("bad_reference", f"{step_id}: {name} is not a known reference")
        if found["path"]:
            index = int(found["path"])
            if index > len(paths):
                raise PlanRefused("bad_reference", f"{step_id}: {name} names no such input")
            path = paths[index - 1]
            if prop.get("format") == "dir-path" and not path.is_dir():
                raise PlanRefused("bad_reference", f"{step_id}: {name} needs a folder")
            if prop.get("format") == "file-path" and path.is_dir():
                raise PlanRefused("bad_reference", f"{step_id}: {name} needs a file")
            key = f"path_{index}"
            used_paths[key] = path
            return f"${key}"
        source, output = found["step"], found["field"]
        fields = outputs_of.get(source, {}).get("properties", {})
        if output not in fields:
            raise PlanRefused("bad_reference", f"{step_id}: {name} refers to no earlier output")
        if fields[output].get("type") == "file" and prop.get("format") not in ("file-path",):
            # The runner lets a string take a file as its path's text (a reviewed composite's
            # choice); in a model's plan that is a document whose body is a file name.
            raise PlanRefused(
                "file_into_text", f"{step_id}: {name} takes text, and {source}.{output} is a file"
            )
        referenced.setdefault(source, set()).add(output)
        return f"${source}_{output}"
    if prop.get("format") in _PATH_FORMATS:
        raise PlanRefused("path_not_named", f"{step_id}: {name} must be a path the words named")
    if "enum" in prop:
        if value not in prop["enum"] or str(value).lower() not in said:
            raise PlanRefused("not_in_words", f"{step_id}: {name} is not a choice the words name")
        return value
    kind = prop.get("type")
    if kind == "string" and isinstance(value, str) and value.strip():
        if " ".join(value.lower().split()) not in said:
            raise PlanRefused("not_in_words", f"{step_id}: {name} is not in the request's words")
        return value
    if (
        kind in ("integer", "number")
        and isinstance(value, int | float)
        and not isinstance(value, bool)
    ):
        if re.search(rf"(?<![\d.]){re.escape(str(value))}(?![\d.])", said) is None:
            raise PlanRefused("not_in_words", f"{step_id}: {name} is not a number the words say")
        return value
    if kind == "boolean" and isinstance(value, bool) and value == prop.get("default"):
        return value  # the default said again changes nothing
    raise PlanRefused("not_in_words", f"{step_id}: {name} is not a value the request gives")


def _composite(
    steps: list[dict[str, Any]], specs: list[CapabilitySpec], paths: Mapping[str, Path],
    finals: list[str],
) -> CapabilitySpec:  # fmt: skip
    last = steps[-1]["id"]
    last_props = specs[-1].output_schema.get("properties", {})
    level = max((str(s.side_effects) for s in specs), key=_EFFECT_ORDER.index)
    digest = hashlib.sha256(
        json.dumps({"steps": steps, "paths": sorted(paths)}, sort_keys=True).encode()
    ).hexdigest()[:12]
    does = "; then ".join(spec.intent.description.rstrip(".") for spec in specs)
    data = {
        "id": f"{PREFIX}p{digest}",
        "version": "1.0.0",
        "class": "COMPOSITE",
        "status": "ACTIVE",
        "intent": {
            "description": f"A plan of {len(specs)} steps made for this request: {does}",
            # Never embedded or matched (a plan is not registered): the validator's minimum.
            "examples": [
                *(f"step {n}: {spec.intent.description}" for n, spec in enumerate(specs, 1)),
                "a plan made for one request",
            ],
        },
        "input_schema": {
            "type": "object",
            "required": sorted(paths),
            "properties": {
                name: {
                    "type": "string",
                    "must_exist": True,
                    "format": "dir-path" if path.is_dir() else "file-path",
                }
                for name, path in paths.items()
            },  # fmt: skip
        },
        "output_schema": {
            "type": "object",
            "properties": {f"{last}_{name}": dict(last_props[name]) for name in finals},
        },
        "steps": steps,
        "side_effects": level,
        "reversible": all(bool(spec.reversible) for spec in specs),
        "confirmation": "CONFIRM",  # a model's plan is always shown before it runs
        "requires_network": any(bool(spec.requires_network) for spec in specs),
        "max_sensitivity": "NORMAL",
        "verifier": ["output_matches_schema"],
        "cost_model": {
            "money_usd": sum(spec.cost_model.money_usd for spec in specs),
            "latency_ms_p50": sum(spec.cost_model.latency_ms_p50 or 0 for spec in specs),
            "latency_ms_p95": sum(spec.cost_model.latency_ms_p95 or 0 for spec in specs),
            "runs_local": all(spec.cost_model.runs_local for spec in specs),
        },
        "smoke_test": {"skip": "a plan is made for one request and never registered"},
    }
    try:
        return CapabilitySpec.from_mapping(data, source=f"{PREFIX}plan")
    except Exception as error:  # noqa: BLE001 - the validator names every problem
        raise PlanRefused("invalid_plan", f"the plan is not a valid composite: {error}") from None


def _json(answer: str) -> Any:
    body = answer.strip()
    fenced = re.match(r"^```(?:json)?\s*\n(.*?)\n```$", body, re.DOTALL)
    if fenced:
        body = fenced.group(1)
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return None


Runtime = Callable[..., Any]
