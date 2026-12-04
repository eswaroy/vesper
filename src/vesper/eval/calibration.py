"""The resolver's score against live outcomes, and what it can promise (top-tier C4).

The resolver dispatches on a cosine (``core/resolver.Thresholds``: direct 0.80, a lead of 0.05,
asking from 0.76). Those cuts were measured by hand, and a cosine is not a probability (``vesper
eval`` prints ECE 0.262 were it read as one). This module reads what the person did with each
request, never the golden set or the held-out slice, and says three things:

- **How calibrated the score is**, and how calibrated it becomes through Platt scaling on the
  score and the lead (a logistic regression on two numbers, cross-fitted for the error it
  reports: the discriminative row, invariant 3).
- **What the dispatch rule promises**: among requests the rule dispatches by score, the share
  that ran the wrong capability is below a stated bound with a stated confidence (the exact
  Clopper-Pearson bound). Looser rules are tested in a fixed order, today's first, and a rule is
  *certified* only while it and every rule before it keep the bound under ``alpha`` (Learn then
  Test, fixed-sequence: the order is set before the data is read, so the promise holds).
- **What the asking band catches**: the floor that keeps all but a stated share of the
  capabilities people wanted (split conformal over the wanted capability's score), beside how
  many of today's questions were needless (the top was right, or nothing was wanted).

**Labels are what the person did**, read from columns, never words: a capability that ran and
was neither undone nor rated bad nor asked again was wanted; a plain answer or a wish-list entry
that was not asked again means nothing was wanted, but only when the capability the resolver
ranks first today was ranked then too (a capability built later would read every earlier answer
as a refusal of it); a declined or undone capability was not wanted. Each request is decided again
by today's resolver on its stored vector, as ``vesper replay`` does, so the score and the lead are
today's. Nothing here changes a threshold: a certified rule is a proposal that goes through the
golden set like any routing change (invariant 8).
"""

import json
import math
import random
import re
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from typing import Any

from vesper.memory.sqlite import Connection

# The rule the resolver uses today, then looser ones, in the order they are tested: fixed before
# any data is read. Two paths, each at half the error budget (Bonferroni).
TODAY = (0.80, 0.05)
DIRECT_PATH = (TODAY, (0.79, 0.05), (0.78, 0.05), (0.77, 0.05), (0.76, 0.05))
GAP_PATH = (TODAY, (0.80, 0.04), (0.80, 0.03), (0.80, 0.02), (0.80, 0.01), (0.80, 0.0))
FLOOR = 0.76
_CAPABILITY = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z0-9_]+)+$")
_REFUSED = ("declined", "undone", "partly_undone")


@dataclass(frozen=True, slots=True)
class Label:
    """What one request's outcome says, in ids and hashes only."""

    trace_id: str
    text_hash: str
    wanted: str | None  # the capability wanted; "" when nothing was; None when only refused
    refused: str | None  # the capability declined or undone
    source: str  # the outcome it was read from
    offered: frozenset[str]  # what the resolver ranked when the request was made


@dataclass(frozen=True, slots=True)
class Point:
    """One request decided again by today's resolver, with its label."""

    score: float
    lead: float | None  # None: the only capability that could be offered
    verdict: str
    top: str
    right: bool  # the top candidate was the capability wanted
    wanted_score: float | None = None  # the wanted capability's score (a capability was wanted)
    nothing_wanted: bool = False

    def passes(self, direct: float, gap: float) -> bool:
        return self.score >= direct and (1.0 if self.lead is None else self.lead) >= gap


# ------------------------------------------------------------------ labels
def _capability(executed: str | None) -> str | None:
    from vesper.eval.holdout import OWN_COMMANDS

    name = (executed or "").split("@", 1)[0]
    if not _CAPABILITY.match(name) or name in OWN_COMMANDS:
        return None
    if name.startswith(("vesper.", "maintenance.")):
        return None
    return name


