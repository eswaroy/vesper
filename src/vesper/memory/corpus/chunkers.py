"""Structure-aware chunking per file type (plan section 18; retrieval-corpus skill section 3).

Never fixed-size windows: a document's own structure decides where a chunk ends.

| Type | Boundary | Locator (for a citation that resolves to a real span) |
|---|---|---|
| Markdown, notebook markdown | heading; the heading path is carried into the title | heading path |
| Word (.docx) | heading styles, in document order; tables as rows | heading path |
| Python | top-level function or class (``ast``); a long class by method | symbol, first line |
| Other code and config | blank-line blocks | first line |
| PDF | page, then paragraph (the page's own text blocks) | page |
| Excel (.xlsx) | sheet, rows with the header row repeated; named ranges listed | sheet, rows |
| PowerPoint (.pptx) | slide | slide number |
| Plain text | paragraph | first line |

A section longer than ``MAX_CHARS`` is split at paragraphs, then sentences, then words (never
mid-word). Every chunk carries a **title** (the file's name and where in it: a heading path, a
page, a symbol), so a chunk reading "it depends on the caller" still says what it is about, and
the title is indexed for BM25 and prepended for the embedding.

Readers are the same libraries vesper already uses for these formats (PyMuPDF, python-docx,
openpyxl, the deck reader's zip-and-XML); nothing here runs a file's macros or code.
"""

import ast
import json
import re
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Bumped whenever a reader or a boundary changes: the next index run re-reads every file (an
# unchanged chunk's text still reuses its vector). 1: first build; 2: byte-order marks (UTF-16);
# 3: long code split at lines, not sentences, and exact line numbers (Phase 5 review).
CHUNKER_VERSION = 3
MAX_CHARS = 1_500  # ~375 tokens: inside bge-small's 512 with the title, and one idea long
MAX_SHEET_ROWS = 5_000  # rows read per sheet: past it a sheet is data, said in the last chunk
SEPARATOR = " > "

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE = re.compile(r"^\s*(```|~~~)")
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_BLANK = re.compile(r"\n\s*\n")


class ChunkError(ValueError):
    """A file could not be read as its type says (damaged, locked, password-protected)."""


@dataclass(frozen=True, slots=True)
class Piece:
    """One chunk before redaction and embedding."""

    where: tuple[str, ...]  # the path inside the file: headings, "page 3", a symbol
    text: str
    chunk_type: str
    locator: dict[str, Any] = field(default_factory=dict)

    def title(self, file_name: str) -> str:
        return SEPARATOR.join((file_name, *self.where))


def chunk_file(path: Path, file_type: str) -> list[Piece]:
    """The file's chunks, in order. ChunkError when it cannot be read as ``file_type``."""
    reader = _READERS.get(file_type)
    if reader is None:
        raise ChunkError(f"no chunker for {file_type}")
    try:
        pieces = list(reader(Path(path)))
    except ChunkError:
        raise
    except (OSError, UnicodeDecodeError, ValueError, KeyError, zipfile.BadZipFile) as error:
        raise ChunkError(f"could not read it as {file_type}: {type(error).__name__}") from None
    return [p for p in pieces if p.text.strip()]


# ------------------------------------------------------------------ splitting
def pack(paragraphs: list[str], limit: int = MAX_CHARS) -> list[str]:
    """Paragraphs joined up to ``limit`` characters; a longer one split at sentences, then
    words. Never splits inside a word."""
    out: list[str] = []
    current = ""
    for paragraph in (p.strip() for p in paragraphs):
        if not paragraph:
            continue
        for part in _split_long(paragraph, limit):
            if current and len(current) + 2 + len(part) > limit:
                out.append(current)
                current = part
            else:
                current = f"{current}\n\n{part}" if current else part
    if current:
        out.append(current)
    return out


def _split_long(text: str, limit: int) -> list[str]:
    if len(text) <= limit:
        return [text]
    parts: list[str] = []
    current = ""
    for sentence in _SENTENCE.split(text):
        pieces = [sentence] if len(sentence) <= limit else _by_words(sentence, limit)
        for piece in pieces:
            if current and len(current) + 1 + len(piece) > limit:
                parts.append(current)
                current = piece
            else:
                current = f"{current} {piece}" if current else piece
    if current:
        parts.append(current)
    return parts


def _by_words(text: str, limit: int) -> list[str]:
    parts: list[str] = []
    current = ""
    for word in text.split():
        if current and len(current) + 1 + len(word) > limit:
            parts.append(current)
            current = word
        else:
            current = f"{current} {word}" if current else word
    if current:
        parts.append(current)
    return parts


def pack_code(text: str, limit: int = MAX_CHARS) -> list[str]:
    """Code up to ``limit`` characters a piece, split **between lines** (Phase 5 review: the
    prose packer split long code at sentence ends and joined it with spaces, so an excerpt lost
    its line structure); a single line longer than ``limit`` is split at words."""
    if len(text) <= limit:
        return [text]
    out: list[str] = []
    current: list[str] = []
    size = 0
    for line in text.splitlines():
        parts = [line] if len(line) <= limit else _by_words(line, limit)
        for part in parts:
            if current and size + len(part) + 1 > limit:
                out.append("\n".join(current).strip("\n"))
                current, size = [], 0
            current.append(part)
            size += len(part) + 1
    if current:
        out.append("\n".join(current).strip("\n"))
    return [piece for piece in out if piece.strip()]


def _blocks(text: str) -> Iterator[tuple[int, str]]:
    """The text's blank-line-separated blocks, each with the line it starts on (exact: a
    separator may be several blank lines, or carry spaces)."""
    position = 0
    for match in [*_BLANK.finditer(text), None]:
        end = match.start() if match is not None else len(text)
        block = text[position:end]
        if block.strip():
            leading = len(block) - len(block.lstrip("\r\n"))
            yield text.count("\n", 0, position + leading) + 1, block.strip("\r\n")
        if match is not None:
            position = match.end()


def _sections_to_pieces(
    sections: list[tuple[tuple[str, ...], list[str]]], chunk_type: str
) -> Iterator[Piece]:
    for where, paragraphs in sections:
        heading = SEPARATOR.join(where)
        for text in pack(paragraphs):
            yield Piece(where, text, chunk_type, {"heading": heading} if heading else {})


# ------------------------------------------------------------------ markdown and text
_BOMS = (
    (b"\xef\xbb\xbf", "utf-8-sig"),
    (b"\xff\xfe", "utf-16"),  # Windows PowerShell and Notepad save text this way
    (b"\xfe\xff", "utf-16"),
)


def read_text(path: Path) -> str:
    """A text file's characters: UTF-16 or UTF-8 by its byte-order mark, else UTF-8 (bad bytes
    replaced). A NUL left in the result means it is not text."""
    data = path.read_bytes()
    for mark, encoding in _BOMS:
        if data.startswith(mark):
            text = data.decode(encoding, errors="replace")
            break
    else:
        text = data.decode("utf-8", errors="replace")
    if "\x00" in text:
        raise ChunkError("binary content in a text file")
    return text


def _markdown_sections(lines: list[str]) -> list[tuple[tuple[str, ...], list[str]]]:
    sections: list[tuple[tuple[str, ...], list[str]]] = []
    stack: list[tuple[int, str]] = []
    body: list[str] = []
    in_fence = False

    def close() -> None:
        text = "\n".join(body).strip()
        if text:
            sections.append((tuple(t for _, t in stack), _BLANK.split(text)))
        body.clear()

    for line in lines:
        if _FENCE.match(line):
            in_fence = not in_fence
            body.append(line)
            continue
        heading = None if in_fence else _HEADING.match(line)
        if heading:
            close()
            level = len(heading.group(1))
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, heading.group(2).strip()))
            continue
        body.append(line)
    close()
    return sections


