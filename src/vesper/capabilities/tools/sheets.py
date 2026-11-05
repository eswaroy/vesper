"""``xlsx.analyze`` and ``xlsx.reconcile``: spreadsheet analysis checked against its source
(W09, documents/document-workflows.md). Rules only: every number is computed exactly from the
cells (``Decimal``), never estimated, never a model's.

**Analyze**: one aggregation (sum, average, median, min, max, count, distinct) of one column,
for the whole table or per group of another column, over an ``.xlsx`` sheet or a ``.csv``.
What would make the answer wrong is said with its rows: empty cells, text, numbers stored as
text (left out, as a spreadsheet's SUM leaves them out), formula errors, formulas no program
calculated, duplicated rows, rows below a blank row, units mixed within the rows (never added
across: one result per unit). A result over rows some of which were left out is marked
partial, with the rows; a result is never presented as complete when it is not.

**Reconcile**: two tables (two versions of one, or two sources) matched row by row on a key
column: columns added, removed or renamed; rows only in one; rows whose values changed (each
cell named); duplicated keys (not matched, named); each shared numeric column's total in both
and the difference. "What changed between january.xlsx and february.xlsx" is this.

Both are read-only: the source's SHA-256 before and after is in the result. Both write their
findings as a new workbook in the run folder (``analysis.xlsx``, ``reconciliation.xlsx``),
which reaches a folder of the owner's only through ``--out`` (the undo journal); every text
cell there is stored as text, so nothing from a document becomes a formula.
"""

import re
from collections import Counter
from decimal import Decimal
from pathlib import Path
from statistics import median
from typing import Any

from vesper.capabilities.errors import PreconditionError

OPERATIONS = ("sum", "average", "median", "min", "max", "count", "distinct")
COUNTED = frozenset({"number", "text_number", "text", "date", "bool"})
LISTED = 200  # rows of changes shown; the counts are always whole
# A heading that names a row's identity: chosen as the key when it alone of the columns unique
# in both tables reads like one ("Invoice", "Order ID", "SKU"); otherwise the key is a question.
KEY_HEADING = re.compile(
    r"(?:\b(?:ids?|keys?|codes?|no|nos|numbers?|invoices?|orders?|skus?|refs?|references?|"
    r"accounts?|serials?|tickets?)\b|#)",
    re.IGNORECASE,
)


def _table(path: str, sheet: str = "") -> Any:
    from vesper.core.tables import TableError, read_table

    try:
        return read_table(path, sheet)
    except TableError as error:
        raise PreconditionError(str(error)) from None


def _column(table: Any, name: str) -> int:
    from vesper.core.tables import TableError

    try:
        return table.column(name)
    except TableError as error:
        raise PreconditionError(str(error)) from None


def _written(cell: Any) -> str:
    """A cell as counted: a number by its value (1001 and 1001.0 are one), else its text."""
    from vesper.core.numbers import shown

    if cell.kind in ("number", "text_number") and cell.value is not None:
        return shown(cell.value.normalize())
    if cell.kind == "text_number":
        return str(cell.raw).strip()
    return str(cell.value).strip()


def _aggregate(operation: str, values: list[Decimal]) -> Decimal | None:
    if not values:
        return None
    if operation == "sum":
        return sum(values, Decimal(0))
    if operation == "average":
        return sum(values, Decimal(0)) / len(values)
    if operation == "median":
        return Decimal(median(values))
    return min(values) if operation == "min" else max(values)


