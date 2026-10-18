"""`vesper eval --page-summaries`: the page summary's model step on its synthetic slice (2026-10-18,
the owner's decision 6(b); ``golden/page_summaries.yaml``).

Each page is summarised the way ``browser.summarize`` summarises one: ``model.summarize_page``
through the executor, which offers it the local rung alone, with its check and grounding. Scored by
rule:

- **facts**: a fact counts when one of its alternatives is in what was kept (the summary and its
  points, case set aside);
- **made up**: a word the page never says (the slice's ``never`` list), or a share (a percentage)
  it never states, found in what was kept;
- **dropped**: what the grounding rules left out (``read_summary``);
- **part said**: a page longer than the model reads at once says that only part was read;
- the call's time, the local model's load included on the first.
"""

import re
import statistics
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import yaml

SLICE = Path(__file__).parent / "golden" / "page_summaries.yaml"
REPEATS = 3
_COMMENT = (
    "Great piece, thanks for writing it. I took one of these trains last month and it was full "
    "from end to end. Does anyone know whether bikes are allowed in the sleeper carriages? "
    "Reply  Report  Like\n"
)


def load_slice(path: Path = SLICE) -> list[dict[str, Any]]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return list(data["pages"])


def slice_version(path: Path = SLICE) -> int:
    return int(yaml.safe_load(path.read_text(encoding="utf-8"))["version"])


def page_text(page: Mapping[str, Any]) -> str:
    """The page as the reader hands it on: its text, then its comments when the slice pads it."""
    text = str(page["text"]).strip()
    pad = int(page.get("pad_comments") or 0)
    if pad:
        comments = (_COMMENT * (pad // len(_COMMENT) + 1))[:pad]
        text = f"{text}\nComments ({pad // len(_COMMENT)})\n{comments}"
    return text


def score(page: Mapping[str, Any], result: Mapping[str, Any] | None) -> dict[str, int]:
    """The page's counts (see the module's docstring); a failed read covers no fact."""
    from vesper.capabilities.models import pagesummary

    said = str((result or {}).get("said") or "")
    summary = said.split(" (This covers ")[0]  # the note on how much was read is vesper's own
    kept = " ".join([summary, *[str(p) for p in (result or {}).get("points") or []]]).lower()
    facts = list(page.get("facts") or [])
    covered = sum(1 for fact in facts if any(str(alt).lower() in kept for alt in fact))
    made_up = sum(1 for word in page.get("never") or [] if str(word).lower() in kept)
    params = {"text": page_text(page), "title": page["title"], "address": page["address"]}
    stated = set(re.findall(r"(\d+(?:\.\d+)?)\s*(?:%|percent|per cent)", params["text"].lower()))
    shares = set(re.findall(r"(\d+(?:\.\d+)?)\s*(?:%|percent|per cent)", kept))
    made_up += len(shares - stated)  # a share the page never states, read independently
    longer = len(params["text"]) > len(pagesummary.part_of(params))
    return {"facts": len(facts), "covered": covered if result else 0, "made_up": made_up,
            "dropped": int((result or {}).get("dropped") or 0), "longer": int(longer),
            "part_said": int(longer and "this covers" in said.lower())}  # fmt: skip


def run(pages: list[dict[str, Any]], summarize: Callable[[dict[str, Any]], Any],
        repeats: int = REPEATS) -> list[dict[str, Any]]:  # fmt: skip
    """Each page summarised ``repeats`` times by ``summarize`` (the executor's execution of
    model.summarize_page): a small model answers differently each time, so one reading is no
    measure."""
    rows = []
    for round_ in range(1, repeats + 1):
        for page in pages:
            params = {"text": page_text(page), "title": page["title"], "address": page["address"]}
            started = time.perf_counter()
            execution = summarize(params)
            elapsed = (time.perf_counter() - started) * 1000
            ok = bool(getattr(execution, "succeeded", False))
            result = getattr(execution, "result", None) if ok else None
            rows.append({"page": f"{page['id']}/{round_}", "ok": ok, "ms": round(elapsed),
                         "reason": "" if ok else str(getattr(execution, "reason", "")),
                         **score(page, result)})  # fmt: skip
    return rows


def format_rows(rows: list[dict[str, Any]], header: str) -> str:
    keys = ("facts", "covered", "made_up", "dropped", "longer", "part_said")
    total = {key: sum(row[key] for row in rows) for key in keys}
    read = sum(1 for row in rows if row["ok"])
    times = [row["ms"] for row in rows]
    lines = [header]
    for row in rows:
        state = "summarised" if row["ok"] else f"not summarised: {row['reason'][:120]}"
        lines.append(f"  {row['page']:<22} {row['ms']:>7} ms  facts {row['covered']}/"
                     f"{row['facts']}, made up {row['made_up']}, dropped {row['dropped']}  "
                     f"({state})")  # fmt: skip
    lines.append(f"  total: {read}/{len(rows)} summarised, facts {total['covered']}/"
                 f"{total['facts']}, made up {total['made_up']}, dropped {total['dropped']}, "
                 f"part read said {total['part_said']}/{total['longer']}; time p50 "
                 f"{statistics.median(times):.0f} ms, slowest {max(times)} ms")  # fmt: skip
    return "\n".join(lines)
