"""Anticipation (signature capability S11): answers ready before they are asked.

**A linear model, not a generative one.** A multinomial logistic regression over the owner's own
history (the trace store's rows, read-only) predicts the capability asked for within ``HOLD_S``
of a request from the time of day, whether it is a weekend and the request just finished. It is
trained by ``vesper anticipate train`` or the night shift, and kept as plain JSON: capability ids
and numbers, never a word of a request.

**Only what is provably safe runs ahead**, and the executor enforces it
(``Executor.execute(..., speculative=True)`` refuses anything else before a run folder exists):

- the spec says a TOOL that runs without asking, offline, at most reading files, with no
  required parameter and no store of vesper's it changes (no ``undo_note``);
- and it is on the reviewed list ``AHEAD``: pure reads. Left out on review, though their specs
  pass: ``briefing.give`` (marks the briefing given), ``corpus.reindex`` (writes the index),
  ``browser.read_page`` (reads the screen in front of the owner); and, refused by the spec rule
  too, ``project.standup`` (opening its store creates the folder and the tables).

The result waits in memory for ``HOLD_S`` (5 minutes) for the very next request: used only when
that request runs the same capability with the same parameters, else discarded and counted as
waste. **Off until the owner types ``vesper anticipate on``; never on battery.** Each run ahead is
one content-free line (capability, milliseconds, used or not) in ``data/anticipate/runs.jsonl``;
a request served from one says so in its own row (``decision_detail.anticipated``).
"""

import json
import math
import threading
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

AHEAD = frozenset({
    "calendar.agenda", "code.agent_result", "commitments.list", "factory.proposals",
    "gaps.list", "jobs.list", "learn.history", "models.list", "reminders.list",
    "system.power_status", "triggers.list",
})  # fmt: skip
# Parameters that carry only the words that asked ("nothing to fill in", or a word a needs rule
# looked for): the handler never reads them, so they never change the result (a test reads each
# handler's body to hold this). A run ahead matches a request on every other parameter, with the
# spec's defaults filled in.
WORDS_ONLY = {
    "reminders.list": {"asked"}, "gaps.list": {"request", "asked"},
    "models.list": {"request", "about"}, "triggers.list": {"request", "asked"},
    "jobs.list": {"request"}, "factory.proposals": {"request", "asked"},
    "code.agent_result": {"asked"}, "system.power_status": {"request"},
}  # fmt: skip
OTHER = "other"
HOLD_S = 5 * 60  # a result run ahead waits this long for the very next request
THRESHOLD = 0.5
MIN_EXAMPLES = 30
MIN_PER_CLASS = 5
WINDOW_DAYS = 90


class SpeculationRefused(RuntimeError):
    """A capability that may not run ahead of a request. Nothing ran."""


def refusal(spec: Any) -> str:
    """Why ``spec`` may not run ahead; empty when it may (the executor's check)."""
    from vesper.capabilities.spec import CapabilityClass, Confirmation
    from vesper.core.enums import SideEffectLevel

    if spec.id not in AHEAD:
        return f"{spec.id} is not on the reviewed list of pure reads"
    if spec.capability_class is not CapabilityClass.TOOL:
        return f"{spec.id} is not a TOOL"
    if spec.side_effects not in (SideEffectLevel.NONE, SideEffectLevel.FILESYSTEM_READ):
        return f"{spec.id} changes something ({spec.side_effects})"
    if spec.confirmation is not Confirmation.AUTO:
        return f"{spec.id} asks first"
    if spec.requires_network:
        return f"{spec.id} uses the network"
    if spec.input_schema.get("required"):
        return f"{spec.id} needs words to run"
    if getattr(spec, "undo_note", None):
        return f"{spec.id} changes a store of vesper's"
    return ""


# ------------------------------------------------------------------ the owner's switch
def _folder() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "anticipate"


def is_on() -> bool:
    try:
        return bool(json.loads((_folder() / "settings.json").read_text("utf-8")).get("on"))
    except (OSError, ValueError):
        return False


