"""Papers: ``paper.fetch`` — a paper from arXiv or a PDF address, split into titled sections.

Deterministic from end to end (the swap record says why it is a TOOL): fetch, extract,
split. Deciding *which* sections to read is a model's job over this output, later.

**Which paper.** An arXiv identifier (``1706.03762``, ``arXiv:1706.03762v5``, the old
``hep-th/9901001`` form) or any arXiv ``abs``/``pdf``/``html`` address; or the address of a
PDF. arXiv papers come from ``export.arxiv.org``, the mirror arXiv asks programs to use:
title and authors from its API, the PDF from its ``pdf`` path. A DOI is refused with what
to give instead: the imported history names papers by arXiv id (9 questions) and never by
DOI, so resolving publishers' landing pages waits for evidence.

**Which sections.** A PDF's own outline (bookmarks), when it has one, names the sections
exactly; each entry is found on its page and the text is split there. "Abstract",
"References" and similar standalone headings the outline leaves out are added. Without an
outline, headings are read from the layout: short lines, larger or bold than the body,
numbered ("3.2 Training") or with a standard name. What was used is reported (``method``);
a paper where neither finds a heading is returned whole, as one section, and says so.

Every fetch goes through ``web.get``: the address passes the egress gate, every hop must be
public, the size is capped.
"""

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from vesper.capabilities.errors import CapabilityError, PreconditionError
from vesper.capabilities.tools import web

MAX_PDF_BYTES = 50 * 1024 * 1024
ARXIV = "https://export.arxiv.org"
_NEW_ID = re.compile(r"(?<![\w./])(?:arxiv:\s*)?(\d{4}\.\d{4,5}(?:v\d+)?)(?![\w.])", re.I)
_OLD_ID = re.compile(
    r"(?<![\w./])(?:arxiv:\s*)?([a-z-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)(?![\w.])", re.I
)
_ARXIV_URL = re.compile(
    r"https?://(?:www\.|export\.)?arxiv\.org/(?:abs|pdf|html)/([^\s?#]+?)(?:\.pdf)?/?(?:[?#]\S*)?$",
    re.I,
)
_DOI = re.compile(r"\b10\.\d{4,9}/\S+|doi\.org/", re.I)
_ATOM = "{http://www.w3.org/2005/Atom}"

# Headings a paper uses without a number; matched only as a line on its own.
NAMED = frozenset(
    {
        "abstract", "introduction", "background", "related work", "method", "methods",
        "methodology", "approach", "experiments", "experimental setup", "evaluation",
        "results", "discussion", "limitations", "conclusion", "conclusions",
        "future work", "acknowledgments", "acknowledgements", "acknowledgment",
        "acknowledgement", "references", "bibliography", "appendix", "appendices",
    }
)  # fmt: skip
_BACK_MATTER = frozenset({"references", "bibliography", "appendix", "appendices"})
_NUMBERED = re.compile(r"^(?:(\d{1,2}(?:\.\d{1,2}){0,2})|([A-H](?:\.\d{1,2}){0,2}))\.?\s+(\S.*)$")
_NUMBER_PREFIX = re.compile(
    r"^(?:\d{1,2}(?:\.\d{1,2}){0,2}|[A-H](?:\.\d{1,2}){0,2}|[IVX]{1,4})\.?\s+"
)
_PAGE_NUMBER = re.compile(r"^\s*\d{1,3}\s*$")
_SLUG = re.compile(r"[^A-Za-z0-9]+")


@dataclass(frozen=True, slots=True)
class Reference:
    kind: str  # "arxiv" or "pdf"
    value: str  # the arXiv id, or the PDF's address


def reference(text: str) -> Reference:
    """Which paper ``text`` names. Raises ``PreconditionError`` when it names none."""
    text = text.strip()
    match = _ARXIV_URL.match(text)
    if match:
        return Reference("arxiv", match.group(1))
    for pattern in (_NEW_ID, _OLD_ID):
        match = pattern.fullmatch(text) or (
            pattern.search(text) if not text.lower().startswith("http") else None
        )
        if match:
            return Reference("arxiv", match.group(1))
    if _DOI.search(text):
        raise PreconditionError(
            "DOIs are not resolved yet; give the paper's arXiv id or the address of its PDF"
        )
    if text.lower().startswith(("http://", "https://")):
        return Reference("pdf", text)
    raise PreconditionError(f"{text!r} is not an arXiv id, an arXiv address or a PDF address")


