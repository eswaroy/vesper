"""The held-out golden slice (Phase 6): the owner's own requests, labelled by the owner, never
seen by a session that tunes vesper.

The visible golden set (``golden/phase-1.yaml``) has been read, extended and, in practice, tuned
against for twenty-seven versions. A held-out slice catches that overfitting only if nobody who
tunes ever looks at it (evaluation skill, section 1), so this one is built so that no session
can:

- **Drawn from real requests**, by a seeded, stratified sample of the trace store: the owner's
  live typed and spoken requests, split by what vesper did with them (so dispatches, model
  answers and the rest are all present), and their imported chat history (the real distribution
  of what they ask an assistant). NORMAL only (an unrated row is left out), one per distinct
  text, never a request the visible set already holds (compared by the stored text hash, so no
  words are read to draw).
- **Labelled by the owner** at their own terminal (``vesper holdout label``), with vesper's own
  decision hidden so it cannot anchor the answer. A session never runs it: it prints the
  owner's words, and it refuses without a terminal.
- **No words in the file.** ``data/eval/held-out/held-out.json`` keeps trace ids, text hashes
  and labels only. The words are read from the encrypted trace store when the slice is scored,
  so it is no less protected than the history, and ``vesper forget`` / ``vesper purge`` take an
  entry's words with its trace (``forget`` also leaves a tombstone in the file: it is one of the
  private labelled sets that command cleans). Never committed: git keeps its hash and its scores.
- **Reported in aggregate only** (``eval/report.format_sealed``): never an entry, its id or its
  words, in text or JSON. A wrong decision on it is found by sampling new requests into the
  visible set, never by looking.

Scoring it is off the always-run path: ``vesper eval`` only.
"""

import hashlib
import json
import random
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.core import paths
from vesper.eval.golden import ROUTES, GoldenEntry, GoldenSet

KIND = "vesper held-out golden slice"
FORMAT = 1
SEED = 20261004  # the day the slice was designed; recorded in the file, so a draw can be repeated
# What is drawn: (stratum, how many). A live stratum short of its share leaves the rest to the
# imported history, which is last and never short (3,859 distinct requests on 2026-10-04).
STRATA: tuple[tuple[str, int], ...] = (
    ("live-dispatched", 30),
    ("live-model", 20),
    ("live-other", 15),
    ("imported", 35),
)
# Where a person types or speaks a request (`ui`, `ui_voice`: the local web page, 2026-10-04).
# Read only when a slice is drawn, which happens once: an existing slice is never redrawn.
PERSON = ("cli", "shell", "voice", "hotkey", "ui", "ui_voice", "ui_remote", "ui_remote_voice",
          "signal", "telegram", "telegram_voice", "vscode")  # fmt: skip
_SOURCES = {"cli": "typed", "shell": "typed", "hotkey": "typed", "voice": "spoken",
            "ui": "typed", "ui_voice": "spoken", "ui_remote": "typed",
            "ui_remote_voice": "spoken", "signal": "typed", "telegram": "typed",
            "telegram_voice": "spoken", "vscode": "typed"}  # fmt: skip


def source_of(entry_point: str) -> str:
    """typed | spoken: how a person's request came (eval/quality.py draws by it too)."""
    return _SOURCES[entry_point]


OWN_COMMANDS = frozenset(
    {
        "vesper.undo",
        "humanize.review",
        "profile.learn",
        "profile.review",
        "conversation.resume",  # the page's Continue: a press, read as context only
        "corpus.index",
        "conversations.index",
        "google.auth",
        "evals.run",
        "reader.teach",  # top-tier C3: the reader's teacher pass
        "factory.propose",
        "factory.approve",
        "factory.rollback",
        "remote.on",
        "remote.off",
        "remote.pair",
        "remote.voice_on",
        "remote.voice_off",
        "remote.stay",
        "remote.startup",
        "remote.revoke",
        "remote.push",
        "remote.passkey",
        "remote.app_setup",  # top-tier E6: the Android wrapper's kit
        "remote.app_build",  # and its build
        "preferences.train",  # top-tier C5: the reward head
        "inbox.capture",
        "recover.settle",  # W03: the owner settled an interrupted operation
    }
)
SKIP = "skip"
FORGOTTEN = "forgotten"  # what `vesper forget` leaves in place of an entry (safety/retention.py)
SHOWN_CHARS = 700  # a pasted traceback is judged by its start


