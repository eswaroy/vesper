"""xlsx.create, xlsx.set_cell and xlsx.read: Excel files, edited as files.

Every workbook here is built in a temporary folder with openpyxl, and the known-folder
lookup is pointed at one, so no test touches a real workbook.
"""

import hashlib
import zipfile
from datetime import datetime

import openpyxl
import pytest
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Font

from vesper.capabilities.actions import known_folders
from vesper.capabilities.actions.filesystem import PreconditionError
from vesper.capabilities.actions.xlsx import (
    cell_reference,
    plan_create,
    plan_set_cell,
    typed,
)
from vesper.capabilities.errors import PreconditionError as ToolPreconditionError
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools.spreadsheets import plain, read_range
from vesper.core.executor import Executor
from vesper.core.parameters import extract
from vesper.core.resolver import Resolver, Verdict
from vesper.safety.confirm import decide
from vesper.safety.side_effects import classify, combine
from vesper.safety.undo import UndoJournal
from vesper.verify.checks.spreadsheets import (
    new_workbook_opens,
    only_the_asked_cell_changed,
    xlsx_read_matches_the_file,
)


@pytest.fixture
def journal(tmp_path):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    with UndoJournal(tmp_path / "undo", trash=lambda p: p.rename(bin_ / p.name)) as opened:
        yield opened


@pytest.fixture(scope="module")
def registry():
    return Registry.load()


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    folder = tmp_path / "Desktop ñ"
    folder.mkdir()
    monkeypatch.setattr(
        known_folders, "location", lambda name: folder if name == "Desktop" else None
    )
    return folder


def make_book(path, *, extra=False):
    """A small workbook: numbers, a formula, bold text, a merged range, a second sheet."""
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Budget"
    sheet["A1"], sheet["B1"] = "Item", "Cost"
    sheet["A2"], sheet["B2"] = "Rent", 1200
    sheet["A3"], sheet["B3"] = "Food", 300.5
    sheet["B4"] = "=SUM(B2:B3)"
    sheet["A1"].font = Font(bold=True)
    sheet["B2"].number_format = "0.00"
    sheet.merge_cells("D1:E1")
    sheet["D1"] = "Notes"
    other = book.create_sheet("Q1")
    other["A1"] = "quarter one"
    if extra:
        book.defined_names["TotalCost"] = openpyxl.workbook.defined_name.DefinedName(
            "TotalCost", attr_text="Budget!$B$4"
        )
    book.save(path)
    return path


@pytest.fixture
def book(tmp_path):
    return make_book(tmp_path / "budget ñ.xlsx", extra=True)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(spec, journal, tmp_path, **params):
    executor = Executor(runs_root=tmp_path / "runs")
    planned = executor.plan_action(spec, params)
    assert planned.planned, planned.reason
    return executor.execute(spec, params, journal=journal, trace_id="t1", plan=planned.plan)


# ------------------------------------------------------------------ helpers
@pytest.mark.parametrize(
    ("text", "ref"), [("b3", "B3"), (" AA10 ", "AA10"), ("XFD1048576", "XFD1048576")]
)
def test_cell_references_are_normalised(text, ref):
    assert cell_reference(text) == ref


@pytest.mark.parametrize("text", ["3B", "B0", "B", "XFE1", "A1048577", "B3:C4", ""])
def test_a_bad_cell_reference_is_refused(text):
    with pytest.raises(PreconditionError):
        cell_reference(text)


@pytest.mark.parametrize(
    ("text", "value"),
    [("45", 45), ("-7", -7), ("3.5", 3.5), (".5", 0.5), ("=SUM(A1:A3)", "=SUM(A1:A3)"),
     ("paid", "paid"), ("true", "true"), ("12 apples", "12 apples")],
)  # fmt: skip
def test_a_typed_value_is_read_as_excel_would(text, value):
    assert typed(text) == value and type(typed(text)) is type(value)


