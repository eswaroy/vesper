"""`vesper eval --analysis`: the safe code interpreter's fixture tasks (top-tier D2).

Each task of ``golden/analysis_tasks.yaml`` runs as ``data.analyze`` runs: ``data.inspect`` reads
the synthetic file's shape, ``model.write_analysis`` is asked through the model runtime (the
ladder: the files are synthetic and NORMAL), and ``code.run_analysis`` runs the code in the real
container (Docker Desktop and the analysis image). The mid-chain question is answered yes: the
code and data are the slice's own. Scored by rule against the answers computed when the slice was
written:

- a **number** passes when a number in the output is within 0.05% of it (or its tolerance);
- a **label** passes when it is in the output's last line, or is the only one of its choices said;
- a **chart** passes when the run made a PNG.

The plan's target is 80% of tasks complete. Never tune the prompt against the slice.
"""

import re
import tempfile
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import yaml

SLICE = Path(__file__).parent / "golden" / "analysis_tasks.yaml"
PACE_S = 4.5  # the free tier's quota
TARGET = 0.80
_NUMBER = re.compile(r"-?\d[\d,]*(?:\.\d+)?(?:[eE][-+]?\d+)?|-?\.\d+")


def load_slice(path: Path = SLICE) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def numbers(text: str) -> list[float]:
    found = []
    for match in _NUMBER.finditer(text):
        try:
            found.append(float(match.group(0).replace(",", "")))
        except ValueError:
            continue
    return found


def _said(label: str, text: str) -> bool:
    pattern = rf"(?<![\w.]){re.escape(label)}(?![\w]|\.\d)"
    return re.search(pattern, text, re.IGNORECASE) is not None


def passed(task: Mapping[str, Any], result: Mapping[str, Any] | None) -> bool:
    """Whether ``result`` (code.run_analysis's) answers ``task``, by rule."""
    if not result or result.get("error"):
        return False
    output = str(result.get("output") or "")
    if task.get("chart"):
        return any(str(f).lower().endswith(".png") for f in result.get("files") or [])
    if "number" in task:
        expected = float(task["number"])
        tolerance = float(task.get("tolerance") or abs(expected) * 0.0005 or 0.005)
        return any(abs(value - expected) <= tolerance for value in numbers(output))
    label = str(task["label"])
    lines = [line for line in output.splitlines() if line.strip()]
    if lines and _said(label, lines[-1]):
        others = [c for c in task.get("choices") or () if str(c) != label]
        return not any(_said(str(c), lines[-1]) for c in others)
    said = [str(c) for c in task.get("choices") or () if _said(str(c), output)]
    return said == [label]


def run(
    slice_: Mapping[str, Any],
    analyse: Callable[[str, Path], Mapping[str, Any] | None],
    *,
    pace_s: float = PACE_S,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> list[dict[str, Any]]:
    """Every task once: ``analyse(asked, path)`` returns code.run_analysis's result (None when
    the chain stopped). Rows hold ids, outcomes and times, never a file's values."""
    rows = []
    with tempfile.TemporaryDirectory(prefix="vesper-analysis-bench-") as scratch:
        folder = Path(scratch)
        for name, text in slice_["files"].items():
            (folder / name).write_text(text, encoding="utf-8", newline="\n")
        for number, task in enumerate(slice_["tasks"]):
            if number:
                sleep(pace_s)
            started = clock()
            try:
                result = analyse(str(task["asked"]), folder / str(task["file"]))
                why = "" if result else "the chain stopped"
            except Exception as error:  # a failed task is a row, never the end of the run
                result, why = None, type(error).__name__
            ok = passed(task, result)
            if not ok and not why:
                why = "ran; wrong answer" if not (result or {}).get("error") else "the code failed"
            rows.append({"id": task["id"], "passed": ok, "why": why,
                         "seconds": round(clock() - started, 2)})  # fmt: skip
    return rows


def format_rows(rows: list[dict[str, Any]], header: str) -> str:
    done = sum(row["passed"] for row in rows)
    lines = [header]
    lines += [f"  {row['id']:8} {'ok  ' if row['passed'] else 'MISS'} {row['seconds']:6.1f} s"
              + (f"  {row['why']}" if row["why"] else "") for row in rows]  # fmt: skip
    share = done / len(rows) if rows else 0.0
    verdict = "meets" if share >= TARGET else "misses"
    lines.append(f"complete {done}/{len(rows)} ({share:.0%}); the target {TARGET:.0%} {verdict}")
    return "\n".join(lines)
