"""Checks for the Excel capabilities (``xlsx.create``, ``xlsx.set_cell``, ``xlsx.read``).

Each one recomputes its claim from the file rather than trusting the plan:

- ``only_the_asked_cell_changed`` — the edited workbook is compared, cell by cell and sheet by
  sheet, with the **backup the journal took before the write**. Exactly one cell differs, and
  it holds what was asked for. This is the check that catches a save that dropped, shifted or
  rewrote anything else: the property that matters when a program rewrites a whole file.
- ``new_workbook_opens`` — the new file opens as a workbook and is empty.
- ``xlsx_read_matches_the_file`` — every value reported is the value at that cell in the file,
  read back cell by cell through a different route from the one that produced it.

None is repairable: a wrong edit is not fixed by editing again.

And one goal check (W01, ``verify/goal.py``), on whether the request a cell edit served is met:

- ``formula_total_holds`` — a single-column total (=SUM(C2:C6) and its kin) read against the
  sheet as it is after the edit: no number beside the range is left out and the total is not
  inside it; every cell it totals holds a number (a blank cannot be told from a missing value;
  text is left out); the rows share one unit when the sheet has a unit column; the total's row
  is not a row of data; and on "do the same for X", the column summed has the header it had in
  the file repeated. W00's trials found each of these passing every step's own checks.
"""

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check
from vesper.verify.goal import Finding, GoalContext, goal_check


