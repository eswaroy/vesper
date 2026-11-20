"""Earned autonomy (signature capability S4; the owner's Z1, 2026-11-16: yes, with the limits).

A **shape** is one capability doing one kind of thing between the same folders: the capability,
its operations, the folders its changes come from and go to. Its **evidence** is what the gate
recorded for it: every time the owner was asked about that shape, typed, the rules having chosen
it from their own words, what they answered and whether they kept it (not undone, the goal not
left short). The evidence is a query over the trace store (``ledger``), never a store of its
own, so `vesper forget` and `vesper purge` reach it by construction.

**Vesper only proposes** (``proposals``). A shape is offered when, since its last decline or
undo, at least ``MIN_KEPT`` of its runs were kept, none was declined or undone in the last
``QUIET_DAYS``, and the Wilson lower bound (one-sided 95%) on "approved and kept" is at least
``BAR``. The plan's own wording, "98% with at least 30 cases", cannot be a lower bound: with no
failure at all, a 95% bound reaches 98% only after about 190 cases. Vesper uses the reading its
own example implies (about 30 to 40 kept approvals), and says so: the owner's decision to change.

**The owner promotes by typing** (`vesper autonomy promote N`, a terminal only). A promotion
carries a **blast-radius cap**: no more changes than the most the owner ever approved for that
shape, in exactly those folders.

**Never eligible**, whatever the record: anything irreversible, anything that always asks,
anything that sends or tells people, anything that deletes or edits (only new folders, new files
and moves are earned), anything a model's reading or pasted text chose, anything spoken, asked
on the phone, or with nobody to ask, and anything named from the session ("do it again").

**Re-checked at every use** (``earned``), never trusted from storage: the spec read now, the
gate's decision for this very request, the surface, the evidence recomputed from the trace store
(the stored cap is only ever lowered by it), and any decline or undo of the shape since the
promotion, which demotes it at once.
"""

import hashlib
import json
import math
import os
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

EARNED = "earned"  # the gate's answer when a promotion settled it (side_effect_detail.gate)
OPERATIONS = frozenset({"mkdir", "create", "move"})  # never trash or edit, though reversible
TYPED_SURFACES = ("terminal", "window")
APPROVED = ("approved", "pre_approved", EARNED)
MIN_KEPT = 30
QUIET_DAYS = 30
BAR = 0.90
Z = 1.6449  # one-sided 95%
_DAY = 86_400.0


class NotEarned(ValueError):
    """The record does not earn a promotion (or the capability can never have one)."""


def folder(path: Any) -> str:
    return os.path.normcase(str(Path(str(path))))


@dataclass(frozen=True, slots=True)
class Shape:
    capability: str
    operations: tuple[str, ...]
    sources: tuple[str, ...]  # the folders changes come from (a move's), normalised
    targets: tuple[str, ...]  # the folders changes go into

    @property
    def key(self) -> str:
        data = json.dumps([self.capability, self.operations, self.sources, self.targets])
        return hashlib.sha256(data.encode()).hexdigest()[:16]

    def describe(self) -> str:
        said = {"mkdir": "make folders", "create": "make files", "move": "move files"}
        what = " and ".join(said.get(op, op) for op in self.operations)
        where = ""
        if self.sources:
            where += f" from {', '.join(self.sources)}"
        if self.targets:
            where += f" into {', '.join(self.targets)}"
        return f"{self.capability}: {what}{where}"

    def as_dict(self) -> dict[str, Any]:
        return {"capability": self.capability, "operations": list(self.operations),
                "sources": list(self.sources), "targets": list(self.targets)}  # fmt: skip


def _field(change: Any, name: str) -> Any:
    return change.get(name) if isinstance(change, dict) else getattr(change, name, None)


def shape_of(capability: str, changes: Sequence[Any]) -> Shape | None:
    if not changes:
        return None
    operations = sorted({str(_field(c, "operation")) for c in changes})
    sources = sorted({folder(Path(str(_field(c, "source"))).parent) for c in changes
                      if _field(c, "source")})  # fmt: skip
    targets = sorted({folder(Path(str(_field(c, "target"))).parent) for c in changes
                      if _field(c, "target")})  # fmt: skip
    return Shape(capability, tuple(operations), tuple(sources), tuple(targets))


def never_eligible(spec: Any) -> str | None:
    """Why this capability can never earn a promotion, read from its spec now; None if it may."""
    from vesper.capabilities.spec import CapabilityClass, Confirmation
    from vesper.core.enums import SideEffectLevel

    if spec is None:
        return "it is not a capability vesper has"
    if spec.capability_class is not CapabilityClass.ACTION:
        return "only an ACTION's question is ever skipped"
    if not spec.reversible:
        return "it cannot be undone"
    if spec.confirmation is Confirmation.ALWAYS_CONFIRM:
        return "it always asks"
    if spec.side_effects is SideEffectLevel.IRREVERSIBLE:
        return "it is irreversible"
    if spec.requires_network or getattr(spec, "egress", None):
        return "it sends something"
    return None