def fetch_egress(paper: str, **_: object) -> list[tuple[str, str]]:
    """What ``fetch`` sends, and where, for the gate to show. Refusals are the handler's."""
    try:
        ref = reference(paper)
    except PreconditionError:
        return []  # nothing will be sent: the handler refuses before connecting
    if ref.kind == "arxiv":
        return [(f"the arXiv id {ref.value} (for its record, then its PDF)", "export.arxiv.org")]
    return [(f"the address {ref.value} (and any address it redirects to)", web._host(ref.value))]


def fetch(paper: str, client=None, resolve=None) -> dict:
    """Fetch ``paper`` and write it as titled sections to ``<slug>.md`` beside its PDF.

    ``client`` and ``resolve`` exist for tests, as in ``web.fetch_clean``.
    """
    ref = reference(paper)
    owned = client is None
    client = client or web.open_client("application/pdf, application/atom+xml;q=0.9")
    try:
        title, authors = "", []
        if ref.kind == "arxiv":
            title, authors = _arxiv_metadata(client, ref.value, resolve)
            pdf_url = f"{ARXIV}/pdf/{ref.value}"
        else:
            pdf_url = ref.value
        pdf = web.get(
            client, pdf_url, check_type=_pdf_only, resolve=resolve,
            max_bytes=MAX_PDF_BYTES, what="PDF",
        )  # fmt: skip
    finally:
        if owned:
            client.close()

    import pymupdf

    try:
        document = pymupdf.open(stream=pdf.body, filetype="pdf")
    except Exception as error:  # noqa: BLE001  PyMuPDF raises its own bare types on bad files
        raise PreconditionError(
            f"the PDF from {web._host(pdf.url)} is not readable: {error}"
        ) from None
    with document:
        if document.needs_pass:
            raise PreconditionError("the paper's PDF is password-protected")
        lines = _lines(document)
        if not any(line.text.strip() for line in lines):
            raise PreconditionError(
                "the paper's PDF has no text layer; it looks scanned, and reading scans needs "
                "OCR, which arrives in Phase 4"
            )
        title = title or _pdf_title(document, lines)
        sections, method = split(lines, document.get_toc(simple=True))
        page_count = document.page_count

    source = f"arXiv:{ref.value}" if ref.kind == "arxiv" else ref.value
    markdown = render(title, authors, source, sections)
    stem = _slug(title) or "paper"
    try:
        Path(f"{stem}.pdf").write_bytes(pdf.body)
        Path(f"{stem}.md").write_text(markdown, encoding="utf-8")
    except OSError as error:
        raise CapabilityError(f"could not write the paper: {error}") from None

    return {
        "artifact": f"{stem}.md",
        "pdf": f"{stem}.pdf",
        "title": title,
        "authors": authors,
        "source": source,
        "pdf_url": pdf.url,
        "page_count": page_count,
        "method": method,
        "sections": [
            {"title": s.title, "level": s.level, "page": s.page, "words": len(s.text.split())}
            for s in sections
        ],
        "words": sum(len(s.text.split()) for s in sections),
    }


# ------------------------------------------------------------------ arXiv
def _arxiv_metadata(client, arxiv_id: str, resolve) -> tuple[str, list[str]]:
    from lxml import etree

    fetched = web.get(
        client, f"{ARXIV}/api/query?id_list={arxiv_id}", check_type=_atom_only,
        resolve=resolve, max_bytes=1024 * 1024, what="arXiv record",
    )  # fmt: skip
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
    try:
        feed = etree.fromstring(fetched.body, parser)
    except etree.XMLSyntaxError:
        raise CapabilityError("arXiv sent a record that is not readable") from None
    entry = feed.find(f"{_ATOM}entry")
    entry_title = entry.findtext(f"{_ATOM}title") if entry is not None else None
    if entry is None or not entry_title or entry_title.strip() == "Error":
        raise PreconditionError(f"arXiv has no paper {arxiv_id}")
    authors = [
        " ".join((author.findtext(f"{_ATOM}name") or "").split())
        for author in entry.findall(f"{_ATOM}author")
    ]
    return " ".join(entry_title.split()), [a for a in authors if a]


def _atom_only(content_type: str, url: str) -> None:
    if content_type not in ("application/atom+xml", "application/xml", "text/xml"):
        raise CapabilityError(f"arXiv sent {content_type or 'no stated type'}, not a record")


def _pdf_only(content_type: str, url: str) -> None:
    if content_type != "application/pdf":
        raise PreconditionError(
            f"{web._host(url)} sent {content_type or 'no stated type'}, not a PDF; for a web "
            "page, web.fetch_clean keeps its text"
        )


