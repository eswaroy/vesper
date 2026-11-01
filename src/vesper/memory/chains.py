"""W04 item 8: chains that keep working, counted from the trace store and drafted for review.

A model's plan is made for one request and never remembered (``core/planner.py``). When the same
chain keeps running and being judged completed, it is worth a reviewed COMPOSITE of its own: no
planning call, a fixed and tested chain, its own examples and triggers. The orchestration rule:
**five** observed completions before a chain is proposed (``MIN_OCCURRENCES``).

This module only reads and drafts. ``load`` groups the owner's live requests (``traces_live``:
never imported history or shadows) that ran a plan, ended ``executed`` and whose goal verdict was
``completed``, by the plan's shape (``decision_detail.plan.shape``: capabilities and wiring,
never the person's words; a revised plan counts by the shape that ran). ``write_draft`` writes a
draft spec into a folder of vesper's own (``data/reports/chains/``), never over a file, which
cannot load until a person completes it: an id to choose, a description and at least three
examples in their own words, each input's source to decide. Moving it into the registry, and its
golden-set number, are the reviewer's (``capability-authoring``); vesper registers nothing.
"""

import json
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

MIN_OCCURRENCES = 5
_EFFECT_ORDER = ("NONE", "NETWORK", "FILESYSTEM_READ", "FILESYSTEM_WRITE", "APP_STATE",
                 "IRREVERSIBLE")  # fmt: skip


@dataclass(slots=True)
class Chain:
    digest: str  # the shape's sha256
    shape: Mapping[str, Any]
    count: int = 0
    first: float = 0.0
    last: float = 0.0
    _days: set[date] = field(default_factory=set, repr=False)
    _conversations: set[str] = field(default_factory=set, repr=False)

    @property
    def days(self) -> int:
        return len(self._days)

    @property
    def conversations(self) -> int:
        return len(self._conversations)

    @property
    def capabilities(self) -> tuple[str, ...]:
        return tuple(step["capability"] for step in self.shape.get("steps", ()))

    def as_dict(self) -> dict[str, Any]:
        """Content-free: counts, dates and capability ids."""
        return {
            "digest": self.digest, "capabilities": list(self.capabilities), "count": self.count,
            "days": self.days, "conversations": self.conversations,
            "first": datetime.fromtimestamp(self.first).date().isoformat(),
            "last": datetime.fromtimestamp(self.last).date().isoformat(),
        }  # fmt: skip


def load(conn: Any, since: float = 0.0) -> list[Chain]:
    """Every chain a plan ran and completed, most often first. ``conn``: the trace store."""
    rows = conn.execute(
        "SELECT ts, session_id, decision_detail FROM traces_live WHERE parent_id IS NULL "
        "AND executed LIKE 'planned.%' AND outcome = 'executed' AND ts >= ?",
        (since,),
    ).fetchall()
    chains: dict[str, Chain] = {}
    for ts, session_id, raw in rows:
        detail = json.loads(raw) if isinstance(raw, str) else (raw or {})
        if (detail.get("goal") or {}).get("status") != "completed":
            continue  # ran, but the request was not judged achieved: not a chain to keep
        ran = _ran(detail)
        if ran is None:
            continue
        chain = chains.setdefault(ran["shape_sha256"], Chain(ran["shape_sha256"], ran["shape"]))
        chain.count += 1
        chain.first = min(chain.first or ts, ts)
        chain.last = max(chain.last, ts)
        chain._days.add(datetime.fromtimestamp(ts).date())
        chain._conversations.add(str(session_id or ""))
    return sorted(chains.values(), key=lambda c: (-c.count, -c.last))


