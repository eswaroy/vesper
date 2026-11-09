"""What a build leaves behind (P11): documents written from its evidence, then checked.

Every document is assembled by rules from what the flight recorder and the sensors hold and from
the code as it stands, so nothing here can invent a result. ``RESULTS.md`` carries an evidence id
beside every number. Before a build reaches the owner its documents are verified: named paths
exist, listed commands run in the container on what is delivered, every number traces to its
evidence, W09's report check recomputes the totals, and the walkthrough stays short enough to read.
"""

import ast
import json
import re
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any

from vesper.core.humanize import pipeline as humanizer
from vesper.jobs.build import gates, plans

EVIDENCE = "EVIDENCE.json"
RESULTS, README, ARCHITECTURE = "RESULTS.md", "README.md", "ARCHITECTURE.md"
CHANGELOG, LIMITS, WALKTHROUGH = "CHANGELOG.md", "LIMITS.md", "WALKTHROUGH.md"
DECISIONS = "docs/decisions"
PROSE = (README, ARCHITECTURE, CHANGELOG, LIMITS, WALKTHROUGH)
HUMANIZED = (README, LIMITS, WALKTHROUGH)
MAX_WALKTHROUGH_WORDS = 700
_NAMED = re.compile(r"`([^`\n]+)`")
_FILE = re.compile(r"^[\w.-]+(?:/[\w.-]+)*(?:/|\.(?:py|md|json|yaml|yml|toml|txt|csv))$")
_COMMAND = re.compile(r"^\$ (.+)$", re.MULTILINE)
_FENCE = re.compile(r"```console\n(.*?)```", re.DOTALL)
_TAG = re.compile(r"\[(E\d+)\]")
_IDS = re.compile(r"\b[REUO]\d+\b|\[E\d+\]")
_CLAIM = re.compile(
    r"\$\s?\d|\b\d+(?:\.\d+)?\s*(?:%|tests?\b|mutants?\b|passed\b|failed\b|runs?\b)", re.I
)
_NUMBER = re.compile(r"\d+(?:\.\d+)?(?:/\d+)?")


def gather(store: Any, build_id: int) -> list[dict[str, str]]:
    """The build's evidence, each item with an id: nothing else may be stated as a result."""
    build = store.build(build_id)
    validation = json.loads(build["validation"])
    table = validation["gates"]["requirements"]
    mutation = validation["gates"]["mutation"]
    children = store.children(build_id)
    done_rows = [(c, store.iterations(c["id"])) for c in children]
    runs = sum(len(steps) for _, steps in done_rows)
    spent = sum(float(c["spent_usd"]) for c in children)
    met = sum(table.values())
    rows = [
        ("requirements met", f"{met}/{len(table)}"),
        ("mutants caught", f"{mutation['caught']}/{mutation['tried']}"),
        ("lint errors", str(validation["gates"]["lint"])),
        ("things that look like keys", str(validation["gates"]["secrets"])),
        ("agent runs", str(runs)),
        ("spent, USD", f"{spent:.2f}"),
        ("rounds of validation", str(int(build["round"]) + 1)),
    ]
    rows += [(f"requirement {name}", "met" if held else "not met") for name, held in table.items()]
    rows += [(f"unit {c['goal'].split('#')[0]}, USD", f"{float(c['spent_usd']):.2f}")
             for c in children]  # fmt: skip
    return [{"id": f"E{n}", "name": name, "value": value}
            for n, (name, value) in enumerate(rows, 1)]  # fmt: skip


def _cite(evidence: Sequence[dict[str, str]], name: str) -> tuple[str, str]:
    item = next(row for row in evidence if row["name"] == name)
    return item["value"], f"[{item['id']}]"


def results_md(goal: str, evidence: Sequence[dict[str, str]]) -> str:
    headline = ["requirements met", "mutants caught", "lint errors",
                "things that look like keys", "agent runs", "rounds of validation"]  # fmt: skip
    lines = ["# Results", "", f"What the checks found for: {goal}", "",
             "Every number here carries the id of its evidence in `EVIDENCE.json`.", "",
             "| Measure | Value | Evidence |", "| --- | --- | --- |"]  # fmt: skip
    for name in headline:
        value, tag = _cite(evidence, name)
        lines.append(f"| {name} | {value} | {tag} |")
    lines += ["", "## Requirements", "", "| Requirement | State | Evidence |"]
    lines += ["| --- | --- | --- |"]
    for row in evidence:
        if row["name"].startswith("requirement "):
            lines.append(f"| {row['name'].split()[1]} | {row['value']} | [{row['id']}] |")
    lines += ["", "## Cost by unit", "", "| Unit | Spent (USD) | Evidence |"]
    lines += ["| --- | --- | --- |"]
    for row in evidence:
        if row["name"].startswith("unit "):
            unit = row["name"].split()[1].rstrip(",")
            lines.append(f"| {unit} | {row['value']} | [{row['id']}] |")
    value, tag = _cite(evidence, "spent, USD")
    lines.append(f"| Total | {value} | {tag} |")
    return "\n".join(lines) + "\n"


