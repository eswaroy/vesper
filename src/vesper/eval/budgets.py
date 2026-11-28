"""G2 of the top-tier plan: the per-stage latency budgets of vesper-guardrails section 4, held.

Invariant 5: nothing on the always-run path exceeds its budget or calls a generative model. The
budgets were checked by hand; here they are a number every ``vesper eval --record`` line keeps.

- **What is measured**: a seeded sample of the golden set's requests (``SAMPLE``), each through
  the real ``run_request`` as a dry run in a scratch home (offline, no model, nothing executed,
  **no ACTION planned**: planning reads this machine and is not on the always-run path), and each
  budgeted stage's time per request: the sum of its parts as ``latency_by_stage`` names them
  (stage 3 is ``3_embedding``, ``3_triage`` and ``3_side_effects``). ``2_cache_load``, built once
  per session, is left out. A stage a dry run does not reach (cost, on a model's route) has none.
- **How** (measured, 2026-11-28, AC): the sample is run once untimed (a first pass in a process
  is cold: stage 6's p95 29.6 ms, 5.9 ms by the third), then ``REPEATS`` times, each stage's
  fastest run kept (another program's load doubled every stage of one pass; it only ever adds
  time). Two runs then agree within 0.2 ms. This is a **warm process** (the page, the tray,
  voice); a one-shot command's cold start is not judged here.
- **The gate**: a stage over its budget fails ``vesper eval``. A stage that was already over at
  the last record on the same power fails only when its p95 grows by more than ``WORSE_SHARE``
  (and ``WORSE_MS``): a breach older than the gate is said every time, never hidden, and held.
  **On battery nothing fails** (the CPU runs at about a third of its clock): every time is an
  upper bound, reported.

Numbers only; no request's words are kept.
"""

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from statistics import median
from typing import Any

# vesper-guardrails section 4, by stage number (ms). Stage 1 (intake) records no time of its own.
BUDGETS_MS: dict[str, float] = {"2": 5.0, "3": 20.0, "4": 10.0, "5": 5.0, "6": 10.0,
                                "10": 5.0, "11": 1.0}  # fmt: skip
NAMES = {"2": "cache lookup", "3": "triage", "4": "sensitivity gate", "5": "session",
         "6": "capability resolution", "10": "plan validation", "11": "cost check"}  # fmt: skip
ONE_OFF = frozenset({"2_cache_load"})
# Stage 10's budget is plan validation; the only stage-10 times recorded are an ACTION's read-only
# planning (10_plan: it reads the files, the app catalogue, the window in front) and the recovery
# check (10_recovery), neither on the always-run path. They are not counted against it.
NOT_MEASURED = {"10": "no stage time is plan validation's (10_plan is an ACTION's read-only "
                      "planning, off the always-run path)"}  # fmt: skip
MEASURED = frozenset(BUDGETS_MS) - frozenset(NOT_MEASURED)
WORSE_SHARE = 0.20  # an old breach fails when its p95 grows by more than this share
WORSE_MS = 1.0  # ... and by at least this much (timer noise on a few milliseconds)


def stage_number(name: str) -> str:
    return name.split("_", 1)[0]


def per_request(latency_by_stage: Mapping[str, float] | None) -> dict[str, float]:
    """One request's time in each budgeted stage, its parts summed."""
    found: dict[str, float] = {}
    for name, ms in (latency_by_stage or {}).items():
        number = stage_number(name)
        if number in MEASURED and name not in ONE_OFF and isinstance(ms, int | float):
            found[number] = round(found.get(number, 0.0) + float(ms), 3)
    return found


def _p95(values: Sequence[float]) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]


def measure(rows: Iterable[Mapping[str, float] | None]) -> dict[str, dict[str, Any]]:
    """n, p50 and p95 (nearest rank) per budgeted stage over many requests' stage times."""
    times: dict[str, list[float]] = {}
    for row in rows:
        for number, ms in per_request(row).items():
            times.setdefault(number, []).append(ms)
    return {
        number: {"n": len(values), "p50": round(median(values), 3), "p95": round(_p95(values), 3)}
        for number, values in sorted(times.items(), key=lambda kv: int(kv[0]))
    }


SAMPLE = 400  # golden requests timed, a seeded sample
REPEATS = 3  # each request run this many times; each stage's fastest run is kept
SEED = 20261128


def sample(requests: Sequence[str], size: int = SAMPLE) -> list[str]:
    """A seeded sample, the same every run (all of them when there are fewer)."""
    import random

    if len(requests) <= size:
        return list(requests)
    return random.Random(SEED).sample(list(requests), size)  # noqa: S311 - a sample, not a secret


def fastest(runs: Sequence[Mapping[str, float]]) -> dict[str, float]:
    """One request's stage times over its repeated runs: each stage's minimum. Other work on the
    machine only ever adds time, so the fastest run is what the code itself costs."""
    found: dict[str, float] = {}
    for run in runs:
        for name, ms in run.items():
            if isinstance(ms, int | float):
                found[name] = min(found.get(name, float(ms)), float(ms))
    return found


