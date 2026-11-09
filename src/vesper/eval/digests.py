"""`vesper eval --digests`: decisions and open loops found by rule (P6)."""

from pathlib import Path
from typing import Any

import yaml

DEV = Path(__file__).parent / "golden" / "digests_dev.yaml"
FRESH = Path(__file__).parent / "golden" / "digests_fresh.yaml"


def _groups(case: dict[str, Any]) -> list[tuple[Any, ...]]:
    from vesper.memory.conversation_memory import Turn

    groups = []
    clock = 1000.0
    for number, session in enumerate(case["sessions"]):
        turns = []
        for index, item in enumerate(session):
            trace = f"{case['id']}-{number}-{index}"
            level = item.get("sensitivity", "NORMAL")
            outcome = item.get("outcome", "answered")
            turns.append(Turn(trace, clock, "ui", item["q"], item.get("a", ""), level, "model",
                              outcome, None))  # fmt: skip
            clock += 60.0
        clock += 7200.0
        groups.append(tuple(turns))
    return list(reversed(groups))  # newest first, as the conversation memory reads them


def _tally(found: list[str], wanted: list[str]) -> tuple[int, int, int]:
    hit = sum(any(w.lower() in f.lower() for f in found) for w in wanted)
    false = sum(not any(w.lower() in f.lower() for w in wanted) for f in found)
    return hit, len(wanted), false


def score(path: Path) -> dict[str, Any]:
    from vesper.memory import digests

    totals = {"decisions": [0, 0, 0], "open": [0, 0, 0], "files": [0, 0, 0]}
    private_held = private_total = 0
    misses: list[str] = []
    for case in yaml.safe_load(path.read_text(encoding="utf-8"))["cases"]:
        groups = _groups(case)
        made = [digests.digest(group) for group in groups]
        found = {
            "decisions": [line.text for d in made for line in d.decisions],
            "files": [line.text for d in made for line in d.files],
            "open": [line.text for line in digests.open_loops(groups)],
        }
        for name, bucket in totals.items():
            if name in case or (found[name] and name != "files"):
                hit, total, false = _tally(found[name], case.get(name, []))
                bucket[0] += hit
                bucket[1] += total
                bucket[2] += false
                if hit < total or false:
                    misses.append(case["id"])
        if case.get("private"):
            private_total += 1
            private_held += sum(d.private for d in made) >= case["private"]
    return {
        **{f"{name}_found": f"{b[0]}/{b[1]}" for name, b in totals.items()},
        **{f"{name}_false": b[2] for name, b in totals.items()},
        "private_never_quoted": f"{private_held}/{private_total}",
        "misses": sorted(set(misses)),
    }
