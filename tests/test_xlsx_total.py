"""W04, F5: where a column's total goes, located by rules and refused rather than guessed."""

import pytest

from vesper.capabilities.errors import PreconditionError

HEAD = ["item", "unit", "amount"]
ROWS = [
    ["Hosting", "INR", 1200],
    ["Licences", "INR", 450],
    ["Travel", "INR", 2250],
    ["Training", "INR", 800],
    ["Support", "INR", 300],
]


def book(path, head=HEAD, rows=ROWS, extra=()):
    import openpyxl

    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Costs"
    sheet.append(head)
    for row in rows:
        sheet.append(row)
    for coordinate, value in extra:
        sheet[coordinate] = value
    workbook.save(path)
    return str(path)


def locate(path, column="", sheet=""):
    from vesper.capabilities.tools.spreadsheets import locate_total

    return locate_total(path, column=column, sheet=sheet)


def test_the_total_goes_under_the_named_column_and_covers_every_data_row(tmp_path):
    found = locate(book(tmp_path / "sep.xlsx"), "amount")
    assert found == {
        "workbook": str(tmp_path / "sep.xlsx"),
        "sheet": "Costs",
        "heading": "amount",
        "cell": "C7",
        "formula": "=SUM(C2:C6)",
        "rows": 5,
        "total": 5000,
    }


def test_a_plural_or_differently_cased_name_still_finds_the_heading(tmp_path):
    assert locate(book(tmp_path / "a.xlsx"), "Amounts")["cell"] == "C7"


def test_a_moved_column_and_an_extra_row_are_followed_not_assumed(tmp_path):
    rows = [
        ["Hosting", "INR", 1, 1250],
        ["Licences", "INR", 3, 450],
        ["Travel", "INR", 2, 1800],
        ["Training", "INR", 1, 600],
        ["Support", "INR", 1, 300],
        ["Hardware", "INR", 1, 3200],
    ]
    found = locate(book(tmp_path / "oct.xlsx", ["item", "unit", "qty", "amount"], rows), "amount")
    assert (found["cell"], found["formula"], found["total"]) == ("D8", "=SUM(D2:D7)", 7600)


def test_an_unnamed_column_is_the_only_column_of_numbers(tmp_path):
    assert locate(book(tmp_path / "a.xlsx"))["heading"] == "amount"
    rows = [[name, unit, 1, value] for name, unit, value in ROWS]
    two = book(tmp_path / "two.xlsx", ["item", "unit", "qty", "amount"], rows)
    with pytest.raises(PreconditionError, match="qty.*amount|which column"):
        locate(two)


def test_formulas_in_the_data_count_but_leave_no_precomputed_total(tmp_path):
    rows = [*ROWS[:4], ["Support", "INR", "=100*3"]]
    found = locate(book(tmp_path / "f.xlsx", rows=rows), "amount")
    assert found["formula"] == "=SUM(C2:C6)"
    assert "total" not in found


@pytest.mark.parametrize(
    ("rows", "extra", "column", "said"),
    [
        ([*ROWS[:2], ["Travel", "INR", None], *ROWS[3:]], (), "amount", "C4 is empty"),
        ([*ROWS[:2], ["Travel", "USD", 27], *ROWS[3:]], (), "amount", "INR.*USD"),
        ([*ROWS[:2], ["Travel", "INR", "n/a"], *ROWS[3:]], (), "amount", "C4 holds text"),
        (ROWS, (("A7", "Total"), ("C7", "=SUM(C2:C6)")), "amount", "already"),
        (ROWS, (("C9", 99),), "amount", "below"),
        (ROWS, (), "cost", "no column headed 'cost'"),
    ],
)
def test_what_cannot_be_totalled_for_sure_is_refused_saying_why(
    tmp_path, rows, extra, column, said
):
    path = book(tmp_path / "x.xlsx", rows=rows, extra=extra)
    with pytest.raises(PreconditionError, match=said):
        locate(path, column)


def test_two_columns_with_the_heading_asked_for_are_a_question(tmp_path):
    rows = [[name, value, value] for name, _, value in ROWS]
    path = book(tmp_path / "x.xlsx", ["item", "amount", "Amount"], rows)
    with pytest.raises(PreconditionError, match="two columns|B and C"):
        locate(path, "amount")


