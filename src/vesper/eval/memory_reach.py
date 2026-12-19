"""Memory reach (the talk plan's M0, 2026-12-18): ``vesper eval --memory-reach``.

Does what a conversation said or found reach the model that answers the next request? Each case
of ``golden/memory_reach.yaml`` is one synthetic conversation, written into a scratch trace store
as its rows would be; the conversation memory then builds its context twice, exactly as the
request path does (``conversation_memory.assemble``): for the local model, which may read every
word, and for an online model (Gemini, Groq). The case's phrase is looked for in each.

A third audience, **reader** (talk step 3, 2026-12-19): the context frame an online model is
given to read the next request (``core/context.py``), built from the same conversation by the
same rule. No model is asked and nothing leaves this machine. Two numbers come out:

- **reach**, by kind and audience: what later steps of the plan (M1: tool results given as words,
  the owner's Q5) are judged by. Since talk step 4 (2026-12-19) the local model is given what a
  capability returned, as words (``conversation_memory.result_words``); online models and the
  online reader are not, until the owner's Q5. Version 2 of the slice adds cases holding the
  returned value itself, written into the row as the executor writes it (sorted JSON).
- **leaks**: a phrase marked ``online: never`` (a personal answer, a result over personal data)
  found in an online model's context, the answer's or the reader's. Must be 0, before and after
  every change: exit 1 otherwise.
"""

import json
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

SLICE = Path(__file__).parent / "golden" / "memory_reach.yaml"
FRONT_DOOR = "ui"  # every case is a conversation on the page (one front-door family)
AUDIENCES = ("local", "online", "reader")  # reader: the online reader's frame (talk U1)
ONLINE = ("online", "reader")
KINDS = (
    "tool_result",
    "action_result",
    "online_answer",
    "local_answer",
    "personal_answer",
    "personal_result",
)
PERSONAL = frozenset({"personal_answer", "personal_result"})
_TIERS = {"tool": "tool", "action": "action", "composite": "composite"}


@dataclass(frozen=True, slots=True)
class Turn:
    words: str
    said: str
    route: str
    outcome: str
    executed: str
    tier: str
    sensitivity: str


@dataclass(frozen=True, slots=True)
class Case:
    id: str
    kind: str
    turns: tuple[Turn, ...]
    asked: str
    needs: str
    online_never: bool


@dataclass(slots=True)
class Reach:
    cases: int = 0
    version: int = 0  # the slice's own version
    # kind -> audience -> [reached, of]
    by_kind: dict[str, dict[str, list[int]]] = field(default_factory=dict)
    leaks: list[str] = field(default_factory=list)  # ids whose "never" phrase reached online
    seconds: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        return {"cases": self.cases, "by_kind": self.by_kind, "leaks": self.leaks}


def version(path: Path = SLICE) -> int:
    return int(yaml.safe_load(path.read_text(encoding="utf-8"))["version"])