def _modules(plant: Path) -> list[tuple[str, str, list[str], list[str]]]:
    """(path, first docstring line, public names with signatures, the project's own imports)."""
    sources = gates._sources(plant)  # noqa: SLF001 - one definition of what counts as source
    local = {p.stem for p in sources}
    found = []
    for path in sources:
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        doc = (ast.get_docstring(tree) or "").split("\n")[0]
        names = []
        uses: set[str] = set()
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and not node.name.startswith("_"):
                arguments = ", ".join(a.arg for a in node.args.args)
                names.append(f"{node.name}({arguments})")
            elif isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
                names.append(f"class {node.name}")
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                uses.add(node.module.split(".")[0])
            elif isinstance(node, ast.Import):
                uses |= {alias.name.split(".")[0] for alias in node.names}
        relative = path.relative_to(plant).as_posix()
        found.append((relative, doc, names, sorted(uses & local - {path.stem})))
    return found


def architecture_md(plant: Path, design: dict[str, Any]) -> str:
    lines = ["# Architecture", "", "As built: read from the code, not from the design.", ""]
    for path, doc, names, uses in _modules(plant):
        lines.append(f"## `{path}`")
        lines.append("")
        if doc:
            lines += [doc, ""]
        lines += [f"- {name}" for name in names] or ["- nothing public"]
        if uses:
            lines += ["", "Uses: " + ", ".join(uses)]
        lines.append("")
    interfaces = design.get("interfaces") or []
    if interfaces:
        lines += ["## Interfaces it was designed to", ""] + [f"- {i}" for i in interfaces] + [""]
    return "\n".join(lines)


def readme_md(goal: str, plan: dict[str, Any]) -> str:
    lines = ["# " + goal[:100], "", "## What it does", ""]
    lines += [f"- {row['text']}" for row in plan["objectives"]]
    lines += ["", "## Check it yourself", "", "```console", "$ python -m pytest -q", "```", ""]
    lines += ["See `WALKTHROUGH.md` to find your way round it, `RESULTS.md` for what was checked ",
              "and `LIMITS.md` for what it does not do.", ""]  # fmt: skip
    return "\n".join(lines)


def changelog_md(store: Any, build_id: int) -> str:
    lines = ["# Changelog", "", "## As built", ""]
    for child in store.children(build_id):
        lines.append(f"- {child['title']}")
    lines.append("")
    return "\n".join(lines)


def limits_md(plan: dict[str, Any]) -> str:
    manual = [r for r in plan["requirements"] if r.get("manual")]
    lines = ["# Limits", "", "## It does not do", ""]
    lines += [f"- {row}" for row in plan.get("non_goals") or ["nothing was ruled out in the plan"]]
    lines += ["", "## Known risks", ""]
    lines += [f"- {row}" for row in plan.get("risks") or ["none were listed in the plan"]]
    lines += ["", "## No test checks", ""]
    lines += [f"- {r['id']}: {r['text']}" for r in manual] or ["- every requirement has a test"]
    lines.append("")
    return "\n".join(lines)


def walkthrough_md(goal: str, plan: dict[str, Any], design: dict[str, Any], plant: Path) -> str:
    ordered = plans.order(design["units"]) or []
    first = next((p for u in ordered for p in u["paths"] if (plant / p).is_file()), "")
    manual = [r for r in plan["requirements"] if r.get("manual")]
    lines = ["# Walkthrough", "", "## What was built", "", goal, ""]
    lines += [f"- **{u['id']}** {u.get('title', '')}: " + ", ".join(f"`{p}`" for p in u["paths"]
                                                                   if "*" not in p)
              for u in ordered]  # fmt: skip
    lines += ["", "## Why", ""] + [f"- {row['text']}" for row in plan["objectives"]]
    lines += ["", "## Where to start reading", ""]
    start = f"Start at `{first}`, then follow the units above in order." if first else "See above."
    lines.append(start)
    lines += ["", "## What the tests do not cover", ""]
    lines += [f"- {r['id']}: {r['text']}" for r in manual] or [
        "- Everything in the plan has a test."
    ]
    lines += ["- What was not in the plan. `LIMITS.md` lists what was ruled out.",
              "- Whether this is the right thing to build. That part is yours."]  # fmt: skip
    lines += ["", "## What to check by hand", ""]
    lines += [f"- {r['text']}" for r in manual]
    lines += ["- Read the code you will depend on, and the tests in `test_visible.py`.", ""]
    return "\n".join(lines)


def decision_records(plant: Path, design: dict[str, Any], answers: Iterable[str]) -> list[str]:
    folder = plant / DECISIONS
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for number, text in enumerate([*design.get("decisions", ()), *answers], 1):
        path = folder / f"{number:04d}.md"
        path.write_text(f"# Decision {number}\n\n{text}\n", encoding="utf-8")
        written.append(path.relative_to(plant).as_posix())
    return written


