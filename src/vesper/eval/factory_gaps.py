"""`vesper eval --factory-gaps`: the gap detector on its synthetic slice (2026-10-18, feature 10 of
documents/engineer-features.md; ``golden/factory_gaps.yaml``, written before the detector ran).

Each request becomes a wish-list row as the trace store would hold it (its words, its
conversation, and the closest capability the resolver scores for it today), is embedded with the
local model, and the detector groups them (``factory/gaps.detect``). Scored by rule:

- per intended group: the found group sharing most of its requests, its **recall** (how many of
  the group's requests it holds) and **purity** (how many of its own are the group's), the
  conversations counted, and whether the factory may write a tool for it;
- **one-offs absorbed** into some group (must be 0) and **groups no one intended**.

Nothing is sent anywhere; the trace store is not read.
"""

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml

SLICE = Path(__file__).parent / "golden" / "factory_gaps.yaml"


def load_slice(path: Path = SLICE) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def rows(slice_: Mapping[str, Any], closest: Callable[[str], tuple[str | None, float | None]]
         ) -> list[dict[str, Any]]:  # fmt: skip
    """The slice as wish-list rows (``TraceStore.unmet_requests``' shape)."""
    found = []
    for number, request in enumerate(slice_["requests"], start=1):
        capability, score = closest(request["text"])
        found.append({
            "id": f"r{number:02d}", "ts": float(number), "raw_text": request["text"],
            "entry_point": "cli", "matched_capability": capability, "match_score": score,
            "outcome": "no_capability", "outcome_reason": None, "sensitivity": "NORMAL",
            "session_id": request["conversation"],
        })  # fmt: skip
    return found


def score(slice_: Mapping[str, Any], wish_rows: Sequence[Mapping[str, Any]],
          detection: Any) -> dict[str, Any]:  # fmt: skip
    from vesper.factory import gaps

    pairs = zip(wish_rows, slice_["requests"], strict=True)
    label = {row["id"]: request["group"] for row, request in pairs}
    found = [set(g.trace_ids) for g in detection.groups]
    per_group = {}
    for name, expected in slice_["groups"].items():
        members = {tid for tid, group in label.items() if group == name}
        best = max(range(len(found)), key=lambda i: len(found[i] & members), default=None)
        held = found[best] & members if best is not None else set()
        group = detection.groups[best] if best is not None and held else None
        per_group[name] = {
            "requests": len(members),
            "recall": round(len(held) / len(members), 3) if members else None,
            "purity": round(len(held) / len(found[best]), 3) if group else None,
            "conversations": group.conversations if group else 0,
            "kind": group.suggested if group else None,
            "actionable": gaps.actionable(group) if group else False,
            "expected_actionable": bool(expected.get("actionable")),
            "near_miss": (
                f"{group.closest} {group.closest_score}" if group and group.near_miss else ""
            ),
        }  # fmt: skip
    absorbed = sum(1 for tid, group in label.items() if group == "none"
                   and any(tid in members for members in found))  # fmt: skip
    claimed = {name for name in slice_["groups"]}
    orphans = sum(1 for members in found
                  if not any(label[t] in claimed for t in members))  # fmt: skip
    return {"groups": per_group, "found": len(found), "one_offs_absorbed": absorbed,
            "groups_no_one_intended": orphans, "instructions": detection.instructions,
            "others": detection.others, "one_offs": detection.one_offs}  # fmt: skip


def format_result(result: Mapping[str, Any], header: str) -> str:
    lines = [header, f"  groups found {result['found']}; one-offs absorbed "
             f"{result['one_offs_absorbed']} (must be 0); groups no one intended "
             f"{result['groups_no_one_intended']}; read as questions or blocked "
             f"{result['others']}"]  # fmt: skip
    for name, found in result["groups"].items():
        recall = "-" if found["recall"] is None else f"{found['recall']:.2f}"
        purity = "-" if found["purity"] is None else f"{found['purity']:.2f}"
        verdict = "ready" if found["actionable"] else "not for a tool"
        expected = "as intended" if found["actionable"] == found["expected_actionable"] else (
            "NOT as intended")  # fmt: skip
        near = f"; near miss of {found['near_miss']}" if found["near_miss"] else ""
        lines.append(f"  {name:<15} recall {recall}  purity {purity}  "
                     f"{found['conversations']} conversation(s), {found['kind'] or '-'}: "
                     f"{verdict} ({expected}){near}")  # fmt: skip
    return "\n".join(lines)
