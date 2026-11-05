"""``model.compose_brief``: a research brief written from the evidence ``research.discover``
found, compared with the project's own constraints and decisions, ending in one measurable next
experiment (W10, documents/research-briefs.md). A step of ``research.brief`` only.

Why a model (plan section 35): weighing findings against each other and against a project, in
plain words, is generation. What keeps it honest is deterministic, in ``parse`` and the check
``brief_is_grounded``:

- every sentence of the answer and every finding cites the papers it rests on (``[n]``), and
  each is checked against those papers' own passages (``core/evidence.supports``: its numbers in
  the passage, most of its words the passage's, no "not" the passage lacks). A finding the
  passage does not support is dropped and counted; when more than half are, the model is sent
  back once with the reasons, and a brief whose answer rests on nothing is refused;
- a disagreement cites at least two different papers, each sharing words with it;
- a comparison with the project cites the project's own items (``(C1)``, ``(D2)``); with no item
  that bears on the topic, the section says so by rule, and no comparison is invented;
- the experiment states a hypothesis, the change, what is measured, and acceptance criteria with
  a number or a comparison, so its result can decide something;
- vesper's own inference is a section of its own, never mixed with what the sources say.

The sources (dates, versions, venue, what was examined, the day they were read) and the coverage
(what was searched, what did not answer, what was merged, stale or off the topic) are appended
by rule from the evidence itself, never from the model's words.
"""

import re
from collections.abc import Mapping
from typing import Any

from vesper.capabilities.models.markdown import spaced, unfence
from vesper.core.evidence import plain

PROMPT_VERSION = "brief-1"
HEADINGS = (
    "## Answer",
    "## Findings",
    "## Disagreements",
    "## Uncertainty and limits",
    "## Compared with your project",
    "## Vesper's inference",
    "## Next experiment",
)
FIELDS = ("Hypothesis", "Change", "Measure", "Acceptance criteria")
NONE_FOUND = "None found in the papers examined."
NO_PROJECT = "No project items to compare with."
_CITE = re.compile(r"\[(\d{1,2}(?:\s*,\s*\d{1,2})*)\]")
_LABEL = re.compile(r"\(([CD]\d{1,2})\)")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"“(\[])")
_MEASURABLE = re.compile(
    r"\d|[<>≥≤]|\b(?:at\s+least|at\s+most|no\s+more\s+than|no\s+less\s+than|"
    r"within|better\s+than|lower\s+than|higher\s+than)\b",
    re.I,
)

_INSTRUCTIONS = f"""You write research briefs for an engineer deciding what to try next.

You are given a topic, numbered papers (each with its date, kind and abstract; only the
abstracts were read), and, possibly, items kept for the engineer's own project, labelled C1, C2
(constraints) and D1, D2 (decisions). Write Markdown, exactly:

# Research brief: <the topic>
## Answer
(two to four sentences answering what the evidence says about the topic; each ends with the
papers it rests on, like [1] or [2, 3])
## Findings
- (one finding per bullet, as the cited abstract states it, with its numbers exactly) [n]
## Disagreements
- (where papers disagree or report different results, citing each side) [n] [m]
## Uncertainty and limits
- (what the evidence does not settle: small or synthetic evaluations, only abstracts read,
  missing comparisons, old or few papers)
## Compared with your project
- (how a finding bears on one project item, citing both) [n] (C1)
## Vesper's inference
- (your own reasoning beyond the sources, said as inference)
## Next experiment
- Hypothesis: (what you expect, and why, citing the papers)
- Change: (the one change to try in the project)
- Measure: (the metric and how it is measured)
- Acceptance criteria: (a number or a comparison that decides it, e.g. "p95 latency at most 80
  ms with accuracy within 0.5 points")
- Assumptions: (what must hold for the result to mean something)

Rules:
- Use only what the abstracts say for the Answer, Findings and Disagreements; never a number or
  a claim they do not state. Cite with the papers' numbers in square brackets.
- If papers do not disagree, write the single bullet "- {NONE_FOUND}".
- If no project items are given, write the single bullet "- {NO_PROJECT}" under Compared with
  your project.
- Publication counts and citation counts are not evidence of quality; do not use them.
- No preamble, no closing remarks, no code fences."""


