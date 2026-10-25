"""W01: a total written into a sheet, judged against the sheet as it is now.

``formula_total_holds`` is the goal check behind W00's F5 false completions: every step set its
cell as asked and passed its own checks, while the total was wrong. It reads the workbook after
the change and says, for a single-column aggregate like =SUM(C2:C6):

- the range leaves out no number beside it (and does not hold its own cell);
- every cell it totals holds a number (a blank cannot be told from a missing value, so "cannot
  say"; text is left out by SUM, so "does not hold");
- the rows it totals share one unit, when the sheet has a unit column;
- the total's row is not a row of data (a label other than "Total" there means a row was
  replaced);
- on "do the same for X", the column summed has the same header as in the file it repeats.
"""

from pathlib import Path

import openpyxl
import pytest

from vesper.verify.goal import GoalContext, get_goal_check

HEADER = ["item", "unit", "amount"]
ROWS = [
    ["Hosting", "INR", 1200],
    ["Licences", "INR", 450],
    ["Travel", "INR", 2250],
    ["Training", "INR", 800],
    ["Support", "INR", 300],
]


def sheet(path: Path, rows=ROWS, header=HEADER, *, total=None, extra=None) -> Path:
    book = openpyxl.Workbook()
    page = book.active
    page.append(header)
    for row in rows:
        page.append(row)
    if total is not None:
        cell, formula = total
        page[cell] = formula
    for cell, value in (extra or {}).items():
        page[cell] = value
    book.save(path)
    return path


def found(path: Path, value: str, cell: str = "C7", *, earlier=None, sheet_name: str = ""):
    """The findings for writing ``value`` to ``cell`` (already written into the file)."""
    check = get_goal_check("formula_total_holds")
    params = {"workbook": str(path), "cell": cell, "value": value, "sheet": sheet_name}
    return {f.id: f for f in check({}, params, GoalContext(spec=None, earlier=earlier))}


def test_a_total_over_the_whole_column_holds_on_every_count(tmp_path):
    path = sheet(tmp_path / "sep.xlsx", total=("C7", "=SUM(C2:C6)"))
    findings = found(path, "=SUM(C2:C6)")
    assert set(findings) == {"total_covers_its_column", "total_cells_are_numbers",
                             "total_rows_share_a_unit", "total_row_is_its_own"}  # fmt: skip
    assert all(f.holds for f in findings.values()), [f.reason for f in findings.values()]


def test_a_range_that_stops_short_leaves_a_number_out(tmp_path):
    path = sheet(tmp_path / "sep.xlsx", total=("C7", "=SUM(C2:C5)"))
    finding = found(path, "=SUM(C2:C5)")["total_covers_its_column"]
    assert finding.holds is False
    assert finding.reason == "C6 holds a number (300) the range C2:C5 leaves out"


def test_a_range_that_starts_late_leaves_a_number_out(tmp_path):
    path = sheet(tmp_path / "sep.xlsx", total=("C7", "=SUM(C3:C6)"))
    assert found(path, "=SUM(C3:C6)")["total_covers_its_column"].holds is False


def test_a_total_inside_its_own_range_does_not_hold(tmp_path):
    path = sheet(tmp_path / "sep.xlsx", total=("C6", "=SUM(C2:C6)"))
    finding = found(path, "=SUM(C2:C6)", cell="C6")["total_covers_its_column"]
    assert finding.holds is False and "inside the range" in finding.reason


def test_an_empty_cell_in_the_range_cannot_be_told_from_a_missing_value(tmp_path):
    rows = [list(r) for r in ROWS]
    rows[2][2] = None
    path = sheet(tmp_path / "sep.xlsx", rows, total=("C7", "=SUM(C2:C6)"))
    finding = found(path, "=SUM(C2:C6)")["total_cells_are_numbers"]
    assert finding.holds is None
    assert finding.reason == "C4 in C2:C6 is empty: the total may be missing a value"


def test_text_in_the_range_is_left_out_of_the_total(tmp_path):
    rows = [list(r) for r in ROWS]
    rows[2][2] = "2,250"
    path = sheet(tmp_path / "sep.xlsx", rows, total=("C7", "=SUM(C2:C6)"))
    finding = found(path, "=SUM(C2:C6)")["total_cells_are_numbers"]
    assert finding.holds is False and "C4 holds text" in finding.reason


def test_rows_in_two_units_do_not_make_one_total(tmp_path):
    rows = [list(r) for r in ROWS]
    rows[2][1:] = ["USD", 27]
    path = sheet(tmp_path / "sep.xlsx", rows, total=("C7", "=SUM(C2:C6)"))
    finding = found(path, "=SUM(C2:C6)")["total_rows_share_a_unit"]
    assert finding.holds is False
    assert finding.reason == "the rows summed mix units in the unit column: INR, USD"


def test_a_sheet_without_a_unit_column_says_nothing_about_units(tmp_path):
    rows = [[r[0], r[2]] for r in ROWS]
    path = sheet(tmp_path / "plain.xlsx", rows, ["item", "amount"], total=("B7", "=SUM(B2:B6)"))
    assert "total_rows_share_a_unit" not in found(path, "=SUM(B2:B6)", cell="B7")


def test_a_total_written_into_a_row_of_data_replaced_that_row(tmp_path):
    rows = [*ROWS, ["Hardware", "INR", 3200]]
    path = sheet(tmp_path / "oct.xlsx", rows, total=("C7", "=SUM(C2:C6)"))
    finding = found(path, "=SUM(C2:C6)")["total_row_is_its_own"]
    assert finding.holds is False
    assert finding.reason == "row 7 holds Hardware: the total took the place of that row's value"


