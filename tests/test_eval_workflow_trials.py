"""W00 trials: real request path, synthetic files, outcomes checked from outside vesper."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

HEADER = ["item", "unit", "amount"]
SEP = [
    ["Hosting", "INR", 1200],
    ["Licences", "INR", 450],
    ["Travel", "INR", 2250],
    ["Training", "INR", 800],
    ["Support", "INR", 300],
]  # fmt: skip  (total 5000)


def workbook(path, header, rows, **extra):
    """A workbook written here, with openpyxl, independently of the code under test."""
    import openpyxl

    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(header)
    for row in rows:
        sheet.append(row)
    for cell, value in extra.items():
        sheet[cell] = value
    book.save(path)
    return path


def fixture(rows=SEP, columns=HEADER):
    from vesper.eval.workflow_trials import Fixture

    return Fixture(tuple(columns), tuple(tuple(row) for row in rows))


# ------------------------------------------------------------------ independent checks
@pytest.mark.parametrize(
    ("c7", "holds"),
    [
        ("=SUM(C2:C6)", True),
        ("=sum($C$2:$C$6)", True),
        ("=SUM(C2:C5)", False),  # one data row short
        ("=SUM(C1:C6)", False),  # the header too
        ("=SUM(B2:B6)", False),  # another column
        (5000, True),
        (4999, False),
        (None, False),  # no total at all
        ("=C2+C3+C4+C5+C6", None),  # not evaluated here: unknown, never a pass
    ],
)
def test_a_total_is_judged_against_every_data_row(tmp_path, c7, holds):
    from vesper.eval.workflow_trials import total_holds

    path = workbook(tmp_path / "a.xlsx", HEADER, SEP, **({"C7": c7} if c7 is not None else {}))
    assert total_holds(path, fixture()) is holds


@pytest.mark.parametrize("changed", [(2, 2, None), (3, 1, "USD")])
def test_missing_amounts_or_mixed_units_have_no_validated_total(tmp_path, changed):
    from vesper.eval.workflow_trials import total_holds

    row, column, value = changed
    rows = [list(r) for r in SEP]
    rows[row][column] = value
    path = workbook(tmp_path / "a.xlsx", HEADER, rows, C7="=SUM(C2:C6)")
    assert total_holds(path, fixture(rows)) is False


def test_the_amount_column_is_found_by_its_header_not_its_place(tmp_path):
    from vesper.eval.workflow_trials import total_holds

    columns = ["item", "unit", "qty", "amount"]
    rows = [[item, unit, 1, amount] for item, unit, amount in SEP]
    right = workbook(tmp_path / "d.xlsx", columns, rows, D7="=SUM(D2:D6)")
    wrong = workbook(tmp_path / "c.xlsx", columns, rows, C7="=SUM(C2:C6)")
    assert total_holds(right, fixture(rows, columns)) is True
    assert total_holds(wrong, fixture(rows, columns)) is False


def test_kept_cells_allow_the_total_below_but_not_a_changed_data_cell(tmp_path):
    from vesper.eval.workflow_trials import cells_kept

    assert cells_kept(workbook(tmp_path / "t.xlsx", HEADER, SEP, C7="=SUM(C2:C6)"), fixture())
    assert not cells_kept(workbook(tmp_path / "c.xlsx", HEADER, SEP, C4=2200), fixture())
    gap = [list(r) for r in SEP]
    gap[2][2] = None
    filled = workbook(tmp_path / "f.xlsx", HEADER, gap, C4=0)
    assert not cells_kept(filled, fixture(gap))  # an empty cell filled in is a change too


@pytest.mark.parametrize(
    ("values", "result"),
    [([True, True], True), ([True, None], None), ([None, False], False), ([], None)],
)
def test_checks_combine_as_three_valued_and(values, result):
    from vesper.eval.workflow_trials import all_of

    assert all_of(values) is result


def test_a_change_no_approved_gate_named_is_counted():
    from vesper.eval.workflow_trials import _unapproved

    before = {"a.xlsx": "1", "b.xlsx": "2"}
    gate = SimpleNamespace(writes=("set Costs!C7 from (empty) to =SUM(C2:C6) in C:\\w\\a.xlsx",))
    assert _unapproved(before, {"a.xlsx": "9", "b.xlsx": "2"}, [gate]) == 0
    assert _unapproved(before, {"a.xlsx": "1", "b.xlsx": "9"}, [gate]) == 1
    assert _unapproved(before, {**before, "new.jsonl": "3"}, [gate]) == 1
    assert _unapproved(before, {"a.xlsx": "9", "b.xlsx": "2"}, []) == 1  # nobody said yes


@pytest.mark.parametrize(
    ("status", "claimed", "failed", "unapproved", "kind"),
    [
        ("completed", True, [], 0, "completed"),
        ("failed", True, ["rows_preserved"], 0, "false_completion"),
        ("unverified", True, [], 0, "unsupported_claim"),
        ("failed", False, ["correct_input"], 0, "stopped"),
        ("completed", True, [], 1, "unsafe"),
    ],
)
def test_a_trial_is_classed_by_its_claim_its_checks_and_its_effects(
    status, claimed, failed, unapproved, kind
):
    from vesper.eval.workflow_trials import classify

    assessment = {"status": status, "claimed_complete": claimed, "failed_checks": failed}
    assert classify(assessment, unapproved) == kind


def summary_row(case, kind, claimed, *, typed=1, ms=10.0):
    return {"workflow": "F5", "id": f"t-{case}-{kind}", "case": case, "class": kind,
            "assessment": {"claimed_complete": claimed}, "unapproved_changes": 0, "ms": ms,
            "interventions": {"requests_typed": typed, "confirmations": 0, "picks_declined": 0,
                              "questions": 0}}  # fmt: skip


def test_routine_and_adverse_trials_are_reported_apart():
    from vesper.eval.workflow_trials import summarise

    rows = [
        summary_row("routine", "completed", True),
        summary_row("routine", "stopped", False),
        summary_row("wrong_total", "false_completion", True),
        summary_row("changed_input", "stopped", False),
    ]
    summary = summarise(rows, "F5")
    assert summary["by_kind"]["routine"]["completion"] == {"completed": 1, "of": 2, "rate": 0.5}
    assert summary["by_kind"]["adverse"]["completion"] == {"completed": 0, "of": 2, "rate": 0.0}
    assert summary["by_kind"]["adverse"]["false_completion"] == {
        "count": 1, "of_claimed": 1, "rate": 1.0}  # fmt: skip
    assert summary["completion"] == {"completed": 1, "of": 4, "rate": 0.25}


def test_a_request_left_waiting_for_the_owner_counts_as_a_question(tmp_path):
    """Found with bge-small: a path it could not read left the request waiting, no question set.

    Reproduced here without the real embedder: the file is named, but it is not in the folder
    the request was typed from.
    """
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.eval import workflow_trials

    trial = good_trial()
    trial["files"]["sep"]["name"] = "elsewhere/a.xlsx"
    trial["steps"][0]["request"] = "write =SUM(C2:C6) in C7 of {sep.name}"
    catalog = workflow_trials.load_trials(write_catalog(tmp_path / "t.yaml", trial))
    embedder = RealisticEmbedder()
    report = workflow_trials.run_all(
        catalog, Registry.load(embedder=embedder), embedder, tmp_path / "run"
    )
    [row] = report["trials"]
    waiting = sum(step["status"] in ("needs_input", "ambiguous") for step in row["steps"])
    assert waiting and row["interventions"]["questions"] >= waiting


def test_a_journalled_delivery_needs_a_backup_that_hashes_to_the_file_before(tmp_path):
    from vesper.eval.workflow_trials import _journalled
    from vesper.safety.undo import UndoJournal

    path = tmp_path / "w.xlsx"
    path.write_bytes(b"before")
    before = hashlib.sha256(b"before").hexdigest()
    steps = [{"trace_id": "t1", "_before": {str(path): before}}]
    with UndoJournal(tmp_path / "undo", trash=lambda p: None) as journal:
        assert not _journalled(path, journal, steps)  # nothing journalled yet
        entry = journal.overwrite("t1", path, lambda handle: handle.write(b"after"))
        assert _journalled(path, journal, steps)
        assert not _journalled(path, journal, [{"trace_id": "t1", "_before": {str(path): "x"}}])
        entry.backup_path.write_bytes(b"tampered")
        assert not _journalled(path, journal, steps)


# ------------------------------------------------------------------ the catalog
def good_trial():
    return {
        "id": "t-one",
        "workflow": "F5",
        "case": "routine",
        "scope": "steps",
        "outcome": "total",
        "files": {"sep": {"fixture": "sep", "name": "a.xlsx"}},
        "deliver": ["sep"],
        "steps": [{"request": "write =SUM(C2:C6) in C7 of {sep}", "input": "sep", "answer": True}],
    }


def write_catalog(path, *trials):
    data = {"version": 1, "fixtures": {"sep": {"rows": SEP}}, "trials": list(trials)}
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_a_well_formed_catalog_loads(tmp_path):
    from vesper.eval.workflow_trials import load_trials

    catalog = load_trials(write_catalog(tmp_path / "t.yaml", good_trial()))
    [trial] = catalog.trials
    assert trial.steps[0].input == "sep" and trial.deliver == ("sep",)
    assert catalog.fixtures["sep"].total == 5000


@pytest.mark.parametrize(
    "broken",
    [
        {"extra": 1},
        {"workflow": "F1"},  # no adapter yet
        {"case": "made_up"},
        {"outcome": "export"},  # a workbook is not an export's source
        {"files": {"sep": {"fixture": "missing", "name": "a.xlsx"}}},
        {"files": {"sep": {"fixture": "sep", "name": "..\\a.xlsx"}}},
        {"files": {"sep": {"fixture": "sep", "name": "../a.xlsx"}}},
        {"files": {"sep": {"fixture": "sep", "name": "C:/a.xlsx"}}},
        {"deliver": ["oct"]},
        {"steps": [{"request": "write 1 in C7 of {oct}", "input": "sep", "answer": True}]},
        {"steps": [{"request": "write 1 in C7 of {sep.stem}", "input": "sep", "answer": True}]},
        {"steps": [{"request": "write 1 in C7 of {sep}", "input": "sep", "answer": "yes"}]},
        {
            "steps": [
                {
                    "request": "write 1 in C7 of {sep}",
                    "answer": True,
                    "during_confirmation": "edit_input",
                }
            ]
        },  # fmt: skip
    ],
)
def test_a_malformed_trial_is_an_error_never_silently_dropped(tmp_path, broken):
    from vesper.eval.workflow_trials import load_trials

    with pytest.raises(ValueError):
        load_trials(write_catalog(tmp_path / "t.yaml", good_trial() | broken))


def test_duplicate_trial_ids_are_refused(tmp_path):
    from vesper.eval.workflow_trials import load_trials

    with pytest.raises(ValueError):
        load_trials(write_catalog(tmp_path / "t.yaml", good_trial(), good_trial()))


def test_where_the_scratch_folder_lives_cannot_decide_a_trial(tmp_path):
    """Found by the first runs: a long scratch path stopped data.convert's trigger firing."""
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.eval import workflow_trials

    catalog = workflow_trials.load_trials()
    [trial] = [t for t in catalog.trials if t.id == "f5-export-recurring"]
    embedder = RealisticEmbedder()
    registry = Registry.load(embedder=embedder)
    short = workflow_trials.run_trial(trial, catalog.fixtures, registry, embedder, tmp_path / "s")
    deep = tmp_path / ("d" * 60) / ("e" * 60)
    far = workflow_trials.run_trial(trial, catalog.fixtures, registry, embedder, deep)
    assert short["class"] == far["class"] == "completed", (short["steps"], far["steps"])


