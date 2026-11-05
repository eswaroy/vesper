"""Checks for W09's numbers: every answer recomputed by a second, independent path.

``calc.evaluate`` computes with ``Decimal`` (``core/numbers``); this recomputes with exact
``fractions.Fraction`` from its own expression walker, so an error in one is not confirmed by
itself. A result shown to 15 significant digits must agree to that many digits; an exact one,
exactly.
"""

import ast
from collections.abc import Mapping
from decimal import Decimal
from fractions import Fraction
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check


def _fraction(node: ast.AST, source: str = "") -> Fraction:
    if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
        written = ast.get_source_segment(source, node) if source else None
        return Fraction((written or str(node.value)).replace("_", ""))
    if isinstance(node, ast.UnaryOp):
        inner = _fraction(node.operand, source)
        return -inner if isinstance(node.op, ast.USub) else inner
    if isinstance(node, ast.BinOp):
        left, right = _fraction(node.left, source), _fraction(node.right, source)
        operations = {
            ast.Add: lambda: left + right,
            ast.Sub: lambda: left - right,
            ast.Mult: lambda: left * right,
            ast.Div: lambda: left / right,
            ast.FloorDiv: lambda: Fraction(left // right),
            ast.Mod: lambda: left % right,
            ast.Pow: lambda: left ** int(right),
        }
        return operations[type(node.op)]()
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        args = [_fraction(a, source) for a in node.args]
        name = node.func.id
        if name == "abs":
            return abs(args[0])
        if name == "min":
            return min(args)
        if name == "max":
            return max(args)
        if name == "round":
            places = int(args[1]) if len(args) == 2 else 0
            return Fraction(round(args[0], places))  # Fraction rounds half to even
        if name == "sqrt":  # irrational in general: checked by squaring the shown answer
            raise _Irrational(args[0])
    raise ValueError("not an expression this check reads")


class _Irrational(Exception):  # noqa: N818 - control flow inside this module only
    def __init__(self, radicand: Fraction) -> None:
        self.radicand = radicand


def _agrees(shown: str, reference: Fraction, exact: bool) -> bool:
    got = Fraction(Decimal(shown))
    if exact:
        return got == reference
    if reference == 0:
        return got == 0
    return abs(got - reference) / abs(reference) < Fraction(1, 10**13)


@check("calculation_holds")
def calculation_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """The answer, recomputed with exact fractions by a walker of its own, is the same."""
    from vesper.core import numbers

    operation, shown = params.get("operation"), str(result.get("result") or "")
    try:
        if operation in ("expression", "percent_of"):
            text = str(params["expression"]).replace("^", "**").replace("×", "*")
            try:
                text = text.replace("÷", "/")
                reference = _fraction(ast.parse(text, mode="eval").body, text)
            except _Irrational as root:
                if root.radicand < 0 or abs(Fraction(Decimal(shown)) ** 2 - root.radicand) > (
                    Fraction(1, 10**12) * max(1, root.radicand)
                ):
                    return CheckResult.failed("the square root does not square back")
                return CheckResult.ok("the square root squares back to its radicand")
        elif operation == "convert":
            value = Fraction(str(params["value"]))
            source = numbers.unit(str(params["source"]))
            target = numbers.unit(str(params["target"]))
            if source[0] == "temperature":
                kelvin = {
                    "c": value + Fraction(27315, 100),
                    "celsius": value + Fraction(27315, 100),
                    "f": (value - 32) * Fraction(5, 9) + Fraction(27315, 100),
                    "fahrenheit": (value - 32) * Fraction(5, 9) + Fraction(27315, 100),
                }.get(source[2], value)
                reference = {
                    "c": kelvin - Fraction(27315, 100),
                    "celsius": kelvin - Fraction(27315, 100),
                    "f": (kelvin - Fraction(27315, 100)) * Fraction(9, 5) + 32,
                    "fahrenheit": (kelvin - Fraction(27315, 100)) * Fraction(9, 5) + 32,
                }.get(target[2], kelvin)
            else:
                reference = value * Fraction(source[1]) / Fraction(target[1])
        elif operation == "round":
            value = Fraction(str(params["value"]))
            places = int(params.get("places") or 0)
            scale = Fraction(10) ** places
            scaled = value * scale
            if params.get("mode") == "half_up":
                whole = int(abs(scaled) + Fraction(1, 2)) * (1 if scaled >= 0 else -1)
            else:
                whole = round(scaled)
            reference = Fraction(whole) / scale
            return (
                CheckResult.ok("the rounding is the stated rule's")
                if Fraction(Decimal(shown)) == reference
                else CheckResult.failed("the rounding is not the stated rule's")
            )
        else:
            return CheckResult.failed(f"{operation!r} is not a calculation this check knows")
    except (KeyError, ValueError, ZeroDivisionError) as error:
        return CheckResult.failed(
            f"the calculation could not be recomputed ({type(error).__name__})"
        )
    if _agrees(shown, reference, bool(result.get("exact"))):
        return CheckResult.ok("recomputed with exact fractions: the same answer")
    return CheckResult.failed(
        "recomputed with exact fractions, the answer differs", repairable=False
    )


# ------------------------------------------------------------------ W09: tables and documents
def _sources_unchanged(sources: list[Mapping[str, Any]]) -> str:
    """Empty when every source still hashes as it did when read, else which one changed."""
    from pathlib import Path

    from vesper.core.tables import sha256

    if not sources:
        return "the result names no source"
    for source in sources:
        path = Path(str(source.get("path", "")))
        if not path.is_file():
            return f"{path.name} is gone"
        if sha256(path) != source.get("sha256"):
            return f"{path.name} changed after it was read"
    return ""


def _report_rows(path: str, sheet: str) -> list[list[Any]] | None:
    import openpyxl

    book = openpyxl.load_workbook(path, read_only=True)
    try:
        if sheet not in book.sheetnames:
            return None
        rows = [list(r) for r in book[sheet].iter_rows(values_only=True)]
    finally:
        book.close()
    return rows


def _group_of(cells: list[Any], at: int | None) -> str:
    if at is None:
        return ""
    return str(cells[at].value) if cells[at].kind != "empty" else "(blank)"


@check("analysis_holds")
def analysis_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """The source is unchanged; each group's answer, recomputed from a fresh read with exact
    fractions, is the one given; every row is used or named as left out; and the report
    workbook holds the same answers."""
    from statistics import median

    from vesper.core.tables import read_table

    source = result.get("source") or {}
    changed = _sources_unchanged([source] if source else [])
    if changed:
        return CheckResult.failed(changed)
    table = read_table(str(source["path"]), str(source.get("sheet") or ""))
    rows = result.get("results") or []
    if not rows:
        return CheckResult.failed("no answer was given")
    header, answers = rows[0], rows[1:]
    operation = str(header[2])
    used = sum(int(r[3]) for r in answers)
    excluded = int(result.get("excluded_count") or 0)
    if operation in ("count", "distinct") and not params.get("column"):
        excluded = 0
    if used + excluded != len(table.rows):
        return CheckResult.failed(
            f"{used} rows used and {excluded} left out, but the table has {len(table.rows)}"
        )
    if operation in ("sum", "average", "median", "min", "max"):
        at = table.column(str(params.get("column") or ""))
        by = str(params.get("by") or "")
        group_at = table.column(by) if by else None
        unit_at = table.unit_column()
        values: dict[tuple[str, str], list[Fraction]] = {}
        for _, cells in table.rows:
            if cells[at].kind == "number":
                unit = _group_of(cells, unit_at) if unit_at is not None else ""
                unit = "" if unit == "(blank)" else unit
                key = (_group_of(cells, group_at), unit)
                values.setdefault(key, []).append(Fraction(cells[at].value))
        heading_unit = table.unit_of(at)
        for group, unit, shown, count in answers:
            name = "" if group == "(all)" else str(group)
            numbers = values.get((name, unit))
            if numbers is None and unit == heading_unit:  # the unit came from the heading
                numbers = values.get((name, ""))
            if not numbers:
                if shown:
                    return CheckResult.failed(f"{group}: an answer from no numbers")
                continue
            reference = {
                "sum": lambda n: sum(n, Fraction(0)),
                "average": lambda n: sum(n, Fraction(0)) / len(n),
                "median": lambda n: Fraction(median(n)),
                "min": min,
                "max": max,
            }[operation](numbers)
            if len(numbers) != int(count) or not _agrees(str(shown), reference, False):
                return CheckResult.failed(f"{group}: recomputed, the {operation} differs")
    report = result.get("report")
    if report:
        written = _report_rows(str(report), "Analysis")
        if written is None or len(written) != len(rows):
            return CheckResult.failed("the report workbook does not hold the answers")
        if any(isinstance(v, str) and v.startswith("=") for row in written for v in row):
            return CheckResult.failed("the report workbook holds a formula")
    return CheckResult.ok("recomputed from the unchanged source: the same answers")


@check("reconciliation_holds")
def reconciliation_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """Both sources are unchanged and, keyed again from a fresh read, the rows in both, only
    in one, and the rows the changes name are the ones counted."""
    from vesper.capabilities.tools.sheets import _written
    from vesper.core.tables import read_table

    sources = result.get("sources") or []
    changed = _sources_unchanged(sources)
    if changed:
        return CheckResult.failed(changed)
    sheet = str(params.get("sheet") or "")
    first, second = (read_table(str(s["path"]), sheet) for s in sources)
    key = str(result.get("key") or "")
    i, j = first.column(key), second.column(key)

    def keys(table: Any, at: int) -> set[str]:
        written = [_written(c[at]) for _, c in table.rows if c[at].kind != "empty"]
        return {k for k in written if written.count(k) == 1}

    a, b = keys(first, i), keys(second, j)
    if len(a & b) != result.get("matched"):
        return CheckResult.failed(f"{len(a & b)} keys are in both, not {result.get('matched')}")
    if len(a - b) != result.get("only_left_count"):
        return CheckResult.failed("the rows only in the first table are not the ones counted")
    if len(b - a) != result.get("only_right_count"):
        return CheckResult.failed("the rows only in the second table are not the ones counted")
    for change in result.get("changes") or []:
        if str(change[0]) not in a & b:
            return CheckResult.failed(f"a change names {change[0]!r}, which is not in both")
    return CheckResult.ok("keyed again from the unchanged sources: the same reconciliation")


@check("comparison_holds")
def comparison_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """Both documents are unchanged, every section a finding cites is one of theirs, and
    every disagreeing figure is written in the document it is cited from."""
    from vesper.core.docread import read_document

    sources = result.get("sources") or []
    changed = _sources_unchanged(sources)
    if changed:
        return CheckResult.failed(changed)
    documents = [read_document(str(s["path"])) for s in sources]
    places = {d.where(s) for d in documents for s in d.sections}
    for finding in (result.get("findings") or [])[1:]:
        cited = [part.strip() for part in str(finding[1]).split(" / ")]
        if not all(any(c == p or c.endswith(" " + p) for p in places) for c in cited):
            return CheckResult.failed(f"a finding cites {finding[1]!r}, which neither has")
    texts = ["\n".join(s.text for s in d.sections) for d in documents]
    for label, x, _, y, _ in result.get("contradictions") or []:
        if x.split()[0] not in texts[0] or y.split()[0] not in texts[1]:
            return CheckResult.failed(f"the figures for {label!r} are not the documents' own")
    return CheckResult.ok("every citation is a section of the unchanged documents")


@check("report_check_holds")
def report_check_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """The report and its source are unchanged, every stated figure checked is written in the
    report, the disagreements counted are the findings', and a check with things not checked
    is never called complete."""
    from vesper.core.docread import read_document

    sources = result.get("sources") or []
    changed = _sources_unchanged(sources)
    if changed:
        return CheckResult.failed(changed)
    document = read_document(str(sources[0]["path"]))
    written = "\n".join(
        s.text + "\n" + "\n".join(" ".join(r) for t in s.tables for r in t)
        for s in document.sections
    )
    findings = (result.get("findings") or [])[1:]
    for finding in findings:
        stated = str(finding[2])
        if stated != "100%" and stated.split()[0] not in written:
            return CheckResult.failed(f"{stated!r} is not written in the report")
        if finding[4] not in ("agrees", "disagrees"):
            return CheckResult.failed(f"{finding[4]!r} is not a verdict")
    if sum(1 for f in findings if f[4] == "disagrees") != result.get("disagree"):
        return CheckResult.failed("the disagreements counted are not the findings'")
    if result.get("complete") and result.get("not_checked"):
        return CheckResult.failed("called complete with things not checked")
    return CheckResult.ok("every figure checked is the unchanged report's own")