def _markdown(path: Path) -> Iterator[Piece]:
    lines = read_text(path).splitlines()
    yield from _sections_to_pieces(_markdown_sections(lines), "markdown")


def _text(path: Path) -> Iterator[Piece]:
    text = read_text(path)
    paragraphs = list(_blocks(text))
    current: list[str] = []
    start = 1
    size = 0
    for number, block in paragraphs:
        if current and size + len(block) > MAX_CHARS:
            for part in pack(current):
                yield Piece((f"line {start}",), part, "text", {"line": start})
            current, size = [], 0
        if not current:
            start = number
        current.append(block)
        size += len(block) + 2
    for part in pack(current):
        yield Piece((f"line {start}",), part, "text", {"line": start})


# ------------------------------------------------------------------ code
def _python(path: Path) -> Iterator[Piece]:
    source = read_text(path)
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        yield from _code_blocks(source)
        return
    lines = source.splitlines()
    covered: set[int] = set()
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            continue
        start = min([node.lineno, *(d.lineno for d in node.decorator_list)])
        end = node.end_lineno or node.lineno
        covered.update(range(start, end + 1))
        segment = "\n".join(lines[start - 1 : end])
        if isinstance(node, ast.ClassDef) and len(segment) > MAX_CHARS:
            yield from _class_by_method(node, lines)
            continue
        for part in pack_code(segment):
            yield Piece((node.name,), part, "code", {"symbol": node.name, "line": start})
    rest = [line for number, line in enumerate(lines, start=1) if number not in covered]
    module_text = "\n".join(rest).strip()  # the docstring, imports and constants
    if module_text:
        for part in pack_code(module_text):
            yield Piece(("module",), part, "code", {"symbol": "<module>", "line": 1})


