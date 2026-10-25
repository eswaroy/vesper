"""W00 workflow trials: synthetic, multi-step, and checked from outside vesper.

A trial is a committed synthetic scenario (``golden/workflow_trials.yaml``): its world is made
in a scratch folder, then its requests are typed in order through
``core/orchestrator.run_request`` with the real registry, executor, undo journal and trace
store, with no generative model, at the ``cli`` entry point (``eval/trial_runner.py``). After the
last step the workflow's own checks (``golden/workflows.yaml``) are evaluated from the outside:
files re-read, the journal's hashes and backups recomputed, stores and traces read back.
vesper's own verifier passing is only its *claim*, never one of the checks.

This module holds the catalog and the F5 adapter (spreadsheet totals and dataset exports);
``eval/workflow_mail.py`` holds F4's. Fixture results say what the request path does with these
synthetic worlds; they are not the owner's daily success rate.
"""

import csv
import hashlib
import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from vesper.eval import trial_runner as runner
from vesper.eval import (
    workflow_experiment,
    workflow_mail,
    workflow_meeting,
    workflow_research,
    workflows,
)
from vesper.eval.trial_runner import (  # noqa: F401  re-exported: the tests and the CLI read them here
    CLASSES,
    PLANNED_TRIALS,
    Step,
    TrialExecutor,
    all_of,
    classify,
)
from vesper.eval.trial_runner import unapproved as _unapproved  # noqa: F401  re-exported

TRIALS = Path(__file__).parent / "golden" / "workflow_trials.yaml"
COLUMNS = ("item", "unit", "amount")
SCOPES = ("whole", "steps")
OUTCOMES = {"total": ".xlsx", "export": ".csv"}  # what is delivered, from which kind of file
CHANGES = ("edit_input",)  # what a trial may change while the gate waits
# The roadmap's adverse cases (section 27) and the handover's two, so coverage is reported
# against what was planned, not against what happened to be written. F5's last two were found
# by the first trial runs (2026-10-25): where a file lives changed whether its trigger fired.
ADVERSE = {
    "F5": (
        "changed_schema", "wrong_units", "missing_values", "stale_routine",
        "output_collision", "interruption", "changed_input", "wrong_total",
        "long_path", "path_with_spaces",
    ),
    "F4": workflow_mail.ADVERSE,
    "F1": workflow_meeting.ADVERSE,
    "F2": workflow_research.ADVERSE,
    "F3": workflow_experiment.ADVERSE,
}  # fmt: skip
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
    trials: tuple[Any, ...]  # Trial (F5) or workflow_mail.MailTrial (F4)
    mail: Mapping[str, Any] = field(default_factory=dict)  # F4's synthetic messages by id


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


def _f5_trial(row: dict[str, Any], fixtures: Mapping[str, Fixture]) -> Trial:
    tid, files = row["id"], row["files"]
    keys = {"id", "workflow", "case", "scope", "outcome", "files", "deliver", "steps"}
    if set(row) != keys:
        raise _invalid(f"an F5 trial has exactly {sorted(keys)}")
    if row["outcome"] not in OUTCOMES:
        raise _invalid(f"{tid}: outcome is one of {tuple(OUTCOMES)}")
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
    try:
        steps = tuple(
            runner.parse_step(step, made, CHANGES, interrupts=runner.JOURNAL_STOPS)
            for step in row["steps"]
        )
    except ValueError as error:
        raise _invalid(f"{tid}: {error}") from error
    if any(step.repeat and step.input not in deliver for step in steps):
        raise _invalid(f"{tid}: a repeated step acts on a delivered file")
    return Trial(tid, row["workflow"], row["case"], row["scope"], row["outcome"], made,
                 tuple(deliver), steps)  # fmt: skip


