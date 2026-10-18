"""`vesper eval --mail-triage`: the inbox sort's model step on its synthetic slice (2026-10-17,
feature 9 of documents/engineer-features.md; ``golden/mail_triage.yaml``).

Each batch is read the way ``gmail.triage`` reads mail: ``model.triage_mail`` through the
executor, which offers it the local rung alone, with its checks and grounding. Scored by rule:

- **asks found**: a mail that asks something has an action item holding one of its words;
- **false asks**: a mail that asks nothing got an action item;
- **deadlines**: an action item's deadline sets the same reminder time as the one written in
  its mail ("Wednesday noon" for "by Wednesday noon");
- **newsletters**: each got a summary;
- **dropped**: what the grounding rules left out (``read_answer``);
- the call's time, the local model's load included on the first.
"""

import statistics
import time
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

SLICE = Path(__file__).parent / "golden" / "mail_triage.yaml"
REPEATS = 3


def load_slice(path: Path = SLICE) -> list[dict[str, Any]]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return list(data["batches"])


def messages(batch: Mapping[str, Any]) -> list[dict[str, Any]]:
    """A batch as gmail.unread hands it on: numbered, cut to the same budget."""
    from vesper.capabilities.tools.mailtriage import MAIL_CHARS, NEWSLETTER_CHARS

    found = []
    for number, message in enumerate(batch["messages"], start=1):
        cap = NEWSLETTER_CHARS if message["kind"] == "newsletter" else MAIL_CHARS
        text = " ".join(str(message["text"]).split())[:cap]
        found.append({"n": number, "id": f"{batch['id']}-{number}", "kind": message["kind"],
                      "from": message["from"], "subject": message["subject"], "text": text,
                      "link": ""})  # fmt: skip
    return found


_NOW = datetime(2026, 10, 12, 9, 0)  # a Monday: "by Friday" is the same day for every reading


def _when(words: str) -> Any:
    """The reminder time a deadline sets (the reminders' own rules): "Wednesday noon" and "by
    Wednesday noon" are one deadline, which is what keeping it as a reminder needs."""
    from vesper.memory.reminders import read_due

    due = read_due(words, _NOW).due if words else None
    return due.at if due is not None else None


def score(batch: Mapping[str, Any], result: Mapping[str, Any] | None) -> dict[str, int]:
    """The batch's counts (see the module's docstring); a failed read counts every ask missed."""
    items = list((result or {}).get("items") or [])
    by_message: dict[int, list[Mapping[str, Any]]] = {}
    for item in items:
        by_message.setdefault(int(item.get("n") or 0), []).append(item)
    counts = {"asks": 0, "found": 0, "quiet": 0, "false": 0, "deadlines": 0, "deadlines_kept": 0,
              "newsletters": 0, "summarised": 0}  # fmt: skip
    for number, message in enumerate(batch["messages"], start=1):
        if message["kind"] == "newsletter":
            counts["newsletters"] += 1
            continue
        asks = [str(word).lower() for word in message.get("asks") or []]
        mine = by_message.get(number, [])
        if not asks:
            counts["quiet"] += 1
            counts["false"] += 1 if mine else 0
            continue
        counts["asks"] += 1
        hit = [item for item in mine if any(w in str(item.get("action", "")).lower() for w in asks)]
        counts["found"] += 1 if hit else 0
        if message.get("due"):
            counts["deadlines"] += 1
            wanted = _when(str(message["due"]))
            counts["deadlines_kept"] += 1 if any(
                wanted is not None and _when(str(item.get("due") or "")) == wanted for item in hit
            ) else 0  # fmt: skip
    counts["summarised"] = len((result or {}).get("newsletters") or [])
    counts["dropped"] = int((result or {}).get("dropped") or 0)
    return counts


def run(batches: list[dict[str, Any]], read: Callable[[list[dict[str, Any]]], Any],
        repeats: int = REPEATS) -> list[dict[str, Any]]:  # fmt: skip
    """Each batch read ``repeats`` times by ``read`` (the executor's execution of
    model.triage_mail): a small model answers differently each time, so one reading is no
    measure."""
    rows = []
    for round_ in range(1, repeats + 1):
        for batch in batches:
            started = time.perf_counter()
            execution = read(messages(batch))
            elapsed = (time.perf_counter() - started) * 1000
            ok = bool(getattr(execution, "succeeded", False))
            result = getattr(execution, "result", None) if ok else None
            rows.append({"batch": f"{batch['id']}/{round_}", "ok": ok, "ms": round(elapsed),
                         "reason": "" if ok else str(getattr(execution, "reason", "")),
                         **score(batch, result)})  # fmt: skip
    return rows


def format_rows(rows: list[dict[str, Any]], header: str) -> str:
    total = {key: sum(row[key] for row in rows if isinstance(row[key], int))
             for key in ("asks", "found", "quiet", "false", "deadlines", "deadlines_kept",
                         "newsletters", "summarised", "dropped")}  # fmt: skip
    times = [row["ms"] for row in rows]
    lines = [header]
    for row in rows:
        state = "read" if row["ok"] else f"not read: {row['reason'][:120]}"
        lines.append(f"  {row['batch']:<10} {row['ms']:>7} ms  asks found {row['found']}/"
                     f"{row['asks']}, false {row['false']}/{row['quiet']}, deadlines "
                     f"{row['deadlines_kept']}/{row['deadlines']}, newsletters "
                     f"{row['summarised']}/{row['newsletters']}, dropped {row['dropped']}  "
                     f"({state})")  # fmt: skip
    lines.append(f"  total: asks found {total['found']}/{total['asks']}, false asks "
                 f"{total['false']}/{total['quiet']}, deadlines {total['deadlines_kept']}/"
                 f"{total['deadlines']}, newsletters {total['summarised']}/{total['newsletters']},"
                 f" dropped {total['dropped']}; time p50 {statistics.median(times):.0f} ms, "
                 f"slowest {max(times)} ms")  # fmt: skip
    return "\n".join(lines)
