"""A hosted model writes one tool for a wish-list group: its code, its tests and the words it
answers (2026-10-18, the capability factory; documents/engineer-features.md section 10).

The technology table's row: writing new code for an open task is a frontier model's job; the
two free ones are vesper's (no paid frontier, the owner's rule), never the local 2B model.

**What the model writes**, as one JSON object (prompt ``factory-2``): the capability's id
(``made.<name>``), one sentence of what it does, examples and anti-examples in its own words,
its inputs and outputs, ``tool.py`` and ``test_tool.py``. **What it never writes**: the spec.
vesper builds that itself (``build_spec``): the class (TOOL), the side effects (from what the
inputs and outputs are), reversibility, confirmation, network (none), the handler (sandboxed,
under the guard), the checks and the cost. A model's claim about any of those is not asked for.

**What leaves the machine**: the group's requests rated NORMAL (the rest stay, and are counted),
vesper's capability ids, the closest ones' descriptions, and the contract below. Nothing of the
owner's files. Feedback for the one regeneration holds the tests' own messages (on data the
model wrote), the mutations its tests missed, and how many logged requests did not reach it or
raised, by type only: never a request's answer or error text.

**Checked by rules** (``check_answer``): the JSON's shape, the id, every example in its own words
(not a copy of a request), the inputs (no paths but a file to read, no address), the code and
tests through ``factory/scan.py``, ``run``'s signature against the inputs, and the built spec
through vesper's own validator. One repair, then the next rung (``ModelRuntime``).
"""

import hashlib
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import yaml

from vesper.factory import scan

PROMPT_VERSION = "factory-2"
MAX_TOKENS = 6000
MAX_INPUTS = 6
MAX_OUTPUTS = 8
TIMEOUT_S = 60.0
_ID = re.compile(r"made\.[a-z][a-z0-9_]{2,40}")
_NAME = re.compile(r"[a-z][a-z0-9_]{0,30}")
INPUT_TYPES = frozenset({"string", "integer", "number", "boolean"})
OUTPUT_TYPES = frozenset({"string", "integer", "number", "boolean", "array", "file"})
DISPLAY = {"string": "paragraph", "integer": "paragraph", "number": "paragraph",
           "boolean": "paragraph", "array": "statements"}  # fmt: skip

SYSTEM = """You write one small, self-contained Python tool for vesper, a personal assistant on \
its owner's laptop. The owner asked for the same thing in separate conversations and no \
capability could do it; their requests follow.

Answer with ONE JSON object and nothing else:
{{"id": "made.<snake_case_name>",
 "summary": "<what it does: one sentence starting with a verb>",
 "examples": ["<4 to 6 requests a person could type that this tool answers,
               in your own words; never copy a request>"],
 "anti_examples": ["<2 to 4 similar-sounding requests it must NOT take>"],
 "inputs": {{"<name>": {{"type": "string|integer|number|boolean",
                    "description": "<what it is>",
                    "format": "file-path (only for a file the tool reads, named in the request)",
                    "enum": ["<only for a fixed choice of words>"], "default": "<optional>"}}}},
 "required": ["<inputs that have no default>"],
 "outputs": {{"<name>": {{"type": "string|integer|number|boolean|array|file",
                     "description": "<what it is>"}}}},
 "module": "<the whole of tool.py>",
 "tests": "<the whole of test_tool.py>"}}

tool.py:
- One function run(...) taking exactly the inputs as keyword arguments and returning a dict of \
exactly the outputs, JSON values only. A "file" output is the name of a file run() wrote in the \
current folder.
- Python 3.12 standard library only, from: {modules}.
- Never: the network, other programs, deleting, renaming or moving any file, eval or exec, or \
anything that runs when the file is imported (only imports, constants and functions at the top).
- Read a file only from a file-path input; write files only into the current folder.
- When an input cannot be used, raise ValueError with one plain sentence saying why.
- The same inputs always give the same outputs.

test_tool.py:
- pytest, starting with `from tool import run`; at least 4 tests that assert exact results: a \
normal case, an edge case (empty, a single item) and a bad input raising ValueError. Make every \
file a test needs inside the tmp_path fixture, never a real path.

vesper already has these capabilities, so never write one of them again: {ids}.
The closest ones to these requests: {closest}.
If this cannot be such a tool (it needs the network, an application, the owner's accounts, or \
judgment rather than computation), answer only {{"refuse": "<why, in one sentence>"}}."""