# ------------------------------------------------------------------ xlsx.create
def test_a_new_workbook_is_planned(tmp_path):
    plan = plan_create(str(tmp_path / "tracker.xlsx"))
    (change,) = plan.changes
    assert change.operation == "create" and change.content.startswith(b"PK")


def test_a_new_workbook_must_be_named_xlsx(tmp_path):
    with pytest.raises(PreconditionError, match="named with .xlsx"):
        plan_create(str(tmp_path / "tracker.xls"))


def test_a_workbook_that_exists_is_never_overwritten(book):
    with pytest.raises(PreconditionError, match="never overwrites"):
        plan_create(str(book))


def test_create_confirmed_verified_and_undone(registry, journal, tmp_path):
    target = tmp_path / "New book.xlsx"
    execution = run(registry.get("xlsx.create"), journal, tmp_path, path=str(target))
    assert execution.succeeded, execution.reason
    opened = openpyxl.load_workbook(target)
    assert opened.sheetnames == ["Sheet1"] and opened["Sheet1"]["A1"].value is None
    assert {c.name for c in execution.verification.runs} >= {"new_workbook_opens"}
    assert all(r.reversed for r in journal.undo("t1")) and not target.exists()


def test_the_new_workbook_check_catches_a_workbook_with_data(registry, journal, tmp_path):
    target = tmp_path / "New book.xlsx"
    params = {"path": str(target)}
    execution = run(registry.get("xlsx.create"), journal, tmp_path, **params)
    tampered = openpyxl.load_workbook(target)
    tampered.active["A1"] = "surprise"
    tampered.save(target)
    outcome = new_workbook_opens(execution.result, params, None)
    assert not outcome.passed and "not a new, empty" in outcome.reason


# ------------------------------------------------------------------ xlsx.set_cell: the plan
def test_the_plan_shows_the_old_and_the_new_value(book):
    plan = plan_set_cell(str(book), "B3", "45")
    (change,) = plan.changes
    assert change.operation == "edit" and change.target == book
    assert change.note == "set Budget!B3 from 300.5 to 45"
    assert change.before_sha256 == sha(book)


def test_an_empty_cell_is_said_to_be_empty(book):
    assert "from (empty) to" in plan_set_cell(str(book), "C9", "x").changes[0].note


def test_a_named_sheet_is_used_and_matched_without_case(book):
    note = plan_set_cell(str(book), "A1", "hello", "q1").changes[0].note
    assert note == "set Q1!A1 from 'quarter one' to 'hello'"


def test_an_unknown_sheet_lists_the_real_ones(book):
    with pytest.raises(PreconditionError, match="its sheets are 'Budget', 'Q1'"):
        plan_set_cell(str(book), "A1", "x", "Nope")


def test_a_cell_that_already_holds_the_value_is_refused(book):
    with pytest.raises(PreconditionError, match="already holds"):
        plan_set_cell(str(book), "B2", "1200")


def test_a_cell_inside_a_merged_range_is_refused(book):
    with pytest.raises(PreconditionError, match="inside the merged range D1:E1"):
        plan_set_cell(str(book), "E1", "x")


def test_a_protected_sheet_is_refused(tmp_path):
    path = tmp_path / "locked.xlsx"
    workbook = openpyxl.Workbook()
    workbook.active.protection.sheet = True
    workbook.save(path)
    with pytest.raises(PreconditionError, match="protected"):
        plan_set_cell(str(path), "A1", "x")


def test_a_workbook_open_in_excel_is_refused(book):
    (book.parent / f"~${book.name}").write_bytes(b"lock")
    with pytest.raises(PreconditionError, match="open in Excel"):
        plan_set_cell(str(book), "A1", "x")


@pytest.mark.parametrize("name", ["old.xls", "macros.xlsm", "notes.csv", "letter.docx"])
def test_other_file_types_are_refused(tmp_path, name):
    (tmp_path / name).write_bytes(b"x")
    with pytest.raises(PreconditionError, match="not an .xlsx workbook"):
        plan_set_cell(str(tmp_path / name), "A1", "x")