def wilson_lower(kept: int, cases: int, z: float = Z) -> float:
    if cases == 0:
        return 0.0
    p = kept / cases
    centre = p + z * z / (2 * cases)
    spread = z * math.sqrt(p * (1 - p) / cases + z * z / (4 * cases * cases))
    return (centre - spread) / (1 + z * z / cases)


# ------------------------------------------------------------------ the trust ledger (a query)
@dataclass(slots=True)
class Case:
    trace: str
    ts: float
    changes: int
    answer: str
    kept: bool
    undone: bool


@dataclass(slots=True)
class Evidence:
    shape: Shape
    cases: list[Case] = field(default_factory=list)  # the counted ones, oldest first
    last_bad: float | None = None  # when it was last declined or undone

    def since_bad(self) -> list[Case]:
        return [c for c in self.cases if self.last_bad is None or c.ts > self.last_bad]

    @property
    def kept(self) -> int:
        return sum(1 for c in self.since_bad() if c.kept)

    @property
    def declined(self) -> int:
        return sum(1 for c in self.cases if c.answer == "rejected")

    @property
    def undone(self) -> int:
        return sum(1 for c in self.cases if c.undone)

    @property
    def lower_bound(self) -> float:
        counted = [c for c in self.since_bad() if c.answer in APPROVED]
        return wilson_lower(sum(1 for c in counted if c.kept), len(counted))

    @property
    def max_changes(self) -> int:
        return max((c.changes for c in self.since_bad() if c.kept), default=0)

    def offer(self, now: float | None = None) -> str | None:
        """Why this shape is not offered; None when its record earns the offer."""
        now = now if now is not None else time.time()
        if not set(self.shape.operations) <= OPERATIONS:
            return "only new folders, new files and moves are ever earned"
        recent = [c for c in self.cases if c.ts >= now - QUIET_DAYS * _DAY]
        if any(c.answer == "rejected" for c in recent):
            return f"declined in the last {QUIET_DAYS} days"
        if any(c.undone for c in recent):
            return f"undone in the last {QUIET_DAYS} days"
        if self.kept < MIN_KEPT:
            return f"{self.kept} kept since its last decline or undo; {MIN_KEPT} are needed"
        if self.lower_bound < BAR:
            return f"its record ({self.lower_bound:.2f}) is under the bar ({BAR:.2f})"
        return None


_ROWS = (
    "SELECT id, ts, executed, outcome, undone, plan_json, side_effect_detail, decision_detail "
    "FROM traces WHERE parent_id IS NULL AND executed IS NOT NULL AND plan_json LIKE '%changes%'"
)


