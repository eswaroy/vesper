"""The memory calculator against published practice (``golden/memory_fit.yaml``; 2026-10-17,
feature 8 of the engineer features). ``vesper eval --memory-fit`` prints it; a test holds it.

Each case states a model's size, a method, a precision and a card, and the verdicts that agree
with what is published. No model, no network: the formula only (``capabilities/tools/gpumemory``).
"""

from pathlib import Path
from typing import Any

import yaml

SLICE = Path(__file__).parent / "golden" / "memory_fit.yaml"


def score(path: Path = SLICE) -> dict[str, Any]:
    """{cases, agree, disagree: [what: verdict (total of card)]}."""
    from vesper.capabilities.tools import gpumemory

    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    disagree = []
    cases = data["cases"]
    for case in cases:
        found = gpumemory.estimate(case["params_b"], case["method"], case.get("precision", ""),
                                   gpu="slice", gpu_gb=case["gpu_gb"])  # fmt: skip
        if found.verdict not in case["fits"]:
            disagree.append(f"{case['what']}: {found.verdict} ({found.total_gb} of "
                            f"{case['gpu_gb']} GB)")  # fmt: skip
    return {"cases": len(cases), "agree": len(cases) - len(disagree), "disagree": disagree,
            "version": data.get("version")}  # fmt: skip


def format_score(found: dict[str, Any]) -> str:
    lines = [f"memory calculator (golden/memory_fit.yaml v{found['version']}): "
             f"{found['agree']} of {found['cases']} agree with published practice"]  # fmt: skip
    lines.extend(f"  disagrees: {line}" for line in found["disagree"])
    return "\n".join(lines)