def test_only_an_existing_xlsx_workbook_is_read(tmp_path):
    (tmp_path / "notes.txt").write_text("hello", encoding="utf-8")
    for path in (tmp_path / "notes.txt", tmp_path / "missing.xlsx"):
        with pytest.raises(PreconditionError):
            locate(str(path), "amount")


def test_the_location_check_rereads_the_file(tmp_path):
    from vesper.verify.checks.spreadsheets import total_location_holds

    path = book(tmp_path / "sep.xlsx")
    good = locate(path, "amount")
    params = {"workbook": path, "column": "amount", "sheet": ""}
    assert total_location_holds(good, params, None).passed
    assert not total_location_holds(good | {"cell": "C6"}, params, None).passed
    assert not total_location_holds(good | {"formula": "=SUM(C2:C5)"}, params, None).passed
    assert not total_location_holds(good | {"total": 4999}, params, None).passed


def test_the_written_check_reads_the_formula_back_from_the_cell(tmp_path):
    import openpyxl

    from vesper.verify.checks.spreadsheets import total_written_where_located

    path = book(tmp_path / "sep.xlsx")
    result = {"cell": "C7", "formula": "=SUM(C2:C6)", "heading": "amount", "rows": 5,
              "edited": 1, "on_sheet": "Costs"}  # fmt: skip
    params = {"workbook": path, "column": "amount"}
    assert not total_written_where_located(result, params, None).passed
    workbook = openpyxl.load_workbook(path)
    workbook["Costs"]["C7"] = "=SUM(C2:C6)"
    workbook.save(path)
    assert total_written_where_located(result, params, None).passed


def _request(tmp_path, monkeypatch, words, answer=True):
    """The owner's words through the whole request path: rules, gate, runner, journal, trace."""
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.core.executor import Executor
    from vesper.core.orchestrator import run_request
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate
    from vesper.safety.undo import UndoJournal

    embedder = RealisticEmbedder()
    # Its fixtures are found from the real home, so it is loaded before the scratch one.
    registry = Registry.load(embedder=embedder)
    monkeypatch.setenv("VESPER_HOME", str(tmp_path / "home"))
    asked = []
    bin_ = tmp_path / "bin"
    bin_.mkdir(exist_ok=True)
    with (
        TraceWriter(tmp_path / "traces.sqlite") as writer,
        TraceStore(writer.db_path) as store,
        UndoJournal(tmp_path / "undo", trash=lambda p: p.rename(bin_ / p.name)) as journal,
    ):
        result = run_request(
            words,
            registry=registry,
            embedder=embedder,
            executor=Executor(runs_root=tmp_path / "runs"),
            writer=writer,
            store=store,
            gate=EgressGate(Redactor()),
            journal=journal,
            cwd=tmp_path,
            understand=False,
            confirm=lambda gate: asked.append(gate) or answer,
        )
        writer.flush()
        row = store.get(result.trace_id)
        return result, asked, row, journal


def _cells(path):
    import openpyxl

    return [list(r) for r in openpyxl.load_workbook(path)["Costs"].iter_rows(values_only=True)]


def test_the_whole_request_totals_the_column_after_one_question(tmp_path, monkeypatch):
    path = book(tmp_path / "atlas-2026-09.xlsx")
    words = (
        "Prepare this month's Atlas cost report from atlas-2026-09.xlsx: total the amount "
        "column below the data and keep every row as it is."
    )
    result, asked, row, _ = _request(tmp_path, monkeypatch, words)
    assert result.status == "executed", result.reason
    assert row["executed"] == "xlsx.add_total@1.0.0"
    assert len(asked) == 1  # one question, with the exact change
    assert any("C7" in line and "=SUM(C2:C6)" in line for line in asked[0].writes)
    assert _cells(path) == [HEAD, *ROWS, [None, None, "=SUM(C2:C6)"]]
    assert str(result.goal.status) == "completed"