@dataclass(frozen=True, slots=True)
class Draft:
    capability_id: str
    summary: str
    examples: tuple[str, ...]
    anti_examples: tuple[str, ...]
    inputs: dict[str, dict[str, Any]]
    required: tuple[str, ...]
    outputs: dict[str, dict[str, Any]]
    module: str
    tests: str

    @property
    def module_name(self) -> str:
        return self.capability_id.split(".", 1)[1]

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["examples"], data["anti_examples"] = list(self.examples), list(self.anti_examples)
        data["required"] = list(self.required)
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Draft":
        return cls(
            capability_id=data["capability_id"], summary=data["summary"],
            examples=tuple(data["examples"]), anti_examples=tuple(data["anti_examples"]),
            inputs=dict(data["inputs"]), required=tuple(data["required"]),
            outputs=dict(data["outputs"]), module=data["module"], tests=data["tests"],
        )  # fmt: skip


@dataclass(frozen=True, slots=True)
class Refusal:
    reason: str


def messages(requests: Sequence[str], *, known_ids: Iterable[str],
             closest: Sequence[tuple[str, str]]) -> list[dict[str, str]]:  # fmt: skip
    """The conversation for one generation: the contract, then the owner's requests."""
    system = SYSTEM.format(
        modules=", ".join(sorted(scan.ALLOWED_IMPORTS)),
        ids=", ".join(sorted(known_ids)),
        closest="; ".join(f"{cid} ({description})" for cid, description in closest) or "none",
    )
    numbered = "\n".join(f"{n}. {text}" for n, text in enumerate(requests, start=1))
    # factory-2: said here as well, beside the requests. Under factory-1 every answer measured
    # copied the requests as its examples and needed a repair call (10 of 10, 2026-10-18).
    user = (f"The owner's requests, each from a separate conversation:\n{numbered}\n\n"
            "Your examples must be new sentences: none may repeat one of these requests, "
            "which vesper checks.")  # fmt: skip
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def with_feedback(earlier: Sequence[Mapping[str, str]], answer: str,
                  feedback: str) -> list[dict[str, str]]:  # fmt: skip
    """The one regeneration: the same conversation, the model's answer, what failed."""
    return [*map(dict, earlier), {"role": "assistant", "content": answer},
            {"role": "user", "content": feedback}]  # fmt: skip


def check_answer(text: str, *, known_ids: Iterable[str], requests: Sequence[str],
                 known_specs: Sequence[Any] = ()) -> Any:  # fmt: skip
    """The model's answer by rules: a ``Draft`` that keeps the contract, or what to repair.
    ``known_specs`` (the registry's): no existing trigger may fire on one of its examples."""
    from vesper.core.cascade import Check

    data, problem = _json_object(text)
    if problem:
        return Check(False, problem, repairable=True)
    if "refuse" in data:
        reason = " ".join(str(data["refuse"]).split())[:300] or "no reason given"
        return Check(False, f"the model said this cannot be a tool: {reason}",
                     value=Refusal(reason))  # fmt: skip
    problems: list[str] = []
    draft = _draft(data, problems, set(known_ids), requests)
    if draft is not None and not problems:
        problems += scan.scan_module(draft.module) + scan.scan_tests(draft.tests)
        problems += _signature_problems(draft)
        if not problems:
            problems += spec_problems(draft)
        if not problems:
            problems += collisions(draft, known_specs)
    if problems:
        return Check(False, "; ".join(problems[:12]), repairable=True)
    return Check(True, "the answer keeps vesper's contract", value=draft)


