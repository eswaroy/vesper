"""The answer-quality set (top-tier A3): the owner's own questions, two answers each, judged
blind by the owner, with a sealed part reported in aggregate only.

Every other test set scores routing; this one scores answers (fine-tuning blocker 3). Tracks B
and C of the top-tier plan are judged against it.

- **Drawn from real questions** by a seeded, stratified sample of the trace store, reading ids,
  hashes and columns, never words:
  - live: the owner's typed and spoken questions that a model answered, on their own: not built
    on the owner's files, past conversations, library or remembered facts, and not a follow-up
    to an earlier turn;
  - imported: the first question of each imported conversation (later ones lean on it).

  NORMAL only, one per distinct text, never a visible golden request or one in the routing
  held-out slice (compared by the stored text hash).
- **Split by the text hash alone** with a frozen salt: about one question in three is sealed,
  and the same question is always in the same part, whatever is drawn around it.
- **Two answers per question**, asked by ``vesper quality prepare`` through ``orchestrator.ask``
  (every gate of ``vesper ask``: the egress gate first, free tiers NORMAL only, governor,
  breaker; no memory, no conversation), at the entry point ``eval``, so a measurement is never
  counted as use. Each answer is a traced row in the encrypted store; the file holds its id.
- **Judged blind by the owner** (``vesper quality label``): a seeded order per question, fixed
  once, both orders equally likely; no model's name is shown during a session. The owner may
  say A, B, about the same, both bad, or skip the question (it needs earlier context, is
  unclear, or private).
- **No words in the file.** ``data/eval/quality/quality.json`` keeps trace ids, text hashes, the
  models' ids and the picks. ``vesper forget`` and ``vesper purge`` reach it like the held-out
  slice (a forgotten question becomes a tombstone; a forgotten answer takes its pair out).
- **Sealed in use**: the open part may be scored as often as wanted; the sealed part is for a
  gate, scored in aggregate (per pair of models, never an entry) and recorded with its hash.

Off the always-run path: ``vesper quality`` only.
"""

import hashlib
import json
import math
import random
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.core import paths
from vesper.eval.holdout import OWN_COMMANDS, PERSON, source_of

KIND = "vesper answer-quality set"
FORMAT = 1
SEED = 20261129  # the day the set was designed; recorded in the file, so a draw can be repeated
SALT = "vesper answer-quality 2026-11-29"  # frozen: changing it moves questions between parts
SIZE = 150
SEALED_EVERY = 3  # one question in three is sealed
SEALED = SIZE // SEALED_EVERY
# What is drawn: (stratum, how many). A live stratum short of its share leaves the rest to the
# imported history, in the same part.
STRATA: tuple[tuple[str, int], ...] = (("live", 60), ("imported", 90))
PARTS = ("open", "sealed")
TIE, BOTH_BAD = "tie", "both_bad"
PACE_S = 4.5  # between two calls to the same model: the free tiers' per-minute quotas
QUESTION_CHARS = 1500
ANSWER_CHARS = 8000
FORGOTTEN = "forgotten"  # what `vesper forget` leaves in place of an entry (safety/retention.py)


class QualityError(ValueError):
    """The quality file is not one this code wrote."""


def default_path() -> Path:
    return paths.data_dir() / "eval" / "quality" / "quality.json"


def results_path() -> Path:
    """Committed, append-only, content-free: one line per recorded score."""
    return Path(__file__).resolve().parent / "results" / "quality.jsonl"


# ------------------------------------------------------------------ the split
def part_of(text_hash: str) -> str:
    """open | sealed, by the text hash alone: the same question is always in the same part."""
    digest = hashlib.sha256((SALT + text_hash).encode("utf-8")).hexdigest()
    return "sealed" if int(digest, 16) % SEALED_EVERY == 0 else "open"


def quotas() -> dict[tuple[str, str], int]:
    """How many of each (stratum, part) a full draw takes."""
    out = {}
    for stratum, size in STRATA:
        sealed = size // SEALED_EVERY
        out[(stratum, "open")] = size - sealed
        out[(stratum, "sealed")] = sealed
    return out