def _json(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return None
    return value


def ledger(conn: Any, capability: str | None = None) -> list[Evidence]:
    """Every shape's evidence, from the trace store as it is now."""
    # A request's row names the capability with its version ("fs.make_folder@1.1.0").
    where = " AND (executed = ? OR executed LIKE ?)" if capability else ""
    sql = _ROWS + where + " ORDER BY ts"
    found: dict[str, Evidence] = {}
    for row in conn.execute(sql, (capability, f"{capability}@%") if capability else ()):
        trace, ts, executed, outcome, undone, plan, effects, decision = tuple(row)
        changes = (_json(plan) or {}).get("changes") if isinstance(_json(plan), dict) else None
        shape = shape_of(str(executed).split("@", 1)[0], changes or [])
        gate = (
            ((_json(effects) or {}).get("gate") or {}) if isinstance(_json(effects), dict) else {}
        )
        if shape is None or not gate.get("required"):
            continue
        if gate.get("chosen_by", "rules") != "rules" or gate.get("surface") not in TYPED_SURFACES:
            continue  # only the owner's own typed words, chosen by the rules, are evidence
        answer = str(gate.get("answer"))
        goal = ((_json(decision) or {}).get("goal") or {}) if isinstance(_json(decision), dict) \
            else {}  # fmt: skip
        short = goal.get("status") in ("partial", "contradicted", "not_done")
        was_undone = bool(undone)
        kept = answer in APPROVED and outcome == "executed" and not was_undone and not short
        evidence = found.setdefault(shape.key, Evidence(shape))
        evidence.cases.append(Case(str(trace), float(ts), len(changes or []), answer, kept,
                                   was_undone))  # fmt: skip
        if answer == "rejected" or was_undone:
            evidence.last_bad = max(evidence.last_bad or 0.0, float(ts))
    return list(found.values())


def proposals(conn: Any, registry: Any, now: float | None = None) -> list[Evidence]:
    """The shapes vesper would offer the owner now (computed; nothing is stored)."""
    offered = []
    for evidence in ledger(conn):
        spec = registry.get(evidence.shape.capability) if evidence.shape.capability in \
            registry else None  # fmt: skip
        if never_eligible(spec) is None and evidence.offer(now) is None:
            offered.append(evidence)
    return offered


# ------------------------------------------------------------------ the replay
@dataclass(frozen=True, slots=True)
class Replay:
    would_run: int  # asked, and would have run without asking
    asked_anyway: int  # would still have been asked (model or paste chose it, spoken, over cap)
    declined_among: int  # of those that would have run: declined (must be 0)
    undone_among: int  # of those that would have run: undone (must be 0)
    cases: tuple[Case, ...]


def replay(conn: Any, evidence: Evidence, now: float | None = None, days: int = QUIET_DAYS
           ) -> Replay:  # fmt: skip
    """The last ``days`` of this shape, as if it had been promoted: what would have run
    unattended, and whether any of that was declined or undone."""
    now = now if now is not None else time.time()
    since = now - days * _DAY
    cap = evidence.max_changes
    counted = {c.trace for c in evidence.cases}
    would: list[Case] = []
    asked = 0
    sql = _ROWS + " AND (executed = ? OR executed LIKE ?) AND ts >= ? ORDER BY ts"
    name = evidence.shape.capability
    for row in conn.execute(sql, (name, f"{name}@%", since)):
        trace, _, _, _, _, plan, _, _ = tuple(row)
        changes = (_json(plan) or {}).get("changes") or []
        if shape_of(evidence.shape.capability, changes) != evidence.shape:
            continue
        case = next((c for c in evidence.cases if c.trace == str(trace)), None)
        if str(trace) not in counted or case is None or case.changes > cap:
            asked += 1
            continue
        would.append(case)
    return Replay(len(would), asked, sum(1 for c in would if c.answer == "rejected"),
                  sum(1 for c in would if c.undone), tuple(would))  # fmt: skip


# ------------------------------------------------------------------ promotions (the owner's)
def default_path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "autonomy" / "autonomy.sqlite"


def store_key() -> Any:
    from vesper.memory.attention import store_key as trace_key

    return trace_key()


@dataclass(frozen=True, slots=True)
class Promotion:
    id: int
    capability: str
    shape: Shape
    cap: int
    promoted_at: float
    demoted_at: float | None
    demoted_why: str | None


_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS promotions (id INTEGER PRIMARY KEY, capability TEXT NOT NULL,"
    " shape_key TEXT NOT NULL, shape TEXT NOT NULL, cap INTEGER NOT NULL,"
    " promoted_at REAL NOT NULL, demoted_at REAL, demoted_why TEXT)"
)


class AutonomyStore:
    """The owner's promotions: shapes and caps only (folders, never anyone's words), encrypted
    with the trace store's key when the trace store is."""

    def __init__(self, path: Path | None = None, key: Any = None) -> None:
        from vesper.memory import sqlite as db

        self.path = Path(path) if path is not None else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = db.connect(self.path, key)
        self._db.execute(_SCHEMA)
        self._db.commit()

    def _conn(self) -> Any:
        return self._db

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> "AutonomyStore":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def promote(self, evidence: Evidence, spec: Any, now: float | None = None) -> int:
        """The owner's typed promotion; refused when the record does not earn it."""
        why = never_eligible(spec) or evidence.offer(now)
        if why is not None:
            raise NotEarned(why)
        cursor = self._db.execute(
            "INSERT INTO promotions (capability, shape_key, shape, cap, promoted_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (evidence.shape.capability, evidence.shape.key, json.dumps(evidence.shape.as_dict()),
             max(1, evidence.max_changes), now if now is not None else time.time()),
        )  # fmt: skip
        self._db.commit()
        return int(cursor.lastrowid)

    def demote(self, promotion_id: int, why: str, now: float | None = None) -> None:
        self._db.execute(
            "UPDATE promotions SET demoted_at = ?, demoted_why = ? WHERE id = ?"
            " AND demoted_at IS NULL",
            (now if now is not None else time.time(), why, promotion_id),
        )
        self._db.commit()

    def promotions(self) -> list[Promotion]:
        found = []
        for row in self._db.execute(
            "SELECT id, capability, shape, cap, promoted_at, demoted_at, demoted_why"
            " FROM promotions ORDER BY id"
        ):
            raw = json.loads(row[2])
            shape = Shape(raw["capability"], tuple(raw["operations"]), tuple(raw["sources"]),
                          tuple(raw["targets"]))  # fmt: skip
            found.append(Promotion(int(row[0]), str(row[1]), shape, int(row[3]), float(row[4]),
                                   row[5], row[6]))  # fmt: skip
        return found