def test_a_workbook_that_is_not_a_zip_is_refused(tmp_path):
    (tmp_path / "broken.xlsx").write_bytes(b"this is not a workbook")
    with pytest.raises(PreconditionError, match="not a readable .xlsx"):
        plan_set_cell(str(tmp_path / "broken.xlsx"), "A1", "x")


def test_a_workbook_with_a_chart_is_refused_because_it_would_be_lost(tmp_path):
    path = tmp_path / "chart.xlsx"
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    for row in (("a", 1), ("b", 2), ("c", 3)):
        sheet.append(row)
    chart = BarChart()
    chart.add_data(Reference(sheet, min_col=2, min_row=1, max_row=3))
    sheet.add_chart(chart, "D2")
    workbook.save(path)
    before = sha(path)
    with pytest.raises(PreconditionError, match="charts"):
        plan_set_cell(str(path), "A1", "x")
    assert sha(path) == before


@pytest.mark.parametrize(
    ("part", "label"),
    [
        ("xl/pivotTables/pivotTable1.xml", "pivot tables"),
        ("xl/vbaProject.bin", "macros"),
        ("xl/externalLinks/externalLink1.xml", "links to other workbooks"),
        ("xl/media/image1.png", "pictures"),
        ("xl/slicers/slicer1.xml", "slicers"),
    ],
)
def test_every_part_openpyxl_would_drop_is_refused(book, part, label):
    with zipfile.ZipFile(book, "a") as archive:
        archive.writestr(part, b"x")
    with pytest.raises(PreconditionError, match=label):
        plan_set_cell(str(book), "A1", "x")


def test_a_relative_path_is_never_guessed():
    with pytest.raises(PreconditionError, match="not a full path"):
        plan_set_cell("budget.xlsx", "A1", "x")


# ------------------------------------------------------- xlsx.set_cell: through the executor
def test_set_cell_confirmed_verified_and_undone_to_the_exact_bytes(
    registry, book, journal, tmp_path
):
    original = sha(book)
    params = {"workbook": str(book), "cell": "B3", "value": "45", "sheet": ""}
    execution = run(registry.get("xlsx.set_cell"), journal, tmp_path, **params)
    assert execution.succeeded, execution.reason
    assert openpyxl.load_workbook(book)["Budget"]["B3"].value == 45
    assert {c.name for c in execution.verification.runs} >= {"only_the_asked_cell_changed"}
    assert sha(book) != original
    assert all(r.reversed for r in journal.undo("t1"))
    assert sha(book) == original  # not merely equivalent: the very same file


def test_an_edit_keeps_everything_else_in_the_workbook(registry, book, journal, tmp_path):
    params = {"workbook": str(book), "cell": "B3", "value": "45", "sheet": ""}
    assert run(registry.get("xlsx.set_cell"), journal, tmp_path, **params).succeeded
    after = openpyxl.load_workbook(book)
    sheet = after["Budget"]
    assert after.sheetnames == ["Budget", "Q1"] and after["Q1"]["A1"].value == "quarter one"
    assert sheet["A1"].font.bold and sheet["B2"].number_format == "0.00"
    assert sheet["B4"].value == "=SUM(B2:B3)"  # a formula stays a formula
    assert [str(r) for r in sheet.merged_cells.ranges] == ["D1:E1"]
    assert "TotalCost" in after.defined_names


def test_a_formula_is_written_as_a_formula(registry, book, journal, tmp_path):
    params = {"workbook": str(book), "cell": "B5", "value": "=B2*2", "sheet": "budget"}
    assert run(registry.get("xlsx.set_cell"), journal, tmp_path, **params).succeeded
    assert openpyxl.load_workbook(book)["Budget"]["B5"].value == "=B2*2"