# ------------------------------------------------------------------ drawing
@dataclass(frozen=True, slots=True)
class Candidate:
    trace: str
    text_hash: str
    stratum: str  # live | imported
    source: str  # typed | spoken | imported: shown to the owner

    @property
    def part(self) -> str:
        return part_of(self.text_hash)


def exclusions(visible_hashes: Iterable[str], held_out: Mapping[str, Any] | None) -> set[str]:
    """Text hashes never drawn: the visible golden set's and the routing held-out slice's."""
    out = set(visible_hashes)
    for entry in (held_out or {}).get("entries", ()):
        if isinstance(entry, dict) and isinstance(entry.get("text_hash"), str):
            out.add(entry["text_hash"])
    return out


_ON_THEIR_OWN = (
    "AND json_extract(coalesce(plan_json, '{}'), '$.corpus') IS NULL "
    "AND json_extract(coalesce(plan_json, '{}'), '$.past') IS NULL "
    "AND json_extract(coalesce(plan_json, '{}'), '$.knowledge') IS NULL "
    "AND json_extract(coalesce(plan_json, '{}'), '$.conversation') IS NULL "
    "AND coalesce(json_array_length(decision_detail, '$.facts.surfaced'), 0) = 0 "
)


def candidates(conn: Any, *, exclude_hashes: Iterable[str] = ()) -> dict[str, list[Candidate]]:
    """Every question that may be drawn, by stratum. Reads ids, hashes and columns, never words."""
    seen = set(exclude_hashes)
    pools: dict[str, list[Candidate]] = {name: [] for name, _ in STRATA}
    marks = ", ".join("?" for _ in PERSON)
    live = conn.execute(
        "SELECT id, text_hash, entry_point, executed FROM traces_live "  # noqa: S608 - placeholders only
        f"WHERE parent_id IS NULL AND entry_point IN ({marks}) "
        "AND raw_text IS NOT NULL AND raw_text != '' AND text_hash IS NOT NULL "
        "AND sensitivity = 'NORMAL' "
        "AND json_extract(coalesce(implicit_signals, '{}'), '$.compare') IS NULL "
        "AND (route IN ('model', 'cache') OR (route IS NULL AND executed LIKE '%/%' "
        "AND executed NOT LIKE '%@%')) " + _ON_THEIR_OWN + "ORDER BY ts",
        PERSON,
    ).fetchall()
    for trace, text_hash, entry_point, executed in live:
        if (executed or "") in OWN_COMMANDS or text_hash in seen:
            continue
        seen.add(text_hash)
        pools["live"].append(Candidate(trace, text_hash, "live", source_of(entry_point)))
    imported = conn.execute(
        "SELECT t.id, t.text_hash FROM traces t WHERE t.is_bootstrap = 1 AND t.parent_id IS NULL "
        "AND t.raw_text IS NOT NULL AND t.raw_text != '' AND t.text_hash IS NOT NULL "
        "AND t.sensitivity = 'NORMAL' AND t.ts = (SELECT min(f.ts) FROM traces f "
        "WHERE f.session_id = t.session_id AND f.is_bootstrap = 1 AND f.parent_id IS NULL) "
        "ORDER BY t.ts"
    ).fetchall()
    for trace, text_hash in imported:
        if text_hash in seen:
            continue
        seen.add(text_hash)
        pools["imported"].append(Candidate(trace, text_hash, "imported", "imported"))
    return pools


def draw(pools: Mapping[str, Sequence[Candidate]], *, seed: int = SEED) -> list[Candidate]:
    """A seeded sample stratified by stratum and part, shuffled so no run of one kind shows."""
    rng = random.Random(seed)  # noqa: S311 - a reproducible sample, not a secret
    want = quotas()
    chosen: list[Candidate] = []
    for part in PARTS:
        short = 0
        for stratum, _ in STRATA:
            pool = sorted(
                (c for c in pools.get(stratum, ()) if c.part == part), key=lambda c: c.trace
            )
            size = want[(stratum, part)] + (short if stratum == "imported" else 0)
            take = min(size, len(pool))
            chosen.extend(rng.sample(pool, take))
            if stratum != "imported":
                short += size - take
    rng.shuffle(chosen)
    return chosen


