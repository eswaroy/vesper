"""A document as titled sections, tables and figures, with its version facts (W09).

For ``docs.compare`` and ``report.check``: ``.docx`` (headings by their Heading styles, tables
cell by cell, inline pictures and charts counted), ``.md`` (``#`` headings, pipe tables, images
counted), ``.txt`` (one section) and ``.pdf`` (a section per page; tables are not read from a
PDF, and the result says so). Read-only; a macro-enabled ``.docm`` is refused. Every place a
finding cites is ``§ <heading>`` (or "page N"), the table's number and its row.

``statements(text)`` finds labelled figures, the words before a number naming it: "Revenue was
$1.2 million", "Total cost: 4,500", "headcount of 42". The label is the last few meaningful
words; two documents that give one label different numbers contradict each other.
"""

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

MAX_BYTES = 30_000_000
SUPPORTED = (".docx", ".md", ".markdown", ".txt", ".pdf")
PLACEHOLDER = re.compile(
    r"\b(?:TBD|TBC|TODO|FIXME|XXX+)\b|\[\s*to\s+fill\s+in[^\]]*\]|\?\?\?|<\s*insert[^>]*>|"
    r"\b(?:lorem\s+ipsum)\b",
    re.IGNORECASE,
)


class DocumentError(ValueError):
    """The file cannot be read as a document here: the message says why."""


@dataclass(slots=True)
class Section:
    title: str
    text: str = ""
    tables: list[list[list[str]]] = field(default_factory=list)


@dataclass(slots=True)
class Document:
    path: Path
    sections: list[Section]
    figures: int = 0  # pictures and charts: their numbers cannot be read here
    modified: float = 0.0  # the file's own time
    properties: dict[str, Any] = field(default_factory=dict)  # a .docx's core properties
    notes: list[str] = field(default_factory=list)

    def where(self, section: Section) -> str:
        return section.title if section.title.startswith("page ") else f"§ {section.title}"


def read_document(text: str) -> Document:
    path = Path(text)
    suffix = path.suffix.lower()
    if suffix in (".docm", ".dotm"):
        raise DocumentError(f"{path.name} is macro-enabled; it is not read here (save it as .docx)")
    if suffix not in SUPPORTED:
        raise DocumentError(f"{path.name} is not a .docx, .md, .txt or .pdf file")
    if not path.is_file():
        raise DocumentError(f"{path} does not exist")
    if path.stat().st_size > MAX_BYTES:
        raise DocumentError(f"{path.name} is over {MAX_BYTES:,} bytes; too large to read whole")
    if suffix == ".docx":
        document = _docx(path)
    elif suffix == ".pdf":
        document = _pdf(path)
    else:
        document = _markdown(path, plain=suffix == ".txt")
    document.modified = path.stat().st_mtime
    return document


def _docx(path: Path) -> Document:
    import docx
    from docx.oxml.ns import qn

    try:
        source = docx.Document(str(path))
    except Exception as error:  # noqa: BLE001 - python-docx raises many types for a damaged file
        raise DocumentError(f"{path.name} could not be read ({type(error).__name__})") from None
    sections = [Section("(opening)")]
    tables = {id(t._tbl): t for t in source.tables}
    for block in source.element.body.iterchildren():
        if block.tag == qn("w:p"):
            import docx.text.paragraph

            paragraph = docx.text.paragraph.Paragraph(block, source)
            style = (paragraph.style.name if paragraph.style is not None else "") or ""
            if style.lower().startswith(("heading", "title")) and paragraph.text.strip():
                sections.append(Section(" ".join(paragraph.text.split())))
            elif paragraph.text.strip():
                sections[-1].text += paragraph.text.strip() + "\n"
        elif block.tag == qn("w:tbl") and id(block) in tables:
            table = tables[id(block)]
            sections[-1].tables.append(
                [[" ".join(c.text.split()) for c in row.cells] for row in table.rows]
            )
    figures = len(source.inline_shapes)
    figures += len(source.element.body.findall(".//" + qn("c:chart"))) if figures == 0 else 0
    core = source.core_properties
    properties = {
        "revision": core.revision,
        "modified": core.modified.replace(tzinfo=UTC).isoformat() if core.modified else "",
        "title": core.title or "",
    }
    return Document(
        path,
        [s for s in sections if s.text or s.tables or s.title != "(opening)"],
        figures,
        properties=properties,
    )


_MD_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_MD_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")


def _markdown(path: Path, *, plain: bool) -> Document:
    text = path.read_bytes().decode("utf-8-sig", errors="replace")
    sections = [Section("(opening)" if not plain else "(whole document)")]
    lines = text.splitlines()
    figures = len(re.findall(r"!\[[^\]]*\]\([^)]+\)", text)) if not plain else 0
    index = 0
    while index < len(lines):
        line = lines[index]
        heading = None if plain else _MD_HEADING.match(line)
        if heading:
            sections.append(Section(" ".join(heading.group(2).split())))
        elif (
            not plain
            and "|" in line
            and index + 1 < len(lines)
            and _MD_TABLE_RULE.match(lines[index + 1])
        ):
            rows = [_cells(line)]
            index += 2
            while index < len(lines) and "|" in lines[index] and lines[index].strip():
                rows.append(_cells(lines[index]))
                index += 1
            sections[-1].tables.append(rows)
            continue
        elif line.strip():
            sections[-1].text += line.strip() + "\n"
        index += 1
    return Document(
        path, [s for s in sections if s.text or s.tables or not s.title.startswith("(")], figures
    )