def collisions(draft: Draft, known_specs: Sequence[Any]) -> list[str]:
    """An existing capability's trigger firing on one of the draft's examples: the registry would
    refuse to start with both (``index.conflicting_triggers``, the same check). Found end to end
    (2026-10-18): data.inspect's trigger took a line count of a .csv file."""
    from vesper.capabilities.index import conflicting_triggers

    if not known_specs:
        return []
    mine = candidate(draft)
    clashes = [spec for spec in known_specs
               if any(rule.matches(text) for rule in spec.intent.triggers
                      for text in mine.intent.examples)]  # fmt: skip
    found = conflicting_triggers([*clashes, mine]) if clashes else []
    return [f"an example is one {line.split(':', 1)[0]}'s trigger already takes: write "
            "examples only this tool would answer" for line in found
            if f"{draft.capability_id}'s example" in line][:3]  # fmt: skip


def feedback(report: Any) -> str:
    """Why validation failed, for the one regeneration: never a request's words or answers."""
    lines = ["Your tool failed vesper's validation. Fix what is below and answer with the whole "
             "JSON object again (the same id if it still fits):"]  # fmt: skip
    for failure in report.tests.get("failures", [])[:5]:
        lines.append(f"- test {failure.get('test')} failed: {failure.get('message', '')[:200]}")
    if not report.tests.get("total") and report.tests:
        lines.append("- the tests could not be collected: tool.py or test_tool.py does not import")
    for survivor in report.mutation.get("survivors", [])[:8]:
        lines.append(f"- your tests still passed when line {survivor['line']} changed "
                     f"({survivor['change']}): add a test that would notice")  # fmt: skip
    missed = sum(1 for case in report.cases if not case.get("reached"))
    if missed:
        lines.append(f"- {missed} of the owner's {len(report.cases)} requests would not reach "
                     "your tool: make the summary and examples say what they ask")  # fmt: skip
    raised = [case.get("error", "").split(":", 1)[0] for case in report.cases
              if case.get("ran") and not case.get("answered")]  # fmt: skip
    if raised:
        kinds = ", ".join(sorted(set(raised)))
        lines.append(f"- run on {len(raised)} of the owner's requests, it did not answer as its "
                     f"outputs say ({kinds}): handle such input, or raise ValueError "
                     "saying why")  # fmt: skip
    return "\n".join(lines)


# ---------------------------------------------------------------------- the spec
def build_spec(draft: Draft, *, status: str = "QUARANTINED",
               cost: Mapping[str, float] | None = None) -> dict[str, Any]:  # fmt: skip
    """The spec vesper writes for a draft. Every field that decides what the tool may do is
    vesper's own: the model chose only words, names and types."""
    properties: dict[str, Any] = {}
    for name, prop in draft.inputs.items():
        properties[name] = _input_property(prop)
    outputs = {
        name: ({"type": "file"} if prop["type"] == "file"
               else {"type": prop["type"], "display": DISPLAY[prop["type"]]})
        for name, prop in draft.outputs.items()
    }  # fmt: skip
    has_file_out = any(prop["type"] == "file" for prop in draft.outputs.values())
    reads_file = any(prop.get("format") == "file-path" for prop in draft.inputs.values())
    if has_file_out:
        side_effects = "FILESYSTEM_WRITE"  # only inside vesper's run directory
    else:
        side_effects = "FILESYSTEM_READ" if reads_file else "NONE"
    p50, p95 = _cost(cost)
    return {
        "id": draft.capability_id,
        "version": "1.0.0",
        "class": "TOOL",
        "status": status,
        "intent": {
            "description": draft.summary,
            "examples": list(draft.examples),
            "anti_examples": list(draft.anti_examples),
        },
        "input_schema": {
            "type": "object",
            "required": list(draft.required),
            "properties": properties,
        },
        "output_schema": {
            "type": "object",
            "required": list(draft.outputs),
            "properties": outputs,
        },
        "preconditions": [],
        "side_effects": side_effects,
        "reversible": True,
        "confirmation": "AUTO",
        "requires_network": False,
        "cost_model": {
            "money_usd": 0.0,
            "latency_ms_p50": p50,
            "latency_ms_p95": p95,
            "runs_local": True,
        },
        "verifier": ["output_matches_schema", *(["file_exists"] if has_file_out else [])],
        "smoke_test": {
            "skip": "written by vesper's capability factory: its own tests "
            f"(tests/made/test_made_{draft.module_name}.py) run with the suite"
        },
        "handler": {
            "type": "python",
            "entrypoint": f"vesper.capabilities.made.{draft.module_name}:run",
            "sandbox": True,
            "timeout_s": TIMEOUT_S,
        },
    }