def new_set(chosen: Sequence[Candidate], *, seed: int = SEED, now: float | None = None) -> dict:
    return {
        "kind": KIND,
        "format": FORMAT,
        "seed": seed,
        "salt": SALT,
        "drawn": time.strftime("%Y-%m-%d", time.localtime(time.time() if now is None else now)),
        "entries": [
            {
                "trace": c.trace,
                "text_hash": c.text_hash,
                "part": c.part,
                "stratum": c.stratum,
                "source": c.source,
                "skip": False,
                "pairs": [],
            }
            for c in chosen
        ],
    }


# ------------------------------------------------------------------ the file
def load(path: Path | None = None) -> dict | None:
    """The set, or None when none has been drawn. Raises QualityError on a foreign file."""
    path = path or default_path()
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise QualityError(f"{path} is not JSON: {error}") from None
    if not isinstance(data, dict) or data.get("kind") != KIND:
        raise QualityError(f"{path} is not an answer-quality set vesper wrote")
    if data.get("format") != FORMAT or not isinstance(data.get("entries"), list):
        raise QualityError(f"{path} has a format this code does not read")
    return data


def save(data: Mapping[str, Any], path: Path | None = None) -> Path:
    """Written whole and then renamed into place: a crash never leaves half a file."""
    path = path or default_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(json.dumps(data, indent=1, sort_keys=True).encode("utf-8"))
    temporary.replace(path)
    return path


def _entries(data: Mapping[str, Any]) -> list[dict]:
    """Drawn entries, tombstones left out."""
    return [e for e in data.get("entries", ()) if isinstance(e, dict) and "trace" in e]


def _whole(pair: Mapping[str, Any]) -> bool:
    """Both answers still there (a forgotten answer takes its pair out)."""
    answers = pair.get("answers")
    models = pair.get("models") or ()
    return isinstance(answers, dict) and len(models) == 2 and all(m in answers for m in models)


def _prepared(pair: Mapping[str, Any]) -> bool:
    return _whole(pair) and isinstance(pair.get("shown"), list)


def _judged(pair: Mapping[str, Any]) -> bool:
    return _prepared(pair) and pair.get("pick") is not None


# ------------------------------------------------------------------ preparing
class _Pacer:
    """At least ``pace_s`` between two calls to the same model."""

    def __init__(self, pace_s: float, clock: Callable[[], float], sleep: Callable[[float], Any]):
        self.pace_s, self.clock, self.sleep = pace_s, clock, sleep
        self.last: dict[str, float] = {}

    def wait(self, model: str) -> None:
        if model in self.last:
            waited = self.clock() - self.last[model]
            if waited < self.pace_s:
                self.sleep(self.pace_s - waited)

    def called(self, model: str) -> None:
        self.last[model] = self.clock()


def blind_order(trace: str, models: Sequence[str], *, seed: int = SEED) -> list[str]:
    """The order a question's two answers are shown in: seeded per question, fixed once."""
    order = list(models)
    random.Random(f"{seed}:{trace}:{'|'.join(models)}").shuffle(order)  # noqa: S311 - blinding
    return order


