"""One learned decision in the notify policy: hold a notice for the digest, or say it now
(top-tier F1, documents/learned-notify.md). Row of the technology table: discriminative (a
logistic regression on a dozen numbers; no model of words, no generative model).

**It can only make vesper quieter.** ``Attention.flush`` asks it only after every rule said
"now"; a held notice is said when the digest window ends (never dropped); urgent kinds are never
asked. With a probability ``EPSILON`` a notice it would hold is said anyway, so its own choices
can be learned from without bias (inverse propensity weights): that is what the rules allowed,
never more. Every decision is logged on the notice with its propensity, numbers only.

**Shadow until its gate passes.** The policy's ``learned`` field is ``shadow`` by default: the
decision is computed and logged, never applied. ``vesper attention learn on`` refuses unless the
saved model's gate passed: at least ``MIN_LABELS`` labelled notices, and on the newest 30% (time
order) at least 90% of what it would hold went unacted on, and it would have held at most 10% of
what was acted on.

**Labels, by rule.** The owner's feedback first ("useful" 1, "too frequent" 0); else a notice
whose kind has a follow-up (``FOLLOW_UPS``) is 1 when a request of the owner's ran that follow-up
within ``FOLLOW_S`` of it being said, 0 once that window passed without one. Kinds with no
follow-up are labelled by feedback only. Read from the trace store's columns, never words.
"""

import json
import math
import random
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np

from vesper.memory.attention import KINDS

EPSILON = 0.05
HOLD_BELOW = 0.2  # held when the chance it is acted on is under this
FOLLOW_S = 30 * 60
MIN_LABELS = 200
NAMES: tuple[str, ...] = (
    *(f"kind={k}" for k in sorted(KINDS)),
    "hour_sin", "hour_cos", "weekend", "delivered_last_hour", "minutes_since_kind",
)  # fmt: skip
# What the owner does next when a notice of this kind was worth saying: capability id prefixes.
FOLLOW_UPS: dict[str, tuple[str, ...]] = {
    "reminder.due": ("reminders.",),
    "calendar.upcoming": ("calendar.", "gcal.", "meeting."),
    "calendar.starting": ("calendar.", "gcal.", "meeting."),
    "ci.finished": ("gh.ci",),
    "training.finished": ("kaggle.",),
    "training.nan": ("kaggle.",),
    "trigger.notice": ("triggers.",),
    "meeting.prepare": ("meeting.",),
    "reply.arrived": ("gmail.", "mail."),
    "dataset.changed": ("data.",),
    "order.result": ("orders.",),
    "page.changed": ("web.watch", "browser."),
}


@dataclass(frozen=True, slots=True)
class Model:
    weights: list[float]
    bias: float
    trained_at: float
    gate: dict = field(default_factory=dict)

    def p(self, x: Sequence[float]) -> float:
        z = float(np.dot(self.weights, x)) + self.bias
        return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, z))))


@dataclass(frozen=True, slots=True)
class Decision:
    p: float | None
    would_hold: bool
    hold: bool
    propensity: float  # the probability of what was done (hold, or say now)
    explored: bool
    mode: str

    def logged(self, x: Sequence[float]) -> str:
        return json.dumps({**asdict(self), "x": [round(v, 6) for v in x], "version": 1})


def features(kind: str, now: float, *, zone: str, delivered_last_hour: int,
             minutes_since_kind: float | None) -> list[float]:  # fmt: skip
    """The numbers a decision sees: the kind, the hour and weekday (in the policy's zone), how
    many notices were just said, and how long since this kind was last said."""
    local = datetime.fromtimestamp(now, ZoneInfo(zone) if zone != "local" else None)
    hour = (local.hour + local.minute / 60) / 24 * 2 * math.pi
    since = 24 * 60 if minutes_since_kind is None else max(0.0, minutes_since_kind)
    values = {f"kind={k}": float(k == kind) for k in KINDS}
    values.update(hour_sin=math.sin(hour), hour_cos=math.cos(hour),
                  weekend=float(local.weekday() >= 5),
                  delivered_last_hour=min(delivered_last_hour, 10) / 10,
                  minutes_since_kind=math.log1p(min(since, 7 * 24 * 60)) / 10)  # fmt: skip
    return [float(values[name]) for name in NAMES]


def decide(model: Model | None, x: Sequence[float], *, mode: str, rng: random.Random,
           epsilon: float = EPSILON) -> Decision:  # fmt: skip
    if model is None:
        return Decision(None, False, False, 1.0, False, mode)
    p = model.p(x)
    would = p < HOLD_BELOW
    if mode != "on" or not would:
        return Decision(round(p, 4), would, False, 1.0, False, mode)
    if rng.random() < epsilon:  # said as the rules allowed: the counterfactual it learns from
        return Decision(round(p, 4), True, False, epsilon, True, mode)
    return Decision(round(p, 4), True, True, 1.0 - epsilon, False, mode)


def fit(rows: Sequence[Sequence[float]], labels: Sequence[int], weights: Sequence[float],
        *, l2: float = 1.0, steps: int = 50) -> Model:  # fmt: skip
    """Weighted logistic regression by Newton's method (weights: 1 / propensity)."""
    x = np.asarray(rows, float)
    x = np.hstack([x, np.ones((len(x), 1))])
    y = np.asarray(labels, float)
    w = np.asarray(weights, float)
    theta = np.zeros(x.shape[1])
    penalty = np.eye(x.shape[1]) * l2
    penalty[-1, -1] = 0.0  # the bias is not shrunk
    for _ in range(steps):
        p = 1.0 / (1.0 + np.exp(-np.clip(x @ theta, -30, 30)))
        gradient = x.T @ (w * (p - y)) + penalty @ theta
        hessian = (x * (w * p * (1 - p))[:, None]).T @ x + penalty
        step = np.linalg.solve(hessian, gradient)
        theta -= step
        if np.abs(step).max() < 1e-8:
            break
    return Model([float(v) for v in theta[:-1]], float(theta[-1]), 0.0)