def _class_by_method(node: ast.ClassDef, lines: list[str]) -> Iterator[Piece]:
    methods = [n for n in node.body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)]
    first_method = min((m.lineno for m in methods), default=node.end_lineno or node.lineno)
    header = "\n".join(lines[node.lineno - 1 : first_method - 1]).rstrip()
    # Every part of a long header (a class's docstring and fields), not only the first.
    for part in pack_code(header) if header else [f"class {node.name}"]:
        yield Piece((node.name,), part, "code", {"symbol": node.name, "line": node.lineno})
    for method in methods:
        start = min([method.lineno, *(d.lineno for d in method.decorator_list)])
        end = method.end_lineno or method.lineno
        segment = "\n".join(lines[start - 1 : end])
        symbol = f"{node.name}.{method.name}"
        for part in pack_code(segment):
            yield Piece((symbol,), part, "code", {"symbol": symbol, "line": start})


def _code(path: Path) -> Iterator[Piece]:
    yield from _code_blocks(read_text(path))


def _code_blocks(text: str) -> Iterator[Piece]:
    current: list[str] = []
    start = 1
    size = 0
    for line, block in _blocks(text):
        if current and size + len(block) > MAX_CHARS:
            yield from _emit_code(current, start)
            current, size = [], 0
        if not current:
            start = line
        current.append(block)
        size += len(block) + 2
    yield from _emit_code(current, start)


def _emit_code(blocks: list[str], start: int) -> Iterator[Piece]:
    if not blocks:
        return
    for part in pack_code("\n\n".join(blocks)):
        yield Piece((f"line {start}",), part, "code", {"line": start})


# ------------------------------------------------------------------ pdf
def _pdf(path: Path) -> Iterator[Piece]:
    import pymupdf

    try:
        document = pymupdf.open(path)
    except Exception as error:  # noqa: BLE001  PyMuPDF raises its own bare types on bad files
        raise ChunkError(f"not a readable PDF ({type(error).__name__})") from None
    with document:
        if document.needs_pass:
            raise ChunkError("password-protected")
        found = False
        for number, page in enumerate(document, start=1):
            blocks = [b[4] for b in page.get_text("blocks") if len(b) > 6 and b[6] == 0]
            paragraphs = [" ".join(b.split()) for b in blocks if b.strip()]
            if paragraphs:
                found = True
            for text in pack(paragraphs):
                yield Piece((f"page {number}",), text, "pdf", {"page": number})
        if not found:
            raise ChunkError("no text layer (a scan: reading it needs OCR)")


# ------------------------------------------------------------------ docx
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _docx(path: Path) -> Iterator[Piece]:
    import docx

    try:
        document = docx.Document(str(path))
    except Exception as error:  # noqa: BLE001  python-docx raises several unrelated types
        raise ChunkError(f"not a readable Word document ({type(error).__name__})") from None
    styles = {style.style_id: style.name or "" for style in document.styles}
    sections: list[tuple[tuple[str, ...], list[str]]] = []
    stack: list[tuple[int, str]] = []
    body: list[str] = []

    def close() -> None:
        if any(p.strip() for p in body):
            sections.append((tuple(t for _, t in stack), list(body)))
        body.clear()

    for element in document.element.body.iterchildren():
        if element.tag == f"{_W}p":
            text = "".join(node.text or "" for node in element.iter(f"{_W}t")).strip()
            style = element.find(f"{_W}pPr/{_W}pStyle")
            name = styles.get(style.get(f"{_W}val"), "") if style is not None else ""
            level = _heading_level(name)
            if level is not None and text:
                close()
                while stack and stack[-1][0] >= level:
                    stack.pop()
                stack.append((level, text))
            elif text:
                body.append(text)
        elif element.tag == f"{_W}tbl":
            for row in element.iter(f"{_W}tr"):
                cells = [
                    " ".join("".join(t.text or "" for t in cell.iter(f"{_W}t")).split())
                    for cell in row.iter(f"{_W}tc")
                ]
                if any(cells):
                    body.append(" | ".join(cells))
    close()
    yield from _sections_to_pieces(sections, "docx")


def _heading_level(style_name: str) -> int | None:
    lowered = style_name.lower()
    if lowered == "title":
        return 0
    match = re.fullmatch(r"heading\s*(\d)", lowered)
    return int(match.group(1)) if match else None


