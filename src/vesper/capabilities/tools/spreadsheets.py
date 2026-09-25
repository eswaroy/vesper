"""``xlsx.read`` — what is in a range of an Excel file, without opening Excel.

Read-only and local: nothing is written anywhere, not even in the run folder, and the values
stay on this machine (``max_sensitivity: CRITICAL``, no network). The result is a grid of
values, with the sheet's name, the range actually read, and whether the sheet has more than
was shown, so a cut-short answer never passes for a complete one.

A formula's **calculated value** is read from the file, which Excel stores when it saves. A
workbook that was written by a program and never opened in Excel has formulas and no
calculated values; those cells show the formula itself, and the result counts them
(``uncalculated``) so nobody mistakes a formula for its answer.
"""

import re
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

from vesper.capabilities.errors import CapabilityError, PreconditionError

DEFAULT_ROWS, DEFAULT_COLUMNS = 20, 15  # what is read when no range is asked for
MAX_CELLS_READ = 2_000  # the most one read returns
MAX_FILE_BYTES = 10_000_000
_RANGE = re.compile(
    r"^\$?([A-Za-z]{1,3})\$?([1-9][0-9]{0,6})(?::\$?([A-Za-z]{1,3})\$?([1-9][0-9]{0,6}))?$"
)


def read_range(workbook: str, sheet: str = "", cells: str = "") -> dict[str, Any]:
    """The values in ``cells`` (``A1:C10``, or one cell) of ``sheet``; the top left if neither."""
    import openpyxl
    from openpyxl.utils import get_column_letter

    path = Path(workbook)
    if path.suffix.lower() != ".xlsx":
        raise PreconditionError(f"{path.name} is not an .xlsx workbook")
    if not path.is_file():
        raise PreconditionError(f"{path} does not exist")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise PreconditionError(
            f"{path.name} is over {MAX_FILE_BYTES:,} bytes; too large to read whole"
        )
    try:
        values = openpyxl.load_workbook(path, data_only=True)
    except Exception as error:  # noqa: BLE001  openpyxl raises many types for a damaged file
        raise CapabilityError(f"{path.name} could not be read as a workbook ({error})") from error

    names = [worksheet.title for worksheet in values.worksheets]
    title = _pick(names, sheet, path)
    grid = values[title]
    formulas: dict[str, Any] = {}  # loaded only if a cell in the range is empty

    def written() -> Any:
        """The sheet with its formulas as written: a second load, needed only for empty cells."""
        if not formulas:
            formulas["sheet"] = openpyxl.load_workbook(path, data_only=False)[title]
        return formulas["sheet"]

    first_row, first_col, last_row, last_col = _bounds(cells, grid, get_column_letter)
    if (last_row - first_row + 1) * (last_col - first_col + 1) > MAX_CELLS_READ:
        raise PreconditionError(
            f"that range is over {MAX_CELLS_READ:,} cells; ask for a smaller range such as A1:J50"
        )

    rows: list[list[Any]] = []
    uncalculated = 0
    for row in range(first_row, last_row + 1):
        line: list[Any] = []
        for column in range(first_col, last_col + 1):
            value = grid.cell(row=row, column=column).value
            if value is None:  # empty, or a formula nobody calculated: only the file can say
                formula = written().cell(row=row, column=column).value
                if isinstance(formula, str) and formula.startswith("="):
                    value, uncalculated = formula, uncalculated + 1
            line.append(plain(value))
        rows.append(line)

    shown = f"{get_column_letter(first_col)}{first_row}:{get_column_letter(last_col)}{last_row}"
    more = (not cells) and (grid.max_row > last_row or grid.max_column > last_col)
    return {
        "workbook": str(path),
        "sheet": title,
        "sheets": names,
        "range": shown,
        "rows": rows,
        "truncated": bool(more),
        "uncalculated": uncalculated,
    }


def plain(value: Any) -> Any:
    """A cell value as plain JSON: dates as ISO text, anything unusual as its text."""
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, datetime | date | time):
        return value.isoformat()
    return str(value)


def _pick(names: list[str], wanted: str, path: Path) -> str:
    if not wanted:
        return names[0]
    for name in names:
        if name.lower() == wanted.strip().lower():
            return name
    raise PreconditionError(
        f"{path.name} has no sheet called {wanted!r}; its sheets are "
        + ", ".join(repr(name) for name in names)
    )


def _bounds(cells: str, grid: Any, letter: Any) -> tuple[int, int, int, int]:
    from openpyxl.utils import column_index_from_string

    if not cells:
        return (
            1,
            1,
            min(max(grid.max_row, 1), DEFAULT_ROWS),
            min(max(grid.max_column, 1), DEFAULT_COLUMNS),
        )
    match = _RANGE.match(cells.strip())
    if match is None:
        raise PreconditionError(f"{cells!r} is not a range such as A1:C10 or B3")
    c1, r1, c2, r2 = match.groups()
    first_col, first_row = column_index_from_string(c1.upper()), int(r1)
    last_col = column_index_from_string(c2.upper()) if c2 else first_col
    last_row = int(r2) if r2 else first_row
    if last_col < first_col or last_row < first_row:
        first_col, last_col = sorted((first_col, last_col))
        first_row, last_row = sorted((first_row, last_row))
    return first_row, first_col, last_row, last_col
