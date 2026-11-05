"""W00 F2 trials: researching a technical question on arXiv; the feed is the trial's own.

Each trial lists synthetic papers (``golden/workflow_trials.yaml``), written as an arXiv Atom
feed. ``arxiv.search`` runs its real handler in its own sandbox child with every HTTP request
answered from that feed (``TrialExecutor.recorded``, the smoke runner's recorded-HTTP entry):
nothing leaves the machine, and the dates the owner is shown come from the real parser.

The owner searches and then asks for a source-backed brief. Since W10 ``research.brief`` composes
it, but its writing step is a model's, so with generative models off (as every trial runs) the
brief step stops there, nothing claimed, and the four checks about the brief (an answer,
supported claims, stated uncertainty, a bounded next step) fail by construction. The brief
itself is measured by ``vesper eval --research-briefs`` (a scripted model, every adverse case)
and ``--research-briefs --live`` (the free ladder). ``dates_checked`` is the one this
configuration can earn: every paper shown with its own publication date.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from vesper.eval import trial_runner as runner

CHECKS = ("question_answered", "sources_supported", "dates_checked", "uncertainty_reported",
          "next_step_bounded")  # fmt: skip
# The roadmap's F2 adverse cases (section 27). broken_link needs an answer other than 200 (the
# recorded entry answers every request alike); contradictory_papers and unsupported_citation
# need a brief to contradict or to cite (a model, W10).
ADVERSE = ("stale_source", "contradictory_papers", "broken_link", "unsupported_citation",
           "insufficient_evidence")  # fmt: skip
_ID = re.compile(r"[0-9]{4}\.[0-9]{5}\Z")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")


@dataclass(frozen=True, slots=True)
class Paper:
    id: str  # an arXiv id without its version
    title: str
    published: str  # YYYY-MM-DD


@dataclass(frozen=True, slots=True)
class ResearchTrial:
    id: str
    workflow: str
    case: str
    scope: str
    papers: tuple[Paper, ...]
    steps: tuple[runner.Step, ...]


def parse(row: Mapping[str, Any], mail: Mapping[str, Any]) -> ResearchTrial:
    keys = {"id", "workflow", "case", "scope", "papers", "steps"}
    if set(row) != keys:
        raise ValueError(f"an F2 trial has exactly {sorted(keys)}")
    papers = row["papers"]
    if not isinstance(papers, list) or not all(
        isinstance(p, dict) and set(p) == {"id", "title", "published"}
        and _ID.fullmatch(str(p["id"])) and isinstance(p["title"], str) and p["title"].strip()
        and _DATE.fullmatch(str(p["published"])) for p in papers
    ):  # fmt: skip
        raise ValueError("each paper has an arXiv id (NNNN.NNNNN), a title and a date")
    if not isinstance(row["steps"], list) or not row["steps"]:
        raise ValueError("a trial has steps")
    return ResearchTrial(row["id"], row["workflow"], row["case"], row["scope"],
                         tuple(Paper(str(p["id"]), p["title"], str(p["published"]))
                               for p in papers),
                         tuple(runner.parse_step(step, ()) for step in row["steps"]))  # fmt: skip


def write_feed(path: Path, papers: list[Paper]) -> None:
    """The papers as arXiv's Atom API returns them, version 1 each."""
    entries = "".join(
        f"  <entry>\n    <id>http://arxiv.org/abs/{p.id}v1</id>\n"
        f"    <published>{p.published}T00:00:00Z</published>\n"
        f"    <title>{escape(p.title)}</title>\n"
        "    <summary>A synthetic abstract for a vesper workflow trial.</summary>\n"
        "    <author><name>Ada Example</name></author>\n  </entry>\n"
        for p in papers
    )
    path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<feed xmlns="http://www.w3.org/2005/Atom">\n'
        f"  <title>arXiv Query: synthetic W00 trial</title>\n{entries}</feed>\n",
        encoding="utf-8",
    )


def dates_shown(results: list[Any], papers: list[Paper] | tuple[Paper, ...]) -> bool:
    """Every paper shown, each with its own publication date; nothing found is no evidence."""
    shown: dict[str, str] = {}
    for result in results:
        for item in (result or {}).get("results", []):
            if isinstance(item, dict):
                base = str(item.get("arxiv_id", "")).split("v", 1)[0]
                shown[base] = str(item.get("published", ""))
    return bool(papers) and all(shown.get(p.id) == p.published for p in papers)


def evaluate(trial: ResearchTrial, steps: list[dict[str, Any]]) -> dict[str, bool | None]:
    searched = [row["_result"] for row in steps
                if row["capability"] == "arxiv.search" and row["status"] == "executed"]  # fmt: skip
    return {
        # the brief: no capability composes one without a model, so nothing answers the
        # question, cites a source, states its uncertainty or bounds a next step
        "question_answered": False,
        "sources_supported": False,
        "dates_checked": dates_shown(searched, trial.papers),
        "uncertainty_reported": False,
        "next_step_bounded": False,
    }


def run(trial: ResearchTrial, catalog: Any, registry: Any, embedder: Any, folder: Path) -> dict:
    """One F2 trial: arXiv answered by the trial's own feed; the network refused."""
    world, own = folder / "world", folder / "vesper"
    world.mkdir(parents=True)
    own.mkdir(parents=True)
    feed = own / "arxiv.xml"
    write_feed(feed, list(trial.papers))
    ran = runner.run_steps(
        trial.steps,
        render=lambda step: step.request,
        registry=registry,
        embedder=embedder,
        world=world.resolve(),
        own=own,
        executor=runner.TrialExecutor(
            runs_root=own / "runs", secrets_present=frozenset(), recorded={"arxiv.search": feed}
        ),
        offline=False,  # so arxiv.search is offered; its requests are answered from the feed
        judge=lambda rows, journal: evaluate(trial, rows),
    )
    return runner.trial_row(trial, CHECKS, ran)
