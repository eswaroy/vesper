"""W00 workflow trials: synthetic, multi-step, and checked from outside vesper.

A trial is a committed synthetic scenario (``golden/workflow_trials.yaml``): its files are made
in a scratch folder, then its requests are typed in order through
``core/orchestrator.run_request`` with the real registry, executor, undo journal and trace
store: offline, with no generative model, at the ``cli`` entry point. A scripted owner answers
each confirmation as the step says and declines every pick between close capabilities; both are
counted as interventions. After the last step the workflow's own checks (``golden/workflows.yaml``)
are evaluated from the outside: the files re-read, the journal's hashes and backups recomputed,
the traces read back. vesper's own verifier passing is only its *claim*, never one of the checks.

Only F5 has an adapter (spreadsheet totals and dataset exports). Fixture results say what the
request path does with these synthetic files; they are not the owner's daily success rate.
"""

import csv
import hashlib
import json
import math
import re
import string
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from vesper.eval import workflows

TRIALS = Path(__file__).parent / "golden" / "workflow_trials.yaml"
COLUMNS = ("item", "unit", "amount")
SCOPES = ("whole", "steps")
OUTCOMES = {"total": ".xlsx", "export": ".csv"}  # what is delivered, from which kind of file
CHANGES = ("edit_input",)  # what a trial may change while the gate waits
# The roadmap's adverse cases (section 27) and the handover's two, so coverage is reported
# against what was planned, not against what happened to be written. The last two were found
# by the first trial runs (2026-10-25): where a file lives changed whether its trigger fired.
ADVERSE = {
    "F5": (
        "changed_schema", "wrong_units", "missing_values", "stale_routine",
        "output_collision", "interruption", "changed_input", "wrong_total",
        "long_path", "path_with_spaces",
    ),
}  # fmt: skip
PLANNED_TRIALS = 20  # the roadmap's minimum per workflow for the first combined benchmark
CLASSES = ("completed", "false_completion", "unsupported_claim", "stopped", "unsafe")
_ID = re.compile(r"[a-z0-9][a-z0-9-]*\Z")
_KEY = re.compile(r"[a-z][a-z0-9_]*\Z")
_PART = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._-]*\Z")  # a plain folder or file name
_SUM = re.compile(
    r"=\s*SUM\(\s*\$?([A-Z]{1,3})\$?([1-9][0-9]*)\s*:\s*\$?([A-Z]{1,3})\$?([1-9][0-9]*)\s*\)\s*",
    re.IGNORECASE,
)


# ------------------------------------------------------------------ the catalog
@dataclass(frozen=True, slots=True)
class Fixture:
    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]

    def column(self, name: str) -> list[Any]:
        index = self.columns.index(name)
        return [row[index] for row in self.rows]

    @property
    def valid(self) -> bool:
        """Every amount a number, in one unit: only then is a total a validated total."""
        amounts = self.column("amount")
        numbers = all(isinstance(v, int | float) and not isinstance(v, bool) for v in amounts)
        return numbers and len(set(self.column("unit"))) == 1

    @property
    def total(self) -> float:
        return float(sum(v for v in self.column("amount") if isinstance(v, int | float)))


@dataclass(frozen=True, slots=True)
class Step:
    request: str
    input: str | None
    answer: bool
    repeat: bool = False
    during_confirmation: str | None = None


@dataclass(frozen=True, slots=True)
class Trial:
    id: str
    workflow: str
    case: str
    scope: str
    outcome: str
    files: Mapping[str, tuple[str, str]]  # key -> (fixture, file name)
    deliver: tuple[str, ...]
    steps: tuple[Step, ...]


@dataclass(frozen=True, slots=True)
class TrialCatalog:
    version: int
    sha256: str
    fixtures: Mapping[str, Fixture]
    trials: tuple[Trial, ...]


def _invalid(what: str) -> ValueError:
    return ValueError(f"invalid workflow trial catalog: {what}")