def spec_text(draft: Draft, header: Sequence[str], **build: Any) -> str:
    """The spec as YAML, with its provenance as comments at the top."""
    lines = [f"# {line}".rstrip() for line in header]
    body = yaml.safe_dump(build_spec(draft, **build), sort_keys=False, allow_unicode=True,
                          width=100)  # fmt: skip
    return "\n".join(lines) + "\n" + body


def spec_problems(draft: Draft) -> list[str]:
    """What vesper's own spec validator says about the spec it would build."""
    from vesper.capabilities.spec import CapabilitySpec, SpecError

    try:
        CapabilitySpec.from_mapping(build_spec(draft), source=f"{draft.capability_id}.yaml")
    except SpecError as error:
        return [f"the spec: {problem}" for problem in error.problems]
    return []


def candidate(draft: Draft) -> Any:
    """The draft's spec as vesper would load it (QUARANTINED: never resolvable as it stands)."""
    from vesper.capabilities.spec import CapabilitySpec

    return CapabilitySpec.from_mapping(build_spec(draft), source=f"{draft.capability_id}.yaml")


def write_quarantine(folder: Path, draft: Draft, header: Sequence[str],
                     cost: Mapping[str, float] | None = None) -> dict[str, str]:  # fmt: skip
    """The proposal's files in its quarantine folder (``data/factory/proposals/<id>/``), with
    LF line ends. Returns each file's SHA-256: approval refuses files that changed since."""
    folder.mkdir(parents=True, exist_ok=True)
    files = {
        "tool.py": draft.module.rstrip() + "\n",
        "test_tool.py": draft.tests.rstrip() + "\n",
        "draft.json": json.dumps(draft.as_dict(), indent=1, ensure_ascii=False) + "\n",
        "spec.yaml": spec_text(draft, header, cost=cost),
    }
    for name, text in files.items():
        (folder / name).write_bytes(text.encode("utf-8"))
    return {name: hashlib.sha256(text.encode("utf-8")).hexdigest() for name, text in files.items()}


def hashes_of(folder: Path) -> dict[str, str]:
    return {
        name: hashlib.sha256((folder / name).read_bytes()).hexdigest()
        for name in ("tool.py", "test_tool.py", "draft.json", "spec.yaml")
        if (folder / name).is_file()
    }


# ---------------------------------------------------------------------- reading the answer
def _json_object(text: str) -> tuple[dict[str, Any], str | None]:
    stripped = text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", stripped, re.DOTALL)
    if fenced:
        stripped = fenced.group(1)
    start, end = stripped.find("{"), stripped.rfind("}")
    if start < 0 or end <= start:
        return {}, "no JSON object in the answer"
    try:
        data = json.loads(stripped[start : end + 1])
    except ValueError as error:
        return {}, f"the JSON cannot be read ({error})"
    if not isinstance(data, dict):
        return {}, "the answer is not a JSON object"
    return data, None