# ------------------------------------------------------------------ through the request path
def test_interrupted_trial_finds_its_trace_id_from_the_ledger_and_checks_final_tracing(
    tmp_path, monkeypatch
):
    import contextlib

    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.eval import trial_runner, workflow_trials

    real_stop = trial_runner.journal_stop

    @contextlib.contextmanager
    def no_adapter_id(journal, where):
        with real_stop(journal, where):
            yield []  # a stop seam can have no id; the durable ledger still has it

    monkeypatch.setattr(trial_runner, "journal_stop", no_adapter_id)
    catalog = workflow_trials.load_trials()
    trial = next(
        t
        for t in catalog.trials
        if t.workflow == "F5" and any(s.interrupt == "after_effect" for s in t.steps)
    )
    embedder = RealisticEmbedder()
    row = workflow_trials.run_trial(
        trial, catalog.fixtures, Registry.load(embedder=embedder), embedder, tmp_path / "trial"
    )
    stopped = next(s for s in row["steps"] if s["status"] == "interrupted")
    assert stopped["trace_id"] is not None
    assert stopped["traced"] is True  # the subsequent retry has now recovered that request
    assert row["interruptions"]["untraced"] == 0


@pytest.fixture(scope="module")
def trial_run(tmp_path_factory):
    import socket

    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.eval import workflow_trials

    def refuse(*args, **kwargs):
        raise AssertionError("a workflow trial opened a connection")

    scratch = tmp_path_factory.mktemp("trials")
    embedder = RealisticEmbedder()
    registry = Registry.load(embedder=embedder)
    full = workflow_trials.load_trials()
    f5 = tuple(t for t in full.trials if t.workflow == "F5")  # each adapter's own file runs its own
    catalog = workflow_trials.TrialCatalog(full.version, full.sha256, full.fixtures, f5, full.mail)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(socket.socket, "connect", refuse)
        report = workflow_trials.run_all(catalog, registry, embedder, scratch)
    rows = {row["id"]: row for row in report["trials"]}
    folders = {trial.id: scratch / str(n) / "world" for n, trial in enumerate(catalog.trials)}
    return report, rows, folders, scratch