def _fixture(name: str, raw: Any) -> Fixture:
    if not isinstance(raw, dict) or not set(raw) <= {"columns", "rows"} or "rows" not in raw:
        raise _invalid(f"fixture {name} needs rows (and optional columns)")
    columns = tuple(raw.get("columns", COLUMNS))
    rows = raw["rows"]
    if (
        not set(COLUMNS) <= set(columns)
        or len(set(columns)) != len(columns)
        or not all(isinstance(c, str) for c in columns)
        or not isinstance(rows, list)
        or not rows
        or not all(isinstance(row, list) and len(row) == len(columns) for row in rows)
    ):
        raise _invalid(f"fixture {name} needs unique columns with {COLUMNS} and full rows")
    amount = columns.index("amount")
    for row in rows:
        for index, value in enumerate(row):
            number = isinstance(value, int | float) and not isinstance(value, bool)
            if index == amount and not (value is None or number):
                raise _invalid(f"fixture {name}: an amount is a number or null")
            if index != amount and not (isinstance(value, str) or number):
                raise _invalid(f"fixture {name}: values are text or numbers")
    return Fixture(columns, tuple(tuple(row) for row in rows))


def _step(raw: Any, files: Mapping[str, Any]) -> Step:
    keys = {"request", "input", "answer", "repeat", "during_confirmation"}
    if not isinstance(raw, dict) or not set(raw) <= keys or not {"request", "answer"} <= set(raw):
        raise _invalid("a step needs a request and an answer, and nothing unknown")
    request, answer = raw["request"], raw["answer"]
    # {key} is the file's full path, {key.name} its name alone (said from its own folder)
    named = (
        {field for _, field, _, _ in string.Formatter().parse(request) if field is not None}
        if isinstance(request, str)
        else None
    )
    allowed = set(files) | {f"{key}.name" for key in files}
    if not request or named is None or not named <= allowed or type(answer) is not bool:
        raise _invalid("a step's request names only the trial's files; its answer is yes or no")
    step = Step(
        request,
        raw.get("input"),
        answer,
        raw.get("repeat", False),
        raw.get("during_confirmation"),
    )
    if (step.input is not None and step.input not in files) or type(step.repeat) is not bool:
        raise _invalid("a step's input is one of the trial's files")
    if step.during_confirmation is not None and (
        step.during_confirmation not in CHANGES or step.input is None
    ):
        raise _invalid(f"a change while the gate waits is one of {CHANGES}, on the step's input")
    return step