def test_a_file_saved_after_the_plan_is_never_overwritten(registry, book, journal, tmp_path):
    """The person saved something in Excel between the yes and the write."""
    spec = registry.get("xlsx.set_cell")
    executor = Executor(runs_root=tmp_path / "runs")
    params = {"workbook": str(book), "cell": "B3", "value": "45", "sheet": ""}
    planned = executor.plan_action(spec, params)
    theirs = openpyxl.load_workbook(book)
    theirs["Budget"]["B2"] = 9999
    theirs.save(book)
    saved = sha(book)
    execution = executor.execute(spec, params, journal=journal, trace_id="t1", plan=planned.plan)
    assert not execution.succeeded
    assert sha(book) == saved  # their work is untouched
    assert (
        "changed since it was planned"
        in str(execution.result or execution.reason) + execution.reason
    )


def test_undo_refuses_to_overwrite_work_saved_after_the_edit(registry, book, journal, tmp_path):
    params = {"workbook": str(book), "cell": "B3", "value": "45", "sheet": ""}
    run(registry.get("xlsx.set_cell"), journal, tmp_path, **params)
    later = openpyxl.load_workbook(book)
    later["Budget"]["A2"] = "Rent (updated)"
    later.save(book)
    kept = sha(book)
    assert not any(r.reversed for r in journal.undo("t1"))
    assert sha(book) == kept


def test_the_cell_check_catches_a_second_cell_changing(registry, book, journal, tmp_path):
    params = {"workbook": str(book), "cell": "B3", "value": "45", "sheet": ""}
    execution = run(registry.get("xlsx.set_cell"), journal, tmp_path, **params)
    sneaky = openpyxl.load_workbook(book)
    sneaky["Budget"]["A2"] = "changed too"
    sneaky.save(book)
    outcome = only_the_asked_cell_changed(execution.result, params, None)
    assert not outcome.passed and "Budget!A2" in outcome.reason


def test_the_cell_check_catches_a_wrong_value(registry, book, journal, tmp_path):
    params = {"workbook": str(book), "cell": "B3", "value": "45", "sheet": ""}
    execution = run(registry.get("xlsx.set_cell"), journal, tmp_path, **params)
    outcome = only_the_asked_cell_changed(execution.result, dict(params, value="46"), None)
    assert not outcome.passed


def test_the_cell_check_catches_the_wrong_workbook(registry, book, journal, tmp_path):
    params = {"workbook": str(book), "cell": "B3", "value": "45", "sheet": ""}
    execution = run(registry.get("xlsx.set_cell"), journal, tmp_path, **params)
    other = make_book(tmp_path / "other.xlsx")
    outcome = only_the_asked_cell_changed(execution.result, dict(params, workbook=str(other)), None)
    assert not outcome.passed and "was asked for" in outcome.reason


def test_the_gate_asks_and_shows_the_change(registry, book):
    spec = registry.get("xlsx.set_cell")
    plan = plan_set_cell(str(book), "B3", "45")
    params = {"workbook": str(book), "cell": "B3", "value": "45"}
    decision = decide(
        spec, combine(classify("set B3 to 45"), spec.side_effects), params, changes=plan.changes
    )
    assert decision.required and decision.reversible
    assert "from 300.5 to 45" in decision.writes[0] and "vesper undo" in decision.undo


# ------------------------------------------------------------------ xlsx.read
def test_read_the_top_left_and_say_when_there_is_more(book):
    result = read_range(str(book))
    assert result["sheet"] == "Budget" and result["sheets"] == ["Budget", "Q1"]
    assert result["range"] == "A1:E4" and result["truncated"] is False
    assert result["rows"][1][:2] == ["Rent", 1200]


def test_a_range_and_a_sheet(book):
    assert read_range(str(book), "Budget", "A1:B2")["rows"] == [["Item", "Cost"], ["Rent", 1200]]
    assert read_range(str(book), "q1", "A1")["rows"] == [["quarter one"]]


def test_a_backwards_range_is_read_the_right_way_round(book):
    assert read_range(str(book), "", "B2:A1")["range"] == "A1:B2"


def test_a_formula_nobody_calculated_shows_itself_and_is_counted(book):
    result = read_range(str(book), "Budget", "B4")
    assert result["rows"] == [["=SUM(B2:B3)"]] and result["uncalculated"] == 1