class HeldOutError(ValueError):
    """The held-out file is not one this code wrote."""


def default_path() -> Path:
    return paths.data_dir() / "eval" / "held-out" / "held-out.json"


# ------------------------------------------------------------------ drawing
@dataclass(frozen=True, slots=True)
class Candidate:
    trace: str
    text_hash: str
    stratum: str
    source: str  # typed | spoken | imported: shown to the owner; the stratum never is


def _stratum(route: str | None, executed: str | None) -> str:
    """What vesper did with a live request, from stored columns. Used to draw, never shown."""
    if route in {"tool", "action", "composite"}:
        return "live-dispatched"
    if route in {"model", "cache"}:
        return "live-model"
    if route is None and executed:
        if "@" in executed:
            return "live-dispatched"
        if "/" in executed:  # `vesper ask`: a provider answered
            return "live-model"
    return "live-other"


def candidates(conn: Any, *, exclude_hashes: Iterable[str] = ()) -> dict[str, list[Candidate]]:
    """Every request that may be drawn, by stratum. Reads ids, hashes and routes, never words."""
    seen = set(exclude_hashes)
    pools: dict[str, list[Candidate]] = {name: [] for name, _ in STRATA}
    marks = ", ".join("?" for _ in PERSON)
    live = conn.execute(
        "SELECT id, text_hash, route, executed, entry_point FROM traces_live "  # noqa: S608 - placeholders only
        f"WHERE parent_id IS NULL AND entry_point IN ({marks}) "
        "AND raw_text IS NOT NULL AND raw_text != '' AND text_hash IS NOT NULL "
        "AND sensitivity = 'NORMAL' "
        "AND json_extract(coalesce(implicit_signals, '{}'), '$.compare') IS NULL "
        "AND coalesce(executed, '') NOT LIKE 'maintenance.%' ORDER BY ts",
        PERSON,
    ).fetchall()
    for trace, text_hash, route, executed, entry_point in live:
        if (executed or "") in OWN_COMMANDS or text_hash in seen:
            continue
        seen.add(text_hash)
        pools[_stratum(route, executed)].append(
            Candidate(trace, text_hash, _stratum(route, executed), _SOURCES[entry_point])
        )
    imported = conn.execute(
        "SELECT id, text_hash FROM traces WHERE is_bootstrap = 1 AND parent_id IS NULL "
        "AND raw_text IS NOT NULL AND raw_text != '' AND text_hash IS NOT NULL "
        "AND sensitivity = 'NORMAL' ORDER BY ts"
    ).fetchall()
    for trace, text_hash in imported:
        if text_hash in seen:
            continue
        seen.add(text_hash)
        pools["imported"].append(Candidate(trace, text_hash, "imported", "imported"))
    return pools


def draw(pools: Mapping[str, Sequence[Candidate]], *, seed: int = SEED) -> list[Candidate]:
    """A seeded, stratified sample, shuffled so the owner never labels one stratum in a row."""
    rng = random.Random(seed)  # noqa: S311 - a reproducible sample, not a secret
    chosen: list[Candidate] = []
    short = 0
    for name, size in STRATA:
        pool = sorted(pools.get(name, ()), key=lambda c: c.trace)  # independent of query order
        want = size + (short if name == "imported" else 0)
        take = min(want, len(pool))
        chosen.extend(rng.sample(pool, take))
        if name != "imported":
            short += want - take
    rng.shuffle(chosen)
    return chosen


def new_slice(chosen: Sequence[Candidate], *, seed: int = SEED, now: float | None = None) -> dict:
    return {
        "kind": KIND,
        "format": FORMAT,
        "seed": seed,
        "drawn": time.strftime("%Y-%m-%d", time.localtime(time.time() if now is None else now)),
        "entries": [
            {
                "trace": c.trace,
                "text_hash": c.text_hash,
                "stratum": c.stratum,
                "source": c.source,
                "label": None,
            }
            for c in chosen
        ],
    }


