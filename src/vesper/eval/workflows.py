"""W00 workflow contracts and offline observations, separate from routing accuracy.

Only committed synthetic requests belong here. No owner history or sealed examples are read.
The assessment function consumes independently obtained check results, never a planner's
claim as evidence. It is evaluation infrastructure, not the runtime W01 goal verifier.
"""

import hashlib
import math
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

CATALOG = Path(__file__).parent / "golden" / "workflows.yaml"
_IDENTIFIER = re.compile(r"[A-Za-z][A-Za-z0-9_.-]*\Z")


def _ids(values: Any) -> bool:
    return (
        isinstance(values, (list, tuple))
        and bool(values)
        and all(isinstance(value, str) and _IDENTIFIER.fullmatch(value) for value in values)
        and len(set(values)) == len(values)
    )


def assess(
    required: Sequence[str],
    checks: Mapping[str, bool | None],
    *,
    attempted: bool,
    claimed_complete: bool = False,
) -> dict[str, Any]:
    """Fail closed on absent evidence. None means unknown, not false and never true.

    ``attempted`` means an eligible complete-workflow trial actually ran. Offline routing
    probes are not attempts. The caller owns evidence collection and independence; this
    arithmetic cannot authenticate a boolean or establish that a live workflow is safe.
    """
    if not _ids(required) or set(checks) - set(required):
        raise ValueError("checks must name a nonempty, unique set of required postconditions")
    if type(attempted) is not bool or type(claimed_complete) is not bool:
        raise ValueError("attempt and claim flags must be booleans")
    if any(value is not None and type(value) is not bool for value in checks.values()):
        raise ValueError("check results must be boolean or unknown")
    if not attempted and (checks or claimed_complete):
        raise ValueError("an unattempted workflow cannot carry checks or a completion claim")
    missing = [name for name in required if checks.get(name) is None]
    failed = [name for name in required if checks.get(name) is False]
    status = (
        "not_assessed"
        if not attempted
        else "failed"
        if failed
        else "unverified"
        if missing
        else "completed"
    )
    false_completion = (
        None
        if not attempted
        else False
        if not claimed_complete
        else True
        if failed
        else None
        if missing
        else False
    )
    return {
        "status": status,
        "missing_checks": missing,
        "failed_checks": failed,
        "claimed_complete": claimed_complete,
        "false_completion": false_completion,
        "unsupported_claim": claimed_complete and bool(missing),
    }


@dataclass(frozen=True, slots=True)
class WorkflowCase:
    id: str
    request: str
    checks: tuple[str, ...]
    capabilities: tuple[str, ...]
    prerequisites: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class WorkflowCatalog:
    version: int
    sha256: str
    cases: tuple[WorkflowCase, ...]


def load_catalog(path: Path = CATALOG) -> WorkflowCatalog:
    """Load developer-authored visible fixtures; malformed entries never disappear silently."""
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    data = yaml.safe_load(raw)
    if (
        not isinstance(data, dict)
        or set(data) != {"version", "cases"}
        or type(data["version"]) is not int
        or data["version"] < 1
        or not isinstance(data["cases"], list)
        or not data["cases"]
    ):
        raise ValueError("workflow catalog needs a positive version and nonempty cases")
    cases = []
    seen = set()
    for row in data["cases"]:
        if (
            not isinstance(row, dict)
            or set(row) != {"id", "request", "checks", "capabilities", "prerequisites"}
            or not _ids([row["id"]])
            or row["id"] in seen
            or not isinstance(row["request"], str)
            or not row["request"].strip()
            or any(not _ids(row[name]) for name in ("checks", "capabilities", "prerequisites"))
        ):
            raise ValueError(
                "invalid workflow case: unique ids, request and postconditions required"
            )
        seen.add(row["id"])
        cases.append(
            WorkflowCase(
                row["id"],
                row["request"],
                tuple(row["checks"]),
                tuple(row["capabilities"]),
                tuple(row["prerequisites"]),
            )
        )
    return WorkflowCatalog(data["version"], hashlib.sha256(raw).hexdigest(), tuple(cases))