def labels(conn: Connection, *, exclude_hashes: Iterable[str] = ()) -> list[Label]:
    """Every live request a person made whose outcome says what they wanted. Reads columns,
    never words; ``exclude_hashes`` keeps out the visible golden set and the held-out slice."""
    from vesper.eval.holdout import PERSON

    skip = set(exclude_hashes)
    marks = ", ".join("?" for _ in PERSON)
    rows = conn.execute(
        "SELECT id, text_hash, outcome, executed, implicit_signals, explicit_feedback, "  # noqa: S608 - placeholders only
        "decision_detail, matched_capability FROM traces_live "
        f"WHERE parent_id IS NULL AND is_shadow = 0 AND entry_point IN ({marks}) "
        "AND raw_text IS NOT NULL AND raw_text != '' "
        "AND coalesce(resolution_path, '') NOT IN ('session', 'cache') ORDER BY ts",
        list(PERSON),
    ).fetchall()
    found = []
    for row in rows:
        if row["text_hash"] in skip:
            continue
        signals = json.loads(row["implicit_signals"] or "{}")
        unhappy = bool(signals.get("re_asked")) or row["explicit_feedback"] == -1
        capability = _capability(row["executed"])
        wanted: str | None
        refused = None
        if row["outcome"] in _REFUSED and capability:
            wanted, refused = None, capability
        elif unhappy:
            continue
        elif row["outcome"] == "executed" and capability:
            wanted = capability
        elif row["outcome"] in ("answered", "no_capability"):
            wanted = ""
        else:
            continue
        detail = json.loads(row["decision_detail"] or "{}")
        offered = {str(c[0]) for c in detail.get("candidates") or () if c}
        if row["matched_capability"]:
            offered.add(row["matched_capability"])
        found.append(Label(row["id"], row["text_hash"], wanted, refused, row["outcome"],
                           frozenset(offered)))  # fmt: skip
    return found


# ------------------------------------------------------------------ deciding again
def decide(
    label: Label,
    text: str,
    vector: Sequence[float],
    sensitivity: Any,
    resolver: Any,
    *,
    wanted_score: float | None = None,
) -> Point | None:
    """The request decided by today's resolver, labelled; None when the score did not decide it
    (one trigger fired, nothing was ranked) or the label says nothing about today's top."""
    resolution = resolver.resolve(text, vector, sensitivity=sensitivity)
    if len(resolution.triggers) == 1 or not resolution.candidates:
        return None
    top = resolution.candidates[0]
    if label.wanted == "" and top.spec.id not in label.offered:
        return None  # built since: the plain answer then was no refusal of it
    return Point(
        score=float(top.score), lead=resolution.lead, verdict=str(resolution.verdict),
        top=top.spec.id, right=bool(label.wanted) and label.wanted == top.spec.id,
        wanted_score=wanted_score if label.wanted else None, nothing_wanted=label.wanted == "",
    )  # fmt: skip


def points_from_store(conn: Connection, found: Sequence[Label], *, registry: Any,
                      embedder: Any) -> list[Point]:  # fmt: skip
    """Each labelled request decided again on its stored vector (embedded afresh when none was
    stored by the same model, as replay does). Runs nothing, calls no model, writes nothing."""
    from vesper.core.enums import Sensitivity
    from vesper.core.resolver import Resolver
    from vesper.eval.replay import stored_vector

    resolver = Resolver(registry)
    by_id = {spec.id: spec for spec in registry.specs}
    points = []
    for label in found:
        row = conn.execute("SELECT raw_text, sensitivity FROM traces_live WHERE id = ?",
                           (label.trace_id,)).fetchone()  # fmt: skip
        if row is None:
            continue
        text = row["raw_text"]
        vector = stored_vector(conn, label.trace_id, getattr(embedder, "model_name", ""))
        if vector is None:
            vector = list(embedder.embed([text])[0])
        level = Sensitivity(row["sensitivity"]) if row["sensitivity"] else None
        wanted = by_id.get(label.wanted or "")
        score = None
        if wanted is not None:
            score = float(registry.match(vector, limit=1, among=[wanted])[0].score)
        found_point = decide(label, text, vector, level, resolver, wanted_score=score)
        if found_point is not None:
            points.append(found_point)
    return points


# ------------------------------------------------------------------ the statistics
def upper_bound(wrong: int, n: int, *, confidence: float = 0.9) -> float:
    """The exact one-sided (Clopper-Pearson) upper bound on a rate from ``wrong`` of ``n``."""
    if n <= 0 or wrong >= n:
        return 1.0
    tail = 1.0 - confidence

    def at_most(p: float) -> float:  # P(X <= wrong) when the rate is p
        return sum(math.comb(n, k) * p**k * (1 - p) ** (n - k) for k in range(wrong + 1))

    low, high = wrong / n, 1.0
    for _ in range(80):
        middle = (low + high) / 2
        if at_most(middle) > tail:
            low = middle
        else:
            high = middle
    return high


def certify(
    points: Sequence[Point],
    path: Sequence[tuple[float, float]],
    *,
    alpha: float,
    confidence: float,
) -> list[dict[str, Any]]:
    """Each rule on ``path`` with what it dispatches, how many wrongly, and its bound; certified
    while it and every rule before it bound the wrong share under ``alpha``."""
    steps, holding = [], True
    for direct, gap in path:
        chosen = [p for p in points if p.passes(direct, gap)]
        wrong = sum(1 for p in chosen if not p.right)
        bound = upper_bound(wrong, len(chosen), confidence=confidence)
        holding = holding and bound <= alpha
        steps.append({"direct": direct, "gap": gap, "dispatched": len(chosen), "wrong": wrong,
                      "bound": round(bound, 4), "certified": holding})  # fmt: skip
    return steps