def set_on(on: bool) -> None:
    folder = _folder()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "settings.json").write_text(json.dumps({"on": on}), encoding="utf-8")


def on_battery() -> bool:
    """A power state that cannot be read counts as battery (as the night shift does)."""
    from vesper.core import power

    state = power.read()
    return state is None or state.on_battery


def _now() -> float:
    return time.time()


# ------------------------------------------------------------------ the features
def _label(executed: str | None) -> str:
    capability = (executed or "").split("@", 1)[0]
    return capability if capability in AHEAD else OTHER


def _features(when: float, previous: str) -> list[float]:
    """The moment a request finished and what it was: the time of day (as a circle and in
    four-hour bins), whether it is a weekend, and the request just done (a pure read by name,
    anything else as one)."""
    moment = datetime.fromtimestamp(when)
    hour = moment.hour + moment.minute / 60
    turn = 2 * math.pi * hour / 24
    bins = [1.0 if int(hour // 4) == b else 0.0 for b in range(6)]
    vocabulary = [*sorted(AHEAD), OTHER]
    before = _label(previous)
    return [math.sin(turn), math.cos(turn), *bins, 1.0 if moment.weekday() >= 5 else 0.0,
            *[1.0 if before == v else 0.0 for v in vocabulary]]  # fmt: skip


def _rows(conn: Any, since: float, until: float) -> list[Any]:
    return conn.execute(
        "SELECT ts, executed, params_json FROM traces WHERE parent_id IS NULL "
        "AND is_bootstrap = 0 AND is_shadow = 0 AND executed IS NOT NULL "
        "AND ts >= ? AND ts < ? ORDER BY ts",
        (since, until),
    ).fetchall()


def _soon(before: Any, after: Any) -> str:
    """What the model learns to say after ``before``: the request that came next, when it came
    within ``HOLD_S`` (a result run ahead waits no longer), else nothing worth running."""
    if after is None or after["ts"] - before["ts"] > HOLD_S:
        return OTHER
    return _label(after["executed"])


def _examples(rows: list[Any]) -> tuple[list[list[float]], list[str]]:
    """One example per request: its moment and name, and what was asked within minutes after."""
    features, labels = [], []
    for index, row in enumerate(rows):
        following = rows[index + 1] if index + 1 < len(rows) else None
        features.append(_features(row["ts"], row["executed"]))
        labels.append(_soon(row, following))
    return features, labels


# ------------------------------------------------------------------ the model
@dataclass(frozen=True, slots=True)
class Guess:
    capability: str | None  # None: nothing to run ahead ("other", or not sure enough)
    probability: float


@dataclass(slots=True)
class Model:
    classes: list[str]
    coef: list[list[float]]
    intercept: list[float]
    examples: int
    trained_at: float

    def predict(self, *, when: float, previous: str) -> Guess:
        """What will be asked within ``HOLD_S`` of a request ``previous`` finished at ``when``."""
        import numpy as np

        x = np.asarray(_features(when, previous))
        scores = np.asarray(self.coef) @ x + np.asarray(self.intercept)
        if len(self.classes) == 2:  # sklearn keeps one row for two classes
            scores = np.asarray([0.0, float(scores[0])])
        exp = np.exp(scores - scores.max())
        probabilities = exp / exp.sum()
        best = int(probabilities.argmax())
        name, probability = self.classes[best], float(probabilities[best])
        if name == OTHER or probability < THRESHOLD:
            return Guess(None, probability)
        return Guess(name, probability)

    def as_dict(self) -> dict[str, Any]:
        return {"classes": self.classes, "coef": self.coef, "intercept": self.intercept,
                "examples": self.examples, "trained_at": self.trained_at}  # fmt: skip


def train(conn: Any, *, now: float | None = None) -> Model | None:
    """The model from the last ``WINDOW_DAYS`` of the owner's requests; None with too little."""
    from sklearn.linear_model import LogisticRegression

    now = now if now is not None else _now()
    features, labels = _examples(_rows(conn, now - WINDOW_DAYS * 86400, now))
    counts = Counter(labels)
    usable = [c for c in counts if c != OTHER and counts[c] >= MIN_PER_CLASS]
    if len(labels) < MIN_EXAMPLES or not usable or len(counts) < 2:
        return None
    fitted = LogisticRegression(max_iter=2000, C=1.0).fit(features, labels)
    classes = [str(c) for c in fitted.classes_]  # plain names, never numpy's
    return Model(classes, fitted.coef_.tolist(), fitted.intercept_.tolist(), len(labels), now)


def save(model: Model) -> None:
    folder = _folder()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "model.json").write_text(json.dumps(model.as_dict()), encoding="utf-8")


_LOADED: dict[str, Any] = {}


def loaded() -> Model | None:
    path = _folder() / "model.json"
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        return None
    if _LOADED.get("stamp") != stamp:
        data = json.loads(path.read_text(encoding="utf-8"))
        _LOADED.update(stamp=stamp, model=Model(**data))
    return _LOADED["model"]


# ------------------------------------------------------------------ running ahead
@dataclass(slots=True)
class Slot:
    capability: str
    params: str
    execution: Any
    made_at: float
    ran_ms: float

    @property
    def age_ms(self) -> float:
        return (_now() - self.made_at) * 1000


_lock = threading.Lock()
_slot: list[Slot] = []


def reset() -> None:
    with _lock:
        _slot.clear()


def shape(spec: Any, params: Any) -> str:
    """What decides a capability's result: its parameters with the spec's defaults filled in and
    the words-only ones left out. A run ahead serves a request only when the two agree."""
    properties = (spec.input_schema or {}).get("properties") or {}
    filled = {name: rule.get("default") for name, rule in properties.items()
              if isinstance(rule, dict) and "default" in rule}  # fmt: skip
    filled.update(params or {})
    for name in WORDS_ONLY.get(spec.id, ()):
        filled.pop(name, None)
    return json.dumps(filled, sort_keys=True, default=str)


def _log(slot: Slot, used: bool) -> None:
    folder = _folder()
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "runs.jsonl").open("a", encoding="utf-8") as log:
        log.write(json.dumps({"at": slot.made_at, "capability": slot.capability,
                              "ms": round(slot.ran_ms, 1), "used": used}) + "\n")  # fmt: skip


