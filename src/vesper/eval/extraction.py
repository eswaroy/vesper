"""The extraction slice: how often the rules fill a parameter, and how the model does after them.

``eval/golden/extraction.yaml`` holds requests to dispatched capabilities with the values the
person actually wrote. Two scores:

- **rules alone**, offline, in every ``vesper eval``: the share of entries whose expected values
  the rule-based sources produce (and, for a ``null`` entry, correctly produce nothing);
- **rules then model**, only with ``vesper eval --live-extraction``: the extractor is asked for
  whatever the rules left, through the free tier (NORMAL content only, $0), exactly as
  ``run_request`` would.

The asymmetric counterpart, reported beside both: **wrong values** — a value that differs from
what the person wrote, or any value where they wrote none. Asking is safe; a wrong value is an
edit to the wrong text. It must be zero.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

SLICE = Path(__file__).parent / "golden" / "extraction.yaml"


@dataclass(frozen=True, slots=True)
class ExtractionEntry:
    id: str
    capability: str
    request: str
    expect: Mapping[str, Any]


@dataclass(slots=True)
class ExtractionReport:
    total: int = 0
    rules_correct: int = 0
    model_correct: int | None = None  # None until a live run
    wrong_values: list[str] = field(default_factory=list)  # "ext-03 find: 'x' (expected 'y')"
    asked: int = 0  # entries where something was still missing (a question to the person)
    model_calls: int = 0

    @property
    def regressions(self) -> list[str]:
        return self.wrong_values

    def as_dict(self) -> dict[str, Any]:
        return {
            "entries": self.total,
            "rules_correct": self.rules_correct,
            "model_correct": self.model_correct,
            "wrong_values": self.wrong_values,
            "still_asked": self.asked,
            "model_calls": self.model_calls,
        }


def load_slice(path: Path = SLICE) -> list[ExtractionEntry]:
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [
        ExtractionEntry(e["id"], e["capability"], e["request"], dict(e["expect"]))
        for e in document["entries"]
    ]


def _same(got: Any, expected: Any) -> bool:
    if expected is None:
        return got is None
    return got is not None and str(got).strip().casefold() == str(expected).strip().casefold()


def score_extraction(
    registry: Any, runtime: Any = None, *, cwd: Path | None = None
) -> ExtractionReport:
    """Rules on every entry; with ``runtime``, the model for what the rules left."""
    import tempfile

    from vesper.core.extractor import candidates, extract_with_model
    from vesper.core.parameters import extract

    entries = load_slice()
    report = ExtractionReport(total=len(entries), model_correct=0 if runtime else None)
    scratch = cwd or Path(tempfile.mkdtemp(prefix="vesper-extract-"))
    for entry in entries:
        spec = registry.get(entry.capability)
        extraction = extract(spec, entry.request, cwd=scratch)
        rules = {name: extraction.params.get(name) for name in entry.expect}
        if all(_same(rules[name], expected) for name, expected in entry.expect.items()):
            report.rules_correct += 1
        final = dict(rules)
        if runtime is not None:
            names = [n for n in candidates(spec, extraction) if n in entry.expect]
            if names:
                report.model_calls += 1
                read = extract_with_model(spec, entry.request, names, runtime)
                final.update(read.found)
            if all(_same(final[name], expected) for name, expected in entry.expect.items()):
                report.model_correct += 1
        for name, expected in entry.expect.items():
            got = final[name]
            if got is not None and not _same(got, expected):
                report.wrong_values.append(
                    f"{entry.id} {name}: {got!r} (the request says {expected!r})"
                )
        if any(final[name] is None for name in entry.expect):
            report.asked += 1
    return report


def format_extraction(report: ExtractionReport) -> str:
    lines = [
        "",
        "parameter extraction slice (eval/golden/extraction.yaml)",
        f"  rules alone            {report.rules_correct}/{report.total}",
    ]
    if report.model_correct is None:
        lines.append("  rules then model       not run (vesper eval --live-extraction)")
    else:
        lines.append(
            f"  rules then model       {report.model_correct}/{report.total}   "
            f"({report.model_calls} model call(s), free tier)"
        )
    lines.append(
        f"  wrong values           {len(report.wrong_values)}   "
        "(a value the person did not write: must be 0)"
    )
    lines.append(f"  still asked            {report.asked}   (the person is asked for the rest)")
    for item in report.wrong_values:
        lines.append(f"  WRONG: {item}")
    return "\n".join(lines)