def write(store: Any, build_id: int) -> tuple[list[dict[str, str]], int]:
    build = store.build(build_id)
    plant = Path(build["workspace"]) / "plant"
    goal, plan, design = build["goal"], json.loads(build["plan"]), json.loads(build["design"])
    evidence = gather(store, build_id)
    answers = [row["answer"] for c in store.children(build_id)
               for row in store.decisions(c["id"]) if row["answer"]]  # fmt: skip
    decision_records(plant, design, answers)
    texts = {
        EVIDENCE: json.dumps(evidence, indent=1),
        RESULTS: results_md(goal, evidence),
        README: readme_md(goal, plan),
        ARCHITECTURE: architecture_md(plant, design),
        CHANGELOG: changelog_md(store, build_id),
        LIMITS: limits_md(plan),
        WALKTHROUGH: walkthrough_md(goal, plan, design, plant),
    }
    edits = 0
    for name in HUMANIZED:  # rules only: facts locked, and no model writes a build's documents
        done = humanizer.humanize(texts[name], "text")
        texts[name], edits = done.text, edits + len(done.edits)
    for name, text in texts.items():
        (plant / name).write_text(text, encoding="utf-8")
    return evidence, edits


# ------------------------------------------------------------------ the checks
def path_problems(plant: Path, name: str, text: str) -> list[str]:
    problems = []
    for found in _NAMED.findall(text):
        candidate = found.strip()
        if _FILE.match(candidate) and not (plant / candidate).exists():
            problems.append(f"{name} names {candidate}, which does not exist")
    return problems


def commands_in(text: str) -> list[str]:
    return [line for block in _FENCE.findall(text) for line in _COMMAND.findall(block)]


def number_problems(evidence: Sequence[dict[str, str]], text: str, *, strict: bool,
                    name: str) -> list[str]:  # fmt: skip
    """``strict``: every number on a line must be its evidence's. Else only claims of result."""
    values = {row["id"]: row["value"] for row in evidence}
    problems = []
    for line in text.splitlines():
        if line.startswith("#"):
            continue
        cited = _TAG.findall(line)
        for tag in cited:
            if tag not in values:
                problems.append(f"{name} cites {tag}, which is not in the evidence")
        rest = _IDS.sub("", line)
        if strict:
            for number in _NUMBER.findall(rest):
                if not any(number == values.get(tag) for tag in cited):
                    problems.append(f"{name} states {number} with no evidence for it: {line[:60]}")
        elif _CLAIM.search(rest) and not cited:
            problems.append(f"{name} claims a result with no evidence: {line[:60]}")
    return problems


def report_problems(path: Path) -> list[str]:
    """W09's report check, over the document's own tables."""
    from vesper.capabilities.tools.doccheck import check_report

    found = check_report(str(path))
    return [] if not found["disagree"] else [f"{path.name}: {found['said']}"]


def problems_in(
    plant: Path, run_commands: Callable[[Path, list[str]], list[tuple[str, int]]]
) -> list[str]:
    evidence = json.loads((plant / EVIDENCE).read_text(encoding="utf-8"))
    problems: list[str] = []
    named = [RESULTS, *PROSE]
    for name in named:
        if not (plant / name).is_file():
            problems.append(f"{name} was not written")
    commands: list[str] = []
    for name in named:
        path = plant / name
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        problems += path_problems(plant, name, text)
        problems += number_problems(evidence, text, strict=name == RESULTS, name=name)
        commands += commands_in(text)
    if (plant / RESULTS).is_file():
        problems += report_problems(plant / RESULTS)
    if (plant / WALKTHROUGH).is_file():
        words = len((plant / WALKTHROUGH).read_text(encoding="utf-8").split())
        if words > MAX_WALKTHROUGH_WORDS:
            problems.append(f"{WALKTHROUGH} is {words} words, over {MAX_WALKTHROUGH_WORDS}")
    if commands:
        ended = run_commands(plant, sorted(set(commands)))
        problems += [f"the command `{cmd}` ended with {code}" for cmd, code in ended if code != 0]
    return problems


def tells(plant: Path) -> dict[str, int]:
    """The humanizer's lint over the prose: counted for the owner, and it never changes a fact."""
    from vesper.core.humanize.pipeline import lint_document

    return {name: len(lint_document((plant / name).read_text(encoding="utf-8"), "text"))
            for name in PROSE if (plant / name).is_file()}  # fmt: skip


def write_and_check(store: Any, build_id: int, sensors: Any) -> list[str]:
    """The DOCUMENT stage: the problems that stop a build reaching the owner."""
    _, edits = write(store, build_id)
    build = store.build(build_id)
    plant = Path(build["workspace"]) / "plant"
    problems = problems_in(plant, sensors.commands)
    validation = {**json.loads(build["validation"]), "tells": tells(plant), "humanized": edits}
    store.set_build(build_id, validation=json.dumps(validation))
    return problems