def test_dates_are_plain_text(tmp_path):
    path = tmp_path / "dates.xlsx"
    workbook = openpyxl.Workbook()
    workbook.active["A1"] = datetime(2026, 9, 25, 10, 30)
    workbook.save(path)
    assert read_range(str(path), "", "A1")["rows"] == [["2026-09-25T10:30:00"]]
    assert plain(object()).startswith("<object")


def test_a_big_sheet_is_cut_short_and_says_so(tmp_path):
    path = tmp_path / "big.xlsx"
    workbook = openpyxl.Workbook()
    for row in range(1, 60):
        workbook.active.append([row, row * 2])
    workbook.save(path)
    result = read_range(str(path))
    assert result["truncated"] is True and len(result["rows"]) == 20


@pytest.mark.parametrize(
    ("cells", "message"),
    [("A1:ZZ9999", "over 2,000 cells"), ("here", "not a range"), ("A0", "not a range")],
)
def test_a_bad_or_huge_range_is_refused(book, cells, message):
    with pytest.raises(ToolPreconditionError, match=message):
        read_range(str(book), "", cells)


def test_read_refuses_what_is_not_a_workbook(tmp_path):
    (tmp_path / "a.csv").write_text("x")
    with pytest.raises(ToolPreconditionError, match="not an .xlsx"):
        read_range(str(tmp_path / "a.csv"))


def test_read_through_the_executor_and_verified(registry, book, tmp_path):
    spec = registry.get("xlsx.read")
    params = {"workbook": str(book), "sheet": "", "cells": "A1:B3"}
    execution = Executor(runs_root=tmp_path / "runs").execute(spec, params)
    assert execution.succeeded, execution.reason
    assert {c.name for c in execution.verification.runs} >= {"xlsx_read_matches_the_file"}


def test_the_read_check_catches_a_value_that_differs_from_the_file(book):
    result = read_range(str(book), "", "A1:B3")
    result["rows"][1][1] = 999
    outcome = xlsx_read_matches_the_file(result, {"workbook": str(book)}, None)
    assert not outcome.passed and "differ from the file" in outcome.reason


def test_the_read_check_catches_the_wrong_workbook(book, tmp_path):
    result = read_range(str(book), "", "A1:B3")
    other = make_book(tmp_path / "other.xlsx")
    outcome = xlsx_read_matches_the_file(result, {"workbook": str(other)}, None)
    assert not outcome.passed and "was asked for" in outcome.reason


# ------------------------------------------------------------------ from the request
def test_set_a_cell_from_a_written_path(registry, book):
    extraction = extract(registry.get("xlsx.set_cell"), f'set B3 to 45 in "{book}"')
    assert extraction.complete, extraction.problems
    assert extraction.params == {"workbook": str(book), "cell": "B3", "value": "45"}


def test_a_file_name_and_a_known_folder(registry, desktop):
    make_book(desktop / "budget.xlsx")
    extraction = extract(registry.get("xlsx.set_cell"), "set b3 to 45 in budget.xlsx on my desktop")
    assert extraction.params == {
        "workbook": str(desktop / "budget.xlsx"),
        "cell": "B3",
        "value": "45",
    }


def test_a_file_that_is_not_in_that_folder_is_a_question(registry, desktop):
    extraction = extract(
        registry.get("xlsx.set_cell"), "set B3 to 45 in missing.xlsx on my desktop"
    )
    assert (
        "workbook" in extraction.missing
        and "is not in your Desktop folder" in extraction.problems[0]
    )


def test_a_sheet_called_q1_is_not_the_cell_q1(registry, desktop):
    make_book(desktop / "budget.xlsx")
    text = "put 100 in B5 of budget.xlsx on sheet Q1 on my desktop"
    extraction = extract(registry.get("xlsx.set_cell"), text)
    assert extraction.params["cell"] == "B5" and extraction.params["sheet"] == "Q1"
    assert extraction.params["value"] == "100"