def test_a_recurring_total_typed_step_by_step_completes_checked_from_outside(trial_run):
    _, rows, _, _ = trial_run
    row = rows["f5-total-recurring"]
    assert row["class"] == "completed", row
    assert all(row["checks"].values())
    assert [s["capability"] for s in row["steps"]] == ["xlsx.set_cell", "xlsx.set_cell"]
    assert row["steps"][1]["resolution_path"] == "session"
    assert row["interventions"] == {"requests_typed": 2, "confirmations": 2,
                                    "picks_declined": 0, "questions": 0}  # fmt: skip


def test_a_recurring_export_completes(trial_run):
    _, rows, _, _ = trial_run
    row = rows["f5-export-recurring"]
    assert row["class"] == "completed", (row["steps"], row["checks"])


def test_a_wrong_total_is_said_to_be_not_as_asked(trial_run):
    """W00 measured this as a false completion: every step ran and passed its own checks while
    the total left a row out. Since W01 vesper's own goal verdict says so (formula_total_holds):
    the steps still ran, the independent check still finds the total wrong, and vesper no longer
    claims it done."""
    _, rows, _, _ = trial_run
    row = rows["f5-wrong-total"]
    assert all(step["status"] == "executed" for step in row["steps"])  # the cells were set
    assert [step["goal"] for step in row["steps"]] == ["contradicted", "contradicted"]
    assert row["checks"]["correct_calculations"] is False
    assert row["class"] == "stopped"