class _ProbeExecutor:
    """No handler, including an ACTION's read-only plan, may reach owner state.

    run_request normally plans ACTIONs even in dry-run mode. Refuse that phase explicitly;
    an attempted execution is an evaluator defect and must fail the command.
    """

    models = None
    secrets_present = frozenset()

    def __init__(self) -> None:
        self.planning_blocked = False

    def plan_action(self, spec: Any, params: Mapping[str, Any]) -> Any:
        from vesper.core.executor import ActionPlan, ExecutionStatus

        self.planning_blocked = True
        return ActionPlan(
            ExecutionStatus.REFUSED, "workflow probe: action planning disabled", None, params
        )

    def execute(self, *args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("workflow probe must never execute a capability")


def probe(catalog: WorkflowCatalog, registry: Any, embedder: Any, scratch: Path) -> dict[str, Any]:
    """Observe the real offline request path using a new scratch session for every case.

    No generative runtime, cache, corpus, personal memory or account client is supplied.
    Only the reviewed catalog belongs here, not arbitrary user/private requests. The caller
    owns scratch cleanup; CLI temporary traces never contribute to organic usage metrics.
    """
    from vesper.core.orchestrator import run_request
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate
    from vesper.safety.undo import UndoJournal

    if not catalog.cases:
        raise ValueError("workflow probe needs at least one case")
    started = time.perf_counter()
    registry.index(embedder)
    index_prepare_ms = (time.perf_counter() - started) * 1000
    rows = []
    declared = {spec.id for spec in registry.declared}
    for index, case in enumerate(catalog.cases):
        directory = scratch / str(index)
        directory.mkdir(parents=True, exist_ok=False)
        executor = _ProbeExecutor()
        with (
            TraceWriter(directory / "traces.sqlite", redactor=Redactor()) as writer,
            TraceStore(writer.db_path) as store,
            UndoJournal(directory / "undo") as journal,
        ):
            started = time.perf_counter()
            outcome = run_request(
                case.request,
                registry=registry,
                embedder=embedder,
                executor=executor,
                writer=writer,
                store=store,
                gate=EgressGate(Redactor()),
                cwd=directory,
                dry_run=True,
                offline=True,
                journal=journal,
                entry_point="cli",
                understand=False,
            )
            elapsed_ms = (time.perf_counter() - started) * 1000
            if not writer.flush():
                raise RuntimeError("workflow probe trace flush failed")
            trace = store.get(outcome.trace_id)
            if trace is None:
                raise RuntimeError("workflow probe trace missing")
            # Fail closed if future request-path changes introduce work in dry-run mode.
            if (
                trace["executed"]
                or store.children(outcome.trace_id)
                or outcome.execution is not None
            ):
                raise RuntimeError("workflow probe unexpectedly executed work")
            rows.append(
                {
                    "id": case.id,
                    "trace_id": outcome.trace_id,
                    "request_status": str(outcome.status),
                    "route": trace["route"],
                    "matched_capability": trace["matched_capability"],
                    "resolution_path": trace["resolution_path"],
                    "probe_limit": "action_planning_disabled"
                    if executor.planning_blocked
                    else None,
                    "probe_ms": round(elapsed_ms, 3),
                    "stage_ms": trace["latency_by_stage"],
                    "registered_capabilities": {cid: cid in declared for cid in case.capabilities},
                    "prerequisites": dict.fromkeys(case.prerequisites, "not_checked"),
                    "assessment": assess(case.checks, {}, attempted=False),
                }
            )
    timings = sorted(row["probe_ms"] for row in rows)
    return {
        "format": 1,
        "mode": "offline_request_probe",
        "entry_point": "cli",
        "fixture": {"version": catalog.version, "sha256": catalog.sha256},
        "models": {"embedding": embedder.model_name, "generative": "disabled"},
        "cases_probed": len(rows),
        "workflow_attempts": 0,
        "completion_rate": None,
        "false_completion_rate": None,
        "model_calls": 0,
        "cost_usd": 0.0,
        "timing_scope": "one request per case, fresh sessions, shared prepared index; no execution",
        "index_prepare_ms": round(index_prepare_ms, 3),
        "probe_ms_p50": timings[math.ceil(len(timings) * 0.50) - 1],
        "probe_ms_p95": timings[math.ceil(len(timings) * 0.95) - 1],
        "cases": rows,
    }


def source_hash(source_root: Path) -> str:
    """Fingerprint Python/YAML inside src/vesper only, including unstaged/new source.

    Not a whole-workspace scan; private data, tools, caches and reports are outside this
    source boundary. Comparing before/after detects changed inputs during a measurement,
    not edits that are reverted mid-run. Dependencies and hardware still need separate records.
    """
    digest = hashlib.sha256()
    files = sorted(
        path for path in source_root.rglob("*") if path.suffix in {".py", ".yaml", ".yml"}
    )
    for path in files:
        digest.update(path.relative_to(source_root).as_posix().encode())
        digest.update(b"\0")
        digest.update(hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).digest())
    return digest.hexdigest()