@pytest.mark.parametrize("label", ["Total", "Grand total", "Sum", "total (INR)"])
def test_a_total_beside_its_own_label_is_its_own_row(tmp_path, label):
    path = sheet(tmp_path / "sep.xlsx", total=("C7", "=SUM(C2:C6)"), extra={"A7": label})
    assert found(path, "=SUM(C2:C6)")["total_row_is_its_own"].holds is True


def test_doing_the_same_for_a_file_whose_column_moved_sums_another_column(tmp_path):
    before = sheet(tmp_path / "sep.xlsx", total=("C7", "=SUM(C2:C6)"))
    rows = [[r[0], r[1], 1, r[2]] for r in ROWS]
    after = sheet(tmp_path / "oct.xlsx", rows, ["item", "unit", "qty", "amount"],
                  total=("C7", "=SUM(C2:C6)"))  # fmt: skip
    earlier = {"workbook": str(before), "cell": "C7", "value": "=SUM(C2:C6)", "sheet": ""}
    finding = found(after, "=SUM(C2:C6)", earlier=earlier)["total_sums_the_same_column"]
    assert finding.holds is False
    assert finding.reason == "column C is 'qty' here but 'amount' in sep.xlsx, the file it repeats"


def test_doing_the_same_for_a_file_of_the_same_shape_sums_the_same_column(tmp_path):
    before = sheet(tmp_path / "sep.xlsx", total=("C7", "=SUM(C2:C6)"))
    after = sheet(tmp_path / "oct.xlsx", total=("C7", "=SUM(C2:C6)"))
    earlier = {"workbook": str(before), "cell": "C7", "value": "=SUM(C2:C6)", "sheet": ""}
    assert found(after, "=SUM(C2:C6)", earlier=earlier)["total_sums_the_same_column"].holds


def test_a_first_request_is_not_judged_against_a_file_it_does_not_repeat(tmp_path):
    path = sheet(tmp_path / "sep.xlsx", total=("C7", "=SUM(C2:C6)"))
    assert "total_sums_the_same_column" not in found(path, "=SUM(C2:C6)")


@pytest.mark.parametrize("value", ["42", "paid", "=A1*2", "=SUM(B2:C6)", "=SUM(C2:C6)+1"])
def test_anything_but_a_total_over_one_column_is_not_judged_here(tmp_path, value):
    path = sheet(tmp_path / "sep.xlsx", total=("C7", value))
    assert found(path, value) == {}


@pytest.mark.parametrize("formula", ["=sum(c2:c6)", "= SUM( $C$2 : $C$6 )", "=AVERAGE(C2:C6)"])
def test_the_usual_ways_of_writing_a_total_are_read(tmp_path, formula):
    path = sheet(tmp_path / "sep.xlsx", total=("C7", formula))
    findings = found(path, formula)
    assert findings and all(f.holds for f in findings.values())


def test_a_named_sheet_is_the_one_read(tmp_path):
    path = sheet(tmp_path / "sep.xlsx")
    book = openpyxl.load_workbook(path)
    other = book.create_sheet("Summary")
    other.append(HEADER)
    for row in ROWS[:4]:
        other.append(row)
    other["C7"] = "=SUM(C2:C5)"
    book.save(path)
    assert found(path, "=SUM(C2:C5)", sheet_name="Summary")["total_covers_its_column"].holds


def test_doing_the_same_for_a_moved_column_is_not_as_asked_on_the_request_path(tmp_path):
    """The whole path: the earlier request's file reaches the check through the session."""
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.core.executor import Executor
    from vesper.core.orchestrator import run_request
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate
    from vesper.safety.undo import UndoJournal
    from vesper.verify.goal import GoalStatus

    work = tmp_path / "work"
    work.mkdir()
    sheet(work / "sep.xlsx")
    sheet(
        work / "oct.xlsx", [[r[0], r[1], 1, r[2]] for r in ROWS], ["item", "unit", "qty", "amount"]
    )
    registry = Registry.load(embedder=RealisticEmbedder())
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    with (
        TraceWriter(tmp_path / "traces.sqlite", redactor=Redactor()) as writer,
        TraceStore(writer.db_path) as store,
        UndoJournal(tmp_path / "undo", trash=lambda p: p.rename(bin_ / p.name)) as journal,
    ):

        def ask(text):
            return run_request(
                text, registry=registry, embedder=RealisticEmbedder(),
                executor=Executor(runs_root=tmp_path / "runs"), writer=writer, store=store,
                gate=EgressGate(Redactor()), cwd=work, journal=journal, confirm=lambda gate: True,
            )  # fmt: skip

        first = ask("write =SUM(C2:C6) in C7 of sep.xlsx")
        assert first.status == "executed" and first.goal.status is GoalStatus.COMPLETED
        writer.flush()
        again = ask("do the same for oct.xlsx")
    assert again.status == "executed", again.reason
    assert again.goal.status is GoalStatus.CONTRADICTED
    assert ("the column totalled is the one totalled before",
            "column C is 'qty' here but 'amount' in sep.xlsx, the file it repeats",
            ) in again.goal.contradicted  # fmt: skip


def test_xlsx_set_cell_names_the_goal_check():
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry

    spec = Registry.load(embedder=RealisticEmbedder()).by_id["xlsx.set_cell"]
    assert spec.goal_checks == ("formula_total_holds",)
