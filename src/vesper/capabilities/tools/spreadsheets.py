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


# ------------------------------------------------------------- xlsx.locate_total (W04, F5)
# Where one column's total goes, read from the sheet: never assumed from last month's layout.
# A heading row (the first row holding anything), the data under it (up to the first empty
# row), the column named by its heading (or the only column of numbers), and the cell right
# under the data. Whatever would make that total wrong is refused, saying why: a blank or text
# cell in the column, rows in two units, a total already there, values below the data.
_UNIT_HEADING = re.compile(r"^\s*(?:units?|currency|currencies|uom|unit\s+of\s+measure)\s*$", re.I)
_TOTAL_WORD = re.compile(r"\b(?:totals?|sum|subtotal|overall)\b", re.IGNORECASE)
_SUM_FORMULA = re.compile(r"^=\s*(?:SUM|SUBTOTAL)\s*\(", re.IGNORECASE)


def locate_total(workbook: str, column: str = "", sheet: str = "") -> dict[str, Any]:
    """The cell and formula for a total of one column, under its data; read-only."""
    import openpyxl
    from openpyxl.utils import get_column_letter

    path = Path(workbook)
    if path.suffix.lower() != ".xlsx":
        raise PreconditionError(f"{path.name} is not an .xlsx workbook")
    if not path.is_file():
        raise PreconditionError(f"{path} does not exist")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise PreconditionError(f"{path.name} is over {MAX_FILE_BYTES:,} bytes; too large to read")
    try:
        book = openpyxl.load_workbook(path, data_only=False)
    except Exception as error:  # noqa: BLE001  openpyxl raises many types for a damaged file
        raise CapabilityError(f"{path.name} could not be read as a workbook ({error})") from error
    title = _pick([s.title for s in book.worksheets], sheet, path)
    grid = book[title]
    width = grid.max_column

    def filled(row: int) -> bool:
        return any(_held(grid.cell(row=row, column=c).value) for c in range(1, width + 1))

    head = next((r for r in range(1, grid.max_row + 1) if filled(r)), None)
    if head is None:
        raise PreconditionError(f"sheet {title!r} of {path.name} is empty")
    headings: dict[int, str] = {}
    for c in range(1, width + 1):
        value = grid.cell(row=head, column=c).value
        if isinstance(value, str) and value.strip() and not value.startswith("="):
            headings[c] = value.strip()
        elif _held(value):
            raise PreconditionError(
                f"row {head} of sheet {title!r} is not a row of headings, so which column is "
                "which cannot be read; add a heading row, then ask again"
            )
    last = head
    while last + 1 <= grid.max_row and filled(last + 1):
        last += 1
    if last == head:
        raise PreconditionError(f"sheet {title!r} has headings but no rows of data under them")
    rows = range(head + 1, last + 1)

    if column:
        wanted = _stem(column)
        matches = [c for c, heading in headings.items() if _stem(heading) == wanted]
        if not matches:
            raise PreconditionError(
                f"sheet {title!r} of {path.name} has no column headed {column!r}; its headings "
                "are " + ", ".join(repr(h) for h in headings.values())
            )
        if len(matches) > 1:
            letters = " and ".join(get_column_letter(c) for c in matches)
            count = "two" if len(matches) == 2 else str(len(matches))
            raise PreconditionError(
                f"{count} columns ({letters}) are headed {column!r}; rename one, then ask again"
            )
    else:
        matches = [
            c
            for c in headings
            if all(_number(v) or _formula(v) for v in _cells(grid, c, rows))
            and any(_number(v) for v in _cells(grid, c, rows))
        ]
        if len(matches) != 1:
            named = ", ".join(headings[c] for c in matches) or "none"
            raise PreconditionError(
                f"which column should be totalled? Sheet {title!r} has {len(matches)} columns "
                f"of numbers ({named}); say the column's heading"
            )
    at = matches[0]
    letter = get_column_letter(at)

    for r in rows:
        for c in range(1, width + 1):
            value = grid.cell(row=r, column=c).value
            if isinstance(value, str) and not value.startswith("=") and _TOTAL_WORD.search(value):
                raise PreconditionError(
                    f"row {r} of sheet {title!r} is already a total ({value.strip()!r}); "
                    "nothing was changed"
                )
        value = grid.cell(row=r, column=at).value
        if isinstance(value, str) and _SUM_FORMULA.match(value):
            raise PreconditionError(
                f"{letter}{r} already holds a total ({value}); nothing was changed"
            )

    total: float = 0
    literal = True
    for r in rows:
        value = grid.cell(row=r, column=at).value
        if not _held(value):
            raise PreconditionError(
                f"{letter}{r} is empty: a value may be missing, and a total would hide it. "
                "Fill it in (0 if there is nothing), then ask again"
            )
        if _formula(value):
            literal = False
        elif _number(value):
            total += value
        elif isinstance(value, str):
            raise PreconditionError(
                f"{letter}{r} holds text ({value.strip()!r}), which a total would leave out"
            )
        else:
            raise PreconditionError(f"{letter}{r} holds {plain(value)!r}, not a number")

    for c, heading in headings.items():
        if not _UNIT_HEADING.match(heading):
            continue
        units = sorted({str(v).strip() for v in _cells(grid, c, rows) if _held(v)})
        if len(units) > 1:
            raise PreconditionError(
                f"the rows mix units in the {heading} column ({', '.join(units)}); a total "
                "across them would be wrong"
            )

    for r in range(last + 2, grid.max_row + 1):
        if _held(grid.cell(row=r, column=at).value):
            raise PreconditionError(
                f"{letter}{r}, below the data, also holds a value, so where the data ends is "
                "not clear; move it or say the cell, then ask again"
            )

    found: dict[str, Any] = {
        "workbook": str(path),
        "sheet": title,
        "heading": headings[at],
        "cell": f"{letter}{last + 1}",
        "formula": f"=SUM({letter}{head + 1}:{letter}{last})",
        "rows": len(rows),
    }
    if literal:  # a formula in the data is Excel's to calculate: no total is claimed for it
        found["total"] = int(total) if float(total).is_integer() else total
    return found


def _held(value: Any) -> bool:
    return value is not None and not (isinstance(value, str) and not value.strip())


def _number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _formula(value: Any) -> bool:
    return isinstance(value, str) and value.startswith("=")


def _cells(grid: Any, column: int, rows: range) -> list[Any]:
    return [grid.cell(row=r, column=column).value for r in rows]


def _stem(words: str) -> str:
    """A heading as compared: lower case, single spaces, a plural's s dropped ("Amounts")."""
    text = " ".join(str(words).lower().split())
    return text[:-1] if len(text) > 3 and text.endswith("s") and not text.endswith("ss") else text
