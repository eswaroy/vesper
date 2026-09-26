"""``model.teach_paper``: study notes that teach a paper, every claim tied to a section.

A step of ``notes.compose`` only (``step_only``). The paper comes from ``paper.fetch`` (a
public arXiv paper or PDF address, split into titled sections). Why a model (plan section
35): explaining a paper's findings, techniques and limitations in plain words is generation.
What keeps it honest is deterministic: every bullet under the findings, techniques and
limitations must cite a section by its title (``[§ Title]``), and the check
``notes_cite_the_paper`` refuses a citation of a section the paper does not have (repairable).
It does not prove a claim is *in* that section: that is Phase 5's groundedness model (NLI).

What leaves is an **extract**, not the whole paper: each section's opening, sized so the
prompt and the notes fit the smallest rung (Groq's free tier refuses more than 8,000 tokens a
minute, measured on project.scaffold_docs), and without any line the egress gate rates above
NORMAL (author emails and phone numbers are on most first pages). The notes say how much of the
paper they were written from.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PROMPT_VERSION = "teach-1"
MAX_EXTRACT_CHARS = 19_000  # ~5,000 tokens: with 2,200 out, under the 8,000 a minute of rung 2
MIN_SECTION_CHARS = 350
REQUIRED = ("## In short", "## Key findings", "## Techniques", "## Limitations", "## Glossary")
CITED = ("## Key findings", "## Techniques", "## Limitations")
NOT_STATED = "Not stated in the text shown."

_INSTRUCTIONS = f"""You teach research papers to a reader who wants to understand them.

You are given an extract of one paper: its title and, for each section, the section's
title after "§" and the opening of its text. Write study notes in Markdown, exactly:

# Study notes: <the paper's title>
## In short
(three to five plain sentences: the problem, the idea, the result)
## Key findings
- (one finding per bullet) [§ Section title]
## Techniques
- (one method or technique per bullet, explained simply) [§ Section title]
## Limitations
- (one limitation per bullet) [§ Section title]
## Glossary
- **term**: a plain definition

Rules:
- Every bullet under Key findings, Techniques and Limitations ends with one or more citations
  [§ Section title], using section titles exactly as the extract gives them after "§".
- Use only what the extract says. If it states no limitations, write the single bullet
  "- {NOT_STATED}". Never invent numbers, results or sections.