def conformal_floor(scores: Sequence[float], *, miss: float) -> float | None:
    """The lowest floor that, for a new request wanting a capability, keeps that capability at or
    above it with probability at least 1 - ``miss`` (split conformal; None when too few)."""
    ordered = sorted(scores)
    k = math.floor(miss * (len(ordered) + 1)) + 1
    if k < 2 or k > len(ordered):
        return None
    return ordered[k - 1]


def ece(probabilities: Sequence[float], outcomes: Sequence[bool], *, bins: int = 10) -> float:
    """Expected calibration error over equal-width bins."""
    total = len(probabilities)
    if not total:
        return 0.0
    error = 0.0
    for index in range(bins):
        low, high = index / bins, (index + 1) / bins
        inside = [i for i, p in enumerate(probabilities) if low <= min(max(p, 0.0), 0.9999) < high]
        if inside:
            confidence = sum(probabilities[i] for i in inside) / len(inside)
            accuracy = sum(1 for i in inside if outcomes[i]) / len(inside)
            error += abs(accuracy - confidence) * len(inside) / total
    return error


@dataclass(frozen=True, slots=True)
class Platt:
    """P(the top candidate is right) = sigmoid(intercept + a * score + b * lead)."""

    intercept: float
    score: float
    lead: float

    @classmethod
    def fit(cls, points: Sequence[Point], *, l2: float = 1e-3, steps: int = 50) -> "Platt":
        """Newton's method on the penalised log-likelihood (no intercept penalty)."""
        import numpy as np

        x = np.array([[1.0, p.score, 1.0 if p.lead is None else p.lead] for p in points])
        y = np.array([1.0 if p.right else 0.0 for p in points])
        w = np.zeros(3)
        penalty = np.diag([0.0, l2, l2])
        for _ in range(steps):
            p = 1 / (1 + np.exp(-(x @ w)))
            gradient = x.T @ (p - y) + penalty @ w
            hessian = (x * (p * (1 - p))[:, None]).T @ x + penalty + 1e-9 * np.eye(3)
            change = np.linalg.solve(hessian, gradient)
            w -= change
            if float(np.max(np.abs(change))) < 1e-10:
                break
        return cls(float(w[0]), float(w[1]), float(w[2]))

    def probability(self, score: float, lead: float | None) -> float:
        z = self.intercept + self.score * score + self.lead * (1.0 if lead is None else lead)
        return 1 / (1 + math.exp(-max(min(z, 50.0), -50.0)))

    def as_dict(self) -> dict[str, float]:
        return {k: round(v, 4) for k, v in asdict(self).items()}


def cross_fitted(points: Sequence[Point], *, folds: int = 5, seed: int = 0) -> list[float]:
    """Each point's probability from a fit that never saw it (for an honest error)."""
    order = list(range(len(points)))
    random.Random(seed).shuffle(order)  # noqa: S311 - a fold assignment, not a secret
    fold_of = {index: n % folds for n, index in enumerate(order)}
    held = [0.0] * len(points)
    for fold in range(folds):
        train = [p for i, p in enumerate(points) if fold_of[i] != fold]
        if not train or all(p.right for p in train) or not any(p.right for p in train):
            share = sum(p.right for p in train) / len(train) if train else 0.0
            model = None
        else:
            model = Platt.fit(train)
        for i, p in enumerate(points):
            if fold_of[i] == fold:
                held[i] = model.probability(p.score, p.lead) if model else share
    return held