def analyze(
    workbook: str, operation: str = "sum", column: str = "", by: str = "", sheet: str = ""
) -> dict[str, Any]:
    from vesper.core import tables
    from vesper.core.numbers import shown

    if operation not in OPERATIONS:
        raise PreconditionError(f"{operation!r} is not one of {', '.join(OPERATIONS)}")
    table = _table(workbook, sheet)
    notes: list[str] = []
    count_rows = operation == "count" and not column
    if operation == "count" and column and by:
        from vesper.core.tables import TableError

        try:
            table.column(column)
        except TableError:  # "how many orders per region": the rows are the orders
            count_rows = True
            notes.append(f"no column is headed {column!r}: rows are counted")
    at = None if count_rows else _column(table, column)
    group_at = _column(table, by) if by else None
    unit_at = table.unit_column()
    problems: list[str] = []
    excluded: list[dict[str, Any]] = []
    groups: dict[tuple[str, str], list[Decimal]] = {}
    counted: dict[tuple[str, str], int] = Counter()
    labels: dict[tuple[str, str], list[str]] = {}  # count and distinct: the values as written
    if at is not None:
        found = tables.quality(table, at)
        if operation in ("count", "distinct"):  # text is a value here, not a problem
            found.text, found.text_numbers, found.units = [], [], []
        problems += found.sentences(table.headings[at])
    elif table.rows:
        duplicates = tables.quality(table, 0).duplicates
        if duplicates:
            problems.append(
                f"{len(duplicates)} set(s) of exactly duplicated rows; they are counted"
            )
    for number, cells in table.rows:
        group = ""
        if group_at is not None:
            cell = cells[group_at]
            group = str(cell.value) if cell.kind != "empty" else "(blank)"
        unit = (
            str(cells[unit_at].value)
            if unit_at is not None and cells[unit_at].kind != ("empty")
            else ""
        )
        key = (group, unit)
        if count_rows:
            counted[key] += 1
            groups.setdefault(key, [])
            continue
        cell = cells[at]
        if operation in ("count", "distinct") and cell.kind in COUNTED:
            groups.setdefault(key, [])
            labels.setdefault(key, []).append(_written(cell))  # counted as written
        elif cell.kind == "number" and operation not in ("count", "distinct"):
            groups.setdefault(key, []).append(cell.value)
        else:
            groups.setdefault(key, [])
            excluded.append(
                {
                    "row": number,
                    "reason": {
                        "empty": "empty",
                        "text": "text",
                        "text_number": "a number stored as text",
                        "error": f"formula error {cell.value}",
                        "uncalculated": "uncalculated formula",
                    }.get(cell.kind, cell.kind),
                }
            )
    if table.unread_rows:
        problems.append(
            f"{table.unread_rows} filled row(s) below a blank row were not read; "
            "remove the blank row to include them"
        )
    problems += table.notes + notes
    units = sorted({u for _, u in groups if u})
    unit_name = table.unit_of(at) if at is not None else ""
    results = []
    for (group, unit), values in sorted(groups.items()):
        written = labels.get((group, unit), [])
        if count_rows:
            value, used = Decimal(counted[(group, unit)]), counted[(group, unit)]
        elif operation in ("count", "distinct"):
            value = Decimal(len(written) if operation == "count" else len(set(written)))
            used = len(written)
        else:
            value, used = _aggregate(operation, values), len(values)
        results.append(
            {
                "group": group,
                "unit": unit or unit_name,
                "value": shown(value) if value is not None else "",
                "rows": used,
            }
        )
    complete = not excluded and not table.unread_rows and not table.notes
    label = "rows" if count_rows else f"{operation} of {table.headings[at]}"
    if by:
        label += f" by {table.headings[group_at]}"
    if len(units) > 1:
        label += " (per unit: the rows mix " + ", ".join(units) + ")"
    lines = [
        f"{r['group'] or 'all rows'}{' [' + r['unit'] + ']' if r['unit'] else ''}: "
        f"{r['value'] or 'no numbers'} ({r['rows']} row{'s' if r['rows'] != 1 else ''})"
        for r in results
    ]
    said = f"{label.capitalize()} in {table.path.name}: " + "; ".join(lines[:12])
    said += "." if len(lines) <= 12 else f"; and {len(lines) - 12} more."
    if not complete:
        said += (
            f" Partial: {len(excluded)} row(s) left out"
            + (f", {table.unread_rows} not read" if table.unread_rows else "")
            + " (see problems)."
        )
    report = Path.cwd() / "analysis.xlsx"
    tables.write_workbook(
        report,
        {
            "Analysis": [["group", "unit", operation, "rows"]]
            + [[r["group"], r["unit"], r["value"], r["rows"]] for r in results],
            "Left out": [["row", "reason"]] + [[e["row"], e["reason"]] for e in excluded],
            "Problems": [["problem"]] + [[p] for p in problems],
        },
    )
    return {
        "said": said,
        "results": [["group", "unit", operation, "rows"]]
        + [[r["group"] or "(all)", r["unit"], r["value"], r["rows"]] for r in results],
        "complete": complete,
        "excluded": excluded[:LISTED],
        "excluded_count": len(excluded),
        "problems": problems,
        "source": {
            "path": str(table.path),
            "sheet": table.sheet,
            "sha256": table.sha256,
            "unchanged": tables.sha256(table.path) == table.sha256,
        },
        "report": str(report),
    }


# ------------------------------------------------------------------ reconcile
def _key_column(left: Any, right: Any, key: str) -> tuple[int, int]:
    from vesper.core.tables import stem

    if key:
        return _column(left, key), _column(right, key)
    shared = [h for h in left.headings if h and stem(h) in {stem(x) for x in right.headings}]
    unique = []
    for heading in shared:
        i, j = left.column(heading), right.column(heading)
        a = [_written(c[i]) for _, c in left.rows if c[i].kind != "empty"]
        b = [_written(c[j]) for _, c in right.rows if c[j].kind != "empty"]
        if (
            a
            and b
            and len(set(a)) == len(a) == len(left.rows)
            and len(set(b)) == len(b) == len(right.rows)
        ):
            unique.append(heading)
    named_like_a_key = [h for h in unique if KEY_HEADING.search(h)]
    if len(unique) == 1 or len(named_like_a_key) == 1:
        chosen = unique[0] if len(unique) == 1 else named_like_a_key[0]
        return left.column(chosen), right.column(chosen)
    named = ", ".join(repr(h) for h in unique) or "none"
    raise PreconditionError(
        f"which column identifies a row in both? Columns unique in both: "
        f'{named}; say it ("... by invoice")'
    )