def _unplanned_executor() -> type:
    """An executor that never plans an ACTION: planning reads this machine (the files, the app
    catalogue, the window in front) and is not on the always-run path being timed."""
    from vesper.core.executor import ActionPlan, ExecutionStatus, Executor

    class Unplanned(Executor):
        def plan_action(self, spec: Any, params: Any, *, models: Any = None) -> ActionPlan:
            return ActionPlan(ExecutionStatus.REFUSED, "not planned: timing the always-run path",
                              None, dict(params))  # fmt: skip

    return Unplanned


def collect(requests: Iterable[str], *, registry: Any, embedder: Any, home: Any,
            repeats: int = 1, warm_up: bool = False) -> list[dict]:  # fmt: skip
    """Each request through ``run_request`` as an offline dry run in a scratch store under
    ``home``, ``repeats`` times: its rows' ``latency_by_stage`` as the request path itself
    recorded them, each stage's fastest run kept (``fastest``). ``warm_up`` runs every request
    once, untimed, first: measured on AC in one process, stage 6's p95 was 29.6 ms on a first
    pass and 5.9 ms by the third (the CPU's clock and the caches warm up)."""
    from pathlib import Path

    from vesper.core.orchestrator import run_request
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate
    from vesper.safety.undo import UndoJournal

    def never(path: Path) -> None:  # a dry run changes nothing: nothing may be binned
        raise RuntimeError("a dry run asked to send a file to the Recycle Bin")

    home = Path(home)
    _Unplanned = _unplanned_executor()  # noqa: N806 - a class, made where its imports are
    found = []
    with (
        TraceWriter(home / "traces.sqlite") as writer,
        TraceStore(writer.db_path) as store,
        UndoJournal(home / "undo", trash=never) as journal,
    ):
        executor = _Unplanned(runs_root=home / "runs")
        gate = EgressGate(Redactor())
        requests = list(requests)

        def once(text: str) -> str:
            return run_request(
                text, registry=registry, embedder=embedder, executor=executor, writer=writer,
                store=store, gate=gate, cwd=home, dry_run=True, offline=True, journal=journal,
            ).trace_id  # fmt: skip

        if warm_up:
            for text in requests:
                once(text)
        ids: list[list[str]] = []
        for text in requests:
            ids.append([])
            for _ in range(max(1, repeats)):
                ids[-1].append(once(text))
        writer.flush()
        for runs in ids:
            stages = [dict((store.get(t) or {}).get("latency_by_stage") or {}) for t in runs]
            found.append(fastest(stages))
    return found


@dataclass(slots=True)
class Verdict:
    over: list[str] = field(default_factory=list)  # every stage over its budget, said
    known: list[str] = field(default_factory=list)  # over before, and not worse
    failures: list[str] = field(default_factory=list)  # newly over, or worse than recorded

    @property
    def failed(self) -> bool:
        return bool(self.failures)


def check(
    now: Mapping[str, Mapping[str, Any]],
    before: Mapping[str, Mapping[str, Any]] | None,
    *,
    power: str,
) -> Verdict:
    """The gate. ``before`` is the last recorded stages on the same power, or None."""
    verdict = Verdict()
    for number, found in now.items():
        budget = BUDGETS_MS.get(number)
        if budget is None or found.get("p95") is None:
            continue
        p95 = float(found["p95"])
        if p95 <= budget:
            continue
        line = (f"stage {number} ({NAMES.get(number, '?')}): p95 {p95:g} ms over its "
                f"{budget:g} ms budget")  # fmt: skip
        verdict.over.append(line)
        if power != "AC":
            continue  # on battery or unknown power: reported, never a failure
        earlier = (before or {}).get(number) or {}
        old = earlier.get("p95")
        if old is not None and float(old) > budget:
            grown = p95 - float(old)
            if grown > max(WORSE_MS, WORSE_SHARE * float(old)):
                verdict.failures.append(f"{line}, and worse than the {old:g} ms recorded")
            else:
                verdict.known.append(f"{line} (already over at the last record: {old:g} ms)")
            continue
        verdict.failures.append(line)
    return verdict


def baseline(lines: Sequence[Mapping[str, Any]], *, power: str) -> dict[str, Any] | None:
    """The newest recorded stages measured on the same power, or None."""
    for line in reversed(lines):
        if line.get("power") == power and line.get("stages"):
            return dict(line["stages"])
    return None


def format_verdict(now: Mapping[str, Mapping[str, Any]], verdict: Verdict, *, power: str) -> str:
    rows = [f"latency budgets (guardrails section 4), golden requests as dry runs, {power}:"]
    for number, found in now.items():
        budget = BUDGETS_MS.get(number)
        rows.append(
            f"  {number:>2} {NAMES.get(number, ''):22} p50 {found['p50']:>8.3f}  "
            f"p95 {found['p95']:>8.3f} ms  (budget {budget:g}, n {found['n']})"
        )
    for number, why in NOT_MEASURED.items():
        rows.append(f"  {number:>2} {NAMES[number]}: not measured ({why})")
    for line in verdict.known:
        rows.append(f"  known: {line}")
    for line in verdict.failures:
        rows.append(f"  FAILS: {line}")
    if verdict.over and power != "AC":
        rows.append("  (not on AC power: over-budget stages are reported, never failed)")
    return "\n".join(rows)