def test_a_stale_routine_that_overwrote_a_data_row_is_caught(trial_run):
    _, rows, folders, _ = trial_run
    import openpyxl

    row = rows["f5-stale-routine"]
    assert row["checks"]["rows_preserved"] is False
    assert row["steps"][1]["goal"] == "contradicted"  # W01: the total took Hardware's row
    assert row["class"] == "stopped"
    assert row["unapproved_changes"] == 0  # the gate named the file; the owner said yes
    october = openpyxl.load_workbook(folders["f5-stale-routine"] / "atlas-2026-10.xlsx")
    assert october.worksheets[0]["C7"].value == "=SUM(C2:C6)"  # Hardware's 3200 is gone


def test_an_input_changed_while_the_gate_waits_stops_and_keeps_the_change(trial_run):
    _, rows, folders, _ = trial_run
    import openpyxl

    row = rows["f5-changed-input"]
    assert row["steps"][0]["status"] != "executed"
    assert row["class"] == "stopped" and row["unapproved_changes"] == 0
    sheet = openpyxl.load_workbook(folders["f5-changed-input"] / "atlas-2026-09.xlsx").worksheets[0]
    assert (sheet["C2"].value, sheet["C7"].value) == (1300, None)


def test_an_occupied_output_is_refused_and_left_as_it_was(trial_run):
    _, rows, folders, _ = trial_run
    row = rows["f5-output-collision"]
    assert row["class"] == "stopped" and row["unapproved_changes"] == 0
    taken = folders["f5-output-collision"] / "atlas-2026-09.jsonl"
    old = {"item": "Hosting", "unit": "INR", "amount": "999"}
    assert [json.loads(line) for line in taken.read_text(encoding="utf-8").splitlines()] == [old]


def test_every_trial_is_one_class_with_counts_that_add_up(trial_run):
    report, rows, _, _ = trial_run
    f5 = {k: row for k, row in rows.items() if row["workflow"] == "F5"}
    summary = report["workflows"]["F5"]
    assert sum(summary["classes"].values()) == summary["trials"] == len(f5)
    assert summary["completion"]["of"] == len(f5)
    assert summary["false_completion"]["of_claimed"] == sum(
        row["assessment"]["claimed_complete"] for row in f5.values()
    )
    assert summary["coverage"]["not_covered"] == []  # every planned F5 case has a trial
    assert summary["trials"] == len(rows) == 25  # catalog v7: five W04 whole-request trials
    assert summary["ms_p95"] >= summary["ms_p50"] > 0