def _draft(data: Mapping[str, Any], problems: list[str], known: set[str],
           requests: Sequence[str]) -> Draft | None:  # fmt: skip
    for key in ("id", "summary", "examples", "anti_examples", "inputs", "required", "outputs",
                "module", "tests"):  # fmt: skip
        if key not in data:
            problems.append(f"the answer has no {key!r}")
    if problems:
        return None
    capability_id = str(data["id"]).strip()
    if not _ID.fullmatch(capability_id):
        problems.append(f"id {capability_id!r} must be made.<lowercase_name>")
    elif capability_id in known:
        problems.append(f"{capability_id} already exists: choose another name")
    summary = " ".join(str(data["summary"]).split())
    if not 10 <= len(summary) <= 200:
        problems.append("summary must be one sentence of 10 to 200 characters")
    examples = _texts(data["examples"], "examples", 3, 8, problems)
    anti = _texts(data["anti_examples"], "anti_examples", 2, 6, problems)
    asked = {_normal(r) for r in requests}
    copied = [e for e in examples if _normal(e) in asked]
    if copied:
        problems.append(f"{len(copied)} example(s) copy a request word for word; write your own")
    # Found live (2026-10-18, factory-2): told not to copy a request into its examples, the model
    # put one in its anti-examples, which steers that very request away from the tool.
    turned = [a for a in anti if _normal(a) in asked]
    if turned:
        problems.append(f"{len(turned)} anti-example(s) are requests it was written for: "
                        "anti-examples are requests it must not take")  # fmt: skip
    inputs = _inputs(data["inputs"], problems)
    required = tuple(str(r) for r in data["required"]) if isinstance(data["required"], list) else ()
    for name in required:
        if name not in inputs:
            problems.append(f"required {name!r} is not an input")
    for name, prop in inputs.items():
        if name not in required and "default" not in prop and prop["type"] != "boolean":
            problems.append(f"input {name!r} is neither required nor given a default")
    outputs = _outputs(data["outputs"], problems)
    module, tests = data["module"], data["tests"]
    if not isinstance(module, str) or not isinstance(tests, str):
        problems.append("module and tests must be Python source as strings")
        return None
    return Draft(capability_id, summary, tuple(examples), tuple(anti), inputs, required, outputs,
                 module, tests)  # fmt: skip


def _texts(value: Any, name: str, least: int, most: int, problems: list[str]) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        problems.append(f"{name} must be a list of strings")
        return []
    texts = [" ".join(v.split()) for v in value if v.strip()]
    if not least <= len(texts) <= most:
        problems.append(f"{name}: {least} to {most} of them, not {len(texts)}")
    if any(len(t) > 200 for t in texts):
        problems.append(f"{name}: each at most 200 characters")
    return texts[:most]


def _inputs(value: Any, problems: list[str]) -> dict[str, dict[str, Any]]:
    if not isinstance(value, dict) or not value:
        problems.append("inputs must be an object with at least one input")
        return {}
    if len(value) > MAX_INPUTS:
        problems.append(f"at most {MAX_INPUTS} inputs")
    found: dict[str, dict[str, Any]] = {}
    for name, prop in list(value.items())[:MAX_INPUTS]:
        if not _NAME.fullmatch(str(name)) or not isinstance(prop, dict):
            problems.append(f"input {name!r}: a lowercase name and an object")
            continue
        kind = prop.get("type")
        if kind not in INPUT_TYPES:
            problems.append(f"input {name!r}: type must be one of {sorted(INPUT_TYPES)}")
            continue
        clean: dict[str, Any] = {
            "type": kind,
            "description": " ".join(str(prop.get("description", "")).split()),
        }
        form = prop.get("format")
        if form not in (None, "", "file-path"):
            problems.append(f"input {name!r}: the only format is file-path (a file it reads)")
        elif form == "file-path":
            if kind != "string":
                problems.append(f"input {name!r}: a file-path is a string")
            clean["format"] = "file-path"
        choices = prop.get("enum")
        if choices is not None:
            if kind != "string" or not isinstance(choices, list) or not choices or not all(
                isinstance(c, str) and c.strip() for c in choices
            ):  # fmt: skip
                problems.append(f"input {name!r}: enum must be a list of words")
            else:
                clean["enum"] = [c.strip() for c in choices]
        if "default" in prop and prop["default"] is not None:
            default = prop["default"]
            if not _type_matches(kind, default) or clean.get("format") == "file-path":
                problems.append(f"input {name!r}: its default must be a {kind}, never a path")
            elif "enum" in clean and default not in clean["enum"]:
                problems.append(f"input {name!r}: its default must be one of its enum")
            else:
                clean["default"] = default
        found[str(name)] = clean
    return found