def prepare(
    data: dict,
    *,
    models: Sequence[str],
    answer: Callable[[str, str], str | None],
    text_of: Callable[[str], str | None],
    save_to: Callable[[dict], Any],
    sleep: Callable[[float], Any] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    pace_s: float = PACE_S,
    limit: int | None = None,
) -> dict[str, int]:
    """Ask each of two models every drawn question once; saved after every question.

    ``answer(question, model)`` returns the answer's trace id, or None when that model gave no
    answer (refused, failed, not configured): the answers that came are kept, and the next run
    asks only for the missing one. Returns counts only.
    """
    key = sorted(models)
    if len(key) != 2 or key[0] == key[1]:
        raise ValueError("a pair is two different models")
    pacer = _Pacer(pace_s, clock, sleep)
    counts = {"prepared": 0, "failed": 0, "gone": 0, "already": 0}
    for entry in _entries(data):
        if entry.get("skip"):
            continue
        pair = next((p for p in entry["pairs"] if p.get("models") == key), None)
        if pair is not None and _prepared(pair):
            counts["already"] += 1
            continue
        if limit is not None and counts["prepared"] + counts["failed"] >= limit:
            break
        question = text_of(entry["trace"])
        if question is None:  # forgotten or purged since it was drawn
            counts["gone"] += 1
            continue
        if pair is None:
            pair = {"models": key, "answers": {}, "shown": None, "pick": None, "labelled": None}
            entry["pairs"].append(pair)
        pair.setdefault("answers", {})
        for model in models:
            if model in pair["answers"]:
                continue
            pacer.wait(model)
            trace = answer(question, model)
            pacer.called(model)
            if trace:
                pair["answers"][model] = trace
        if _whole(pair):
            pair["shown"] = blind_order(entry["trace"], key, seed=data.get("seed", SEED))
            counts["prepared"] += 1
        else:
            counts["failed"] += 1
        save_to(data)
    return counts


# ------------------------------------------------------------------ labelling
HELP = """\
  which answer is better?
    a   answer A          b   answer B
    t   about the same    x   both bad
    s   skip this question (it needs an earlier conversation, is unclear, or is private)
    <   back to the one before    ?   this list    q   stop for now (every pick is kept)"""
PROMPT = "a / b / t (about the same) / x (both bad) / s (skip) / < / ? / q > "


def _clip(text: str, limit: int) -> str:
    flat = text.strip()
    if len(flat) <= limit:
        return flat
    return flat[:limit] + f" [... {len(flat) - limit} more characters]"


def label_session(
    data: dict,
    *,
    text_of: Callable[[str], str | None],
    answer_of: Callable[[str], str | None],
    ask: Callable[[str], str],
    say: Callable[[str], None],
    save_to: Callable[[dict], Any],
    today: str | None = None,
) -> dict[str, int]:
    """The owner judges each prepared pair, blind, one at a time; saved after every answer.

    No model's name is ever said here. Returns counts only.
    """
    today = today or time.strftime("%Y-%m-%d")
    todo = [
        (entry, pair)
        for entry in _entries(data)
        if not entry.get("skip")
        for pair in entry["pairs"]
        if _prepared(pair) and pair.get("pick") is None
    ]
    judged: set[int] = set()
    skipped: set[int] = set()
    position = 0
    while position < len(todo):
        entry, pair = todo[position]
        question = text_of(entry["trace"])
        texts = [answer_of(pair["answers"][model]) for model in pair["shown"]]
        if question is None or any(t is None for t in texts):  # forgotten since: nothing to show
            position += 1
            continue
        say(
            f"\n[{position + 1}/{len(todo)}]  ({entry.get('source', '?')})\n"
            f"Question:\n  {_clip(question, QUESTION_CHARS)}"
        )
        for letter, text in zip("AB", texts, strict=True):
            say(f"\n===== Answer {letter} =====\n{_clip(text or '', ANSWER_CHARS)}")
        word = ask(PROMPT).strip().lower()
        picks = {"a": pair["shown"][0], "b": pair["shown"][1], "t": TIE, "x": BOTH_BAD}
        if word in {"q", "quit"}:
            break
        if word in {"?", "help"}:
            say(HELP)
            continue
        if word in {"<", "back"}:
            position = max(0, position - 1)
            continue
        if word in {"s", "skip"}:
            entry["skip"] = True
            pair["pick"] = None
            judged.discard(id(pair))
            skipped.add(id(entry))
        elif word in picks:
            entry["skip"] = False
            skipped.discard(id(entry))
            pair["pick"] = picks[word]
            pair["labelled"] = today
            judged.add(id(pair))
        else:
            say("  not one of the choices: ? lists them")
            continue
        save_to(data)
        position += 1
    left = sum(
        1
        for entry in _entries(data)
        if not entry.get("skip")
        for pair in entry["pairs"]
        if _prepared(pair) and pair.get("pick") is None
    )
    return {"judged": len(judged), "skipped": len(skipped), "left": left}


