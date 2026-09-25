"""``xlsx.create`` and ``xlsx.set_cell`` — Excel files, at tier 1: the application never opens.

Added on the owner's written decision of 2026-09-25 (``documents/capability-expansion.md``)
and built on ``openpyxl``, which the owner approved as a dependency (wheels only, in ``.venv/``).

The file is edited as a file. That is the reliable tier (automation ladder tier 1), and it
comes with limits that are stated here and enforced, not hoped for:

- **Only workbooks ``openpyxl`` can write back without losing anything.** A workbook holding
  charts, pictures, pivot tables, slicers, embedded objects, external links or macros is
  **refused**: ``openpyxl`` would drop them on save, silently. ``.xls`` and ``.xlsm`` are
  refused for the same reason. Values, formulas, styles, merged cells, sheets, defined names
  and data validations survive.
- **A workbook that is open in Excel is refused** (its ``~$`` lock file is next to it):
  Excel holds the file, and writing under it would either fail or lose the other side's work.
- **Formulas are written, not calculated.** Excel calculates them when it next opens the
  file, so a value read by another program before then is empty. ``xlsx.read`` says so.
- **One cell per request**, from a fixed vocabulary, never free-form.

Every edit is planned against the file's exact hash and applied through the journal's
``overwrite`` (a backup copy first, an atomic replace); ``vesper undo`` restores the previous
version and refuses to overwrite anything saved since.
"""

import io
import re
import zipfile
from pathlib import Path
from typing import Any

from vesper.capabilities.actions.filesystem import FileAction, FilePlan, PlanError

# Parts of a workbook that openpyxl does not carry through a load and save.
UNSAFE_PARTS = (
    ("xl/charts/", "charts"),
    ("xl/chartsheets/", "chart sheets"),
    ("xl/drawings/", "drawings or pictures"),
    ("xl/media/", "pictures"),
    ("xl/pivotTables/", "pivot tables"),
    ("xl/pivotCache/", "pivot tables"),
    ("xl/slicers/", "slicers"),
    ("xl/slicerCaches/", "slicers"),
    ("xl/timelines/", "timelines"),
    ("xl/embeddings/", "embedded objects"),
    ("xl/externalLinks/", "links to other workbooks"),
    ("xl/vbaProject.bin", "macros"),
    ("xl/ctrlProps/", "form controls"),
    ("xl/activeX/", "ActiveX controls"),
)
MAX_CELLS = 500_000  # a workbook this vesper will load whole
_CELL = re.compile(r"^([A-Za-z]{1,3})([1-9][0-9]{0,6})$")
_MAX_ROW, _MAX_COLUMN = 1_048_576, 16_384  # Excel's own limits (XFD)


def cell_reference(text: str) -> str:
    """``text`` as a normalised A1 reference (``b3`` -> ``B3``), or PlanError."""
    match = _CELL.match(str(text).strip())
    if match is None:
        raise PlanError(f"{text!r} is not a cell reference such as B3")
    from openpyxl.utils import column_index_from_string

    column, row = match.group(1).upper(), int(match.group(2))
    if column_index_from_string(column) > _MAX_COLUMN or row > _MAX_ROW:
        raise PlanError(f"{text!r} is outside Excel's grid (up to XFD1048576)")
    return f"{column}{row}"


def refuse_unsafe_workbook(path: Path) -> None:
    """Raise PlanError, saying why, unless ``path`` is a workbook that is safe to rewrite."""
    if path.suffix.lower() != ".xlsx":
        raise PlanError(
            f"{path.name} is not an .xlsx workbook; vesper edits .xlsx files "
            "(.xls and macro-enabled .xlsm would lose data)"
        )
    lock = path.with_name(f"~${path.name}")
    if lock.exists():
        raise PlanError(f"{path.name} is open in Excel; close it there first, then ask again")
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
    except (zipfile.BadZipFile, OSError) as error:
        raise PlanError(f"{path.name} is not a readable .xlsx workbook ({error})") from error
    found = sorted({label for prefix, label in UNSAFE_PARTS for n in names if n.startswith(prefix)})
    if found:
        raise PlanError(
            f"{path.name} holds {', '.join(found)}, which vesper would lose when it saves; "
            "edit it in Excel instead"
        )