# ------------------------------------------------------------------ the report
def measure(
    points: Sequence[Point],
    *,
    alpha: float = 0.05,
    confidence: float = 0.9,
    miss: float = 0.1,
) -> dict[str, Any]:
    """Everything the calibration says, in numbers and ids only (recorded as is)."""
    outcomes = [p.right for p in points]
    path_confidence = 1 - (1 - confidence) / 2  # two paths share the error budget
    paths = {
        "direct": certify(points, DIRECT_PATH, alpha=alpha, confidence=path_confidence),
        "gap": certify(points, GAP_PATH, alpha=alpha, confidence=path_confidence),
    }
    certified = {
        name: next(
            ({"direct": s["direct"], "gap": s["gap"]} for s in reversed(steps) if s["certified"]),
            None,
        )  # fmt: skip
        for name, steps in paths.items()
    }
    chosen = [p for p in points if p.passes(*TODAY)]
    wrong = sum(1 for p in chosen if not p.right)
    asked = [p for p in points if p.verdict == "clarify"]
    wanted = [p.wanted_score for p in points if p.wanted_score is not None]
    bands = []
    for low, high, name in ((0.80, 9.0, ">= 0.80"), (0.76, 0.80, "0.76-0.80"),
                            (0.70, 0.76, "0.70-0.76"), (-9.0, 0.70, "< 0.70")):  # fmt: skip
        inside = [p for p in points if low <= p.score < high]
        bands.append({"band": name, "labelled": len(inside),
                      "top_right": sum(p.right for p in inside),
                      "nothing_wanted": sum(p.nothing_wanted for p in inside)})  # fmt: skip
    has_both = any(outcomes) and not all(outcomes)
    platt = Platt.fit(points) if has_both else None
    floor = conformal_floor(wanted, miss=miss)
    return {
        "labelled": len(points),
        "right": sum(outcomes),
        "nothing_wanted": sum(p.nothing_wanted for p in points),
        "bands": bands,
        "ece_raw": round(ece([p.score for p in points], outcomes), 4),
        "ece_platt": round(ece(cross_fitted(points), outcomes), 4) if has_both else None,
        "platt": platt.as_dict() if platt else None,
        "today": {"direct": TODAY[0], "gap": TODAY[1], "dispatched": len(chosen), "wrong": wrong,
                  "bound": round(upper_bound(wrong, len(chosen), confidence=confidence), 4)},
        "alpha": alpha,
        "confidence": confidence,
        "paths": paths,
        "certified": certified,
        "asking": {
            "floor": FLOOR,
            "asked": len(asked),
            "top_right": sum(p.right for p in asked),
            "nothing_wanted": sum(p.nothing_wanted for p in asked),
            "positives": len(wanted),
            "caught_by_floor": sum(1 for s in wanted if s >= FLOOR),
            "miss": miss,
            "conformal_floor": round(floor, 4) if floor is not None else None,
        },
    }  # fmt: skip


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def format_report(report: dict[str, Any]) -> str:
    """The measure in plain words and numbers (no request, id or word of the person's)."""
    today, asking = report["today"], report["asking"]
    confidence = f"{report['confidence'] * 100:g}%"
    lines = [
        f"labelled live requests  {report['labelled']} (top candidate right {report['right']}, "
        f"nothing wanted {report['nothing_wanted']})",
        "  by band               "
        + "; ".join(f"{b['band']} {b['top_right']}/{b['labelled']}" for b in report["bands"]),
        f"  calibration error     the cosine read as a probability {report['ece_raw']:.3f}; "
        + (
            f"Platt on score and lead {report['ece_platt']:.3f} (cross-fitted)"
            if report["ece_platt"] is not None
            else "Platt not fitted (one kind of outcome only)"
        ),
        "",
        f"today's rule            score >= {today['direct']:.2f} and lead >= {today['gap']:.2f}: "
        f"{today['dispatched']} dispatched by score, {today['wrong']} wrong; at {confidence} "
        f"confidence the wrong share is at most {_pct(today['bound'])}",
    ]
    for name, found in report["certified"].items():
        steps = report["paths"][name]
        tried = ", ".join(
            f"{s['direct']:.2f}/{s['gap']:.2f} {s['wrong']}/{s['dispatched']} <= {_pct(s['bound'])}"
            for s in steps
        )
        if found is None:
            verdict = f"no looser rule is certified at {_pct(report['alpha'])}"
        elif (found["direct"], found["gap"]) == TODAY:
            verdict = f"certified: today's rule only, at {_pct(report['alpha'])}"
        else:
            verdict = f"certified: score >= {found['direct']:.2f}, lead >= {found['gap']:.2f}"
        lines.append(f"  {name + ' path':<22}{verdict} ({tried})")
    floor = asking["conformal_floor"]
    lines += [
        "",
        f"asking band             {asking['nothing_wanted'] + asking['top_right']} of "
        f"{asking['asked']} questions were needless (the top was right {asking['top_right']}, "
        f"nothing was wanted {asking['nothing_wanted']})",
        f"  the floor {asking['floor']:.2f}         catches {asking['caught_by_floor']} of "
        f"{asking['positives']} capabilities people wanted; to promise all but "
        f"{_pct(asking['miss'])} it would start at "
        + (f"{floor:.3f}" if floor is not None else "(too few to promise)"),
        "",
        "Nothing here changes a threshold: a certified rule goes through `vesper eval` first.",
    ]
    return "\n".join(lines)