# ------------------------------------------------------------------ scoring
def _two_sided(wins: int, losses: int) -> float:
    """Two-sided sign test (binomial, p = 0.5, ties dropped)."""
    n = wins + losses
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, k) for k in range(max(wins, losses), n + 1)) / 2**n
    return min(1.0, 2 * tail)


def _judged_in(data: Mapping[str, Any], part: str) -> list[tuple[dict, dict]]:
    if part not in PARTS:
        raise ValueError(f"part must be one of {', '.join(PARTS)}")
    return [
        (entry, pair)
        for entry in _entries(data)
        if entry.get("part") == part and not entry.get("skip")
        for pair in entry["pairs"]
        if _judged(pair)
    ]


def score(data: Mapping[str, Any], part: str) -> list[dict[str, Any]]:
    """Per pair of models in one part: wins, ties, both bad, a sign test. Never an entry."""
    groups: dict[tuple[str, ...], list[dict]] = {}
    for _, pair in _judged_in(data, part):
        groups.setdefault(tuple(pair["models"]), []).append(pair)
    out = []
    for models, pairs in sorted(groups.items()):
        first, second = models
        picks = Counter(p["pick"] for p in pairs)
        wins = {first: picks[first], second: picks[second]}
        p = _two_sided(wins[first], wins[second])
        leader = None
        if p <= 0.05 and wins[first] != wins[second]:
            leader = first if wins[first] > wins[second] else second
        out.append(
            {
                "models": list(models),
                "judged": len(pairs),
                "wins": wins,
                "ties": picks[TIE],
                "both_bad": picks[BOTH_BAD],
                "first_shown_won": sum(1 for q in pairs if q["pick"] == q["shown"][0]),
                "p": round(p, 4),
                "leader": leader,
            }
        )
    return out


def set_hash(data: Mapping[str, Any], part: str) -> str:
    """One part's identity: its judged pairs and their picks. Comparable only at the same hash."""
    kept = sorted([e["trace"], q["models"], q["pick"]] for e, q in _judged_in(data, part))
    encoded = json.dumps(kept, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def status(data: Mapping[str, Any] | None) -> dict[str, Any]:
    """Counts only: safe to print anywhere."""
    if data is None:
        return {"drawn": 0}
    entries = _entries(data)
    judged = {part: len(_judged_in(data, part)) for part in PARTS}
    return {
        "drawn": len(entries),
        "drawn_on": data.get("drawn"),
        "by_part": dict(sorted(Counter(e.get("part") for e in entries).items())),
        "by_source": dict(sorted(Counter(e.get("source") for e in entries).items())),
        "skipped": sum(1 for e in entries if e.get("skip")),
        "prepared": sum(1 for e in entries for p in e["pairs"] if _prepared(p)),
        "judged": judged,
        "forgotten": sum(
            1 for e in data.get("entries", ()) if isinstance(e, dict) and FORGOTTEN in e
        ),
        "hash": {part: set_hash(data, part)[:12] for part in PARTS if judged[part]},
    }


def record_line(
    data: Mapping[str, Any],
    part: str,
    *,
    note: str,
    now: float | None = None,
    commit: str | None = None,
) -> dict[str, Any]:
    """One content-free line for ``eval/results/quality.jsonl``: ids of models and counts."""
    stamp = time.time() if now is None else now
    return {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(stamp)),
        "part": part,
        "hash": set_hash(data, part),
        "judged": len(_judged_in(data, part)),
        # Who judged: the owner at `vesper quality label`, or another at the owner's word
        # (``labelled_by``, 2026-12-01: Claude judged the first set).
        "judged_by": sorted({q.get("labelled_by", "owner") for _, q in _judged_in(data, part)}),
        "pairs": score(data, part),
        "commit": commit,
        "note": note,
    }


def append(line: Mapping[str, Any], path: Path | None = None) -> Path:
    path = path or results_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as out:
        out.write(json.dumps(line, sort_keys=True) + "\n")
    return path