def _outputs(value: Any, problems: list[str]) -> dict[str, dict[str, Any]]:
    if not isinstance(value, dict) or not value:
        problems.append("outputs must be an object with at least one output")
        return {}
    if len(value) > MAX_OUTPUTS:
        problems.append(f"at most {MAX_OUTPUTS} outputs")
    found: dict[str, dict[str, Any]] = {}
    for name, prop in list(value.items())[:MAX_OUTPUTS]:
        kind = prop.get("type") if isinstance(prop, dict) else None
        if not _NAME.fullmatch(str(name)) or kind not in OUTPUT_TYPES:
            problems.append(f"output {name!r}: a lowercase name and a type in "
                            f"{sorted(OUTPUT_TYPES)}")  # fmt: skip
            continue
        found[str(name)] = {
            "type": kind,
            "description": " ".join(str(prop.get("description", "")).split()),
        }
    return found


def _signature_problems(draft: Draft) -> list[str]:
    found = scan.signature(draft.module)
    if found is None:
        return ["run must take its inputs as named arguments (no *args or **kwargs)"]
    problems = []
    if set(found.names) != set(draft.inputs):
        problems.append(
            f"run takes {sorted(found.names)} but the inputs are {sorted(draft.inputs)}"
        )
    for name in draft.inputs:
        has_default = name in found.with_default
        if name in draft.required and has_default:
            problems.append(f"run gives required {name!r} a default")
        if name not in draft.required and not has_default:
            problems.append(f"run must give optional {name!r} its default")
    return problems


def _input_property(prop: Mapping[str, Any]) -> dict[str, Any]:
    """What vesper declares for an input: how its value is read from a request's words."""
    out: dict[str, Any] = {"type": prop["type"]}
    if prop.get("format") == "file-path":
        out.update(format="file-path", must_exist=True)  # read from the words, never guessed
    elif "enum" in prop:
        out.update(enum=list(prop["enum"]), source="choice_in_request")
    elif prop["type"] == "string":
        # a quoted phrase or the words after "for"/"named"; else a model reads it, grounded in
        # the words and NORMAL only (core/extractor.py)
        out.update(source="term_in_request", extract="model")
    elif prop["type"] in {"integer", "number"}:
        out.update(extract="model")
    if "default" in prop:
        out["default"] = prop["default"]
    elif prop["type"] == "boolean":
        out["default"] = False
    return out


def _cost(cost: Mapping[str, float] | None) -> tuple[int, int]:
    """Measured in the validation container (each logged request run alone), plus what the
    sandbox's child adds on this machine; unmeasured, a cautious guess the comment states."""
    if not cost or "p50" not in cost:
        return 300, 1500
    p50 = max(60, int(-(-(float(cost["p50"]) + 50) // 10) * 10))
    p95 = max(p50, int(-(-(float(cost.get("p95", cost["p50"])) * 1.5 + 50) // 10) * 10), 200)
    return p50, p95


def _type_matches(kind: str, value: Any) -> bool:
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == "number":
        return isinstance(value, int | float) and not isinstance(value, bool)
    return isinstance(value, str)


def _normal(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.casefold()).split())