def load_workbook(path: Path) -> Any:
    """The workbook with formulas kept as written, after the safety checks."""
    import openpyxl

    refuse_unsafe_workbook(path)
    try:
        workbook = openpyxl.load_workbook(path)
    except Exception as error:  # noqa: BLE001  openpyxl raises many types for a damaged file
        raise PlanError(f"{path.name} could not be read as a workbook ({error})") from error
    cells = sum(sheet.max_row * sheet.max_column for sheet in workbook.worksheets)
    if cells > MAX_CELLS:
        raise PlanError(f"{path.name} is too large to edit whole ({cells:,} cells)")
    return workbook


def workbook_bytes(workbook: Any) -> bytes:
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def typed(value: str) -> Any:
    """What a person typed, as Excel would read it: a formula, a number, or text.

    ``=SUM(B2:B10)`` stays a formula; ``45`` and ``3.5`` become numbers; ``true`` and
    ``false`` stay text, and anything else is text exactly as written.
    """
    text = str(value)
    if text.startswith("="):
        return text
    stripped = text.strip()
    if re.fullmatch(r"-?[0-9]+", stripped):
        return int(stripped)
    if re.fullmatch(r"-?[0-9]*\.[0-9]+", stripped):
        return float(stripped)
    return text


def shown(value: Any) -> str:
    """A cell's value for the plan: short, and empty said as empty."""
    if value is None:
        return "(empty)"
    if isinstance(value, int | float) and not isinstance(value, bool):
        return str(value)  # a number is shown as a number, text in quotes
    text = str(value)
    text = text if len(text) <= 40 else text[:37] + "..."
    return text if text.startswith("=") else repr(text)  # a formula is shown as written


def _sheet(workbook: Any, name: str, path: Path) -> Any:
    if not name:
        return workbook.worksheets[0]
    for sheet in workbook.worksheets:
        if sheet.title.lower() == name.strip().lower():
            return sheet
    raise PlanError(
        f"{path.name} has no sheet called {name!r}; its sheets are "
        + ", ".join(repr(sheet.title) for sheet in workbook.worksheets)
    )


def plan_create(path: str) -> FilePlan:
    """One new, empty workbook (a single sheet called Sheet1)."""
    import openpyxl

    target = Path(path)
    if target.suffix.lower() != ".xlsx":
        raise PlanError("a new workbook must be named with .xlsx")
    book = openpyxl.Workbook()
    book.active.title = "Sheet1"  # what Excel names a new workbook's first sheet
    plan = FilePlan()
    plan.create_file(target, workbook_bytes(book))
    return plan


def plan_set_cell(workbook: str, cell: str, value: str, sheet: str = "") -> FilePlan:
    """Set one cell of an existing workbook; refused, with the reason, if that is unsafe."""
    path = Path(workbook)
    reference = cell_reference(cell)
    if not path.is_absolute():
        raise PlanError(f"{workbook} is not a full path; vesper never guesses where a file is")
    if not path.is_file():
        raise PlanError(f"{path} does not exist")
    book = load_workbook(path)
    target = _sheet(book, sheet, path)
    if target.protection.sheet:
        raise PlanError(
            f"sheet {target.title!r} is protected; vesper does not edit protected sheets"
        )
    for merged in target.merged_cells.ranges:
        if reference in merged and reference != merged.start_cell.coordinate:
            raise PlanError(
                f"{reference} is inside the merged range {merged}; "
                f"its value lives in {merged.start_cell.coordinate}"
            )
    old = target[reference].value
    new = typed(value)
    if old == new and type(old) is type(new):
        raise PlanError(f"{target.title}!{reference} already holds {shown(new)}; nothing to change")
    target[reference].value = new
    note = f"set {target.title}!{reference} from {shown(old)} to {shown(new)}"
    plan = FilePlan()
    plan.edit_file(path, workbook_bytes(book), note=note)
    return plan


def _created(plan: FilePlan, applied: list, skipped: list) -> dict[str, Any]:
    return {"created": sum(1 for a in applied if a.change.operation == "create")}


def _edited(plan: FilePlan, applied: list, skipped: list) -> dict[str, Any]:
    return {"edited": sum(1 for a in applied if a.change.operation == "edit")}


create = FileAction(plan_create, _created)
set_cell = FileAction(plan_set_cell, _edited)