def _cells(line: str) -> list[str]:
    body = line.strip().strip("|")
    return [" ".join(cell.split()) for cell in body.split("|")]


def _pdf(path: Path) -> Document:
    try:
        import pymupdf
    except ImportError:
        raise DocumentError(
            "reading a PDF needs the conversion tools (pymupdf); not installed"
        ) from None
    try:
        source = pymupdf.open(str(path))
    except Exception as error:  # noqa: BLE001 - a damaged or encrypted PDF
        raise DocumentError(f"{path.name} could not be read ({type(error).__name__})") from None
    try:
        if source.needs_pass:
            raise DocumentError(f"{path.name} is password-protected")
        sections = [
            Section(f"page {n + 1}", page.get_text("text")) for n, page in enumerate(source)
        ]
        figures = sum(len(page.get_images()) for page in source)
        metadata = source.metadata or {}
    finally:
        source.close()
    document = Document(
        path, sections, figures, properties={"modified": metadata.get("modDate", "")}
    )
    document.notes.append("tables are not read from a PDF: its figures are checked as text")
    return document


# ------------------------------------------------------------------ labelled figures
_STATEMENT = re.compile(
    r"(?P<label>[A-Za-z][A-Za-z&/'\- ]{1,60}?)\s*(?:\((?P<paren>[^)]{1,15})\)\s*)?"
    r"(?:\s(?:is|was|were|are|of|at|totals?|totalled|totaled|came\s+to|reached|stood\s+at|"
    r"equals?|amounted\s+to)\s+|\s*[:=]\s*)"
    r"(?P<number>[-−]?\s*(?:[$€£₹¥]\s*)?\d[\d,.]*\s*(?:%|percent|per\s*cent)?)"
    r"(?:\s*(?P<scale>million|billion|thousand|bn|mn|m|k)\b)?(?![\w.,]*\d)",
    re.IGNORECASE,
)
_SCALE = {
    "thousand": 1000,
    "k": 1000,
    "million": 10**6,
    "mn": 10**6,
    "m": 10**6,
    "billion": 10**9,
    "bn": 10**9,
}
_FILLER = frozenset(
    {
        "the",
        "a",
        "an",
        "our",
        "its",
        "their",
        "this",
        "that",
        "total",
        "overall",
        "in",
        "for",
        "and",
        "with",
        "of",
        "to",
        "by",
        "q1",
        "q2",
        "q3",
        "q4",
    }
)


@dataclass(frozen=True, slots=True)
class Statement:
    label: str  # the naming words, normalised
    value: Decimal
    shown: str  # as written
    decimals: int  # how precisely it was written
    sentence: str
    total: bool  # "total ..." or "... totals"
    percent: bool = False  # value is a share: 12.5% is 0.125
    scale: int = 1

    @property
    def tolerance(self) -> Decimal:
        """How far the true value may be from the written one: half its last written digit."""
        step = Decimal(1).scaleb(-self.decimals) / 2
        return step * self.scale


def statements(text: str) -> list[Statement]:
    from vesper.core.numbers import parse_number

    found = []
    for sentence in re.split(r"(?<=[.!?;])\s+|\n", text):
        for match in _STATEMENT.finditer(sentence):
            words = [w for w in re.findall(r"[a-z][a-z'\-]*", match["label"].lower())]
            meaningful = [w for w in words if w not in _FILLER][-4:]
            if not meaningful:
                continue
            raw = match["number"].strip().rstrip(".,")
            written = re.sub(r"\s*per\s*cent$|\s*percent$", "%", raw.replace("−", "-"), flags=re.I)
            reading = parse_number(written, mark=".")
            if reading.value is None:
                continue
            value = reading.value
            scale = (match["scale"] or "").lower()
            if scale in _SCALE and not reading.percent:
                value *= _SCALE[scale]
            digits = re.sub(r"[^\d.,]", "", raw)
            decimals = len(digits.rsplit(".", 1)[1]) if "." in digits else 0
            if reading.percent:
                decimals += 2  # 12.5% is 0.125: two more places in the share
            found.append(
                Statement(
                    " ".join(meaningful),
                    value,
                    raw + (f" {scale}" if scale else ""),
                    decimals,
                    sentence.strip()[:200],
                    "total" in words or "totals" in words,
                    reading.percent,
                    _SCALE.get(scale, 1) if not reading.percent else 1,
                )
            )
    return found


def placeholders(text: str) -> list[str]:
    return sorted({m.group(0) for m in PLACEHOLDER.finditer(text)})


def newer(first: Document, second: Document) -> str:
    """Which looks newer, by the documents' own facts, and how that was decided."""
    a, b = first.modified, second.modified
    name = (
        f"{second.path.name} is newer"
        if b > a
        else f"{first.path.name} is newer"
        if a > b
        else "both have the same modified time"
    )
    hints = []
    for document in (first, second):
        revision = document.properties.get("revision")
        if revision:
            hints.append(f"{document.path.name} revision {revision}")
    stamp = ", ".join(
        f"{d.path.name} modified {datetime.fromtimestamp(d.modified):%d %b %Y %H:%M}"
        for d in (first, second)
    )
    said = f"{name} ({stamp}"
    return said + (f"; {', '.join(hints)})" if hints else ")")