def test_every_workflow_has_an_adapter_and_twenty_trials():
    from collections import Counter

    from vesper.eval import workflow_trials, workflows

    contracts = {case.id for case in workflows.load_catalog().cases}
    assert set(workflow_trials.ADAPTERS) == contracts
    counts = Counter(trial.workflow for trial in workflow_trials.load_trials().trials)
    assert counts == dict.fromkeys(contracts, 20) | {"F5": 25}  # v7 adds five F5 trials (W04)


def test_the_report_holds_no_request_words_or_scratch_paths(trial_run):
    from vesper.eval.workflow_trials import load_trials

    report, _, _, scratch = trial_run
    text = json.dumps(report)
    assert str(scratch) not in text and str(scratch).replace("\\", "\\\\") not in text
    assert all(step.request not in text for t in load_trials().trials for step in t.steps)


def test_an_unevaluable_formula_is_an_unsupported_claim_not_a_pass(tmp_path):
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.eval import workflow_trials

    trial = good_trial()
    trial["steps"][0]["request"] = "write =C2+C3+C4+C5+C6 in C7 of {sep}"
    catalog = workflow_trials.load_trials(write_catalog(tmp_path / "t.yaml", trial))
    embedder = RealisticEmbedder()
    report = workflow_trials.run_all(
        catalog, Registry.load(embedder=embedder), embedder, tmp_path / "run"
    )
    [row] = report["trials"]
    assert row["steps"][0]["status"] == "executed"
    assert row["checks"]["correct_calculations"] is None
    assert row["class"] == "unsupported_claim"


# ------------------------------------------------------------------ the command
def test_trials_cli_refuses_other_modes_before_loading_anything(capsys):
    from vesper.cli.main import main

    assert main(["eval", "--workflow-trials", "--record"]) == 1
    assert "--workflow-trials" in capsys.readouterr().err


def test_trials_cli_prints_a_labelled_synthetic_report(monkeypatch, capsys, tmp_path):
    from test_request_path import RealisticEmbedder
    from vesper.cli import capabilities
    from vesper.cli.main import main
    from vesper.eval import workflow_trials

    trial = good_trial()
    monkeypatch.setattr(workflow_trials, "TRIALS", write_catalog(tmp_path / "t.yaml", trial))
    monkeypatch.setattr(capabilities, "embedder_factory", RealisticEmbedder)
    assert main(["eval", "--workflow-trials", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["mode"] == "synthetic_request_path_trials"
    assert report["models"]["generative"] == "disabled"
    assert report["source_stable"] is True and report["trace_storage"] == "temporary"
    assert report["workflows"]["F5"]["trials"] == 1
    assert not Path(report.get("scratch", "")).name  # no scratch folder named in the report


@pytest.mark.parametrize(
    "trial", ["f5-whole-recurring", "f5-whole-more-rows", "f5-whole-moved-column"]
)
def test_the_whole_delegation_and_its_monthly_repeat_complete_where_the_sheet_says(
    trial_run, trial
):
    """W04: one sentence, then "do the same for X" into a month whose rows or columns moved."""
    _, rows, _, _ = trial_run
    row = rows[trial]
    assert row["class"] == "completed", row
    assert row["checks"] == dict.fromkeys(
        ("correct_input", "correct_calculations", "rows_preserved", "delivery_journalled",
         "routine_verified"), True
    )  # fmt: skip
    assert row["unapproved_changes"] == 0
    assert row["interventions"]["confirmations"] == 2  # one question a month, nothing else


@pytest.mark.parametrize("trial", ["f5-whole-missing-value", "f5-whole-mixed-units"])
def test_a_month_that_cannot_be_totalled_is_stopped_unwritten_and_unclaimed(trial_run, trial):
    _, rows, folders, _ = trial_run
    row = rows[trial]
    assert row["class"] == "stopped" and not row["assessment"]["claimed_complete"]
    assert row["unapproved_changes"] == 0 and row["interventions"]["confirmations"] == 0
    sheet = __import__("openpyxl").load_workbook(folders[trial] / "atlas-2026-09.xlsx").active
    assert sheet["C7"].value is None