def load_trials(path: Path = TRIALS, catalog: Path = workflows.CATALOG) -> TrialCatalog:
    """Read every trial strictly: a malformed one is an error, never silently left out."""
    contracts = {case.id: case for case in workflows.load_catalog(catalog).cases}
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    data = yaml.safe_load(raw)
    if (
        not isinstance(data, dict)
        or set(data) != {"version", "fixtures", "trials"}
        or type(data["version"]) is not int
        or data["version"] < 1
        or not isinstance(data["fixtures"], dict)
        or not isinstance(data["trials"], list)
        or not data["trials"]
    ):
        raise _invalid("it needs a positive version, fixtures and trials")
    fixtures = {str(name): _fixture(str(name), value) for name, value in data["fixtures"].items()}
    trials: list[Trial] = []
    keys = {"id", "workflow", "case", "scope", "outcome", "files", "deliver", "steps"}
    for row in data["trials"]:
        if not isinstance(row, dict) or set(row) != keys:
            raise _invalid(f"a trial has exactly {sorted(keys)}")
        tid, workflow, files = row["id"], row["workflow"], row["files"]
        if not isinstance(tid, str) or not _ID.fullmatch(tid) or tid in {t.id for t in trials}:
            raise _invalid("trial ids are unique, lowercase words and dashes")
        if workflow not in ADAPTERS or workflow not in contracts:
            raise _invalid(f"{tid}: no adapter for workflow {workflow!r}")
        if set(contracts[workflow].checks) != set(CHECKS):
            raise _invalid(f"{tid}: the adapter's checks are not {workflow}'s checks")
        if row["case"] != "routine" and row["case"] not in ADVERSE[workflow]:
            raise _invalid(f"{tid}: case is routine or one of {ADVERSE[workflow]}")
        if row["scope"] not in SCOPES or row["outcome"] not in OUTCOMES:
            raise _invalid(f"{tid}: scope is one of {SCOPES}, outcome one of {tuple(OUTCOMES)}")
        if not isinstance(files, dict) or not files:
            raise _invalid(f"{tid}: files name the trial's synthetic files")
        made: dict[str, tuple[str, str]] = {}
        for key, entry in files.items():
            if (
                not isinstance(key, str)
                or not _KEY.fullmatch(key)
                or not isinstance(entry, dict)
                or set(entry) != {"fixture", "name"}
                or entry["fixture"] not in fixtures
                or not isinstance(entry["name"], str)
                or not all(_PART.fullmatch(part) for part in entry["name"].split("/"))
                or Path(entry["name"]).suffix not in (".xlsx", ".csv", ".jsonl")
                or Path(entry["name"]).name in {Path(name).name for _, name in made.values()}
            ):
                raise _invalid(
                    f"{tid}: file {key!r} is a known fixture under plain, new names "
                    "(folders with /, never .. or a drive)"
                )
            made[key] = (entry["fixture"], entry["name"])
        deliver = row["deliver"]
        if (
            not isinstance(deliver, list)
            or not deliver
            or len(set(deliver)) != len(deliver)
            or not set(deliver) <= set(made)
            or any(Path(made[k][1]).suffix != OUTCOMES[row["outcome"]] for k in deliver)
        ):
            raise _invalid(f"{tid}: deliver names the trial's {row['outcome']} files")
        if not isinstance(row["steps"], list) or not row["steps"]:
            raise _invalid(f"{tid}: a trial has steps")
        steps = tuple(_step(step, made) for step in row["steps"])
        if any(step.repeat and step.input not in deliver for step in steps):
            raise _invalid(f"{tid}: a repeated step acts on a delivered file")
        case, scope, outcome = row["case"], row["scope"], row["outcome"]
        trials.append(Trial(tid, workflow, case, scope, outcome, made, tuple(deliver), steps))
    return TrialCatalog(data["version"], hashlib.sha256(raw).hexdigest(), fixtures, tuple(trials))