def run_ahead(spec: Any, params: dict[str, Any], executor: Any, *, wait: bool = False) -> None:
    """Run ``spec`` ahead (the executor refuses anything that is not a pure local read) and keep
    the result for the next request."""

    def work() -> None:
        started = time.perf_counter()
        try:
            execution = executor.execute(spec, params, speculative=True)
        except Exception:  # noqa: BLE001 - a run ahead that fails is simply not there
            return
        if not execution.succeeded:
            return
        slot = Slot(spec.id, shape(spec, params), execution, _now(),
                    (time.perf_counter() - started) * 1000)  # fmt: skip
        with _lock:
            _slot[:] = [slot]

    if wait:
        work()
    else:
        threading.Thread(target=work, name="vesper-anticipate", daemon=True).start()


def take(spec: Any, params: Any) -> Slot | None:
    """The result run ahead, when it is for exactly this (the same capability and ``shape``) and
    still fresh; taken once."""
    with _lock:
        slot = _slot[0] if _slot else None
        if slot is None or slot.capability != spec.id or slot.params != shape(spec, params):
            return None
        _slot.clear()
    if slot.age_ms > HOLD_S * 1000:
        _log(slot, used=False)
        return None
    _log(slot, used=True)
    return slot


def discard() -> None:
    """The result nobody asked for: gone, counted as waste."""
    with _lock:
        slot = _slot[0] if _slot else None
        _slot.clear()
    if slot is not None:
        _log(slot, used=False)