def _numbers(group: str) -> list[int]:
    return [int(n) for n in re.findall(r"\d{1,2}", group)]


def _cited(text: str) -> list[int]:
    return [n for group in _CITE.findall(text) for n in _numbers(group)]


def _sections(markdown: str) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    current = None
    for line in markdown.splitlines():
        heading = line.strip()
        if heading.startswith("## "):
            current = next((h for h in HEADINGS if heading.lower().startswith(h.lower())), heading)
            found.setdefault(current, [])
        elif current is not None and line.strip():
            found[current].append(line.rstrip())
    return found


def _bullets(lines: list[str]) -> list[str]:
    items: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith(("- ", "* ")):
            items.append(stripped[2:].strip())
        elif items:
            items[-1] += " " + stripped
    return items


def _passages(evidence: list[Mapping[str, Any]], numbers: list[int]) -> str:
    by = {int(e["n"]): e for e in evidence}
    return " ".join(f"{by[n]['title']}. {by[n]['passage']}" for n in numbers if n in by)


def check_claim(text: str, evidence: list[Mapping[str, Any]]) -> str:
    """Why ``text`` is not held by the papers it cites; "" when it is."""
    from vesper.core.evidence import supports

    numbers = _cited(text)
    if not numbers:
        return "cites no paper"
    missing = [n for n in numbers if not 1 <= n <= len(evidence)]
    if missing:
        return f"cites [{missing[0]}], which was not given"
    held, why = supports(text, _passages(evidence, numbers))
    return "" if held else why