def load_trials(path: Path = TRIALS, catalog: Path = workflows.CATALOG) -> TrialCatalog:
    """Read every trial strictly: a malformed one is an error, never silently left out."""
    contracts = {case.id: case for case in workflows.load_catalog(catalog).cases}
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    data = yaml.safe_load(raw)
    if (
        not isinstance(data, dict)
        or not {"version", "fixtures", "trials"}
        <= set(data)
        <= {"version", "fixtures", "mail", "trials"}  # fmt: skip
        or type(data["version"]) is not int
        or data["version"] < 1
        or not isinstance(data["fixtures"], dict)
        or not isinstance(data["trials"], list)
        or not data["trials"]
    ):
        raise _invalid("it needs a positive version, fixtures and trials (and optional mail)")
    fixtures = {str(name): _fixture(str(name), value) for name, value in data["fixtures"].items()}
    try:
        mail = workflow_mail.parse_messages(data.get("mail", {}))
    except ValueError as error:
        raise _invalid(str(error)) from error
    trials: list[Any] = []
    for row in data["trials"]:
        if not isinstance(row, dict) or not {"id", "workflow", "case", "scope", "steps"} <= set(
            row
        ):
            raise _invalid("a trial has an id, workflow, case, scope and steps")
        tid, workflow = row["id"], row["workflow"]
        if not isinstance(tid, str) or not _ID.fullmatch(tid) or tid in {t.id for t in trials}:
            raise _invalid("trial ids are unique, lowercase words and dashes")
        if workflow not in ADAPTERS or workflow not in contracts:
            raise _invalid(f"{tid}: no adapter for workflow {workflow!r}")
        if set(contracts[workflow].checks) != set(CHECKS_OF[workflow]):
            raise _invalid(f"{tid}: the adapter's checks are not {workflow}'s checks")
        if row["case"] != "routine" and row["case"] not in ADVERSE[workflow]:
            raise _invalid(f"{tid}: case is routine or one of {ADVERSE[workflow]}")
        if row["scope"] not in SCOPES:
            raise _invalid(f"{tid}: scope is one of {SCOPES}")
        if workflow == "F5":
            trials.append(_f5_trial(row, fixtures))
        else:
            parser = PARSERS[workflow]
            try:
                trials.append(parser(row, mail))
            except ValueError as error:
                raise _invalid(f"{tid}: {error}") from error
    return TrialCatalog(data["version"], hashlib.sha256(raw).hexdigest(), fixtures,
                        tuple(trials), mail)  # fmt: skip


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
PARSERS = {
    "F4": workflow_mail.parse,
    "F1": workflow_meeting.parse,
    "F2": workflow_research.parse,
    "F3": workflow_experiment.parse,
}
CHECKS_OF = {"F5": CHECKS, "F4": workflow_mail.CHECKS, "F1": workflow_meeting.CHECKS,
             "F2": workflow_research.CHECKS, "F3": workflow_experiment.CHECKS}  # fmt: skip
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
    if not changes or changes[-1][0].after_sha256 != runner.sha(path):
        return False
    for entry, before in changes:
        if entry.operation is Operation.CREATE and before is not None:
            return False
        if entry.operation is Operation.OVERWRITE and (
            entry.backup_path is None or runner.sha(entry.backup_path) != before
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


# ------------------------------------------------------------------ running
def run_trial(
    trial: Trial, fixtures: Mapping[str, Fixture], registry: Any, embedder: Any, folder: Path
) -> dict[str, Any]:
    """One F5 trial in its own folder: its files, its own traces, journal and runs. Offline."""
    world, own = folder / "world", folder / "vesper"
    world.mkdir(parents=True)
    world = world.resolve()  # the form the parameter rules store, so paths compare exactly
    paths = {key: world / name for key, (_, name) in trial.files.items()}
    expected = {key: fixtures[name] for key, (name, _) in trial.files.items()}
    for key, path in paths.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        write_fixture(path, expected[key])

    def during(step: Step, before: dict[str, Any]) -> Any:
        if step.during_confirmation != "edit_input":
            return None

        def edit(key: str = step.input) -> None:
            expected[key] = _edited(paths[key], expected[key])
            before[str(paths[key])] = runner.sha(paths[key])  # the trial's change, not vesper's

        return edit

    ran = runner.run_steps(
        trial.steps,
        render=lambda step: step.request.format_map(paths),  # {key} path, {key.name} name
        registry=registry,
        embedder=embedder,
        world=world,
        own=own,
        executor=TrialExecutor(runs_root=own / "runs", secrets_present=frozenset()),
        offline=True,
        judge=lambda rows, journal: evaluate(trial, paths, expected, rows, journal),
        during=during,
        stop=lambda step, journal: runner.journal_stop(journal, step.interrupt),
    )
    return {**runner.trial_row(trial, CHECKS, ran), "outcome": trial.outcome}


ADAPTERS = {
    "F5": lambda trial, catalog, registry, embedder, folder: run_trial(
        trial, catalog.fixtures, registry, embedder, folder
    ),
    "F4": workflow_mail.run,
    "F1": workflow_meeting.run,
    "F2": workflow_research.run,
    "F3": workflow_experiment.run,
}


def summarise(rows: list[dict[str, Any]], workflow: str) -> dict[str, Any]:
    """One workflow's trials, routine and adverse also apart (``trial_runner.summarise``)."""
    return runner.summarise(rows, workflow, ADVERSE[workflow])


def run_all(catalog: TrialCatalog, registry: Any, embedder: Any, scratch: Path) -> dict[str, Any]:
    """Every trial, each in a fresh folder under ``scratch`` (the caller removes it), with
    every network connection refused for the whole run."""
    import time

    started = time.perf_counter()
    registry.index(embedder)
    index_prepare_ms = (time.perf_counter() - started) * 1000
    with runner.no_network(), runner.scratch_home(scratch / "home"):
        rows = [
            ADAPTERS[trial.workflow](trial, catalog, registry, embedder, scratch / str(n))
            for n, trial in enumerate(catalog.trials)
        ]
    contracts = workflows.load_catalog()
    adapted = sorted({row["workflow"] for row in rows})
    return {
        "format": 1,
        "mode": "synthetic_request_path_trials",
        "entry_point": "cli",
        "network": "refused (stand-ins answer the trial's own services)",
        "owner": "scripted: answers each gate as the step says, declines every pick",
        "fixture": {"version": catalog.version, "sha256": catalog.sha256},
        "workflow_catalog": {"version": contracts.version, "sha256": contracts.sha256},
        "models": {"embedding": embedder.model_name, "generative": "disabled"},
        "index_prepare_ms": round(index_prepare_ms, 3),
        "workflows": {workflow: summarise(rows, workflow) for workflow in adapted},
        "without_adapter": sorted({c.id for c in contracts.cases} - set(adapted)),
        "trials": rows,
    }
