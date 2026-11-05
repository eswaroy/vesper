"""A table read from a workbook or a CSV, cell by cell, with every cell's kind said (W09).

One reader for ``xlsx.analyze``, ``xlsx.reconcile`` and ``report.check``: the first filled row
is the headings, the data is every row under it to the first fully empty row, and anything
further down is counted as rows not read (an accurate partial, never a silent one). Each cell
is one of: ``number``, ``text_number`` (a number stored as text: Excel's SUM leaves it out, and
so does vesper, saying so), ``text``, ``empty``, ``error`` (``#DIV/0!``, ``#REF!``),
``uncalculated`` (a formula a program wrote and no spreadsheet calculated), ``date``, ``bool``.

Read-only. A macro-enabled workbook (``.xlsm``) is refused: a document's contents never become
something that runs. A CSV's numbers are text by nature; their decimal mark is decided per
column (``core/numbers.column_locale``), and one the column cannot settle is a problem, not a
guess. The source's SHA-256 is taken before and after, so "unchanged" is evidence.
"""

import csv
import hashlib
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from typing import Any

MAX_BYTES = 20_000_000
MAX_ROWS = 200_000
MAX_LISTED = 50  # rows named in a problem; the count is always whole
ERRORS = frozenset(
    {
        "#DIV/0!",
        "#N/A",
        "#NAME?",
        "#NULL!",
        "#NUM!",
        "#REF!",
        "#VALUE!",
        "#SPILL!",
        "#CALC!",
        "#GETTING_DATA",
    }
)
SUPPORTED = (".xlsx", ".csv")
REFUSED = (".xlsm", ".xltm", ".xlsb", ".xls")
_UNIT_HEADING = re.compile(r"^\s*(?:units?|currency|currencies|uom|unit\s+of\s+measure)\s*$", re.I)
_HEADING_UNIT = re.compile(r"\(\s*([^()]{1,12})\s*\)\s*$")


class TableError(ValueError):
    """The file cannot be read as a table: the message says why and what to do."""


@dataclass(frozen=True, slots=True)
class Cell:
    kind: str
    value: Any  # a Decimal for number / text_number, the text, the error code, None
    raw: Any = None  # the value as the file holds it


@dataclass(slots=True)
class Table:
    path: Path
    sheet: str
    headings: list[str]
    header_row: int
    rows: list[tuple[int, list[Cell]]]  # (row number in the file, cells)
    unread_rows: int = 0  # filled rows below the first fully empty row
    sha256: str = ""
    notes: list[str] = field(default_factory=list)

    def column(self, name: str) -> int:
        """The index of the column headed ``name`` (plurals forgiven); a question otherwise."""
        wanted = stem(name)
        hits = [i for i, h in enumerate(self.headings) if stem(h) == wanted]
        if not hits and wanted.endswith((" value", " values")):  # "the amount values"
            wanted = stem(wanted.rsplit(" ", 1)[0])
            hits = [i for i, h in enumerate(self.headings) if stem(h) == wanted]
        if not hits:
            hits = [
                i
                for i, h in enumerate(self.headings)
                if wanted and wanted in stem(_HEADING_UNIT.sub("", h))
            ]
        if not hits:
            raise TableError(
                f"{self.path.name} has no column headed {name!r}; its headings are "
                + ", ".join(repr(h) for h in self.headings if h)
            )
        if len(hits) > 1:
            named = ", ".join(repr(self.headings[i]) for i in hits)
            raise TableError(f"{len(hits)} columns could be {name!r} ({named}); say which")
        return hits[0]

    def unit_of(self, index: int) -> str:
        """The unit a heading names in brackets ("Amount (USD)"), or ""."""
        found = _HEADING_UNIT.search(self.headings[index])
        return found.group(1).strip() if found else ""

    def unit_column(self) -> int | None:
        hits = [i for i, h in enumerate(self.headings) if _UNIT_HEADING.match(h)]
        return hits[0] if len(hits) == 1 else None


def stem(words: str) -> str:
    """A heading as compared: lower case, single spaces, a plural's s dropped."""
    text = " ".join(str(words).lower().split())
    return text[:-1] if len(text) > 3 and text.endswith("s") and not text.endswith("ss") else text


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def checked_path(text: str) -> Path:
    path = Path(text)
    suffix = path.suffix.lower()
    if suffix in REFUSED:
        raise TableError(
            f"{path.name} is a {suffix} file: macro-enabled and old binary workbooks "
            "are not read here; save it as .xlsx first"
        )
    if suffix not in SUPPORTED:
        raise TableError(f"{path.name} is not an .xlsx workbook or a .csv file")
    if not path.is_file():
        raise TableError(f"{path} does not exist")
    if path.stat().st_size > MAX_BYTES:
        raise TableError(f"{path.name} is over {MAX_BYTES:,} bytes; too large to read whole")
    return path