- No preamble, no closing remarks, no code fences."""

_HEADING = re.compile(r"^(#{2,6})\s+(.+?)\s*$")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_CITATION = re.compile(r"\[§\s*([^\]]+?)\s*\]")
_SECTION_NUMBER = re.compile(r"([0-9]+(?:\.[0-9]+)*)\.?(?=\s|$)")
_SEVERAL = re.compile(r"\s*[;,]\s*§\s*")  # [§ Method; § Results]: two sections in one
_NUMBERING = re.compile(r"^(?:[0-9]+(?:\.[0-9]+)*\.?|[IVXLC]+\.|[A-Z]\.)\s+")


@dataclass(frozen=True, slots=True)
class Section:
    title: str
    text: str


def read_paper(markdown: str) -> tuple[str, list[Section]]:
    """The title and the sections of a ``paper.fetch`` Markdown file."""
    lines = markdown.splitlines()
    title = lines[0][2:].strip() if lines and lines[0].startswith("# ") else "Untitled paper"
    sections: list[Section] = []
    current: str | None = None
    body: list[str] = []
    for line in lines[1:]:
        heading = _HEADING.match(line)
        if heading:
            if current is not None:
                sections.append(Section(current, "\n".join(body).strip()))
            current, body = heading.group(2), []
        elif current is not None:
            body.append(line)
    if current is not None:
        sections.append(Section(current, "\n".join(body).strip()))
    return title, sections


def extract(markdown: str, gate: Any = None) -> tuple[str, dict[str, int]]:
    """The paper, cut to fit the budget: each section's opening sentences, in order.

    Each section gets a share of the budget in proportion to its length, never less than
    ``MIN_SECTION_CHARS``; whole sentences only. A line the egress gate rates above NORMAL
    is left out and counted. Returns the text and what was kept and left.
    """
    from vesper.core.enums import Sensitivity

    if gate is None:
        from vesper.safety.redaction import Redactor
        from vesper.safety.sensitivity import EgressGate

        gate = EgressGate(Redactor())
    title, sections = read_paper(markdown)
    withheld = 0
    cleaned: list[Section] = []
    for section in sections:
        kept_lines = []
        for line in section.text.splitlines():
            if line.strip() and gate.classify(line).level is not Sensitivity.NORMAL:
                withheld += 1
                continue
            kept_lines.append(line)
        cleaned.append(Section(section.title, " ".join(" ".join(kept_lines).split())))
    total = sum(len(s.text) for s in cleaned) or 1
    budget = MAX_EXTRACT_CHARS - len(title) - 40 * len(cleaned) - 200
    shares = [max(MIN_SECTION_CHARS, budget * len(s.text) // total) for s in cleaned]
    scale = min(1.0, budget / max(1, sum(shares)))
    parts = [f"Paper: {title}"]
    shown = 0
    for section, share in zip(cleaned, shares, strict=True):
        room = int(share * scale)
        opening = ""
        for sentence in _SENTENCE_END.split(section.text):
            if len(opening) + len(sentence) + 1 > room:
                break
            opening = f"{opening} {sentence}".strip()
        if not opening and section.text:
            opening = section.text[:room].rsplit(" ", 1)[0]
        left = len(section.text) - len(opening)
        parts.append(f"§ {section.title}\n{opening}" + (" [...]" if left > 0 else ""))
        shown += len(opening)
    if withheld:
        parts.append(f"({withheld} line(s) with contact details or identifiers left out)")
    return "\n\n".join(parts), {
        "shown": shown,
        "total": sum(len(s.text) for s in cleaned),
        "withheld_lines": withheld,
        "sections": len(cleaned),
    }


class TeachPaper:
    max_tokens = 2200

    def messages(self, params: Mapping[str, Any]) -> list[dict[str, str]]:
        text, _ = extract(Path(str(params["paper"])).read_text(encoding="utf-8"))
        return [
            {"role": "system", "content": _INSTRUCTIONS},
            {"role": "user", "content": text},
        ]

    def parse(self, text: str, params: Mapping[str, Any]) -> dict[str, Any]:
        notes = text.strip()
        fence = re.fullmatch(r"```(?:markdown|md)?\s*\n(.*?)\n```", notes, re.DOTALL)
        if fence:
            notes = fence.group(1).strip()
        if not notes.startswith("# "):
            raise ValueError("the notes must start with the '# Study notes: ...' title line")
        missing = [h for h in REQUIRED if not re.search(rf"^{re.escape(h)}\s*$", notes, re.M)]
        if missing:
            raise ValueError(f"the notes lack these headings: {', '.join(missing)}")
        _, stats = extract(Path(str(params["paper"])).read_text(encoding="utf-8"))
        share = round(100 * stats["shown"] / max(1, stats["total"]))
        footer = (
            f"\n\n---\n\nWritten by a model from an extract of the paper ({share}% of its "
            f"text, {stats['sections']} sections). Every claim above names the section it came "
            "from; check the claims that matter against the paper itself.\n"
        )
        notes = _spaced(notes)
        in_short = re.search(r"^## In short\s*$(.*?)(?=^## )", notes, re.M | re.S)
        summary = " ".join((in_short.group(1) if in_short else "").split())
        if not summary:
            raise ValueError("the 'In short' section is empty")
        return {"markdown": notes + footer, "summary": summary}


def _spaced(notes: str) -> str:
    """A blank line around each heading and before a list that follows prose.

    pandoc reads a heading or a list with no blank line before it as part of the paragraph
    above, and models often write them that way (found by docx_matches_its_markdown).
    """
    out: list[str] = []
    for line in notes.splitlines():
        is_heading = line.startswith("#")
        is_item = line.lstrip().startswith(("- ", "* "))
        previous = out[-1] if out else ""
        after_heading = previous.startswith("#")
        prose_before = previous.strip() and not previous.lstrip().startswith(("- ", "* "))
        if (
            out
            and line.strip()
            and previous.strip()
            and (is_heading or after_heading or (is_item and prose_before))
        ):
            out.append("")
        out.append(line)
    return "\n".join(out)


teach_paper = TeachPaper()


def egress(**_: object) -> list[tuple[str, str]]:
    """What leaves: an extract of the fetched public paper, to the ladder's hosts."""
    from urllib.parse import urlparse

    from vesper.core.model_registry import ladder

    hosts = sorted({urlparse(config.base_url).hostname or config.name for config in ladder()})
    return [
        (
            f"an extract of the fetched paper (each section's opening, at most "
            f"{MAX_EXTRACT_CHARS:,} characters; lines with contact details left out)",
            ", ".join(hosts),
        )
    ]


def normalise(title: str) -> str:
    """A section title as a citation may write it: case, numbering and spacing ignored."""
    return " ".join(_NUMBERING.sub("", title.strip()).lower().rstrip(".:").split())


def citation_problems(notes: str, section_titles: list[str]) -> list[str]:
    """Bullets without a citation, and citations of sections the paper does not have."""
    known = {normalise(t) for t in section_titles}
    # "§ 4.1" for "4.1. ImageNet Classification": a section's own number is an exact
    # reference (measured 2026-09-27: it cost a repair on 2 of 5 live papers).
    numbers = {m.group(1) for t in section_titles if (m := _SECTION_NUMBER.match(t.strip()))}
    problems: list[str] = []
    heading = ""
    cited = 0
    for line in notes.splitlines():
        if line.startswith("## "):
            heading = line.strip()
            continue
        if heading not in CITED or not line.lstrip().startswith(("- ", "* ")):
            continue
        item = line.strip()[2:].strip()
        if item == NOT_STATED:
            continue
        titles = [t for group in _CITATION.findall(item) for t in _SEVERAL.split(group) if t]
        if not titles:
            problems.append(f"a bullet under {heading[3:]} cites no section: {item[:60]!r}")
            continue
        for title in titles:
            number = _SECTION_NUMBER.fullmatch(title.strip())
            if normalise(title) in known or (number and number.group(1) in numbers):
                cited += 1
            else:
                problems.append(f"'§ {title}' is not a section of the paper")
    if not cited:
        problems.append("no claim cites a section of the paper")
    return list(dict.fromkeys(problems))  # each problem once, in order