# ------------------------------------------------------------------ the file
def load(path: Path | None = None) -> dict | None:
    """The slice, or None when none has been drawn. Raises HeldOutError on a foreign file."""
    path = path or default_path()
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise HeldOutError(f"{path} is not JSON: {error}") from None
    if not isinstance(data, dict) or data.get("kind") != KIND:
        raise HeldOutError(f"{path} is not a held-out slice vesper wrote")
    if data.get("format") != FORMAT or not isinstance(data.get("entries"), list):
        raise HeldOutError(f"{path} has a format this code does not read")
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


def _labelled(entry: Mapping[str, Any]) -> bool:
    return isinstance(entry.get("label"), dict)


def slice_hash(data: Mapping[str, Any]) -> str:
    """The slice's identity: its labelled entries and their labels, not the file's layout.

    Results are comparable only between runs with the same hash; a label added, changed or
    forgotten makes a new slice (eval/results.py records which one each number came from).
    """
    kept = [[e["trace"], e["label"]] for e in _entries(data) if _labelled(e)]
    encoded = json.dumps(kept, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def status(data: Mapping[str, Any] | None) -> dict[str, Any]:
    """Counts only: safe to print anywhere."""
    if data is None:
        return {"drawn": 0}
    entries = _entries(data)
    labelled = [e for e in entries if _labelled(e)]
    kinds = Counter(_kind(e["label"]) for e in labelled)
    return {
        "drawn": len(entries),
        "drawn_on": data.get("drawn"),
        "labelled": len(labelled),
        "skipped": sum(1 for e in entries if e.get("label") == SKIP),
        "unlabelled": sum(1 for e in entries if e.get("label") is None),
        "forgotten": sum(
            1 for e in data.get("entries", ()) if isinstance(e, dict) and FORGOTTEN in e
        ),
        "by_kind": dict(sorted(kinds.items())),
        "by_stratum": dict(sorted(Counter(e["stratum"] for e in entries).items())),
        "hash": slice_hash(data)[:12] if labelled else None,
    }


def _kind(label: Mapping[str, Any]) -> str:
    """dispatch | model | wish | clarify: what a label asks for, without which capability."""
    return "dispatch" if label.get("verdict") == "dispatch" else str(label.get("route", "?"))


# ------------------------------------------------------------------ scoring
def store_texts(conn: Any) -> Callable[[str], str | None]:
    """The words of a trace, read when the slice is scored or labelled; None once forgotten."""

    def text_of(trace: str) -> str | None:
        row = conn.execute("SELECT raw_text FROM traces WHERE id = ?", (trace,)).fetchone()
        return row[0] if row and row[0] else None

    return text_of


@dataclass(frozen=True, slots=True)
class Sealed:
    """The slice ready to score, and what could not be (counts only)."""

    golden: GoldenSet
    hash: str
    gone: int  # labelled, but the trace was forgotten or purged since
    stale: int  # labelled with a capability that is no longer registered


def to_golden(
    data: Mapping[str, Any],
    text_of: Callable[[str], str | None],
    *,
    known: Iterable[str] = (),
    source: Path | None = None,
) -> Sealed:
    """A sealed GoldenSet over the labelled entries (eval/runner.py scores it, routing only)."""
    known_ids = set(known)
    entries: list[GoldenEntry] = []
    gone = stale = 0
    for number, entry in enumerate(e for e in _entries(data) if _labelled(e)):
        label = entry["label"]
        problems = validate_label(label)
        if problems:  # counted problems would hide a hand edit; stopping shows it
            raise HeldOutError(f"held-out entry {number}: " + "; ".join(problems))
        capability = label.get("capability")
        if capability and known_ids and capability not in known_ids:
            stale += 1
            continue
        text = text_of(entry["trace"])
        if text is None:
            gone += 1
            continue
        entries.append(
            GoldenEntry(
                id=f"held-{number:03d}",
                request=text,
                verdict=label["verdict"],
                capability=capability,
                provenance=entry.get("stratum", ""),
                route=label.get("route"),
            )
        )
    golden = GoldenSet(
        entries=tuple(entries), source=source or default_path(), version=FORMAT, sealed=True
    )
    return Sealed(golden, slice_hash(data), gone, stale)


# ------------------------------------------------------------------ labelling
HELP = """\
  type what vesper should do with this request:
    a capability's id, or the start of one (doc.c = doc.convert): it should run that
    m   a model should answer it (a question, or a request for text)
    w   the wish list: an instruction nothing in vesper does yet
    c   it should ask you which capability you meant (a genuinely close call)
    s   skip it (unclear, mis-heard, or you would rather not)
    b   back to the one before    ?   list the capabilities    q   stop for now (kept)"""


def parse_answer(answer: str, capability_ids: Sequence[str]) -> tuple[str, Any]:
    """(kind, value): ("label", label) | ("skip"|"back"|"help"|"quit", None) | ("again", why)."""
    word = answer.strip().lower()
    simple = {
        "m": ("label", {"verdict": "no_capability", "route": "model"}),
        "model": ("label", {"verdict": "no_capability", "route": "model"}),
        "w": ("label", {"verdict": "no_capability", "route": "wish"}),
        "wish": ("label", {"verdict": "no_capability", "route": "wish"}),
        "c": ("label", {"verdict": "clarify", "route": "clarify"}),
        "clarify": ("label", {"verdict": "clarify", "route": "clarify"}),
        "s": ("skip", None),
        "skip": ("skip", None),
        "b": ("back", None),
        "back": ("back", None),
        "?": ("help", None),
        "help": ("help", None),
        "q": ("quit", None),
        "quit": ("quit", None),
    }
    if word in simple:
        return simple[word]
    if not word:
        return "again", "nothing typed: ? lists the choices"
    exact = [c for c in capability_ids if c.lower() == word]
    matches = exact or [c for c in capability_ids if c.lower().startswith(word)]
    if len(matches) == 1:
        return "label", {"verdict": "dispatch", "capability": matches[0]}
    if not matches:
        return "again", f"no capability starts with {word!r}: ? lists them"
    return "again", "more than one fits: " + ", ".join(sorted(matches)[:8])


def _clip(text: str) -> str:
    flat = text.strip()
    if len(flat) <= SHOWN_CHARS:
        return flat
    return flat[:SHOWN_CHARS] + f" [... {len(flat) - SHOWN_CHARS} more characters]"


def label_session(
    data: dict,
    *,
    text_of: Callable[[str], str | None],
    capabilities: Mapping[str, str],
    ask: Callable[[str], str],
    say: Callable[[str], None],
    save_to: Callable[[dict], Any],
    redo: bool = False,
    today: str | None = None,
) -> dict[str, int]:
    """The owner labels the drawn requests, one at a time, saved after every answer.

    ``capabilities`` maps every resolvable capability's id to its one-line description (for
    ``?``). vesper's own decision about a request is never shown. Returns counts only.
    """
    today = today or time.strftime("%Y-%m-%d")
    ids = sorted(capabilities)
    entries = _entries(data)
    todo = [e for e in entries if redo or e.get("label") is None]
    done = 0
    position = 0
    while position < len(todo):
        entry = todo[position]
        text = text_of(entry["trace"])
        if text is None:  # forgotten or purged since it was drawn: nothing to show
            position += 1
            continue
        say(f"\n[{position + 1}/{len(todo)}]  ({entry.get('source', '?')})\n  {_clip(text)}")
        kind, value = parse_answer(ask("> "), ids)
        if kind == "quit":
            break
        if kind == "help":
            say(HELP)
            say("\n".join(f"    {c:28} {capabilities[c]}" for c in ids))
            continue
        if kind == "again":
            say(f"  {value}")
            continue
        if kind == "back":
            position = max(0, position - 1)
            continue
        entry["label"] = value if kind == "label" else SKIP
        entry["labelled"] = today
        save_to(data)
        done += 1
        position += 1
    left = sum(1 for e in entries if e.get("label") is None)
    return {"answered": done, "left": left}


def validate_label(label: Any) -> list[str]:
    """Problems with one stored label (the labeller writes only good ones; a hand edit may not)."""
    if label in (None, SKIP):
        return []
    if not isinstance(label, dict):
        return [f"a label must be a mapping, {SKIP!r} or null, not {type(label).__name__}"]
    verdict = label.get("verdict")
    if verdict == "dispatch":
        return [] if label.get("capability") else ["a dispatch label names no capability"]
    if verdict in {"no_capability", "clarify"} and label.get("route") in ROUTES:
        return []
    return [f"label {label!r} is not one the labeller writes"]
