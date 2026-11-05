"""``doc.compare`` and ``doc.check_report``: documents checked against each other and against
their data, by rules (W09, documents/document-workflows.md). No model reads them.

**Compare** two documents (``.docx``, ``.md``, ``.txt``, ``.pdf``): sections aligned by their
headings, each changed one cited with the sentences that differ, sections only in one,
labelled figures that disagree ("Revenue was 4.2 million" against "Revenue: 3.9 million"),
each cited by its section, placeholders left in either ("TBD", "[to fill in: ...]"), and which
is newer by the files' own facts (modified time, a Word document's revision).

**Check a report**: every table in it whose rows end in a total ("Total", "Grand total") or
whose last column is a total has each total recomputed from its own cells; a column of shares
("Share", "% of total") must add to 100%; a figure the text states as a table's total must be
that total; and, given a spreadsheet or CSV, a total, average or count the text states for one
of its columns must be the source's. Every comparison allows only the rounding the written
figures carry (half the last digit of each), never more. Pictures and charts are counted as
not checked (their numbers cannot be read), and so is every labelled figure no rule could
compare: a check is never claimed for something not checked.

Read-only: every file's SHA-256 before and after is in the result.
"""

import re
from decimal import Decimal
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from vesper.capabilities.errors import PreconditionError