def test_a_no_at_the_question_changes_nothing(tmp_path, monkeypatch):
    path = book(tmp_path / "sep.xlsx")
    result, asked, _, _ = _request(tmp_path, monkeypatch, "total the amount column of sep.xlsx",
                                   answer=False)  # fmt: skip
    assert result.status == "declined"
    assert len(asked) == 1
    assert _cells(path) == [HEAD, *ROWS]


def test_what_cannot_be_totalled_is_stopped_before_any_question(tmp_path, monkeypatch):
    rows = [*ROWS[:2], ["Travel", "USD", 27], *ROWS[3:]]
    path = book(tmp_path / "sep.xlsx", rows=rows)
    result, asked, _, _ = _request(tmp_path, monkeypatch, "total the amount column of sep.xlsx")
    assert result.status == "failed"
    assert "INR, USD" in result.reason
    assert asked == []
    assert _cells(path) == [HEAD, *rows]


def test_the_total_is_undone_by_the_request_s_own_journal(tmp_path, monkeypatch):
    from vesper.safety.undo import UndoJournal

    path = book(tmp_path / "sep.xlsx")
    result, _, _, _ = _request(tmp_path, monkeypatch, "total the amount column of sep.xlsx")
    assert result.status == "executed", result.reason
    bin_ = tmp_path / "bin"
    with UndoJournal(tmp_path / "undo", trash=lambda p: p.rename(bin_ / p.name)) as journal:
        undone = journal.undo(result.trace_id)
    assert undone and all(u.reversed for u in undone)
    assert _cells(path) == [HEAD, *ROWS]


def test_the_plan_says_the_write_is_asked_about_not_that_nothing_asks(tmp_path):
    """A composite that asks nothing upfront but asks before its ACTION step says so."""
    import io

    from vesper.api.present import gate_view
    from vesper.capabilities.registry import Registry
    from vesper.cli.request import print_gate
    from vesper.safety.confirm import decide
    from vesper.safety.side_effects import assess

    spec = Registry.load().get("xlsx.add_total")
    path = book(tmp_path / "sep.xlsx")
    words = f"total the amount column of {path}"
    gate = decide(spec, assess(words, spec.side_effects), {"workbook": path},
                  step_actions=("xlsx.set_cell",))  # fmt: skip
    assert not gate.required and gate.asks_later == ("xlsx.set_cell",)
    shown = io.StringIO()
    print_gate(gate, file=shown)
    headline = "xlsx.add_total asks before xlsx.set_cell changes anything."
    assert shown.getvalue().splitlines()[0] == headline
    assert gate_view(gate)["headline"] == headline
    assert "without asking" not in shown.getvalue()


def test_the_owner_s_time_at_the_question_is_not_the_task_s_time(tmp_path):
    """Hours at the gate do not use up the task's time bound: only its own work does."""
    from vesper.capabilities.registry import Registry
    from vesper.core.composite import CompositeRunner
    from vesper.core.executor import Executor
    from vesper.core.task_contract import TaskBounds, for_composite
    from vesper.safety.undo import UndoJournal

    class Clock:
        now = 0.0

        def __call__(self):
            self.now += 1.0  # each reading a second after the last
            return self.now

    clock = Clock()
    registry = Registry.load()
    spec = registry.get("xlsx.add_total")
    steps = tuple(registry.get(s.capability) for s in spec.steps)
    path = book(tmp_path / "sep.xlsx")
    params = {"workbook": path, "column": "amount", "sheet": ""}
    task = for_composite(spec, steps, input_names=tuple(params), original_request="total it",
                         sensitivity="NORMAL", bounds=TaskBounds(max_seconds=30))  # fmt: skip

    def answer(*_, **__):
        clock.now += 3 * 3600  # the owner answers three hours later
        return True

    runner = CompositeRunner(Executor(runs_root=tmp_path / "runs"), registry,
                             tasks_root=tmp_path / "tasks", clock=clock)  # fmt: skip
    with UndoJournal(tmp_path / "undo", trash=lambda p: None) as journal:
        run = runner.run(spec, params, journal=journal, trace_id="t1", confirm_step=answer,
                         task=task, request_text="total it")  # fmt: skip
    assert run.succeeded, run.reason
    assert run.run_ms < 30_000 < run.duration_ms
