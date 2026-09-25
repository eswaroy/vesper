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
"""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check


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