def _ran(detail: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """The plan that actually ran: its approved revision (W04 slice 6), else the plan."""
    revision = detail.get("replan") or {}
    if revision.get("answer") == "approved" and revision.get("outcome") == "planned":
        chosen = revision
    else:
        chosen = detail.get("plan") or {}
    return chosen if chosen.get("shape") and chosen.get("shape_sha256") else None


def repeated(chains: Iterable[Chain], minimum: int = MIN_OCCURRENCES) -> list[Chain]:
    return [chain for chain in chains if chain.count >= minimum]


def default_folder() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "reports" / "chains"


def write_draft(chain: Chain, registry: Any, folder: Path | None = None) -> Path:
    """A draft COMPOSITE for the chain, for a person to complete and review; never over a file
    (``FileExistsError``). The registry gives each step's outputs, side effects and cost."""
    import yaml

    folder = Path(folder) if folder is not None else default_folder()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"chain-{chain.digest[:12]}.yaml"
    header = (
        f"# Draft COMPOSITE: a plan that ran and was judged completed {chain.count} times, on "
        f"{chain.days} day(s), in {chain.conversations} conversation(s)\n"
        f"# (vesper plans, {time.strftime('%Y-%m-%d')}). It does not load as it is. To keep it:\n"
        "#   1. choose its id (lower case, two parts: area.what_it_does) and description;\n"
        "#   2. write at least three examples in your own words, and triggers if any;\n"
        "#   3. decide where each words_N input comes from (a source: in its property);\n"
        "#   4. check its confirmation and side effects, then move it into\n"
        "#      src/vesper/capabilities/specs/composites/, run `vesper capabilities check`,\n"
        "#      add golden-set entries and measure with `vesper eval` before committing it.\n"
    )
    with path.open("x", encoding="utf-8") as handle:  # never over a file
        handle.write(header + yaml.safe_dump(_draft(chain, registry), sort_keys=False))
    return path


def _draft(chain: Chain, registry: Any) -> dict[str, Any]:
    shape_steps = list(chain.shape.get("steps", ()))
    specs = [registry.get(step["capability"]) for step in shape_steps]
    words = 0
    inputs: dict[str, Any] = {}
    for name, kind in (chain.shape.get("inputs") or {}).items():
        inputs[name] = {"type": "string", "format": kind, "must_exist": True,
                        "source": "existing_path_in_request"}  # fmt: skip
    steps: list[dict[str, Any]] = []
    referenced: dict[str, set[str]] = {}
    for number, step in enumerate(shape_steps, start=1):
        params: dict[str, Any] = {}
        for name, value in step["params"].items():
            if value == "<words>":
                words += 1
                key = f"words_{words}"
                inputs[key] = {"type": "string"}  # where it comes from is the reviewer's choice
                params[name] = f"${key}"
            elif value.startswith("$path_"):
                params[name] = value
            else:  # "$s1.artifact": an earlier step's output
                source, _, output = value[1:].partition(".")
                referenced.setdefault(source, set()).add(output)
                params[name] = f"${source}_{output}"
        steps.append({"id": f"s{number}", "capability": step["capability"], "params": params})
    last = steps[-1]["id"]
    last_schema = specs[-1].output_schema
    finals = list(last_schema.get("required", last_schema.get("properties", {})))
    referenced.setdefault(last, set()).update(finals)
    for step, spec in zip(steps, specs, strict=True):
        names = sorted(referenced.get(step["id"], ()))
        fields = spec.output_schema.get("properties", {})
        if len(fields) == 1 and len(names) == 1:
            step["produces"] = [f"{step['id']}_{names[0]}"]
        else:
            step["produces"] = [f"{step['id']}_{name}={name}" for name in names]
    props = last_schema.get("properties", {})
    return {
        "id": "TODO.choose_an_id",
        "version": "0.1.0",
        "class": "COMPOSITE",
        "status": "ACTIVE",
        "intent": {"description": "TODO: what it does, in your own words", "examples": []},
        "input_schema": {"type": "object", "required": sorted(inputs), "properties": inputs},
        "output_schema": {
            "type": "object",
            "properties": {f"{last}_{n}": dict(props[n]) for n in finals},
        },  # fmt: skip
        "steps": steps,
        "side_effects": max((str(s.side_effects) for s in specs), key=_EFFECT_ORDER.index),
        "reversible": all(bool(s.reversible) for s in specs),
        "confirmation": "CONFIRM",
        "requires_network": any(bool(s.requires_network) for s in specs),
        "max_sensitivity": "NORMAL",
        "verifier": ["output_matches_schema"],
        "cost_model": {
            "money_usd": sum(s.cost_model.money_usd for s in specs),
            "latency_ms_p50": sum(s.cost_model.latency_ms_p50 or 0 for s in specs),
            "latency_ms_p95": sum(s.cost_model.latency_ms_p95 or 0 for s in specs),
            "runs_local": all(s.cost_model.runs_local for s in specs),
        },
        "smoke_test": {"skip": "a composite follows its steps; it is set aside whenever one is"},
    }