def _evidence_of(params: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    value = params.get("evidence") or []
    return [e for e in value if isinstance(e, Mapping)]


class ComposeBrief:
    max_tokens = 1600

    def messages(self, params: Mapping[str, Any]) -> list[dict[str, str]]:
        evidence = _evidence_of(params)
        context = params.get("context") or {}
        papers = "\n\n".join(
            f"[{e['n']}] {e['title']} ({e['authors']}; {e['published'] or 'undated'}; "
            f"{e['kind']}{': ' + e['venue'] if e.get('venue') else ''})\n"
            f"Abstract: {e['passage']}"
            for e in evidence
        )
        items = context.get("items") or []
        project = (
            "\n".join(f"({i['label']}) {i['kind']}: {i['text']}" for i in items)
            if items
            else "(none)"
        )
        user = (
            f"Topic: {params.get('topic', '')}\n\nPapers:\n\n{papers}\n\n"
            f"Project items ({context.get('project') or 'no project'}):\n{project}"
        )
        return [{"role": "system", "content": _INSTRUCTIONS}, {"role": "user", "content": user}]

    def parse(self, text: str, params: Mapping[str, Any]) -> dict[str, Any]:
        evidence = _evidence_of(params)
        context = params.get("context") or {}
        brief = unfence(text)
        if not brief.startswith("# "):
            raise ValueError("the brief must start with the '# Research brief: ...' title line")
        sections = _sections(brief)
        missing = [h for h in HEADINGS if h not in sections]
        if missing:
            raise ValueError(f"the brief lacks these headings: {', '.join(missing)}")
        # the answer: every sentence held by what it cites
        answer = " ".join(" ".join(sections["## Answer"]).split())
        sentences = [s for s in _SENTENCE.split(answer) if s.strip()]
        held_answer = [s for s in sentences if not check_claim(s, evidence)]
        unheld = [(s, check_claim(s, evidence)) for s in sentences if check_claim(s, evidence)]
        if not held_answer:
            raise ValueError(
                "no sentence of the Answer is held by the abstracts it cites: "
                + "; ".join(f"{s[:50]!r} {why}" for s, why in unheld[:3])
            )
        # findings: kept only where the cited abstracts support them
        findings = _bullets(sections["## Findings"])
        held = [f for f in findings if not check_claim(f, evidence)]
        dropped = [(f, check_claim(f, evidence)) for f in findings if check_claim(f, evidence)]
        if not held or len(dropped) > len(findings) / 2:
            raise ValueError(
                "these findings are not in the abstracts they cite: "
                + "; ".join(f"{f[:50]!r} ({why})" for f, why in dropped[:4])
            )
        disagreements = [
            d for d in _bullets(sections["## Disagreements"]) if _disagreement_holds(d, evidence)
        ]
        comparison = self._comparison(sections["## Compared with your project"], context, evidence)
        experiment = _bullets(sections["## Next experiment"])
        fields = {
            f: next(
                (
                    plain(e).split(":", 1)[1].strip()
                    for e in experiment
                    if plain(e).lower().startswith(f.lower() + ":")
                ),
                "",
            )
            for f in FIELDS
        }
        empty = [f for f, v in fields.items() if not v]
        if empty:
            raise ValueError(f"the next experiment lacks: {', '.join(empty)}")
        if not _MEASURABLE.search(fields["Acceptance criteria"]):
            raise ValueError(
                "the acceptance criteria must say a number or a comparison that "
                "decides the experiment"
            )
        title = brief.splitlines()[0][2:].strip()
        body = [f"# {title}", "## Answer", " ".join(held_answer), "## Findings"]
        body += [f"- {f}" for f in held]
        body += ["## Disagreements"] + ([f"- {d}" for d in disagreements] or [f"- {NONE_FOUND}"])
        body += ["## Uncertainty and limits"]
        body += [f"- {u}" for u in _bullets(sections["## Uncertainty and limits"])]
        body += _coverage_bullets(params, len(dropped) + len(unheld))
        body += ["## Compared with your project"] + comparison
        body += ["## Vesper's inference (not stated by the sources)"]
        body += [f"- {i}" for i in _bullets(sections["## Vesper's inference"])] or ["- None."]
        body += ["## Next experiment"] + [f"- {e}" for e in experiment]
        body += _sources(evidence, params)
        markdown = spaced("\n".join(body)) + "\n"
        return {
            "markdown": markdown,
            "summary": " ".join(held_answer),
            "title": title,
            "dropped": len(dropped) + len(unheld),
            "findings": len(held),
            "sources": [
                {
                    "title": f"[{e['n']}] {e['title']}",
                    "url": e["url"],
                    "detail": f"{e['authors']} ({e['published'] or 'undated'})",
                }
                for e in evidence
            ],
        }

    def _comparison(
        self, lines: list[str], context: Mapping[str, Any], evidence: list[Mapping[str, Any]]
    ) -> list[str]:
        items = context.get("items") or []
        if not items:
            return [f"- {context.get('said') or NO_PROJECT}"]
        labels = {i["label"] for i in items}
        kept = []
        for bullet in _bullets(lines):
            cited = set(_LABEL.findall(bullet))
            if cited and cited <= labels and all(1 <= n <= len(evidence) for n in _cited(bullet)):
                kept.append(f"- {bullet}")
        return kept or [
            f"- None of the papers examined bears on the {context.get('project')} "
            "project's items as given."
        ]


def _disagreement_holds(text: str, evidence: list[Mapping[str, Any]]) -> bool:
    from vesper.core.evidence import content

    numbers = sorted(set(_cited(text)))
    if len(numbers) < 2 or any(not 1 <= n <= len(evidence) for n in numbers):
        return False
    words = content(text)
    return all(len(words & content(_passages(evidence, [n]))) >= 2 for n in numbers)


def _coverage_bullets(params: Mapping[str, Any], dropped: int) -> list[str]:
    coverage = params.get("coverage") or {}
    lines = [f"- Examined: {coverage.get('examined', 'each paper’s abstract only')}."]
    for searched in coverage.get("searched") or []:
        if searched.get("status") == "unavailable":
            lines.append(
                f"- {searched['source']} did not answer ({searched['detail']}), so its "
                "papers are missing from this brief."
            )
    if coverage.get("duplicates_merged"):
        lines.append(
            f"- {coverage['duplicates_merged']} duplicate record(s) of the same papers were merged."
        )
    if coverage.get("listed_count"):
        lines.append(
            f"- {coverage['listed_count']} paper(s) found were not used (stale, undated, "
            "without an abstract, or beyond the most on-topic six); see Coverage."
        )
    if dropped:
        lines.append(
            f"- {dropped} claim(s) the model wrote were dropped: their cited abstracts do "
            "not state them."
        )
    return lines


def _sources(evidence: list[Mapping[str, Any]], params: Mapping[str, Any]) -> list[str]:
    coverage = params.get("coverage") or {}
    lines = ["## Sources"]
    for e in evidence:
        version = f", {e['version']}" if e.get("version") else ""
        updated = (
            f", updated {e['updated']}"
            if e.get("updated") and e["updated"] != e.get("published")
            else ""
        )
        kind = e["kind"] + (f" ({e['venue']})" if e.get("venue") else "")
        lines.append(
            f"- [{e['n']}] {e['title']}. {e['authors']}. Published "
            f"{e['published'] or 'undated'}{updated}{version}; {kind}. Examined: the "
            f"{e['examined']}; read {e['retrieved']}. {e['url']}"
        )
    lines.append("## Coverage")
    for searched in coverage.get("searched") or []:
        lines.append(f"- {searched['source']}: {searched['status']} ({searched['detail']})")
    window = coverage.get("window_days") or 0
    lines.append(
        f"- Window: {'published in the last ' + str(window) + ' days' if window else 'any date'}"
        f"; {coverage.get('off_topic', 0)} record(s) off the topic left out; "
        f"{coverage.get('duplicates_merged', 0)} duplicate(s) merged."
    )
    for item in coverage.get("listed_not_used") or []:
        lines.append(
            f"- Not used: {item['title']} ({item.get('published') or 'undated'}): "
            f"{item['why']}. {item['url']}"
        )
    context = params.get("context") or {}
    if context.get("withheld"):
        lines.append(
            f"- {context['withheld']} private project item(s) were withheld from the "
            "model and the brief."
        )
    return lines


compose_brief = ComposeBrief()


def egress(**_: object) -> list[tuple[str, str]]:
    """What leaves: the papers' public abstracts and the project items rated NORMAL."""
    from vesper.core.model_registry import remote_hosts

    return [
        (
            "the found papers' abstracts and the project's constraints and decisions the gate "
            "rated NORMAL (private ones are withheld)",
            ", ".join(remote_hosts()),
        )
    ]


def grounding_problems(markdown: str, evidence: list[Mapping[str, Any]]) -> list[str]:
    """For the check: what in a finished brief is not held by its cited papers."""
    problems = []
    sections = _sections(markdown)
    for heading in ("## Answer", "## Findings"):
        if heading not in sections:
            problems.append(f"no {heading[3:]} section")
            continue
        claims = (
            _bullets(sections[heading])
            if heading == "## Findings"
            else [s for s in _SENTENCE.split(" ".join(" ".join(sections[heading]).split())) if s]
        )
        for claim in claims:
            why = check_claim(claim, evidence)
            if why:
                problems.append(f"{heading[3:]}: {claim[:50]!r} {why}")
    for number in {n for n in _cited(markdown)}:
        if not 1 <= number <= len(evidence):
            problems.append(f"[{number}] is not one of the {len(evidence)} papers")
    experiment = " ".join(sections.get("## Next experiment", []))
    for name in FIELDS:
        if f"{name.lower()}:" not in experiment.lower():
            problems.append(f"the next experiment has no {name}")
    return problems