def after(previous: str, registry: Any, executor: Any, *, wait: bool = False) -> str | None:
    """After a request: discard what was not used, predict the next one, and run it ahead when
    it is on, plugged in, sure enough and safe. Returns the capability started, if any."""
    discard()
    if not is_on() or on_battery():
        return None
    model = loaded()
    if model is None:
        return None
    guess = model.predict(when=_now(), previous=previous)
    if guess.capability is None:
        return None
    spec = registry.by_id.get(guess.capability) if registry is not None else None
    if spec is None or refusal(spec):
        return None
    run_ahead(spec, {}, executor, wait=wait)
    return spec.id


def afterwards(run_request: Callable[..., Any]) -> Callable[..., Any]:
    """Around ``run_request``: after each request, the next one may be run ahead (S11)."""
    from functools import wraps

    @wraps(run_request)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        outcome = run_request(*args, **kwargs)
        from vesper.core.enums import TOURS

        if kwargs.get("entry_point") not in TOURS and is_on():  # a tour's requests are not use
            import contextlib

            with contextlib.suppress(Exception):  # anticipation is a help, never a failure
                resolution = getattr(outcome, "resolution", None)
                capability = getattr(getattr(resolution, "capability", None), "id", None)
                done = str(getattr(outcome, "status", "")) == "executed"
                after((capability if done else None) or OTHER, kwargs.get("registry"),
                      kwargs.get("executor"))  # fmt: skip
        return outcome

    return wrapped


# ------------------------------------------------------------------ what it is worth
def report() -> dict[str, Any]:
    path = _folder() / "runs.jsonl"
    rows = []
    if path.is_file():
        rows = [json.loads(line) for line in path.read_text("utf-8").splitlines() if line]
    hits = sum(1 for r in rows if r.get("used"))
    wasted = [r for r in rows if not r.get("used")]
    return {"runs": len(rows), "hits": hits, "wasted": len(wasted),
            "wasted_ms": round(sum(r.get("ms", 0) for r in wasted), 1),
            "hit_rate": round(hits / len(rows), 3) if rows else None}  # fmt: skip


def replay(conn: Any, registry: Any, *, now: float | None = None,
           days: int = 30) -> dict[str, Any]:  # fmt: skip
    """The model trained on everything before the last ``days``, played over those days: after
    each request, would it have run something ahead, and did the next request (within
    ``HOLD_S``) then ask for exactly that, with the same ``shape``? Counts only."""
    now = now if now is not None else _now()
    start = now - days * 86400
    model = train(conn, now=start)
    rows = _rows(conn, start, now)
    found = {"requests": len(rows), "runs": 0, "hits": 0, "wasted": 0, "hit_rate": 0.0,
             "trained_on": model.examples if model else 0}  # fmt: skip
    if model is None:
        return found
    for index, row in enumerate(rows):
        guess = model.predict(when=row["ts"], previous=row["executed"])
        spec = registry.by_id.get(guess.capability) if guess.capability else None
        if spec is None or refusal(spec):
            continue
        found["runs"] += 1
        following = rows[index + 1] if index + 1 < len(rows) else None
        asked = _soon(row, following) == spec.id
        params = json.loads(following["params_json"] or "{}") if asked else None
        if asked and shape(spec, params) == shape(spec, {}):
            found["hits"] += 1
        else:
            found["wasted"] += 1
    found["hit_rate"] = round(found["hits"] / found["runs"], 3) if found["runs"] else 0.0
    return found


def overview() -> dict[str, Any]:
    """What the page shows: the switch, the model, the runs; never a request's words."""
    model = None
    try:
        found = loaded()
        if found is not None:
            model = {"examples": found.examples, "trained_at": found.trained_at,
                     "capabilities": [c for c in found.classes if c != OTHER]}  # fmt: skip
    except (OSError, ValueError, TypeError):
        model = None
    on = is_on()
    return {"on": on, "model": model, "report": report(),
            "commands": ["vesper anticipate off" if on else "vesper anticipate on",
                         "vesper anticipate train", "vesper anticipate replay"]}  # fmt: skip
