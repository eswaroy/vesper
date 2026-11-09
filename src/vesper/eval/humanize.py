"""`vesper eval --humanize`: does it remove tells, and leave good writing alone? (P8.)

Tell density is read by the same catalogue the rules fix, so a fall is an upper bound on how much
better the writing is; a blind comparison by the owner is the real measure. False alarms are tells
reported on human abstracts per 1,000 words. Dev may be used to choose; fresh is the measure.
"""

from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).parent / "golden" / "humanize"
FIXTURES = ROOT / "fixtures.yaml"
HUMAN = ROOT / "human.yaml"
MACHINE = ROOT / "machine.yaml"


def locks() -> dict[str, int]:
    """Protected spans identical, and deliberate breaks caught."""
    from vesper.core.humanize import checks, pipeline

    counts = {"spans": 0, "spans_kept": 0, "breaks": 0, "breaks_caught": 0}
    data = yaml.safe_load(FIXTURES.read_text(encoding="utf-8"))
    for kind in ("tex", "python", "text"):
        for case in data[kind]:
            made = pipeline.humanize(case["source"], kind)
            for span in case.get("protected", ()):
                counts["spans"] += 1
                counts["spans_kept"] += span in made.text
            for broken in case["breaks"]:
                counts["breaks"] += 1
                bad = made.text.replace(broken["change"], broken["to"], 1)
                caught = broken["caught_by"] in checks.document_problems(case["source"], bad, kind)
                counts["breaks_caught"] += caught and bad != made.text
    return counts


def passages(path: Path, split: str) -> list[dict[str, Any]]:
    rows = yaml.safe_load(path.read_text(encoding="utf-8"))["passages"]
    return [row for row in rows if row["split"] == split]


def density(split: str, *, rewrite: Any = None) -> dict[str, Any]:
    from vesper.core.humanize import pipeline

    out: dict[str, Any] = {"split": split}
    human_words = human_hits = changed = 0
    for row in passages(HUMAN, split):
        human_words += len(row["text"].split())
        human_hits += len(pipeline.lint_document(row["text"], "text"))
        changed += pipeline.humanize(row["text"], "text").text != row["text"]
    out["human_false_alarms_per_1000"] = round(human_hits * 1000 / human_words, 2)
    out["human_changed_by_rules"] = f"{changed}/{len(passages(HUMAN, split))}"
    words = before = after = rejected = by_model = 0
    for row in passages(MACHINE, split):
        made = pipeline.humanize(row["text"], "text", rewrite=rewrite)
        words += len(row["text"].split())
        before += made.tells_before
        after += made.tells_after
        rejected += made.rejected
        by_model += sum(edit.by == "model" for edit in made.edits)
    out |= {
        "machine_per_1000_before": round(before * 1000 / words, 2),
        "machine_per_1000_after": round(after * 1000 / words, 2),
        "machine_fall": round(1 - after / before, 3) if before else None,
        "model_edits": by_model,
        "edits_refused": rejected,
    }
    return out
