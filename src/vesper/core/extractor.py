"""Parameter extractor v1: a hosted model reads what the rules could not, and proves it.

Plan section 16, orchestration skill section 4. The rules in ``core/parameters.py`` run first
and always; this runs only when a capability was dispatched and a parameter is still missing,
and only for a property whose spec opts in with ``extract: model``.

What it will never do (each enforced here, and by the spec validator):

- **Produce a path, a folder or a web address.** ``extract: model`` is refused on any property
  with a path or URL format or a path source: a path a model invented is the most dangerous
  output in the system (orchestration skill). Those stay rules, the session, or a question.
- **Invent a value.** Every string it returns must appear in the request's own words (case and
  spacing aside), every number must be written there, and an enum's value must be one of its
  members and named in the words too (a member the request never says is a choice, not a
  value read; the audit of 2026-09-27 found membership alone accepted). A value that fails is
  a repairable check (the model is told which and why), then one rung up, then the parameter
  stays missing and the person is asked, exactly as before.
- **Resolve an ambiguity.** Two candidate values are a question for the person, not a choice
  for a model: only parameters the rules found *nothing* for are sent.
- **See anything above NORMAL.** The request's words go to a free-tier model, so the egress gate
  refuses HIGH and CRITICAL first (inside every call), and the caller skips extraction for them.

Why a model at all (plan section 35): parameter extraction is the table's narrow generative
row, "LoRA 1.5B + grammar constraints", reached in Phase 9; the Phase 3 form is the hosted small
model with the answer checked against the schema (build plan, Phase 3 item 4). Grounding makes
its failure mode "asks the person", never "runs with a made-up value".
"""

import json
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

EXTRACT_MODEL = "model"
PROMPT_VERSION = "extract-2"  # 2: never the whole request, the instruction, or a file name
MAX_TOKENS = 400
# Never read by a model: where things are. These stay rules, the session, or a question.
PATH_FORMATS = frozenset({"file-path", "dir-path", "glob", "url"})
PATH_SOURCES = frozenset(
    {
        "path_in_request", "folder_in_request", "existing_path_in_request",
        "new_path_in_request", "working_directory", "url_in_request", "paper_in_request",
        "file_to_phone_in_request",
    }
)  # fmt: skip

_INSTRUCTIONS = """You read one request and copy parameter values out of it.

Reply with one JSON object and nothing else. Its keys are exactly the parameter names given.
For each one, copy the value exactly as it is written in the request: the same words, not a
summary, a translation or a correction. A value is only the part of the request that is the
value: never the whole request, never the instruction around it, and never a file name or
folder (those say where, not what). If the request does not contain a value for a
parameter, give null for it. Never make a value up."""

_FENCE = re.compile(r"^\s*```(?:json)?\s*\n(.*?)\n```\s*$", re.DOTALL)
_SPACE = re.compile(r"\s+")


def model_extractable(prop: Mapping[str, Any]) -> bool:
    """May a model ever read this property? Never a path, folder or address."""
    return (
        prop.get("format") not in PATH_FORMATS
        and prop.get("source") not in PATH_SOURCES
        and prop.get("type") in {"string", "integer", "number"}
    )


def candidates(spec: Any, extraction: Any) -> list[str]:
    """Missing parameters the spec lets a model read: not ambiguous, not paths."""
    from vesper.core.parameters import AMBIGUOUS

    properties = spec.input_schema.get("properties", {})
    ambiguous = {
        name
        for name, problem in zip(extraction.missing, extraction.problems, strict=False)
        if problem.startswith(AMBIGUOUS)
    }
    return [
        name
        for name in extraction.missing
        if name not in ambiguous
        and properties.get(name, {}).get("extract") == EXTRACT_MODEL
        and model_extractable(properties.get(name, {}))
    ]


def _normal(text: str) -> str:
    return _SPACE.sub(" ", text).strip().casefold()


_FILE_TOKEN = re.compile(r"[^\s\"'`]+\.[A-Za-z0-9]{1,5}\b|[A-Za-z]:[\\/]\S*|\S*[\\/]\S+")
# A value this much of the request is the request, not a part of it (measured 2026-09-26: on
# repeat runs the model sometimes returned the whole request as "the text to write").
MAX_SHARE = 0.8