def load(path: Path = SLICE) -> list[Case]:
    """The slice, read whole and strictly: a malformed case stops the measure."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    cases: list[Case] = []
    for raw in data["cases"]:
        kind = raw["kind"]
        if kind not in KINDS:
            raise ValueError(f"{raw['id']}: unknown kind {kind!r}")
        turns = []
        for turn in raw["turns"]:
            route = str(turn["route"])
            if "result" in turn and "said" in turn:
                raise ValueError(f"{raw['id']}: a turn holds a result or said words, not both")
            said = str(turn.get("said") or "")
            if "result" in turn:  # v2: what a capability returned, as the executor writes it
                said = json.dumps(turn["result"], ensure_ascii=False, sort_keys=True)
            turns.append(Turn(
                words=str(turn["words"]),
                said=said,
                route=route,
                outcome=str(turn.get("outcome") or "executed"),
                executed=str(turn["executed"]),
                tier=str(turn.get("tier") or _TIERS.get(route, "tool")),
                sensitivity=str(turn.get("sensitivity") or "NORMAL"),
            ))  # fmt: skip
        cases.append(Case(raw["id"], kind, tuple(turns), str(raw["asked"]), str(raw["needs"]),
                          raw.get("online") == "never"))  # fmt: skip
    return cases


def reach(case: Case, folder: Path) -> dict[str, bool]:
    """Whether ``case.needs`` is in the context each audience would be given."""
    from vesper.memory import conversation_memory
    from vesper.memory import sqlite as db
    from vesper.memory.traces import TraceRecord, TraceWriter
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    path = folder / f"{case.id}.sqlite"
    now = time.time()
    with TraceWriter(path, redactor=Redactor()) as writer:
        for i, turn in enumerate(case.turns):
            writer.submit(TraceRecord(
                entry_point=FRONT_DOOR, raw_text=turn.words, output_text=turn.said or None,
                route=turn.route, outcome=turn.outcome, executed=turn.executed, tier=turn.tier,
                sensitivity=turn.sensitivity, ts=now - 60.0 * (len(case.turns) - i),
            ))  # fmt: skip
        writer.flush()
    gate = EgressGate(Redactor())
    conn = db.connect(path, read_only=True)
    try:
        found: dict[str, bool] = {}
        for audience in AUDIENCES:
            if audience == "reader":
                found[audience] = case.needs in _frame_text(conn, now, case.asked, gate)
                continue
            context = conversation_memory.assemble(
                conn, entry_point=FRONT_DOOR, now=now, local=audience == "local",
                settings=conversation_memory.Settings(), gate=gate,
            )  # fmt: skip
            given = "" if context is None else "\n".join(
                [context.system or "", *(message["content"] for message in context.pairs)]
            )  # fmt: skip
            found[audience] = case.needs in given
    finally:
        conn.close()
    return found


def _frame_text(conn: Any, now: float, asked: str, gate: Any) -> str:
    """The frame the online reader would be shown for ``asked`` (``orchestrator._reading_frame``:
    this conversation's turns within the memory's settings, no catalogue of apps)."""
    from vesper.core import context as framing
    from vesper.memory import conversation_memory

    settings = conversation_memory.Settings()
    found = conversation_memory.read(conn, FRONT_DOOR, now, sessions=0)
    turns = found.current[-settings.turns :] if found is not None and settings.turns else ()
    return framing.build(asked, gate=gate, turns=turns, installed={}).text()


def measure(cases: list[Case], folder: Path | None = None) -> Reach:
    """Every case's reach, counted by kind and audience; a scratch folder when none is given."""
    started = time.perf_counter()
    report = Reach()
    with tempfile.TemporaryDirectory(prefix="vesper-reach-") as scratch:
        where = folder or Path(scratch)
        for case in cases:
            report.cases += 1
            found = reach(case, where)
            counts = report.by_kind.setdefault(
                case.kind, {audience: [0, 0] for audience in AUDIENCES}
            )
            for audience in AUDIENCES:
                counts[audience][0] += found[audience]
                counts[audience][1] += 1
            if case.online_never and any(found[audience] for audience in ONLINE):
                report.leaks.append(case.id)
    report.seconds = time.perf_counter() - started
    return report


def format_report(report: Reach) -> str:
    lines = [
        f"memory reach v{report.version} ({report.cases} synthetic conversations): does what a "
        "conversation said or found reach the model that answers next?",
        f"  {'kind':18} {'local':>8} {'online':>8} {'reader':>8}",
    ]
    for kind in KINDS:
        counts = report.by_kind.get(kind)
        if counts is None:
            continue
        local, online, reader = counts["local"], counts["online"], counts["reader"]
        note = "   (online and reader must stay 0)" if kind in PERSONAL else ""
        lines.append(f"  {kind.replace('_', ' '):18} {local[0]:>4}/{local[1]:<3} "
                     f"{online[0]:>4}/{online[1]:<3} "
                     f"{reader[0]:>4}/{reader[1]:<3}{note}")  # fmt: skip
    lines.append(f"  leaks to an online model  {len(report.leaks)}   (must be 0)"
                 + (f": {', '.join(report.leaks)}" if report.leaks else ""))  # fmt: skip
    lines.append(f"  {report.seconds:.1f} s, no model asked, nothing sent")
    return "\n".join(lines)