# ------------------------------------------------------------------ reading the PDF
@dataclass(slots=True)
class Line:
    page: int  # 1-based
    block: int  # lines of one block are one paragraph
    text: str
    size: float
    bold: bool


@dataclass(slots=True)
class Section:
    title: str
    level: int
    page: int
    lines: list[Line] = field(default_factory=list)

    @property
    def text(self) -> str:
        return _paragraphs(self.lines)


def _lines(document) -> list[Line]:
    import pymupdf

    # Ligatures expanded: "Classiﬁcation" is "Classification" to a reader and a search.
    flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_LIGATURES
    lines: list[Line] = []
    block_number = 0
    for page_number, page in enumerate(document, start=1):
        for block in page.get_text("dict", flags=flags)["blocks"]:
            if block.get("type") != 0:
                continue
            block_number += 1
            for spans in _rows(block["lines"]):
                text = " ".join(_join_spans(spans).split())
                if _PAGE_NUMBER.match(text):
                    continue
                weight = Counter()
                for span in spans:
                    weight[round(span["size"] * 2) / 2] += len(span["text"])
                bold = all(
                    span["flags"] & 16 or "bold" in span.get("font", "").lower() for span in spans
                )
                lines.append(
                    Line(page_number, block_number, text, weight.most_common(1)[0][0], bold)
                )
    return lines


def _rows(raw_lines: list[dict]) -> list[list[dict]]:
    """A block's spans grouped by visual row, left to right.

    PyMuPDF can report one printed line as several ("3.1" and "Encoder and Decoder
    Stacks"); read apart, the number looks like a page number and the heading loses it.
    Rotated lines (arXiv's side stamp, figure labels) are dropped.
    """
    rows: list[tuple[float, float, list[dict]]] = []  # (middle, height, spans)
    for raw in raw_lines:
        direction = raw.get("dir", (1.0, 0.0))
        if abs(direction[0] - 1.0) > 0.01:
            continue
        spans = [span for span in raw["spans"] if span["text"].strip()]
        if not spans:
            continue
        top, bottom = raw["bbox"][1], raw["bbox"][3]
        middle, height = (top + bottom) / 2, max(bottom - top, 1.0)
        if rows and abs(rows[-1][0] - middle) < 0.5 * min(rows[-1][1], height):
            rows[-1][2].extend(spans)
        else:
            rows.append((middle, height, list(spans)))
    return [sorted(spans, key=lambda span: span["bbox"][0]) for _, _, spans in rows]


def _join_spans(spans: list[dict]) -> str:
    """A line's spans, with a space where the page leaves a gap ("1" + "Introduction")."""
    text = spans[0]["text"]
    for previous, span in zip(spans, spans[1:], strict=False):
        gap = span["bbox"][0] - previous["bbox"][2]
        if (
            gap > 0.15 * span["size"]
            and not text.endswith(" ")
            and not span["text"].startswith(" ")
        ):
            text += " "
        text += span["text"]
    return text


def _body_size(lines: list[Line]) -> float:
    weight = Counter()
    for line in lines:
        weight[line.size] += len(line.text)
    return weight.most_common(1)[0][0] if weight else 0.0


def _normal(text: str) -> str:
    text = _NUMBER_PREFIX.sub("", " ".join(text.split()))
    return text.strip(" .:").casefold()


def _named(line: Line) -> bool:
    return _normal(line.text) in NAMED and len(line.text.split()) <= 3


# ------------------------------------------------------------------ splitting
def split(lines: list[Line], toc: list) -> tuple[list[Section], str]:
    """The sections of a paper, and how they were found: outline, layout or none."""
    body = _body_size(lines)
    headings: dict[int, tuple[str, int]] = {}  # line index -> (title, level)
    method = "none"
    if toc:
        headings = _from_outline(lines, toc, body)
        if headings:
            method = "outline"
            for index, line in enumerate(lines):  # standalone named headings it left out
                if index not in headings and _named(line) and _looks_like_heading(line, body):
                    headings[index] = (_title_case(line.text), 1)
    if not headings:
        headings = _from_layout(lines, body)
        method = "layout" if headings else "none"

    sections: list[Section] = []
    current = Section("Front matter", 1, 1)
    for index, line in enumerate(lines):
        if index in headings:
            sections.append(current)
            title, level = headings[index]
            current = Section(title, level, line.page)
        else:
            current.lines.append(line)
    sections.append(current)
    if not sections[0].text:
        sections = sections[1:]  # the paper opens with a heading
    if method == "none":
        return [Section("Full text", 1, 1, [line for s in sections for line in s.lines])], method
    return sections, method