def read_table(text: str, sheet: str = "") -> Table:
    path = checked_path(text)
    before = sha256(path)
    table = _read_csv(path) if path.suffix.lower() == ".csv" else _read_xlsx(path, sheet)
    table.sha256 = before
    if sha256(path) != before:
        raise TableError(f"{path.name} changed while it was read; try again when it is saved")
    return table


def _kind(value: Any, *, csv_text: bool = False) -> Cell:
    from vesper.core.numbers import parse_number

    if value is None or (isinstance(value, str) and not value.strip()):
        return Cell("empty", None, value)
    if isinstance(value, bool):
        return Cell("bool", value, value)
    if isinstance(value, int | float):
        return Cell("number", Decimal(str(value)), value)
    if isinstance(value, datetime | date | time):
        return Cell("date", value.isoformat(), value)
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.upper() in ERRORS:
            return Cell("error", stripped.upper(), value)
        if stripped.startswith("=") and not csv_text:  # a CSV's "=..." is data, not a formula
            return Cell("uncalculated", stripped, value)
        reading = parse_number(stripped)
        if reading.value is not None:
            return Cell("text_number", reading.value, value)
        if reading.problem and "thousands separator or a decimal mark" in reading.problem:
            return Cell("text_number", None, value)  # a number, its mark to be settled
        return Cell("text", stripped, value)
    return Cell("text", str(value), value)


def _rows_from(
    grid: list[list[Any]], *, csv_text: bool = False
) -> tuple[list[str], int, list[tuple[int, list[Cell]]], int]:
    def filled(row: list[Any]) -> bool:
        return any(_kind(v).kind != "empty" for v in row)

    head = next((i for i, row in enumerate(grid) if filled(row)), None)
    if head is None:
        raise TableError("the sheet is empty")
    width = max(len(r) for r in grid)
    headings = [str(v).strip() if v is not None else "" for v in grid[head]] + [""] * (
        width - len(grid[head])
    )
    rows: list[tuple[int, list[Cell]]] = []
    index = head + 1
    while index < len(grid) and filled(grid[index]):
        cells = [_kind(v, csv_text=csv_text) for v in grid[index]] + [Cell("empty", None)] * (
            width - len(grid[index])
        )
        rows.append((index + 1, cells))
        index += 1
        if len(rows) > MAX_ROWS:
            raise TableError(f"over {MAX_ROWS:,} rows; too many to read here")
    unread = sum(1 for row in grid[index:] if filled(row))
    return headings, head + 1, rows, unread


def _read_xlsx(path: Path, sheet: str) -> Table:
    import openpyxl

    try:
        values = openpyxl.load_workbook(path, data_only=True, read_only=True)
        formulas = openpyxl.load_workbook(path, data_only=False, read_only=True)
    except Exception as error:  # noqa: BLE001 - openpyxl raises many types for a damaged file
        raise TableError(
            f"{path.name} could not be read as a workbook ({type(error).__name__})"
        ) from None
    try:
        names = values.sheetnames
        title = (
            names[0]
            if not sheet
            else next((n for n in names if n.lower() == sheet.strip().lower()), None)
        )
        if title is None:
            raise TableError(
                f"{path.name} has no sheet called {sheet!r}; its sheets are "
                + ", ".join(repr(n) for n in names)
            )
        grid = [list(r) for r in values[title].iter_rows(values_only=True)]
        written = [list(r) for r in formulas[title].iter_rows(values_only=True)]
    finally:
        values.close()
        formulas.close()
    for r, row in enumerate(grid):  # a formula with no stored value shows as the formula
        for c, value in enumerate(row):
            if value is None and r < len(written) and c < len(written[r]):
                formula = written[r][c]
                if isinstance(formula, str) and formula.startswith("="):
                    row[c] = formula
    headings, head, rows, unread = _rows_from(grid)
    return Table(path, title, headings, head, rows, unread)