def grounded(value: Any, prop: Mapping[str, Any], request: str) -> str | None:
    """Why ``value`` may not be used for ``prop``; None when it is in the request's words.

    In the words is necessary and not sufficient: the whole request is "in the words" too. So a
    text value may not carry a file name or path from the request (the text to write is never
    the name of where it goes), and may not be most of the request.
    """
    words = _normal(request)
    if "enum" in prop:
        if value not in prop["enum"]:
            return f"{value!r} is not one of {prop['enum']}"
        # A member the request never names is a choice the model made, not a value it read
        # (the rules already take a member the words name; a model gets only what they missed).
        said = _normal(str(value).replace("_", " ").replace("-", " "))
        spoken = _normal(re.sub(r"[_\-]", " ", request))
        if not re.search(rf"(?<!\w){re.escape(said)}(?!\w)", spoken):
            return f"{value!r} is one of the choices, but the request does not say it"
        return None
    kind = prop.get("type")
    if kind in {"integer", "number"}:
        if isinstance(value, bool) or not isinstance(value, int | float):
            return f"{value!r} is not a number"
        if kind == "integer" and not float(value).is_integer():
            return f"{value!r} is not a whole number"
        written = str(int(value)) if float(value).is_integer() else str(value)
        # As a number of its own: 1 is not written in "10" or "report1".
        standalone = rf"(?<![\w.]){re.escape(written)}(?:\.0+)?(?![\w]|\.\d)"
        return None if re.search(standalone, words) else f"{value!r} is not written in the request"
    if not isinstance(value, str) or not value.strip():
        return f"{value!r} is not text"
    normal = _normal(value)
    if normal not in words:
        return f"{value!r} is not in the request's own words"
    carried = [token for token in _FILE_TOKEN.findall(value) if _normal(token) in words]
    if carried:
        return f"it carries the file or path {carried[0]!r}: that says where, not what"
    if len(normal) >= MAX_SHARE * len(words):
        return "it is (nearly) the whole request, not the part of it that is the value"
    if words.startswith(normal) and len(normal.split()) >= 2:
        # A request to a capability starts with the instruction ("make a new text file ..."),
        # so its opening words are the instruction, not the value (measured 2026-09-26).
        return "it is the instruction the request starts with, not a value"
    return None


@dataclass(frozen=True, slots=True)
class ModelExtraction:
    """What the model read, and what it cost; recorded on the request's child row."""

    found: Mapping[str, Any]  # parameter -> value, grounded
    asked: tuple[str, ...]  # the parameters it was asked for
    call: Any  # core.model_runtime.ModelCall
    duration_ms: float
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def refused(self) -> str | None:
        return self.call.refused if self.call is not None else None


def extraction_schema(properties: Mapping[str, Any], names: Sequence[str]) -> dict[str, Any]:
    """The answer's shape as a JSON schema (top-tier B4), the local rung's grammar: every asked
    parameter, of its own type (one of its enum when it has one) or null, and nothing else.
    Whether a value is in the request's words stays ``grounded``'s to say."""

    def one(prop: Mapping[str, Any]) -> dict[str, Any]:
        if "enum" in prop:
            return {"anyOf": [{"enum": list(prop["enum"])}, {"type": "null"}]}
        kind = prop.get("type")
        return {"type": [kind, "null"]} if kind in ("string", "integer", "number") else {}

    return {"type": "object", "properties": {name: one(properties.get(name, {})) for name in names},
            "required": list(names), "additionalProperties": False}  # fmt: skip


def extract_with_model(spec: Any, text: str, names: Sequence[str], runtime: Any) -> ModelExtraction:
    """Ask the model for ``names`` and keep only grounded values. Never raises for bad output."""
    from vesper.core.cascade import Check

    started = time.perf_counter()
    properties = spec.input_schema.get("properties", {})
    listing = "\n".join(
        f"- {name}: {properties[name].get('description') or properties[name].get('type')}"
        + (f" (one of {properties[name]['enum']})" if "enum" in properties[name] else "")
        for name in names
    )
    messages = [
        {"role": "system", "content": _INSTRUCTIONS},
        {"role": "user", "content": f"Parameters:\n{listing}\n\nRequest:\n{text}"},
    ]

    def check(answer: str) -> Check:
        body = answer.strip()
        fenced = _FENCE.match(body)
        if fenced:
            body = fenced.group(1)
        try:
            data = json.loads(body)
        except json.JSONDecodeError:
            return Check(False, "the answer is not a JSON object", repairable=True)
        if not isinstance(data, dict):
            return Check(False, "the answer is not a JSON object", repairable=True)
        found: dict[str, Any] = {}
        problems: list[str] = []
        for name in names:
            value = data.get(name)
            if value is None:
                continue  # "not in the request": the person is asked, as before
            why = grounded(value, properties[name], text)
            if why is None:
                found[name] = value
            else:
                problems.append(f"{name}: {why}")
        if problems:
            return Check(False, "; ".join(problems), repairable=True)
        return Check(True, "grounded", value=found)

    call = runtime.complete(messages, check, max_tokens=MAX_TOKENS,
                            schema=extraction_schema(properties, names),
                            schema_name="parameters")  # fmt: skip
    found = call.result.value if call.result is not None and call.result.succeeded else {}
    notes = tuple(
        f"{name}: {value!r} (read by a model from your words; nothing else was sent)"
        for name, value in (found or {}).items()
    )
    return ModelExtraction(
        dict(found or {}), tuple(names), call, (time.perf_counter() - started) * 1000, notes
    )