LISTED = 100
_TOTAL_LABEL = re.compile(r"^\s*(?:grand\s+|sub-?\s*)?(?:total|sum|overall|all)\b", re.I)
_SHARE_HEADING = re.compile(
    r"(?:\bshare\b|%\s*of\b|\bpercent(?:age)?\s+of\b|\bproportion\b|\bdistribution\b|\bmix\b|"
    r"\bsplit\b|^\s*%\s*$|\(\s*%\s*\))",
    re.I,
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")


def _read(path: str) -> Any:
    from vesper.core.docread import DocumentError, read_document

    try:
        return read_document(path)
    except DocumentError as error:
        raise PreconditionError(str(error)) from None


def _sources(*paths: Path) -> list[dict[str, Any]]:
    from vesper.core.tables import sha256

    return [{"path": str(p), "sha256": sha256(p)} for p in paths]


def _unchanged(before: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from vesper.core.tables import sha256

    return [dict(item, unchanged=sha256(Path(item["path"])) == item["sha256"]) for item in before]


def _key(title: str) -> str:
    return re.sub(r"^\s*(?:\d+(?:\.\d+)*\.?|[ivx]+\.)\s+", "", " ".join(title.lower().split()))


def _sentences(text: str) -> list[str]:
    return [" ".join(s.split()) for s in _SENTENCE.split(text) if s.strip()]


def _short(text: str, limit: int = 160) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


# ------------------------------------------------------------------ compare
def compare(left: str, right: str, asked: str = "") -> dict[str, Any]:
    from vesper.core import docread

    first, second = _read(left), _read(right)
    if first.path.resolve() == second.path.resolve():
        raise PreconditionError("both are the same file; name two documents to compare")
    before = _sources(first.path, second.path)
    a = {_key(s.title): s for s in first.sections}
    b = {_key(s.title): s for s in second.sections}
    findings: list[list[str]] = []
    changed = only_first = only_second = 0
    for key, section in a.items():
        if key not in b:
            only_first += 1
            findings.append(["only in " + first.path.name, first.where(section), ""])
            continue
        other = b[key]
        mine, theirs = _sentences(section.text), _sentences(other.text)
        tables_differ = section.tables != other.tables
        if mine == theirs and not tables_differ:
            continue
        changed += 1
        matcher = SequenceMatcher(a=mine, b=theirs, autojunk=False)
        removed = [
            s
            for tag, i, j, _, _ in matcher.get_opcodes()
            if tag in ("replace", "delete")
            for s in mine[i:j]
        ]
        added = [
            s
            for tag, _, _, k, m in matcher.get_opcodes()
            if tag in ("replace", "insert")
            for s in theirs[k:m]
        ]
        detail = []
        if removed:
            detail.append(
                f"{len(removed)} sentence(s) only in {first.path.name}: “{_short(removed[0])}”"
            )
        if added:
            detail.append(
                f"{len(added)} sentence(s) only in {second.path.name}: “{_short(added[0])}”"
            )
        if tables_differ:
            detail.append("its tables differ")
        findings.append(["changed", first.where(section), "; ".join(detail)])
    for key, section in b.items():
        if key not in a:
            only_second += 1
            findings.append(["only in " + second.path.name, second.where(section), ""])
    contradictions = _contradictions(first, second)
    for label, x, where_x, y, where_y in contradictions:
        findings.append(
            [
                "figures disagree",
                f"{where_x} / {where_y}",
                f"{label}: {x} in {first.path.name}, {y} in {second.path.name}",
            ]
        )
    missing = []
    for document in (first, second):
        for section in document.sections:
            text = section.text + "\n".join(" ".join(r) for t in section.tables for r in t)
            for placeholder in docread.placeholders(text):
                missing.append([document.path.name, document.where(section), placeholder])
                findings.append(
                    [
                        "left to fill in",
                        f"{document.path.name} {document.where(section)}",
                        placeholder,
                    ]
                )
    version = docread.newer(first, second)
    not_checked = []
    for document in (first, second):
        if document.figures:
            not_checked.append(
                f"{document.path.name}: {document.figures} picture(s) or chart(s) "
                "not compared (their contents cannot be read)"
            )
        not_checked += [f"{document.path.name}: {n}" for n in document.notes]
    identical = not findings
    said = (
        "The two documents say the same."
        if identical
        else f"{changed} section(s) changed, {only_first} only in {first.path.name}, "
        f"{only_second} only in {second.path.name}; {len(contradictions)} figure(s) disagree; "
        f"{len(missing)} placeholder(s) left to fill in."
    )
    said += f" {version}."
    sources = _unchanged(before)
    return {
        "said": said,
        "findings": [["finding", "where", "detail"]] + findings[:LISTED],
        "findings_count": len(findings),
        "changed": changed,
        "only_first": only_first,
        "only_second": only_second,
        "contradictions": [list(c) for c in contradictions],
        "placeholders": missing,
        "not_checked": not_checked,
        "version": version,
        "identical": identical,
        "sources": sources,
    }


def _contradictions(first: Any, second: Any) -> list[tuple[str, str, str, str, str]]:
    """Labels both documents give a figure for, where no figure of one fits any of the other's
    within the rounding both carry."""
    from vesper.core.docread import statements

    def by_label(document: Any) -> dict[str, list[tuple[Any, str]]]:
        found: dict[str, list[tuple[Any, str]]] = {}
        for section in document.sections:
            for statement in statements(section.text):
                found.setdefault(statement.label, []).append((statement, document.where(section)))
        return found

    a, b = by_label(first), by_label(second)
    disagree = []
    for label in sorted(set(a) & set(b)):
        if any(_fits(x, y) for x, _ in a[label] for y, _ in b[label]):
            continue
        (x, where_x), (y, where_y) = a[label][0], b[label][0]
        if x.percent != y.percent:
            continue  # a share and an amount under one label are not the same figure
        disagree.append((label, x.shown, where_x, y.shown, where_y))
    return disagree


def _fits(x: Any, y: Any) -> bool:
    return x.percent == y.percent and abs(x.value - y.value) <= x.tolerance + y.tolerance


# ------------------------------------------------------------------ check a report
def check_report(report: str, source: str = "", asked: str = "") -> dict[str, Any]:
    from vesper.core import docread, tables

    if source and Path(report).suffix.lower() in (".xlsx", ".csv"):
        report, source = source, report  # named the other way round: the document is checked
    document = _read(report)
    data = None
    if source:
        try:
            data = tables.read_table(source)
        except tables.TableError as error:
            raise PreconditionError(str(error)) from None
    before = _sources(document.path, *([data.path] if data else []))
    findings: list[list[str]] = []
    not_checked: list[str] = []
    stated_totals: dict[str, tuple[Decimal, int]] = {}  # a table column's stated total
    for section in document.sections:
        for number, grid in enumerate(section.tables, 1):
            where = f"{document.where(section)}, table {number}"
            findings += _check_table(grid, where, stated_totals)
    figures = [
        (s, document.where(section))
        for section in document.sections
        for s in docread.statements(section.text)
    ]
    for statement, where in figures:
        found = _against_tables(statement, where, stated_totals)
        if found is None and data is not None:
            found = _against_source(statement, where, data)
        if found is None:
            not_checked.append(
                f"{where}: “{_short(statement.sentence, 100)}” "
                "(no table or source column to compare it with)"
            )
        else:
            findings.append(found)
    if document.figures:
        not_checked.append(
            f"{document.figures} picture(s) or chart(s): their numbers cannot be "
            "read, so they are not checked"
        )
    not_checked += document.notes
    if data is not None:
        if data.unread_rows:
            not_checked.append(
                f"{data.path.name}: {data.unread_rows} row(s) below a blank row were not read"
            )
        not_checked += [f"{data.path.name}: {n}" for n in data.notes]
    wrong = [f for f in findings if f[4] != "agrees"]
    checked = len(findings)
    if not checked:
        said = (
            f"Nothing in {document.path.name} could be checked: no table with a total, no "
            "share column, and no stated figure matched a table or the source."
        )
    elif not wrong:
        said = f"All {checked} check(s) in {document.path.name} agree."
    else:
        said = (
            f"{len(wrong)} of {checked} check(s) in {document.path.name} disagree: "
            + "; ".join(f"{f[0]} at {f[1]}: stated {f[2]}, found {f[3]}" for f in wrong[:5])
            + ("; and more" if len(wrong) > 5 else "")
            + "."
        )
    if not_checked:
        said += f" {len(not_checked)} thing(s) not checked (listed)."
    return {
        "said": said,
        "findings": [["check", "where", "stated", "found", "result"]] + findings[:LISTED],
        "checked": checked,
        "disagree": len(wrong),
        "not_checked": not_checked,
        "complete": not not_checked,
        "sources": _unchanged(before),
    }


def _number(text: str, mark: str) -> tuple[Decimal | None, int, bool]:
    """A table cell's number, how many places it was written to, and whether it is a share."""
    from vesper.core.numbers import parse_number

    cleaned = re.sub(r"\s*per\s*cent$|\s*percent$", "%", text.strip(), flags=re.I)
    if not cleaned or not re.search(r"\d", cleaned):
        return None, 0, False
    reading = parse_number(cleaned, mark=mark)
    if reading.value is None:
        return None, 0, False
    digits = re.sub(r"[^\d.,]", "", cleaned)
    marker = mark or "."
    places = len(digits.rsplit(marker, 1)[1]) if marker in digits else 0
    return reading.value, places + (2 if reading.percent else 0), reading.percent


def _half(places: int) -> Decimal:
    return Decimal(1).scaleb(-places) / 2


def _check_table(grid: list[list[str]], where: str, stated: dict) -> list[list[str]]:
    from vesper.core.numbers import column_locale, shown
    from vesper.core.tables import stem

    if len(grid) < 3:
        return []
    header, body = grid[0], grid[1:]
    width = max(len(r) for r in grid)
    rows = [r + [""] * (width - len(r)) for r in body]
    header = header + [""] * (width - len(header))
    marks = []
    for c in range(width):
        mark, _ = column_locale([r[c] for r in rows if re.search(r"\d", r[c])])
        marks.append(mark or ".")
    cells = [[_number(r[c], marks[c]) for c in range(width)] for r in rows]
    findings = []
    # a total row: each numeric column's total, against the rows above it since the last total
    start = 0
    for i, row in enumerate(rows):
        if not _TOTAL_LABEL.match(row[0]):
            continue
        for c in range(1, width):
            total, places, share = cells[i][c]
            parts = [cells[k][c] for k in range(start, i) if cells[k][c][0] is not None]
            if total is None or len(parts) < 2 or share:
                continue  # a column of shares is checked as one, below; other % never add up
            computed = sum((v for v, _, _ in parts), Decimal(0))
            allowed = _half(places) + sum(_half(p) for _, p, _ in parts)
            stated[stem(re.sub(r"\(.*?\)", "", header[c]).strip())] = (total, places)
            findings.append(
                [
                    "total row",
                    f"{where}, {row[0].strip()} / {header[c] or c + 1}",
                    rows[i][c],
                    shown(computed),
                    "agrees" if abs(computed - total) < allowed else "disagrees",
                ]
            )
        start = i + 1
    # a total column: the last column headed "total", against the numbers before it in the row
    last = width - 1
    if _TOTAL_LABEL.match(header[last]) and width >= 4:
        for i, row in enumerate(rows):
            total, places, _ = cells[i][last]
            parts = [cells[i][c] for c in range(1, last) if cells[i][c][0] is not None]
            if total is None or len(parts) < 2 or any(p[2] for p in parts):
                continue
            computed = sum((v for v, _, _ in parts), Decimal(0))
            allowed = _half(places) + sum(_half(p) for _, p, _ in parts)
            findings.append(
                [
                    "total column",
                    f"{where}, {row[0].strip() or i + 2} / {header[last]}",
                    row[last],
                    shown(computed),
                    "agrees" if abs(computed - total) < allowed else "disagrees",
                ]
            )
    # a column of shares adds up to 100%
    for c in range(1, width):
        values = [(i, cells[i][c]) for i in range(len(rows)) if not _TOTAL_LABEL.match(rows[i][0])]
        shares = [v for _, v in values if v[0] is not None]
        if not _SHARE_HEADING.search(header[c]) or len(shares) < 2:
            continue
        percent = all(s[2] for s in shares)
        computed = sum((s[0] for s in shares), Decimal(0))
        expected = Decimal(1) if percent else Decimal(100)
        places = [s[1] - (2 if s[2] else 0) for s in shares]
        allowed = sum(_half(p) for p in places) * (Decimal("0.01") if percent else 1)
        shown_sum = shown(computed * 100 if percent else computed) + "%"
        findings.append(
            [
                "shares add to 100%",
                f"{where} / {header[c]}",
                "100%",
                shown_sum,
                "agrees" if abs(computed - expected) < allowed else "disagrees",
            ]
        )
    return findings


def _matching(label: str, headings: list[str]) -> list[str]:
    from vesper.core.tables import stem

    words = {stem(w) for w in label.split()}
    hits = []
    for heading in headings:
        heading_words = {stem(w) for w in re.findall(r"[a-z][a-z'\-]*", heading.lower())}
        heading_words -= {"total", "the", "of", "usd", "eur", "gbp", "inr"}
        if heading_words and (heading_words <= words or words <= heading_words):
            hits.append(heading)
    return hits


def _against_tables(statement: Any, where: str, stated: dict) -> list[str] | None:
    from vesper.core.numbers import shown

    if not statement.total or statement.percent:
        return None
    hits = _matching(statement.label, list(stated))
    if len(hits) != 1:
        return None
    total, places = stated[hits[0]]
    allowed = statement.tolerance + _half(places)
    return [
        "text against the table's total",
        f"{where}: {statement.label}",
        statement.shown,
        shown(total),
        "agrees" if abs(statement.value - total) < allowed else "disagrees",
    ]


def _against_source(statement: Any, where: str, data: Any) -> list[str] | None:
    from vesper.core.numbers import shown

    sentence = statement.sentence.lower()
    whole = statement.value == statement.value.to_integral_value()
    if re.search(r"\b(?:rows?|records?|entries)\b", statement.label) and whole:
        result = "agrees" if statement.value == len(data.rows) else "disagrees"
        return [
            "row count against the source",
            f"{where}: {statement.label}",
            statement.shown,
            str(len(data.rows)),
            result,
        ]
    hits = _matching(statement.label, data.headings)
    if len(hits) != 1 or statement.percent:
        return None
    at = data.headings.index(hits[0])
    values = [cells[at].value for _, cells in data.rows if cells[at].kind == "number"]
    if not values:
        return None
    if re.search(r"\b(?:average|mean|avg)\b", sentence):
        computed, what = sum(values, Decimal(0)) / len(values), "average"
    elif statement.total or re.search(r"\b(?:total|sum|altogether|in\s+all)\b", sentence):
        computed, what = sum(values, Decimal(0)), "total"
    else:
        return None
    skipped = len(data.rows) - len(values)
    result = "agrees" if abs(statement.value - computed) < statement.tolerance else "disagrees"
    found = shown(computed) + (f" ({skipped} row(s) not numbers, left out)" if skipped else "")
    return [
        f"{what} against {data.path.name}",
        f"{where}: {statement.label}",
        statement.shown,
        found,
        result,
    ]