def _same(a: Any, b: Any) -> bool:
    if a.kind in ("number",) and b.kind in ("number",):
        return a.value == b.value
    return (a.kind, str(a.value).strip()) == (b.kind, str(b.value).strip())


def reconcile(left: str, right: str, key: str = "", sheet: str = "") -> dict[str, Any]:
    from vesper.core import tables
    from vesper.core.numbers import shown

    first, second = _table(left, sheet), _table(right, sheet)
    i, j = _key_column(first, second, key)
    key_heading = first.headings[i]
    a_names = {tables.stem(h): h for h in first.headings if h}
    b_names = {tables.stem(h): h for h in second.headings if h}
    added = [b_names[s] for s in b_names if s not in a_names]
    removed = [a_names[s] for s in a_names if s not in b_names]
    shared = [s for s in a_names if s in b_names and s != tables.stem(key_heading)]

    def keyed(table: Any, at: int) -> tuple[dict[str, tuple[int, list]], list[str]]:
        rows: dict[str, tuple[int, list]] = {}
        seen: Counter = Counter(_written(c[at]) for _, c in table.rows if c[at].kind != "empty")
        for number, cells in table.rows:
            value = _written(cells[at])
            if cells[at].kind != "empty" and seen[value] == 1:
                rows[value] = (number, cells)
        return rows, sorted(v for v, n in seen.items() if n > 1)

    a_rows, a_dupes = keyed(first, i)
    b_rows, b_dupes = keyed(second, j)
    only_left = sorted(set(a_rows) - set(b_rows))
    only_right = sorted(set(b_rows) - set(a_rows))
    changes = []
    for value in sorted(set(a_rows) & set(b_rows)):
        (ra, ca), (rb, cb) = a_rows[value], b_rows[value]
        for name in shared:
            x, y = ca[first.column(a_names[name])], cb[second.column(b_names[name])]
            if not _same(x, y):
                changes.append(
                    [value, a_names[name], tables.plain(x.value), tables.plain(y.value), ra, rb]
                )
    totals = []
    for name in shared:
        x_at, y_at = first.column(a_names[name]), second.column(b_names[name])
        xs = [c[x_at].value for _, c in first.rows if c[x_at].kind == "number"]
        ys = [c[y_at].value for _, c in second.rows if c[y_at].kind == "number"]
        if xs and ys and len(xs) >= len(first.rows) // 2:
            sx, sy = sum(xs, Decimal(0)), sum(ys, Decimal(0))
            totals.append([a_names[name], shown(sx), shown(sy), shown(sy - sx)])
    problems = []
    for table, dupes in ((first, a_dupes), (second, b_dupes)):
        if dupes:
            problems.append(
                f"{table.path.name}: {len(dupes)} key value(s) appear more than "
                f"once and were not matched ({', '.join(dupes[:10])})"
            )
        if table.unread_rows:
            problems.append(
                f"{table.path.name}: {table.unread_rows} row(s) below a blank row were not read"
            )
        problems += [f"{table.path.name}: {n}" for n in table.notes]
    said = (
        f"Matched on {key_heading!r}: {len(set(a_rows) & set(b_rows))} rows in both, "
        f"{len(only_left)} only in {first.path.name}, {len(only_right)} only in "
        f"{second.path.name}, {len(changes)} changed value(s)."
    )
    if added or removed:
        said += (
            f" Columns added: {', '.join(added) or 'none'}; removed: "
            f"{', '.join(removed) or 'none'}."
        )
    for name, x, y, delta in totals:
        if delta != "0":
            said += f" {name} total {x} -> {y} ({'+' if not delta.startswith('-') else ''}{delta})."
    if problems:
        said += " Problems: " + "; ".join(problems) + "."
    report = Path.cwd() / "reconciliation.xlsx"
    tables.write_workbook(
        report,
        {
            "Changes": [
                [
                    key_heading,
                    "column",
                    first.path.name,
                    second.path.name,
                    "row before",
                    "row after",
                ]
            ]
            + changes,
            "Only in first": [[key_heading]] + [[v] for v in only_left],
            "Only in second": [[key_heading]] + [[v] for v in only_right],
            "Totals": [["column", first.path.name, second.path.name, "difference"]] + totals,
            "Problems": [["problem"]] + [[p] for p in problems],
        },
    )
    return {
        "said": said,
        "key": key_heading,
        "matched": len(set(a_rows) & set(b_rows)),
        "only_left": only_left[:LISTED],
        "only_right": only_right[:LISTED],
        "only_left_count": len(only_left),
        "only_right_count": len(only_right),
        "changes": changes[:LISTED],
        "changes_count": len(changes),
        "columns_added": added,
        "columns_removed": removed,
        "totals": totals,
        "problems": problems,
        "complete": not problems,
        "sources": [
            {
                "path": str(t.path),
                "sha256": t.sha256,
                "unchanged": tables.sha256(t.path) == t.sha256,
            }
            for t in (first, second)
        ],
        "report": str(report),
    }