def label(row: dict, followed: Callable[[str, float, float], bool], *, now: float) -> int | None:
    """1 acted on, 0 not, None not known (yet)."""
    if row.get("feedback") == "useful":
        return 1
    if row.get("feedback") == "too_frequent":
        return 0
    if row.get("state") != "delivered" or not row.get("attempted"):
        return None
    if row["kind"] not in FOLLOW_UPS:
        return None
    said = float(row["attempted"])
    if followed(row["kind"], said, said + FOLLOW_S):
        return 1
    return 0 if now >= said + FOLLOW_S else None


def gate(examples: Sequence[tuple[Sequence[float], int, float]]) -> dict[str, Any]:
    """Time-ordered: fitted on the oldest 70%, judged on the newest 30%."""
    if len(examples) < MIN_LABELS:
        return {"passed": False, "labels": len(examples),
                "why": f"needs {MIN_LABELS} labelled notices, has {len(examples)}"}  # fmt: skip
    cut = int(len(examples) * 0.7)
    train, test = examples[:cut], examples[cut:]
    model = fit([e[0] for e in train], [e[1] for e in train], [1 / e[2] for e in train])
    held = [e for e in test if model.p(e[0]) < HOLD_BELOW]
    acted = [e for e in test if e[1] == 1]
    precision = sum(e[1] == 0 for e in held) / len(held) if held else 0.0
    missed_held = sum(1 for e in acted if model.p(e[0]) < HOLD_BELOW)
    missed = missed_held / len(acted) if acted else 0.0
    passed = bool(held) and precision >= 0.9 and missed <= 0.1
    return {"passed": passed, "labels": len(examples), "test": len(test), "held": len(held),
            "precision": round(precision, 3), "missed": round(missed, 3),
            "ece": round(_ece(model, test), 3),
            "why": "" if passed else "on the newest 30% it would not hold well enough"}  # fmt: skip


def _ece(model: Model, examples: Sequence[tuple[Sequence[float], int, float]]) -> float:
    if not examples:
        return 0.0
    bins: dict[int, list[tuple[float, int]]] = {}
    for x, y, _ in examples:
        p = model.p(x)
        bins.setdefault(min(int(p * 10), 9), []).append((p, y))
    return sum(len(b) * abs(sum(p for p, _ in b) / len(b) - sum(y for _, y in b) / len(b))
               for b in bins.values()) / len(examples)  # fmt: skip


def switch_on(model: Model | None) -> None:
    """``vesper attention learn on``: only a model whose gate passed."""
    if model is None or not model.gate.get("passed"):
        raise ValueError("its gate has not passed (vesper attention learn status says why)")


# ------------------------------------------------------------------ kept as JSON, never a pickle
def default_path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "attention" / "learned.json"


def save(model: Model, path: Path | None = None) -> None:
    path = path or default_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {"names": list(NAMES), **asdict(model)}
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(body), encoding="utf-8")
    temporary.replace(path)


def load(path: Path | None = None) -> Model | None:
    path = path or default_path()
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if body.get("names") != list(NAMES) or len(body.get("weights") or []) != len(NAMES):
        return None  # made for other features: never used
    return Model([float(v) for v in body["weights"]], float(body["bias"]),
                 float(body.get("trained_at") or 0.0), dict(body.get("gate") or {}))  # fmt: skip


# ------------------------------------------------------------------ training from what happened
def examples(rows: Sequence[dict], followed: Callable[[str, float, float], bool], *,
             now: float) -> list[tuple[list[float], int, float]]:  # fmt: skip
    """(features as decided, label, propensity) for every labelled notice, oldest first."""
    found = []
    for row in sorted(rows, key=lambda r: r.get("attempted") or r.get("created") or 0.0):
        if not row.get("learned_json"):
            continue
        y = label(row, followed, now=now)
        if y is None:
            continue
        logged = json.loads(row["learned_json"])
        if len(logged.get("x") or []) != len(NAMES):
            continue  # decided under other features
        found.append(([float(v) for v in logged["x"]], y, float(logged.get("propensity") or 1)))
    return found


def train(rows: Sequence[dict], followed: Callable[[str, float, float], bool], *,
          now: float) -> tuple[Model | None, dict[str, Any]]:  # fmt: skip
    """The gate's verdict, and a model fitted on every label once there are enough."""
    found = examples(rows, followed, now=now)
    verdict = gate(found)
    if len(found) < MIN_LABELS:
        return None, verdict
    model = fit([e[0] for e in found], [e[1] for e in found], [1 / e[2] for e in found])
    return Model(model.weights, model.bias, now, verdict), verdict


def followed_in(conn: Any, person: frozenset[str]) -> Callable[[str, float, float], bool]:
    """Whether a request of the owner's ran a kind's follow-up in a window (columns only)."""
    marks = ",".join("?" * len(person))

    def followed(kind: str, start: float, end: float) -> bool:
        prefixes = FOLLOW_UPS.get(kind, ())
        query = (
            "SELECT executed FROM traces WHERE parent_id IS NULL AND executed IS NOT NULL "  # noqa: S608 - only "?" placeholders are formatted in
            f"AND ts>=? AND ts<=? AND entry_point IN ({marks})"
        )
        ran = conn.execute(query, (start, end, *sorted(person))).fetchall()
        return any(str(r[0]).startswith(prefixes) for r in ran)

    return followed