def _from_outline(lines: list[Line], toc: list, body: float) -> dict[int, tuple[str, int]]:
    """Find each outline entry's heading line, in order, on its page (or the next).

    Where the same words appear twice — a figure labelled "Multi-Head Attention" above the
    section of that name — the line that looks like a heading (bold or larger) wins.
    """
    found: dict[int, tuple[str, int]] = {}
    cursor = 0
    for level, title, page in toc:
        if level > 3 or not str(title).strip():
            continue
        wanted = _normal(str(title))
        candidates: list[tuple[int, bool]] = []  # (index, heading spread over two lines)
        for index in range(cursor, len(lines)):
            line = lines[index]
            if line.page < page:
                continue
            if line.page > page + 1:
                break  # an entry is on its page, or the next when the outline rounds down
            following = lines[index + 1].text if index + 1 < len(lines) else ""
            if _normal(line.text) == wanted:
                candidates.append((index, False))
            elif following and _normal(f"{line.text} {following}") == wanted:
                candidates.append((index, True))
        if not candidates:
            continue
        index, two_lines = next(
            (c for c in candidates if _looks_like_heading(lines[c[0]], body)), candidates[0]
        )
        found[index] = (" ".join(str(title).split()), level)
        if two_lines:
            lines[index + 1].text = ""  # the heading's second line is not body text
        cursor = index + 1
    return found


def _from_layout(lines: list[Line], body: float) -> dict[int, tuple[str, int]]:
    found: dict[int, tuple[str, int]] = {}
    after_references = False  # "A Proofs" is an appendix heading only after the references
    for index, line in enumerate(lines):
        if not _looks_like_heading(line, body):
            continue
        numbered = _NUMBERED.match(line.text)
        if numbered and numbered.group(3)[:1].isupper() and (numbered.group(1) or after_references):
            number = numbered.group(1) or numbered.group(2)
            found[index] = (line.text, number.count(".") + 1)
        elif _named(line):
            found[index] = (_title_case(line.text), 1)
            after_references = after_references or _normal(line.text) in _BACK_MATTER
    return found


def _looks_like_heading(line: Line, body: float) -> bool:
    words = line.text.split()
    return (
        0 < len(words) <= 12
        and not line.text.endswith((".", ",", ";"))
        and (line.size >= body + 0.9 or line.bold)
    )


def _title_case(text: str) -> str:
    text = _NUMBER_PREFIX.sub("", " ".join(text.split())).strip(" .:")
    return text[:1].upper() + text[1:].lower() if text.isupper() else text


def _paragraphs(lines: list[Line]) -> str:
    paragraphs: list[str] = []
    block, words = None, ""
    for line in lines:
        if not line.text:
            continue
        if line.block != block and words:
            paragraphs.append(words)
            words = ""
        block = line.block
        if words.endswith("-") and line.text[:1].islower():
            words = words[:-1] + line.text  # a word hyphenated across lines
        else:
            words = f"{words} {line.text}" if words else line.text
    if words:
        paragraphs.append(words)
    return "\n\n".join(paragraphs)


def _pdf_title(document, lines: list[Line]) -> str:
    stated = " ".join((document.metadata or {}).get("title", "").split())
    if stated and not stated.lower().startswith(("untitled", "microsoft word")):
        return stated
    first = [line for line in lines if line.page == 1 and line.text]
    if not first:
        return ""
    largest = max(line.size for line in first)
    title = [line.text for line in first if line.size == largest][:3]
    return " ".join(" ".join(title).split())[:200]


# ------------------------------------------------------------------ writing
def render(title: str, authors: list[str], source: str, sections: list[Section]) -> str:
    """The paper as Markdown: title, authors, source, then one heading per section."""
    parts = [f"# {title or 'Untitled paper'}"]
    if authors:
        parts.append(", ".join(authors))
    parts.append(f"Source: {source}")
    for section in sections:
        parts.append(f"{'#' * (section.level + 1)} {section.title}")
        if section.text:
            parts.append(section.text)
    return "\n\n".join(parts) + "\n"


def _slug(name: str) -> str:
    # 40, not 60 (paper.fetch 1.1.0): inside a composite the run folder is nested under the
    # task's, and a long title pushed the PDF's path past Windows' 260 characters (measured
    # 2026-09-27, notes.compose: "could not write the paper").
    return _SLUG.sub("-", name).strip("-").lower()[:40].strip("-")