def earned(store: AutonomyStore, conn: Any, spec: Any, gate: Any, changes: Sequence[Any],
           surface: str, now: float | None = None) -> Promotion | None:  # fmt: skip
    """The promotion that lets this request run without asking, every condition read now; None
    when it must ask. A decline or undo of the shape since its promotion demotes it here."""
    now = now if now is not None else time.time()
    if surface not in TYPED_SURFACES or never_eligible(spec) is not None:
        return None
    if not gate.required or gate.always or gate.sends or gate.chosen_by != "rules":
        return None
    if str(gate.level) in ("IRREVERSIBLE", "SideEffectLevel.IRREVERSIBLE") or gate.opens \
            or gate.acts:  # fmt: skip
        return None
    shape = shape_of(spec.id, list(changes))
    if shape is None or not set(shape.operations) <= OPERATIONS:
        return None
    for promotion in store.promotions():
        if promotion.demoted_at is not None or promotion.shape != shape:
            continue
        if promotion.capability != spec.id or promotion.shape.capability != spec.id:
            continue  # a row that names another capability than its shape is not believed
        evidence = next((e for e in ledger(conn, spec.id) if e.shape == shape), None)
        bad = evidence is not None and any(
            c.ts > promotion.promoted_at and (c.answer == "rejected" or c.undone)
            for c in evidence.cases
        )
        if bad:
            store.demote(promotion.id, "declined or undone since it was promoted", now)
            return None
        if evidence is None or evidence.offer(now) is not None:
            return None  # the record no longer earns it (forgotten, or changed): ask
        if not _recorded(conn, evidence):
            return None  # S1: evidence not written by vesper (or altered since) earns nothing
        if len(changes) > min(promotion.cap, max(1, evidence.max_changes)):
            return None  # over the blast-radius cap: ask
        return promotion
    return None


def _recorded(conn: Any, evidence: Evidence) -> bool:
    """Every case the offer counts is a trace row exactly as vesper's own writer committed it
    to the tamper-evident ledger (S1): rows written behind vesper's back never earn anything."""
    from vesper.safety import ledger

    return all(ledger.row_is_recorded(conn, ledger.TRACES, "traces", case.trace)
               for case in evidence.since_bad())  # fmt: skip


def earned_for(spec: Any, gate: Any, changes: Sequence[Any], surface: str, conn: Any
               ) -> Promotion | None:  # fmt: skip
    """The request path's call: opens the owner's promotions only when there are any."""
    path = default_path()
    if not path.is_file() or not changes:
        return None
    with AutonomyStore(path, key=store_key()) as store:
        return earned(store, conn, spec, gate, changes, surface)


def overview(conn: Any, registry: Any, now: float | None = None) -> dict[str, Any]:
    """What the page and `vesper autonomy` show, read-only: the promotions, what vesper offers
    with its evidence and 30-day replay, and the shapes closest to earning it."""
    now = now if now is not None else time.time()
    promoted: list[Promotion] = []
    if default_path().is_file():
        with AutonomyStore(key=store_key()) as store:
            promoted = store.promotions()
    held = {p.shape.key for p in promoted if p.demoted_at is None}
    offered, near = [], []
    for evidence in ledger(conn):
        spec = registry.get(evidence.shape.capability) if evidence.shape.capability in \
            registry else None  # fmt: skip
        if never_eligible(spec) is not None or evidence.shape.key in held:
            continue
        why = evidence.offer(now)
        row = {"key": evidence.shape.key[:8], "shape": evidence.shape.describe(),
               "kept": evidence.kept, "record": round(evidence.lower_bound, 2),
               "at_most": evidence.max_changes}  # fmt: skip
        if why is None:
            shown = replay(conn, evidence, now)
            offered.append(row | {"replay": {"would_run": shown.would_run,
                                             "declined": shown.declined_among,
                                             "undone": shown.undone_among,
                                             "asked_anyway": shown.asked_anyway}})  # fmt: skip
        else:
            near.append(row | {"why": why})
    near.sort(key=lambda r: -r["kept"])
    return {
        "promoted": [
            {
                "key": p.shape.key[:8],
                "shape": p.shape.describe(),
                "cap": p.cap,
                "promoted_at": p.promoted_at,
                "demoted": p.demoted_at is not None,
                "why": p.demoted_why,
            }
            for p in promoted
        ],  # fmt: skip
        "offered": offered,
        "near": near[:5],
        "needed": MIN_KEPT,
        "quiet_days": QUIET_DAYS,
        "bar": BAR,
    }


def described(promotions: Iterable[Promotion]) -> list[str]:
    return [p.shape.describe() for p in promotions]