def _read_csv(path: Path) -> Table:
    from vesper.core.numbers import column_locale, parse_number

    raw = path.read_bytes()
    text = raw.decode("utf-8-sig", errors="replace")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    grid = [list(r) for r in csv.reader(io.StringIO(text), dialect)]
    headings, head, rows, unread = _rows_from(grid, csv_text=True)
    table = Table(path, "", headings, head, rows, unread)
    for c in range(len(headings)):  # a CSV's numbers are text: each column settles its mark
        texts = [cells[c].raw for _, cells in rows if cells[c].kind == "text_number"]
        mark, problem = column_locale([t for t in texts if isinstance(t, str)])
        if problem:
            table.notes.append(f"column {headings[c]!r}: {problem}")
        for i, (number, cells) in enumerate(rows):
            cell = cells[c]
            if cell.kind != "text_number":
                continue
            value = parse_number(str(cell.raw), mark=mark).value
            cells[c] = (
                Cell("number", value, cell.raw)
                if value is not None and not problem
                else (Cell("text_number", None, cell.raw))
            )
            rows[i] = (number, cells)
    return table


@dataclass(slots=True)
class Quality:
    """What would make an answer from these rows wrong, each with the rows it is in."""

    missing: list[int] = field(default_factory=list)
    text: list[int] = field(default_factory=list)
    text_numbers: list[int] = field(default_factory=list)
    errors: list[int] = field(default_factory=list)
    uncalculated: list[int] = field(default_factory=list)
    duplicates: list[list[int]] = field(default_factory=list)
    units: list[str] = field(default_factory=list)  # more than one: mixed

    def sentences(self, heading: str) -> list[str]:
        said = []
        for rows, what in (
            (self.missing, "empty"),
            (self.text, "text, not a number"),
            (
                self.text_numbers,
                "a number stored as text (left out, as a spreadsheet's SUM leaves it out)",
            ),
            (self.errors, "a formula error"),
            (
                self.uncalculated,
                "a formula never calculated (open and save it in a spreadsheet program)",
            ),
        ):
            if rows:
                listed = ", ".join(map(str, rows[:MAX_LISTED]))
                more = f" and {len(rows) - MAX_LISTED} more" if len(rows) > MAX_LISTED else ""
                said.append(
                    f"{heading}: {len(rows)} row{'s' if len(rows) != 1 else ''} "
                    f"{'is' if len(rows) == 1 else 'are'} {what} (row "
                    f"{listed}{more})"
                )
        if self.duplicates:
            groups = "; ".join(" and ".join(map(str, g)) for g in self.duplicates[:10])
            said.append(
                f"{len(self.duplicates)} set{'s' if len(self.duplicates) != 1 else ''} "
                f"of exactly duplicated rows (rows {groups}); they are counted"
            )
        if len(self.units) > 1:
            said.append(
                f"the rows mix units ({', '.join(self.units)}); nothing is added across them"
            )
        return said


def quality(table: Table, index: int) -> Quality:
    found = Quality()
    for number, cells in table.rows:
        kind = cells[index].kind
        if kind == "empty":
            found.missing.append(number)
        elif kind == "text":
            found.text.append(number)
        elif kind == "text_number":
            found.text_numbers.append(number)
        elif kind == "error":
            found.errors.append(number)
        elif kind == "uncalculated":
            found.uncalculated.append(number)
    seen: dict[tuple, list[int]] = {}
    for number, cells in table.rows:
        seen.setdefault(tuple((c.kind, str(c.value)) for c in cells), []).append(number)
    found.duplicates = [rows for rows in seen.values() if len(rows) > 1]
    unit_at = table.unit_column()
    if unit_at is not None:
        found.units = sorted(
            {str(cells[unit_at].value) for _, cells in table.rows if cells[unit_at].kind != "empty"}
        )
    return found


def plain(value: Any) -> Any:
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value


def safe_text(value: Any) -> Any:
    """A value bound for a workbook vesper writes: text is never a formula (no "=..." from a
    document becomes something a spreadsheet runs)."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@") and not _plain_number(value):
        return "'" + value
    return value


def _plain_number(text: str) -> bool:
    try:
        Decimal(text)
    except ArithmeticError:
        return False
    return True


def write_workbook(path: Path, sheets: dict[str, list[list[Any]]]) -> None:
    """A new workbook of plain values; every text cell is stored as text, never a formula."""
    import openpyxl

    book = openpyxl.Workbook()
    book.remove(book.active)
    for title, rows in sheets.items():
        sheet = book.create_sheet(title[:31])
        for row in rows:
            sheet.append([safe_text(plain(v)) for v in row])
        for row in sheet.iter_rows():
            for cell in row:
                if isinstance(cell.value, str):
                    cell.data_type = "s"  # stored as text whatever it starts with
    book.save(path)
