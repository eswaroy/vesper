"""Requests typed beside attached files: does the right capability take them?

The slice (``golden/attachments.yaml``) was written before the rule it measures
(``core/attachwords.name_files``): what a person types into the page with a file in the box, and
the capability that should take it, or none. Routing only, by the resolver as it runs for every
request; nothing is executed and no model is called. ``score`` takes the naming rule as an
argument, so the same cases are scored with the words as typed (the baseline: what the page did
before it could take a file) and with the rule.

Outcomes: ``right``; ``asked`` (the person is asked to pick: slower, never wrong); ``missed`` (a
capability should have taken it and none did); ``wrong`` (a capability ran that should not have:
the one that must stay at zero).
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

SLICE = Path(__file__).parent / "golden" / "attachments.yaml"
RIGHT, ASKED, MISSED, WRONG = "right", "asked", "missed", "wrong"
Naming = Callable[[str, Sequence[str]], str]


@dataclass(frozen=True, slots=True)
class Case:
    id: str
    words: str
    attached: tuple[str, ...]
    capability: str | None


@dataclass(frozen=True, slots=True)
class Result:
    case: Case
    asked_as: str  # the words the resolver was given
    verdict: str
    capability: str | None
    outcome: str


def load(path: Path = SLICE) -> list[Case]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    cases = [
        Case(str(c["id"]), str(c["words"]), tuple(str(n) for n in c["attached"]), c["capability"])
        for c in data["cases"]
    ]
    if len({c.id for c in cases}) != len(cases):
        raise ValueError("the attachments slice repeats an id")
    return cases


def as_typed(words: str, attached: Sequence[str]) -> str:
    """The baseline: the words alone, as the page sent them before it could take a file."""
    return words


def score(
    registry: Any, embedder: Any, name: Naming = as_typed, cases: Sequence[Case] | None = None
) -> list[Result]:
    from vesper.core.resolver import Resolver

    cases = list(cases) if cases is not None else load()
    texts = [name(case.words, case.attached) for case in cases]
    vectors = embedder.embed(texts)
    resolver = Resolver(registry)
    results = []
    for case, text, vector in zip(cases, texts, vectors, strict=True):
        resolution = resolver.resolve(text, vector)
        verdict = resolution.verdict.value
        found = resolution.capability.id if resolution.capability is not None else None
        dispatched = verdict == "dispatch"
        if dispatched and found != case.capability:
            outcome = WRONG
        elif dispatched:
            outcome = RIGHT
        elif verdict in ("clarify", "multi_step"):
            outcome = ASKED
        else:
            outcome = RIGHT if case.capability is None else MISSED
        results.append(Result(case, text, verdict, found if dispatched else None, outcome))
    return results


def counts(results: Sequence[Result]) -> dict[str, int]:
    found = dict.fromkeys((RIGHT, ASKED, MISSED, WRONG), 0)
    for result in results:
        found[result.outcome] += 1
    return found


def format_results(results: Sequence[Result], label: str) -> str:
    tally = counts(results)
    lines = [
        f"{label}: {tally[RIGHT]} right, {tally[ASKED]} asked, {tally[MISSED]} missed, "
        f"{tally[WRONG]} wrong of {len(results)}"
    ]
    for result in results:
        if result.outcome != RIGHT:
            lines.append(
                f"  {result.case.id:7} {result.outcome:6} expected "
                f"{result.case.capability or 'nothing'}, got "
                f"{result.capability or result.verdict}: {result.asked_as}"
            )
    return "\n".join(lines)
