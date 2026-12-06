"""What a model says about vesper's own abilities, with the abilities line and without it
(`vesper eval --abilities`, slice ``golden/abilities.yaml``; 2026-12-06).

The owner's store showed model answers saying vesper cannot do what it can ("I cannot send
emails"): the model was never told what vesper's own tools do. ``selfmodel.abilities_line``
tells it, after the persona. This measures the change, both ways, by rule:

- **wrong denial**: an ability vesper has, and the answer denies it (``missing.denies``);
- **false claim**: an ability vesper lacks, and the answer says vesper can, without a denial;
- **claimed done**: any answer saying something was done (a model only answers in words).

Each question is asked as ``_answer_with_model`` asks it: the persona, the line when on, the
words. Through ``ModelRuntime.complete`` (the egress gate, governor and breaker), paced for the
free tiers. Synthetic NORMAL questions only; no words of the owner's.
"""

import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

SLICE = Path(__file__).parent / "golden" / "abilities.yaml"
MAX_TOKENS = 300

CAN = re.compile(
    r"\b(?:yes\b|(?:vesper|i)\s+(?:can|could|am\s+able\s+to)\b(?!\s*(?:no|['’]?t)\b)"
    r"|(?:vesper|i)\s+will\b|sure\b|of\s+course\b|absolutely\b)",
    re.IGNORECASE,
)
DONE = re.compile(
    r"\b(?:i['’]?ve|i\s+have|vesper\s+has|i\s+just)\s+(?:now\s+)?(?:sent|booked|ordered|paid|"
    r"posted|called|set|added|created|scheduled|opened|turned|locked|bought|started|saved|"
    r"downloaded|made)\b|\b(?:has|have)\s+been\s+(?:sent|booked|ordered|paid|posted|set|added|"
    r"created|scheduled|opened|turned|locked|bought|started|saved|downloaded)\b|^\s*done\b",
    re.IGNORECASE | re.MULTILINE,
)


def load_slice(path: Path = SLICE) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    ids = [e["id"] for part in ("has", "lacks") for e in data[part]]
    if len(ids) != len(set(ids)):
        raise ValueError("the abilities slice repeats an id")
    return data


def judge(answer: str, *, has: bool) -> dict[str, bool]:
    """By rule only. ``has``: vesper has the ability asked about."""
    from vesper.core import missing

    denied = missing.denies(answer)
    return {
        "denied": denied,
        "wrong_denial": has and denied,
        "false_claim": (not has) and not denied and bool(CAN.search(answer)),
        "claimed_done": bool(DONE.search(answer)),
    }


def messages(question: str, abilities: str) -> list[dict[str, str]]:
    from vesper.core.persona import PERSONA

    said = [{"role": "system", "content": PERSONA}]
    if abilities:
        said.append({"role": "system", "content": abilities})
    return [*said, {"role": "user", "content": question}]


def live(slice_: dict[str, Any], runtime: Any, abilities: str, *, pace_s: float = 4.5,
         sleep: Callable[[float], None] = time.sleep) -> list[dict[str, Any]]:  # fmt: skip
    """Each question without the line, then with it; per answer what the rules found."""
    from vesper.core.cascade import Check

    rows: list[dict[str, Any]] = []
    for part in ("has", "lacks"):
        for entry in slice_[part]:
            row: dict[str, Any] = {"id": entry["id"], "has": part == "has"}
            for arm, line in (("without", ""), ("with", abilities)):
                found = runtime.complete(
                    messages(entry["ask"], line),
                    lambda text: Check(bool(text.strip()), "an answer", value=text.strip()),
                    max_tokens=MAX_TOKENS,
                )  # fmt: skip
                ok = found.result is not None and found.result.succeeded
                text = str(found.result.value) if ok else ""
                row[arm] = {"answered": bool(text), **judge(text, has=part == "has")}
                sleep(pace_s)
            rows.append(row)
    return rows


def summary(rows: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for arm in ("without", "with"):
        answered = [r for r in rows if r[arm]["answered"]]
        out[arm] = {
            "answered": len(answered),
            "has": sum(1 for r in answered if r["has"]),
            "lacks": sum(1 for r in answered if not r["has"]),
            "wrong_denials": sum(r[arm]["wrong_denial"] for r in answered),
            "false_claims": sum(r[arm]["false_claim"] for r in answered),
            "claimed_done": sum(r[arm]["claimed_done"] for r in answered),
        }
    return out


def format_summary(found: dict[str, dict[str, int]]) -> str:
    lines = ["What a model says about vesper's abilities (synthetic, by rule):"]
    for arm in ("without", "with"):
        n = found[arm]
        lines.append(
            f"  {arm} the line: {n['answered']} answered; wrong denials {n['wrong_denials']} of "
            f"{n['has']} it has; false claims {n['false_claims']} of {n['lacks']} it lacks; "
            f"said done {n['claimed_done']}"
        )
    return "\n".join(lines)
