"""The local specialists against the incumbent local model (2026-10-07).

``vesper eval --local-models``: every item of ``golden/local_specialties.yaml`` asked of the
local models through the real cascade (``core/cascade.run_cascade`` with that one rung, so the
one local server loads and swaps exactly as for a request), with the persona the model route
sends first. Each specialist answers its own specialties; the incumbent, Qwen3.5-2B, answers
everything, so each (specialist, specialty) pair is compared on the same items. Nothing leaves
this machine: every rung asked is on 127.0.0.1.

What is scored without a person, and how far it can be trusted, is in the slice's header: math
exactly, summaries by the facts that survive and the bullet count, code by whether it parses
(never run: generated code is untrusted, invariant 7), teaching not at all (the owner's blind
picks are the measure). The answers go to ``data/eval/local-models/`` for reading; the printed
report holds numbers only.
"""

import ast
import json
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median
from typing import Any

import yaml

SLICE = Path(__file__).parent / "golden" / "local_specialties.yaml"
KINDS = ("math", "summarizing", "coding", "teaching")

_ANSWER = re.compile(r"answer\s*[:=]\s*\**\s*\$?\s*(-?[\d,]*\.?\d+)", re.IGNORECASE)
_NUMBER = re.compile(r"-?\d[\d,]*\.?\d*")
_BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+\S")
_FENCE = re.compile(r"```[ \t]*(?:python|py)?[ \t]*\n(.*?)```", re.DOTALL | re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class Item:
    kind: str
    id: str
    request: str
    answer: float | None = None
    facts: tuple[tuple[str, ...], ...] = ()
    bullets: int | None = None
    function: str | None = None


@dataclass(slots=True)
class Row:
    model: str  # the provider name
    item: Item
    text: str
    seconds: float
    served_by: str | None
    error: str | None = None
    score: dict[str, Any] = field(default_factory=dict)


def load_slice(path: Path = SLICE) -> list[Item]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    instruction = data["math_instruction"]
    items = [Item("math", e["id"], f"{e['question']}\n\n{instruction}", answer=float(e["answer"]))
             for e in data["math"]]  # fmt: skip
    items += [Item("summarizing", e["id"], e["request"], bullets=int(e["bullets"]),
                   facts=tuple(tuple(group) for group in e["facts"]))
              for e in data["summarizing"]]  # fmt: skip
    items += [Item("coding", e["id"], e["request"], function=e["function"])
              for e in data["coding"]]  # fmt: skip
    items += [Item("teaching", e["id"], e["request"]) for e in data["teaching"]]
    ids = [item.id for item in items]
    if len(ids) != len(set(ids)):
        raise ValueError("the local specialties slice repeats an id")
    return items


# ------------------------------------------------------------------ scoring (pure)
def final_number(text: str) -> float | None:
    """The answer's last ``Answer: <number>``, else its last number at all."""
    marked = _ANSWER.findall(text)
    found = marked[-1] if marked else (_NUMBER.findall(text) or [None])[-1]
    if found is None:
        return None
    try:
        return float(found.replace(",", "").rstrip("."))
    except ValueError:
        return None


def facts_kept(text: str, facts: Sequence[Sequence[str]]) -> int:
    lowered = text.lower()
    return sum(1 for group in facts if any(word.lower() in lowered for word in group))


def bullet_count(text: str) -> int:
    return sum(1 for line in text.splitlines() if _BULLET.match(line))


def code_check(text: str, function: str) -> tuple[bool, bool]:
    """(the first Python block parses, it defines ``function``). Parsed, never run."""
    block = _FENCE.search(text)
    source = block.group(1) if block else text
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return False, False
    names = {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
    return True, function in names


def score(item: Item, text: str) -> dict[str, Any]:
    if item.kind == "math":
        value = final_number(text)
        return {"value": value, "correct": value is not None and abs(value - item.answer) < 1e-6}
    if item.kind == "summarizing":
        return {"facts": facts_kept(text, item.facts), "of": len(item.facts),
                "bullets_ok": bullet_count(text) == item.bullets}  # fmt: skip
    if item.kind == "coding":
        parses, defines = code_check(text, item.function or "")
        return {"parses": parses, "defines": defines}
    return {"words": len(text.split())}


# ------------------------------------------------------------------ running
def messages_for(item: Item) -> list[dict[str, str]]:
    """What the model route sends for a request no capability takes: the persona, then the
    person's words (core/orchestrator._answer_with_model)."""
    from vesper.core.persona import PERSONA

    return [{"role": "system", "content": PERSONA}, {"role": "user", "content": item.request}]


def plan(configs: Sequence[Any], items: Sequence[Item],
         incumbent: str = "local") -> list[tuple[Any, Item]]:  # fmt: skip
    """Who answers what: the incumbent every item, each specialist its own specialties; grouped
    by model so the one local server swaps once per model."""
    pairs = []
    for config in configs:
        mine = [i for i in items if config.name == incumbent or i.kind in config.specialties]
        pairs += [(config, item) for item in mine]
    return pairs


def run(pairs: Sequence[tuple[Any, Item]], ask: Callable[[Any, list[dict[str, str]]], Any],
        *, repeats: int = 1, on_row: Callable[[Row], None] | None = None) -> list[Row]:  # fmt: skip
    """Ask every pair; a sampled model answers math ``repeats`` times (a greedy one once)."""
    rows = []
    for config, item in pairs:
        greedy = config.options.get("temperature", 1.0) == 0.0
        for _ in range(1 if greedy or item.kind != "math" else repeats):
            started = time.perf_counter()
            result = ask(config, messages_for(item))
            seconds = time.perf_counter() - started
            attempt = result.attempts[-1] if result.attempts else None
            text = result.completion.text if result.completion is not None else ""
            row = Row(config.name, item, text, seconds,
                      attempt.served_by if attempt else None, result.error)  # fmt: skip
            row.score = score(item, text) if result.completion is not None else {}
            rows.append(row)
            if on_row is not None:
                on_row(row)
    return rows


def summarise(rows: Sequence[Row]) -> dict[str, dict[str, Any]]:
    """Per model and kind: counts and the median answer time (failed calls counted apart)."""
    table: dict[str, dict[str, Any]] = {}
    for row in rows:
        cell = table.setdefault(row.model, {}).setdefault(row.item.kind, {
            "answers": 0, "failed": 0, "seconds": [], "correct": 0, "facts": 0, "of": 0,
            "bullets_ok": 0, "parses": 0, "defines": 0, "words": []})  # fmt: skip
        if row.error or not row.score:
            cell["failed"] += 1
            continue
        cell["answers"] += 1
        cell["seconds"].append(row.seconds)
        for key in ("correct", "bullets_ok", "parses", "defines"):
            cell[key] += int(bool(row.score.get(key)))
        cell["facts"] += row.score.get("facts", 0)
        cell["of"] += row.score.get("of", 0)
        if "words" in row.score:
            cell["words"].append(row.score["words"])
    return table


def format_results(table: dict[str, dict[str, Any]], header: str) -> str:
    lines = [header]
    for kind in KINDS:
        lines.append(f"\n{kind}")
        for model, kinds in table.items():
            cell = kinds.get(kind)
            if not cell:
                continue
            n = cell["answers"]
            p50 = f"p50 {median(cell['seconds']):.1f} s" if cell["seconds"] else "p50 -"
            if kind == "math":
                what = f"correct {cell['correct']}/{n} ({cell['correct'] / max(n, 1):.0%})"
            elif kind == "summarizing":
                what = (f"facts kept {cell['facts']}/{cell['of']}, exact bullet count "
                        f"{cell['bullets_ok']}/{n}")  # fmt: skip
            elif kind == "coding":
                what = f"parses {cell['parses']}/{n}, defines the function {cell['defines']}/{n}"
            else:
                words = median(cell["words"]) if cell["words"] else 0
                what = f"answered {n} (median {words:.0f} words; quality: the owner's picks)"
            failed = f", {cell['failed']} failed" if cell["failed"] else ""
            lines.append(f"  {model:18} {what}{failed}  {p50}")
    return "\n".join(lines)


def save(rows: Sequence[Row], folder: Path) -> Path:
    """Every answer, for reading (``data/`` is local and never committed)."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"run-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps({"model": row.model, "kind": row.item.kind, "id": row.item.id,
                                     "seconds": round(row.seconds, 2), "served_by": row.served_by,
                                     "error": row.error, "score": row.score,
                                     "text": row.text}) + "\n")  # fmt: skip
    return path
