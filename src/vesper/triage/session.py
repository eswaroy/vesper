"""The triage labelling session (top-tier C2): the owner labels the pool at their terminal.

The pool (``triage/pool.py``) fixes which imported questions may be labelled and splits them by
text hash before any text is read. This is the session that labels them, built to take a minute
to start and seconds a question:

- **Five keys a question**, one per head, in the order of ``labels.HEADS`` (``8 1 1 1 1``: a
  lookup, about programming, simple, needs no files, a short answer). ``?`` lists every value by
  its key.
- **An order that lets the heads train early**: train batch 1, dev batch 1, calibration batch 1,
  then the remaining train batches. ``vesper triage train`` reads what there is at any point, and
  its dev learning curve says when to stop ("label no more than the heads need").
- **The held-out split is never offered.** It is labelled once, at the end, for a final score.
- **One ordered log**, ``data/triage/labels-session.jsonl``: a label or a skip per line, the
  latest word on a question winning (so going back and skipping withdraws a label). Each line
  holds the text hash, the labels, the schema and the day: never words. ``vesper forget``
  reaches it.
- The split and batch are never shown, so they cannot sway a label.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

from vesper.triage.labels import HEADS, SCHEMA_VERSION

ORDER = (("train", 1), ("dev", 1), ("calibration", 1))  # then the rest of train, by batch
NEVER = "heldout"
SHOWN_CHARS = 1200

_HEADS = tuple(HEADS)
_NAMES = {
    "task_type": "task",
    "domain": "about",
    "complexity": "difficulty",
    "needs_retrieval": "needs your files",
    "expected_format": "answer's shape",
}
HELP = "\n".join(
    f"  {_NAMES[head]:17} "
    + "  ".join(f"{number} {value}" for number, value in enumerate(values, start=1))
    for head, values in HEADS.items()
) + (
    "\n  type one key per line above, in order (spaces are fine): 8 1 1 1 1"
    "\n  s skip this question    < back to the one before    ? this list    q stop (kept)"
)
PROMPT = "task, about, difficulty, files, shape > "


def _rank(item: Mapping[str, Any]) -> tuple[int, int]:
    place = (item["split"], item["batch"])
    if place in ORDER:
        return ORDER.index(place), 0
    return len(ORDER), item["batch"]  # the remaining train batches, in order


def queue(
    items: Iterable[Any], *, labelled: Iterable[str] = (), skipped: Iterable[str] = ()
) -> list[dict[str, Any]]:
    """What is left to label, in the session's order; tombstones and the held-out split out."""
    done = set(labelled) | set(skipped)
    wanted = [
        item
        for item in items
        if isinstance(item, dict)
        and "trace_id" in item
        and item.get("split") != NEVER
        # dev and calibration take one batch each; train goes on batch by batch
        and (item["split"] == "train" or (item["split"], item["batch"]) in ORDER)
        and item["text_hash"] not in done
    ]
    return sorted(wanted, key=_rank)


def parse(answer: str) -> tuple[str, Any]:
    """("label", {head: value}) | ("skip"|"back"|"help"|"quit", None) | ("again", why)."""
    word = answer.strip().lower()
    simple = {"s": "skip", "skip": "skip", "<": "back", "back": "back", "?": "help",
              "help": "help", "q": "quit", "quit": "quit"}  # fmt: skip
    if word in simple:
        return simple[word], None
    keys = word.replace(" ", "").replace(",", "")
    if len(keys) != len(_HEADS) or not keys.isdigit():
        return "again", f"type {len(_HEADS)} keys, one per head (? lists them)"
    labels = {}
    for head, key in zip(_HEADS, keys, strict=True):
        values = HEADS[head]
        number = int(key)
        if not 1 <= number <= len(values):
            return "again", f"{_NAMES[head]}: {number} is not a choice (1 to {len(values)})"
        labels[head] = values[number - 1]
    return "label", labels


def latest(rows: Iterable[Mapping[str, Any]]) -> tuple[list[dict[str, Any]], set[str]]:
    """The latest word on each question: (labels, in the order last given; skipped hashes)."""
    last: dict[str, Mapping[str, Any]] = {}
    for row in rows:
        text_hash = row.get("text_hash")
        if isinstance(text_hash, str):
            last.pop(text_hash, None)  # re-inserted, so the order is the order last given
            last[text_hash] = row
    labels = [dict(row) for row in last.values() if not row.get("skip")]
    skipped = {h for h, row in last.items() if row.get("skip")}
    return labels, skipped


def _clip(text: str) -> str:
    flat = text.strip()
    if len(flat) <= SHOWN_CHARS:
        return flat
    return flat[:SHOWN_CHARS] + f" [... {len(flat) - SHOWN_CHARS} more characters]"


def label_session(
    items: Sequence[Mapping[str, Any]],
    *,
    text_of: Callable[[str], str | None],
    ask: Callable[[str], str],
    say: Callable[[str], None],
    write_label: Callable[[dict[str, Any]], Any],
    write_skip: Callable[[str], Any],
    today: str,
) -> dict[str, int]:
    """Label ``items`` (a ``queue``) one at a time, each answer written at once. Counts only."""
    labelled: set[str] = set()
    skipped: set[str] = set()
    position = 0
    while position < len(items):
        item = items[position]
        text = text_of(item["trace_id"])
        if text is None:  # forgotten or purged since the pool was built
            position += 1
            continue
        say(f"\n[{position + 1}/{len(items)}]\n  {_clip(text)}")
        kind, value = parse(ask(PROMPT))
        if kind == "quit":
            break
        if kind == "help":
            say(HELP)
            continue
        if kind == "again":
            say(f"  {value}")
            continue
        if kind == "back":
            position = max(0, position - 1)
            continue
        text_hash = item["text_hash"]
        if kind == "skip":
            write_skip(text_hash)
            labelled.discard(text_hash)
            skipped.add(text_hash)
        else:
            write_label(
                {"text_hash": text_hash, "labels": value, "schema": SCHEMA_VERSION,
                 "labelled": today}
            )  # fmt: skip
            skipped.discard(text_hash)
            labelled.add(text_hash)
        position += 1
    left = sum(1 for item in items if item["text_hash"] not in labelled | skipped)
    return {"labelled": len(labelled), "skipped": len(skipped), "left": left}