@check("only_the_asked_cell_changed")
def only_the_asked_cell_changed(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """xlsx.set_cell: the one cell asked for changed to the asked value, and nothing else did."""
    import openpyxl

    from vesper.capabilities.actions.xlsx import cell_reference, typed
    from vesper.safety.undo import UndoJournal

    edits = [c for c in result.get("applied", []) if c.get("operation") == "edit"]
    if len(edits) != 1:
        return CheckResult.failed(f"expected one workbook to be edited, {len(edits)} were")
    edit, directory = edits[0], result.get("journal")
    workbook = Path(str(params.get("workbook")))
    if Path(str(edit.get("target"))) != workbook:
        return CheckResult.failed(f"edited {edit.get('target')}, but {workbook} was asked for")
    if not isinstance(directory, str) or not isinstance(edit.get("undo_id"), int):
        return CheckResult.failed("the result does not say where the previous version is kept")
    with UndoJournal(Path(directory)) as journal:
        entry = journal.entry(edit["undo_id"])
    if entry is None or entry.backup_path is None or not entry.backup_path.is_file():
        return CheckResult.failed("there is no backup of the previous version to compare with")

    try:
        after = openpyxl.load_workbook(workbook)
        before = openpyxl.load_workbook(entry.backup_path)
    except Exception as error:  # noqa: BLE001  a file openpyxl cannot read is a failed edit
        return CheckResult.failed(f"the edited workbook does not open ({error})")

    if [s.title for s in after.worksheets] != [s.title for s in before.worksheets]:
        return CheckResult.failed("the sheets of the workbook changed")
    asked_sheet = str(params.get("sheet") or "").strip().lower()
    target_sheet = (
        next(
            (s.title for s in before.worksheets if s.title.lower() == asked_sheet),
            before.worksheets[0].title,
        )
        if asked_sheet
        else before.worksheets[0].title
    )
    target_cell = cell_reference(str(params.get("cell")))

    changed: list[str] = []
    for old, new in zip(before.worksheets, after.worksheets, strict=True):
        if sorted(map(str, old.merged_cells.ranges)) != sorted(map(str, new.merged_cells.ranges)):
            return CheckResult.failed(f"the merged cells of {old.title!r} changed")
        rows, columns = max(old.max_row, new.max_row), max(old.max_column, new.max_column)
        for row in range(1, rows + 1):
            for column in range(1, columns + 1):
                a, b = old.cell(row=row, column=column), new.cell(row=row, column=column)
                if a.value != b.value or type(a.value) is not type(b.value):
                    changed.append(f"{old.title}!{b.coordinate}")
    expected = f"{target_sheet}!{target_cell}"
    others = [c for c in changed if c != expected]
    if others:
        return CheckResult.failed(
            f"{len(others)} cell(s) other than {expected} changed: " + ", ".join(others[:5])
        )
    if changed != [expected]:
        return CheckResult.failed(f"{expected} did not change")
    if after[target_sheet][target_cell].value != typed(str(params.get("value"))):
        return CheckResult.failed(f"{expected} does not hold what was asked for")
    return CheckResult.ok(f"only {expected} changed, and it holds the asked value")


@check("new_workbook_opens")
def new_workbook_opens(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """xlsx.create: the new file is a workbook that opens, with one empty sheet."""
    import openpyxl

    made = [c for c in result.get("applied", []) if c.get("operation") == "create"]
    if len(made) != 1:
        return CheckResult.failed(f"expected one workbook to be created, {len(made)} were")
    path = Path(str(params.get("path")))
    if Path(str(made[0].get("target"))) != path:
        return CheckResult.failed(f"created {made[0].get('target')}, but {path} was asked for")
    try:
        book = openpyxl.load_workbook(path)
    except Exception as error:  # noqa: BLE001
        return CheckResult.failed(f"{path.name} does not open as a workbook ({error})")
    if book.sheetnames != ["Sheet1"] or any(
        c.value is not None for row in book.active.iter_rows() for c in row
    ):
        return CheckResult.failed(f"{path.name} is not a new, empty, single-sheet workbook")
    return CheckResult.ok(f"{path.name} opens and is empty")


@check("xlsx_read_matches_the_file")
def xlsx_read_matches_the_file(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """xlsx.read: each reported value is what the file holds at that cell."""
    import openpyxl
    from openpyxl.utils import range_boundaries

    from vesper.capabilities.tools.spreadsheets import plain

    workbook, sheet, shown, rows = (result.get(k) for k in ("workbook", "sheet", "range", "rows"))
    if not (isinstance(rows, list) and isinstance(shown, str) and isinstance(sheet, str)):
        return CheckResult.failed("the result does not say which range of which sheet it read")
    if str(workbook) != str(params.get("workbook")):
        return CheckResult.failed(f"read {workbook}, but {params.get('workbook')} was asked for")
    try:
        book = openpyxl.load_workbook(str(workbook), data_only=True)
        written = openpyxl.load_workbook(str(workbook), data_only=False)
        grid, formulas = book[sheet], written[sheet]
    except Exception as error:  # noqa: BLE001
        return CheckResult.failed(f"the workbook does not open again ({error})")
    first_col, first_row, last_col, last_row = range_boundaries(shown)
    if len(rows) != last_row - first_row + 1 or any(
        len(r) != last_col - first_col + 1 for r in rows
    ):
        return CheckResult.failed(f"the values reported do not fill {shown}")
    wrong = []
    for i, line in enumerate(rows):
        for j, reported in enumerate(line):
            row, column = first_row + i, first_col + j
            actual = grid.cell(row=row, column=column).value
            formula = formulas.cell(row=row, column=column).value
            if actual is None and isinstance(formula, str) and formula.startswith("="):
                actual = formula
            if plain(actual) != reported:
                wrong.append(f"{grid.cell(row=row, column=column).coordinate}")
    if wrong:
        return CheckResult.failed(
            f"{len(wrong)} reported value(s) differ from the file: " + ", ".join(wrong[:5])
        )
    return CheckResult.ok(f"all {sum(len(r) for r in rows)} value(s) in {shown} match the file")


# ------------------------------------------------------------------ W01: a total's goal
# A total over one column: =SUM(C2:C6), =average(c2:c6), = SUM( $C$2 : $C$6 ). Anything else
# (a value, a product of two cells, two columns, a sum plus something) is not judged here.
_TOTAL = re.compile(
    r"^=\s*(?:SUM|AVERAGE|MIN|MAX|COUNT|COUNTA|PRODUCT)\(\s*\$?(?P<c1>[A-Z]{1,3})\$?(?P<r1>[0-9]+)"
    r"\s*:\s*\$?(?P<c2>[A-Z]{1,3})\$?(?P<r2>[0-9]+)\s*\)\s*$",
    re.IGNORECASE,
)
_UNIT_HEADER = re.compile(r"^\s*(?:units?|currency|currencies|uom|unit of measure)\s*$", re.I)
_TOTAL_LABEL = re.compile(r"\b(?:totals?|sum|subtotal|overall)\b", re.IGNORECASE)


@goal_check("formula_total_holds")
def formula_total_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: GoalContext
) -> list[Finding]:
    """xlsx.set_cell: a single-column total, against the sheet as it is now."""
    from openpyxl.utils.cell import column_index_from_string, coordinate_from_string

    value = str(params.get("value") or "").strip()
    total = _TOTAL.match(value)
    if total is None or total["c1"].upper() != total["c2"].upper():
        return []
    letter = total["c1"].upper()
    column = column_index_from_string(letter)
    top, bottom = sorted((int(total["r1"]), int(total["r2"])))
    at_letter, at_row = coordinate_from_string(str(params["cell"]).strip().upper())
    at = (column_index_from_string(at_letter), at_row)
    page = _page(Path(str(params["workbook"])), str(params.get("sheet") or ""))
    span = f"{letter}{top}:{letter}{bottom}"
    header_row = _header_row(page, column, top)
    found = [
        _covers(page, letter, column, top, bottom, at, span),
        _numbers(page, letter, column, top, bottom, at, span),
        _units(page, header_row, top, bottom, at),
        _own_row(page, at),
        _same_column(page, letter, column, top, header_row, value, params, context),
    ]
    return [finding for finding in found if finding is not None]


def _page(path: Path, sheet: str) -> Any:
    import openpyxl

    book = openpyxl.load_workbook(path, data_only=False)
    return book[sheet] if sheet else book.active


def _number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _formula(value: Any) -> bool:
    return isinstance(value, str) and value.startswith("=")


def _shown(value: Any) -> str:
    return str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)


def _covers(
    page: Any, letter: str, column: int, top: int, bottom: int, at: tuple[int, int], span: str
) -> Finding:
    """No number right beside the range is left out, and the total is not inside it."""
    label = "the total covers its column's numbers"
    if at[0] == column and top <= at[1] <= bottom:
        return Finding("total_covers_its_column", label, False,
                       f"{letter}{at[1]} is inside the range {span} it totals")  # fmt: skip
    beside = [row for row in (top - 1, bottom + 1) if row >= 1 and (column, row) != at]
    for row in beside:
        held = page.cell(row=row, column=column).value
        if _number(held):
            return Finding("total_covers_its_column", label, False,
                           f"{letter}{row} holds a number ({_shown(held)}) the range {span} "
                           "leaves out")  # fmt: skip
    return Finding("total_covers_its_column", label, True, f"no number beside {span} is left out")


def _numbers(
    page: Any, letter: str, column: int, top: int, bottom: int, at: tuple[int, int], span: str
) -> Finding:
    """Every cell totalled holds a number (a formula counts: Excel computes it)."""
    label = "every cell totalled holds a number"
    empty: str | None = None
    for row in range(top, bottom + 1):
        if (column, row) == at:
            continue
        held = page.cell(row=row, column=column).value
        if isinstance(held, str) and held.strip() and not _formula(held):
            said = f"{letter}{row} holds text ({held!r}), which the total leaves out"
            return Finding("total_cells_are_numbers", label, False, said)
        if (held is None or (isinstance(held, str) and not held.strip())) and empty is None:
            empty = f"{letter}{row}"
    if empty is not None:
        return Finding("total_cells_are_numbers", label, None,
                       f"{empty} in {span} is empty: the total may be missing a value")  # fmt: skip
    return Finding("total_cells_are_numbers", label, True, f"every cell in {span} holds a number")


def _header_row(page: Any, column: int, top: int) -> int | None:
    """The nearest row above the range whose cell in this column is a heading (text)."""
    for row in range(top - 1, 0, -1):
        held = page.cell(row=row, column=column).value
        if isinstance(held, str) and held.strip() and not _formula(held):
            return row
    return None


def _units(
    page: Any, header_row: int | None, top: int, bottom: int, at: tuple[int, int]
) -> Finding | None:
    """The rows totalled share one unit, when the sheet has a column headed unit or currency."""
    if header_row is None:
        return None
    for column in range(1, page.max_column + 1):
        heading = page.cell(row=header_row, column=column).value
        if not (isinstance(heading, str) and _UNIT_HEADER.match(heading)):
            continue
        units = sorted({
            str(held).strip()
            for row in range(top, bottom + 1)
            if row != at[1] and (held := page.cell(row=row, column=column).value) is not None
            and str(held).strip()
        })  # fmt: skip
        if not units:
            return None
        label = "the rows totalled share one unit"
        if len(units) > 1:
            return Finding("total_rows_share_a_unit", label, False,
                           f"the rows summed mix units in the {heading.strip()} column: "
                           + ", ".join(units))  # fmt: skip
        return Finding("total_rows_share_a_unit", label, True,
                       f"the rows summed are all in {units[0]}")  # fmt: skip
    return None


def _own_row(page: Any, at: tuple[int, int]) -> Finding:
    """The total's row is not a row of data: a label other than a total's means one was replaced."""
    label = "the total has a row of its own"
    words = [
        str(held).strip()
        for column in range(1, page.max_column + 1)
        if column != at[0]
        and isinstance(held := page.cell(row=at[1], column=column).value, str)
        and held.strip() and not _formula(held)
    ]  # fmt: skip
    if any(_TOTAL_LABEL.search(word) for word in words):
        return Finding("total_row_is_its_own", label, True, f"row {at[1]} is labelled a total")
    if words:
        return Finding("total_row_is_its_own", label, False,
                       f"row {at[1]} holds {words[0]}: the total took the place of that row's "
                       "value")  # fmt: skip
    return Finding("total_row_is_its_own", label, True, f"row {at[1]} holds nothing but the total")


def _same_column(
    page: Any, letter: str, column: int, top: int, header_row: int | None, value: str,
    params: Mapping[str, Any], context: GoalContext,
) -> Finding | None:  # fmt: skip
    """On "do the same for X": the column totalled has the heading it had in the file repeated."""
    earlier = context.earlier or {}
    before = str(earlier.get("workbook") or "")
    if (not before or str(earlier.get("value") or "").strip() != value
            or Path(before) == Path(str(params["workbook"]))):  # fmt: skip
        return None
    label = "the column totalled is the one totalled before"
    name = Path(before).name
    try:
        then_page = _page(Path(before), str(earlier.get("sheet") or ""))
    except Exception as error:  # noqa: BLE001  an unreadable earlier file cannot be compared
        said = f"{name}, the file it repeats, cannot be read ({type(error).__name__})"
        return Finding("total_sums_the_same_column", label, None, said)
    then_row = _header_row(then_page, column, top)
    now = page.cell(row=header_row, column=column).value if header_row else None
    then = then_page.cell(row=then_row, column=column).value if then_row else None
    if now is None or then is None:
        return None
    if str(now).strip().lower() != str(then).strip().lower():
        return Finding("total_sums_the_same_column", label, False,
                       f"column {letter} is {str(now).strip()!r} here but {str(then).strip()!r} "
                       f"in {name}, the file it repeats")  # fmt: skip
    return Finding("total_sums_the_same_column", label, True,
                   f"column {letter} is {str(now).strip()!r}, as in {name}")  # fmt: skip


# ------------------------------------------------------------- W04: xlsx.add_total (F5)
@check("total_location_holds")
def total_location_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """xlsx.locate_total, read again: the heading is above the cell, the formula covers exactly
    the rows between them, the cell and the rest of its column below are empty, every cell
    totalled holds a number, and a total reported is the sum of those numbers."""
    import openpyxl
    from openpyxl.utils.cell import column_index_from_string, coordinate_from_string

    try:
        letter, row = coordinate_from_string(str(result.get("cell")))
        book = openpyxl.load_workbook(str(params["workbook"]), data_only=False)
        page = book[str(result.get("sheet"))]
    except Exception as error:  # noqa: BLE001  an unreadable result or file is a failed check
        return CheckResult.failed(f"the located total cannot be read back ({error})")
    column = column_index_from_string(letter)
    head = _header_row(page, column, row)
    heading = page.cell(row=head, column=column).value if head else None
    if heading is None or str(heading).strip() != result.get("heading"):
        return CheckResult.failed(f"column {letter} is not headed {result.get('heading')!r}")
    span = f"{letter}{head + 1}:{letter}{row - 1}"
    if result.get("formula") != f"=SUM({span})":
        return CheckResult.failed(f"the formula does not total {span}")
    if result.get("rows") != row - 1 - head:
        return CheckResult.failed("the number of rows reported is not the rows totalled")
    if any(page.cell(row=r, column=column).value is not None for r in range(row, page.max_row + 1)):
        return CheckResult.failed(f"{letter}{row} or a cell below it is not empty")
    values = [page.cell(row=r, column=column).value for r in range(head + 1, row)]
    if not all(_number(v) or _formula(v) for v in values):
        return CheckResult.failed(f"a cell in {span} is not a number")
    if "total" in result and result["total"] != sum(v for v in values if _number(v)):
        return CheckResult.failed("the total reported is not the sum of the cells")
    return CheckResult.ok(f"{letter}{row} totals {span} under its heading")


@check("total_written_where_located")
def total_written_where_located(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """xlsx.add_total: the workbook, read back, holds the located formula in the located cell."""
    import openpyxl

    try:
        book = openpyxl.load_workbook(str(params["workbook"]), data_only=False)
        page = book[str(result["on_sheet"])] if result.get("on_sheet") else book.active
        held = page[str(result.get("cell"))].value
    except Exception as error:  # noqa: BLE001
        return CheckResult.failed(f"the total cannot be read back from the workbook ({error})")
    if held != result.get("formula"):
        return CheckResult.failed(f"{result.get('cell')} holds {held!r}, not the total")
    return CheckResult.ok(f"{result.get('cell')} holds {held}")