# ------------------------------------------------------------------ xlsx
def _xlsx(path: Path) -> Iterator[Piece]:
    import openpyxl

    try:
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as error:  # noqa: BLE001  openpyxl raises many types on a bad file
        raise ChunkError(f"not a readable workbook ({type(error).__name__})") from None
    try:
        for sheet in workbook.worksheets:
            yield from _sheet(sheet)
        names = _named_ranges(workbook)
        if names:
            for text in pack(names):
                yield Piece(("named ranges",), text, "xlsx", {"named_ranges": True})
    finally:
        workbook.close()


def _sheet(sheet: Any) -> Iterator[Piece]:
    header: list[str] | None = None
    rows: list[tuple[int, str]] = []
    cut = False
    for number, row in enumerate(sheet.iter_rows(values_only=True), start=1):
        if number > MAX_SHEET_ROWS:
            cut = True
            break
        cells = ["" if value is None else " ".join(str(value).split()) for value in row]
        while cells and not cells[-1]:
            cells.pop()
        if not any(cells):
            continue
        if header is None:
            header = cells
            continue
        rows.append((number, " | ".join(cells)))
    title = sheet.title
    head = f"columns: {' | '.join(header)}" if header else ""
    if header and not rows:
        yield Piece((f"sheet {title}",), head, "xlsx", {"sheet": title, "rows": "1"})
    room = MAX_CHARS - len(head) - 2
    start = rows[0][0] if rows else 0
    current: list[str] = []
    size = 0
    for number, line in rows:
        if current and size + len(line) + 1 > room:
            yield _rows_piece(title, head, current, start, number - 1)
            current, size, start = [], 0, number
        current.append(line[:room])
        size += len(line) + 1
    if current:
        note = [f"(only the first {MAX_SHEET_ROWS} rows are indexed)"] if cut else []
        yield _rows_piece(title, head, current + note, start, rows[-1][0])


def _rows_piece(title: str, head: str, lines: list[str], first: int, last: int) -> Piece:
    text = "\n".join([head, *lines]) if head else "\n".join(lines)
    return Piece((f"sheet {title}", f"rows {first}-{last}"), text, "xlsx",
                 {"sheet": title, "rows": f"{first}-{last}"})  # fmt: skip


def _named_ranges(workbook: Any) -> list[str]:
    try:
        defined = workbook.defined_names
        items = defined.items() if hasattr(defined, "items") else []
    except Exception:  # noqa: BLE001  workbooks without names differ by openpyxl version
        return []
    return [f"{name}: {getattr(item, 'attr_text', '')}" for name, item in items]


# ------------------------------------------------------------------ pptx
def _pptx(path: Path) -> Iterator[Piece]:
    from vesper.capabilities.errors import CapabilityError
    from vesper.capabilities.tools.presentations import read_deck

    # read_deck parses the deck's XML with the standard library's parser. The owner's own files,
    # not the network's; Python 3.12's expat limits entity amplification (billion laughs).
    try:
        slides = read_deck(path)
    except CapabilityError as error:
        raise ChunkError(str(error)) from None
    for number, slide in enumerate(slides, start=1):
        text = "\n".join(part for part in (slide.title, slide.text) if part)
        where = (f"slide {number}" + (f": {slide.title}" if slide.title else ""),)
        for part in pack([text]):
            yield Piece(where, part, "pptx", {"slide": number})


# ------------------------------------------------------------------ notebooks
def _notebook(path: Path) -> Iterator[Piece]:
    data = json.loads(read_text(path))
    cells = data.get("cells") if isinstance(data, dict) else None
    if not isinstance(cells, list):
        raise ChunkError("not a Jupyter notebook")
    stack: list[tuple[int, str]] = []
    for number, cell in enumerate(cells, start=1):
        source = cell.get("source", "") if isinstance(cell, dict) else ""
        text = "".join(source) if isinstance(source, list) else str(source)
        if not text.strip():
            continue
        if cell.get("cell_type") == "markdown":
            for where, paragraphs in _markdown_sections(text.splitlines()):
                if where:
                    stack = [(i, t) for i, t in enumerate(where)]
                heading = tuple(t for _, t in stack)
                for part in pack(paragraphs):
                    yield Piece(heading or (f"cell {number}",), part, "notebook", {"cell": number})
        elif cell.get("cell_type") == "code":  # outputs are never indexed: data, not writing
            heading = tuple(t for _, t in stack)
            for part in pack(_BLANK.split(text)):
                yield Piece((*heading, f"cell {number}"), part, "code", {"cell": number})


_READERS = {
    "markdown": _markdown,
    "text": _text,
    "python": _python,
    "code": _code,
    "pdf": _pdf,
    "docx": _docx,
    "xlsx": _xlsx,
    "pptx": _pptx,
    "notebook": _notebook,
}