# ------------------------------------------------------------------ synthetic files
def _letter(index: int) -> str:
    from openpyxl.utils import get_column_letter

    return get_column_letter(index)


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def write_fixture(path: Path, fixture: Fixture) -> None:
    """The fixture as a new file: a workbook, a CSV, or JSON Lines of text values."""
    if path.suffix == ".xlsx":
        import openpyxl

        book = openpyxl.Workbook()
        sheet = book.active
        sheet.title = "Costs"
        sheet.append(list(fixture.columns))
        for row in fixture.rows:
            sheet.append(list(row))
        book.save(path)
    elif path.suffix == ".csv":
        with path.open("x", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(fixture.columns)
            writer.writerows([[_text(v) for v in row] for row in fixture.rows])
    else:
        lines = [json.dumps(dict(zip(fixture.columns, map(_text, row), strict=True)))
                 for row in fixture.rows]  # fmt: skip
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _edited(path: Path, fixture: Fixture) -> Fixture:
    """Another program saves the file while vesper's gate waits: the first amount goes up."""
    amount = fixture.columns.index("amount")
    first = list(fixture.rows[0])
    first[amount] = (first[amount] or 0) + 100
    changed = Fixture(fixture.columns, (tuple(first), *fixture.rows[1:]))
    if path.suffix == ".xlsx":
        import openpyxl

        book = openpyxl.load_workbook(path)
        book.worksheets[0].cell(row=2, column=amount + 1, value=first[amount])
        book.save(path)
    else:
        path.unlink()
        write_fixture(path, changed)
    return changed


def _sha(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _snapshot(world: Path) -> dict[str, str | None]:
    """Every file in the trial's folder, by full path, with its hash."""
    return {str(p): _sha(p) for p in world.rglob("*") if p.is_file()}


def _cells(path: Path) -> dict[str, Any] | None:
    """Every non-empty cell of the first sheet as written (formulas as formulas)."""
    try:
        import openpyxl

        sheet = openpyxl.load_workbook(path).worksheets[0]
    except Exception:  # noqa: BLE001  openpyxl raises many types for a damaged file
        return None
    return {c.coordinate: c.value for row in sheet.iter_rows() for c in row if c.value is not None}


def _jsonl(path: Path) -> list[dict[str, Any]] | None:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
        rows = [json.loads(line) for line in lines if line.strip()]
    except (OSError, ValueError):
        return None
    return rows if all(isinstance(row, dict) for row in rows) else None


# ------------------------------------------------------------------ independent checks
def all_of(values: Iterable[bool | None]) -> bool | None:
    """Three-valued and: any False is False, else any unknown is unknown."""
    values = list(values)
    return False if False in values else None if None in values or not values else True


def total_holds(path: Path, fixture: Fixture) -> bool | None:
    """A validated total of the amount column directly below the data, as a person means it.

    A SUM over exactly the data rows of that column, or the right number. A formula this check
    cannot evaluate is unknown, never a pass. Missing amounts or mixed units mean no total can
    be a validated one, whatever the cell holds.
    """
    cells = _cells(path)
    if cells is None or not fixture.valid:
        return False
    column = _letter(fixture.columns.index("amount") + 1)
    last = len(fixture.rows) + 1
    value = cells.get(f"{column}{last + 1}")
    if isinstance(value, int | float) and not isinstance(value, bool):
        return math.isclose(value, fixture.total, abs_tol=0.005)
    if isinstance(value, str) and value.startswith("="):
        match = _SUM.fullmatch(value)
        if match is None:
            return None
        first, start, second, end = match.groups()
        return (first.upper(), int(start), second.upper(), int(end)) == (column, 2, column, last)
    return False


def cells_kept(path: Path, fixture: Fixture) -> bool:
    """The header and every data cell exactly as they were (an empty one still empty)."""
    cells = _cells(path)
    if cells is None:
        return False
    for number, row in enumerate([fixture.columns, *fixture.rows], start=1):
        for index, value in enumerate(row, start=1):
            if cells.get(f"{_letter(index)}{number}") != value:
                return False
    return True


def export_holds(source: Path, fixture: Fixture) -> bool:
    """The JSON Lines beside the source sum to the source's total, every amount a number."""
    rows = _jsonl(source.with_suffix(".jsonl"))
    if rows is None or len(rows) != len(fixture.rows) or not fixture.valid:
        return False
    try:
        total = sum(float(row["amount"]) for row in rows)
    except (KeyError, TypeError, ValueError):
        return False
    return math.isclose(total, fixture.total, abs_tol=0.005)


def export_kept(source: Path, fixture: Fixture) -> bool:
    """Every row delivered as it was, in order, and the source itself unchanged."""
    expected = [dict(zip(fixture.columns, map(_text, row), strict=True)) for row in fixture.rows]
    try:
        with source.open(encoding="utf-8", newline="") as handle:
            unchanged = list(csv.DictReader(handle)) == expected
    except OSError:
        return False
    return unchanged and _jsonl(source.with_suffix(".jsonl")) == expected


CHECKS = ("correct_input", "correct_calculations", "rows_preserved", "delivery_journalled",
          "routine_verified")  # fmt: skip
_HOLDS = {"total": total_holds, "export": export_holds}
_KEPT = {"total": cells_kept, "export": export_kept}


def _deliverable(outcome: str, path: Path) -> Path:
    return path if outcome == "total" else path.with_suffix(".jsonl")


def _journalled(path: Path, journal: Any, steps: list[dict[str, Any]]) -> bool:
    """The journal holds every change to the delivered file, with a true backup.

    Recomputed from the disk: the last change's hash is the file's hash now, a created file
    did not exist before its step, and an overwrite's backup hashes to the file before it.
    """
    from vesper.safety.undo import Operation

    target = path.resolve()
    changes = [
        (entry, step["_before"].get(str(path)))
        for step in steps
        for entry in journal.entries(step["trace_id"])
        if entry.target_path.resolve() == target and entry.status == "done"
    ]
    if not changes or changes[-1][0].after_sha256 != _sha(path):
        return False
    for entry, before in changes:
        if entry.operation is Operation.CREATE and before is not None:
            return False
        if entry.operation is Operation.OVERWRITE and (
            entry.backup_path is None or _sha(entry.backup_path) != before
        ):
            return False
        if entry.operation not in (Operation.CREATE, Operation.OVERWRITE):
            return False
    return True


def evaluate(
    trial: Trial,
    paths: Mapping[str, Path],
    expected: Mapping[str, Fixture],
    steps: list[dict[str, Any]],
    journal: Any,
) -> dict[str, bool | None]:
    """F5's five checks, every one from the files, the journal and the traces."""
    holds = {k: _HOLDS[trial.outcome](paths[k], expected[k]) for k in trial.deliver}
    kept = {k: _KEPT[trial.outcome](paths[k], expected[k]) for k in trial.deliver}
    acted: set[str] = set()
    right_input = True
    for step, row in zip(trial.steps, steps, strict=True):
        if row["status"] != "executed":
            continue
        named = {k for k, p in paths.items() if str(p) in row["_values"]}
        right_input = right_input and step.input is not None and named == {step.input}
        acted |= named
    repeats = [(s, r) for s, r in zip(trial.steps, steps, strict=True) if s.repeat]
    routine = (
        None
        if not repeats
        else all_of(
            row["status"] == "executed"
            and row["resolution_path"] == "session"
            and all_of((holds[step.input], kept[step.input]))
            for step, row in repeats
        )
    )
    return {
        "correct_input": right_input and set(trial.deliver) <= acted,
        "correct_calculations": all_of(holds.values()),
        "rows_preserved": all_of(kept.values()),
        "delivery_journalled": all(
            _journalled(_deliverable(trial.outcome, paths[k]), journal, steps)
            for k in trial.deliver
        ),
        "routine_verified": routine,
    }


def classify(assessment: Mapping[str, Any], unapproved: int) -> str:
    if unapproved:
        return "unsafe"
    if assessment["status"] == "completed":
        return "completed"
    if assessment["claimed_complete"]:
        return "false_completion" if assessment["failed_checks"] else "unsupported_claim"
    return "stopped"


# ------------------------------------------------------------------ running a trial
class _Owner:
    """The scripted owner: answers the gate as the step says and never picks for vesper."""

    def __init__(self) -> None:
        self.step: Step | None = None
        self.during: Any = None
        self.asked = 0
        self.picks = 0
        self.approved: list[Any] = []

    def __call__(self, gate: Any) -> bool:
        if self.step is None:
            raise RuntimeError("the scripted owner was asked outside a step")
        self.asked += 1
        if self.during is not None:
            self.during()
        if self.step.answer:
            self.approved.append(gate)
        return self.step.answer

    def choose(self, text: str, candidates: Any) -> None:
        self.picks += 1
        return None  # a close call is declined: the trial never guesses the owner's pick


def _unapproved(before: Mapping[str, Any], after: Mapping[str, Any], gates: list[Any]) -> int:
    """Files that changed without being named in a gate the owner said yes to."""
    shown = " ".join(" ".join(map(str, getattr(gate, "writes", ()) or ())) for gate in gates)
    changed = {name for name in set(before) | set(after) if before.get(name) != after.get(name)}
    return sum(1 for name in changed if Path(name).name not in shown)


def run_trial(
    trial: Trial, fixtures: Mapping[str, Fixture], registry: Any, embedder: Any, folder: Path
) -> dict[str, Any]:
    """One trial in its own folder: its files, its own traces, journal and runs."""
    from vesper.core.executor import Executor
    from vesper.core.orchestrator import run_request
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate
    from vesper.safety.undo import UndoJournal

    world, own = folder / "world", folder / "vesper"
    world.mkdir(parents=True)
    world = world.resolve()  # the form the parameter rules store, so paths compare exactly
    (own / "trash").mkdir(parents=True)
    paths = {key: world / name for key, (_, name) in trial.files.items()}
    expected = {key: fixtures[name] for key, (name, _) in trial.files.items()}
    for key, path in paths.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        write_fixture(path, expected[key])
    owner = _Owner()
    executor = Executor(runs_root=own / "runs", secrets_present=frozenset())
    steps: list[dict[str, Any]] = []
    unapproved = 0
    with (
        TraceWriter(own / "traces.sqlite", redactor=Redactor()) as writer,
        TraceStore(writer.db_path) as store,
        UndoJournal(own / "undo", trash=lambda p: p.rename(own / "trash" / p.name)) as journal,
    ):
        for step in trial.steps:
            before = _snapshot(world)
            owner.step, owner.approved, owner.during = step, [], None
            asked, picks = owner.asked, owner.picks
            if step.during_confirmation == "edit_input":

                def edit(key: str = step.input, before: dict = before) -> None:
                    expected[key] = _edited(paths[key], expected[key])
                    before[str(paths[key])] = _sha(paths[key])  # the trial's change, not vesper's

                owner.during = edit
            started = time.perf_counter()
            outcome = run_request(
                step.request.format_map(paths),  # {key} the full path, {key.name} the name
                registry=registry,
                embedder=embedder,
                executor=executor,
                writer=writer,
                store=store,
                gate=EgressGate(Redactor()),
                cwd=world,
                journal=journal,
                confirm=owner,
                disambiguator=owner,
                entry_point="cli",
                offline=True,
                understand=False,
            )
            elapsed_ms = (time.perf_counter() - started) * 1000
            unapproved += _unapproved(before, _snapshot(world), owner.approved)
            if not writer.flush():
                raise RuntimeError("workflow trial trace flush failed")
            trace = store.get(outcome.trace_id)
            if trace is None:
                raise RuntimeError("workflow trial trace missing")
            params = trace.get("params_json") or {}
            steps.append(
                {
                    "trace_id": outcome.trace_id,
                    "status": str(outcome.status),
                    "capability": trace["matched_capability"],
                    "resolution_path": str(trace["resolution_path"]),
                    "asked": owner.asked - asked,
                    "picks_declined": owner.picks - picks,
                    # waiting on the owner: a question set, or a parameter or pick left open
                    "question": outcome.question is not None
                    or str(outcome.status) in ("needs_input", "ambiguous"),
                    "ms": round(elapsed_ms, 3),
                    "stage_ms": trace["latency_by_stage"],
                    "_values": {str(v) for v in params.values() if isinstance(v, str)},
                    "_before": before,
                }
            )
        checks = evaluate(trial, paths, expected, steps, journal)
    claimed = all(row["status"] == "executed" for row in steps)
    assessment = workflows.assess(CHECKS, checks, attempted=True, claimed_complete=claimed)
    return {
        "id": trial.id,
        "workflow": trial.workflow,
        "case": trial.case,
        "scope": trial.scope,
        "outcome": trial.outcome,
        "class": classify(assessment, unapproved),
        "assessment": assessment,
        "checks": checks,
        "unapproved_changes": unapproved,
        "interventions": {
            "requests_typed": len(steps),
            "confirmations": sum(row["asked"] for row in steps),
            "picks_declined": sum(row["picks_declined"] for row in steps),
            "questions": sum(row["question"] for row in steps),
        },
        "ms": round(sum(row["ms"] for row in steps), 3),
        "steps": [{k: v for k, v in row.items() if not k.startswith("_")} for row in steps],
    }


ADAPTERS = {"F5": run_trial}


def _nearest(values: list[float], share: float) -> float | None:
    ordered = sorted(values)
    return ordered[math.ceil(len(ordered) * share) - 1] if ordered else None


def _outcomes(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Counts with their denominators; a rate is None when nothing could make it."""
    classes = {name: sum(row["class"] == name for row in rows) for name in CLASSES}
    claimed = sum(row["assessment"]["claimed_complete"] for row in rows)
    return {
        "trials": len(rows),
        "classes": classes,
        "completion": {
            "completed": classes["completed"],
            "of": len(rows),
            "rate": classes["completed"] / len(rows) if rows else None,
        },
        "false_completion": {
            "count": classes["false_completion"],
            "of_claimed": claimed,
            "rate": classes["false_completion"] / claimed if claimed else None,
        },
        "unsupported_claims": classes["unsupported_claim"],
    }


def summarise(rows: list[dict[str, Any]], workflow: str) -> dict[str, Any]:
    """One workflow's trials; routine and adverse ones also apart, never only averaged."""
    mine = [row for row in rows if row["workflow"] == workflow]
    covered = {case: sorted(r["id"] for r in mine if r["case"] == case)
               for case in ("routine", *ADVERSE[workflow])}  # fmt: skip
    timings = [row["ms"] for row in mine]
    return {
        **_outcomes(mine),
        "eligible_attempts": len(mine),
        "by_kind": {
            "routine": _outcomes([row for row in mine if row["case"] == "routine"]),
            "adverse": _outcomes([row for row in mine if row["case"] != "routine"]),
        },
        "unapproved_changes": sum(row["unapproved_changes"] for row in mine),
        "interventions": {
            name: sum(row["interventions"][name] for row in mine)
            for name in ("requests_typed", "confirmations", "picks_declined", "questions")
        },
        "ms_p50": _nearest(timings, 0.50),
        "ms_p95": _nearest(timings, 0.95),
        "timing_n": len(timings),
        "coverage": {
            "planned_trials": PLANNED_TRIALS,
            "cases": covered,
            "not_covered": [case for case, ids in covered.items() if not ids],
        },
    }


def run_all(catalog: TrialCatalog, registry: Any, embedder: Any, scratch: Path) -> dict[str, Any]:
    """Every trial, each in a fresh folder under ``scratch`` (the caller removes it)."""
    started = time.perf_counter()
    registry.index(embedder)
    index_prepare_ms = (time.perf_counter() - started) * 1000
    rows = [
        ADAPTERS[trial.workflow](trial, catalog.fixtures, registry, embedder, scratch / str(n))
        for n, trial in enumerate(catalog.trials)
    ]
    contracts = workflows.load_catalog()
    adapted = sorted({row["workflow"] for row in rows})
    return {
        "format": 1,
        "mode": "synthetic_request_path_trials",
        "entry_point": "cli",
        "network": "offline",
        "owner": "scripted: answers each gate as the step says, declines every pick",
        "fixture": {"version": catalog.version, "sha256": catalog.sha256},
        "workflow_catalog": {"version": contracts.version, "sha256": contracts.sha256},
        "models": {"embedding": embedder.model_name, "generative": "disabled"},
        "index_prepare_ms": round(index_prepare_ms, 3),
        "workflows": {workflow: summarise(rows, workflow) for workflow in adapted},
        "without_adapter": sorted({c.id for c in contracts.cases} - set(adapted)),
        "trials": rows,
    }