def test_a_formulas_own_references_are_not_the_cell(registry, desktop):
    make_book(desktop / "budget.xlsx")
    extraction = extract(
        registry.get("xlsx.set_cell"), "write =SUM(B2:B10) in B11 of budget.xlsx on my desktop"
    )
    assert extraction.params["cell"] == "B11" and extraction.params["value"] == "=SUM(B2:B10)"


def test_a_quoted_value_and_a_named_sheet(registry, desktop):
    make_book(desktop / "budget.xlsx")
    text = 'enter "rent due" in cell A9 of budget.xlsx in the Budget sheet on my desktop'
    params = extract(registry.get("xlsx.set_cell"), text).params
    assert params["value"] == "rent due" and params["sheet"] == "Budget" and params["cell"] == "A9"


def test_two_cells_are_a_question(registry, desktop):
    make_book(desktop / "budget.xlsx")
    extraction = extract(
        registry.get("xlsx.set_cell"), "set A1 to 5 and B2 to 6 in budget.xlsx on my desktop"
    )
    assert "cell" in extraction.missing and "more than one cell" in " ".join(extraction.problems)


def test_no_value_is_a_question(registry, desktop):
    make_book(desktop / "budget.xlsx")
    extraction = extract(
        registry.get("xlsx.set_cell"), "change cell B3 in budget.xlsx on my desktop"
    )
    assert "value" in extraction.missing


def test_read_a_range_from_the_request(registry, desktop):
    make_book(desktop / "budget.xlsx")
    extraction = extract(registry.get("xlsx.read"), "show me A1:C10 of budget.xlsx on my desktop")
    assert extraction.params == {"workbook": str(desktop / "budget.xlsx"), "cells": "A1:C10"}


def test_read_one_cell_and_a_sheet(registry, desktop):
    make_book(desktop / "budget.xlsx")
    extraction = extract(
        registry.get("xlsx.read"), "what is in cell B3 of budget.xlsx on sheet Budget on my desktop"
    )
    assert extraction.params["cells"] == "B3" and extraction.params["sheet"] == "Budget"


def test_create_from_a_name_and_a_folder(registry, desktop):
    extraction = extract(
        registry.get("xlsx.create"), "create a new excel file called budget on my desktop"
    )
    assert extraction.params == {"path": str(desktop / "budget.xlsx")}


# ------------------------------------------------------------------ resolution
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("create a new excel file called budget on my desktop", "xlsx.create"),
        ("make a spreadsheet named sales in my documents", "xlsx.create"),
        ("set B3 to 45 in budget.xlsx", "xlsx.set_cell"),
        ("put =SUM(B2:B10) in B11 of budget.xlsx", "xlsx.set_cell"),
        ("show me A1:C10 of budget.xlsx", "xlsx.read"),
        ("read sales.xlsx", "xlsx.read"),
    ],
)
def test_the_requests_dispatch_by_trigger(registry, text, expected):
    resolution = Resolver(registry).resolve(text, None)
    assert resolution.verdict is Verdict.DISPATCH and resolution.capability.id == expected


@pytest.mark.parametrize(
    "text",
    [
        "how do I create a spreadsheet in excel",
        "how should I set a cell to a formula in budget.xlsx",
        "how do I read an excel file in python",
    ],
)
def test_a_question_about_it_changes_nothing(registry, text):
    resolution = Resolver(registry).resolve(text, None)
    assert resolution.verdict is not Verdict.DISPATCH or resolution.capability.id == "xlsx.read"
    assert not (
        resolution.capability and resolution.capability.id in {"xlsx.create", "xlsx.set_cell"}
    )


def test_the_write_capabilities_do_not_take_each_others_requests(registry):
    for text, expected in (
        ("create a new excel file called budget on my desktop", "xlsx.create"),
        ("create a text file called notes.txt on my desktop saying buy milk", "fs.write_text"),
        ("create a new folder called Projects on my desktop", "fs.make_folder"),
    ):
        assert Resolver(registry).resolve(text, None).capability.id == expected
