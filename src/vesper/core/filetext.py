"""The text of a file about to leave the laptop (the Telegram plan's T5).

The egress gate and S2's canaries read words, so a file goes only when its words can be read: all
of them, not what a reader would show. A Word, Excel or PowerPoint file is read part by part
(headers, comments, speaker notes, properties, hidden sheets, link addresses), a PDF with its
title, links, notes and form fields. A part that cannot be read, a password, or a file inside the
file refuses it. Pictures hold no text to read: they are counted, and the owner is told.

Nothing is run or opened in an application, and nothing is written.
"""

import html
import io
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path

from vesper.capabilities.errors import PreconditionError

MAX_BYTES = 50_000_000  # the most a Telegram bot may send
MAX_CHARS = 2_000_000
MAX_UNPACKED = 200_000_000
OFFICE = frozenset({".docx", ".pptx", ".xlsx"})
PICTURES = frozenset({".png", ".jpg", ".jpeg", ".webp"})
TEXT = frozenset({".txt", ".md", ".rst", ".csv", ".tsv", ".json", ".jsonl", ".log", ".tex",
                  ".ipynb", ".diff"})  # fmt: skip
_XML = (".xml", ".rels", ".vml", ".svg")
# Pictures, fonts and a printer's settings inside an Office file.
_PARTS = re.compile(r"(?i)[.](?:png|jpe?g|gif|bmp|tiff?|emf|wmf|wdp|webp)$")
_HARMLESS = re.compile(r"(?i)[.](?:odttf|fntdata)$|/printerSettings\d*[.]bin$|/$")
_BREAK = re.compile(r"<(?:/(?:\w+:)?(?:p|c|v|f|si|row|tr|tc|comment)|(?:\w+:)?(?:br|tab|cr)\b[^>]*)"
                    r"\s*/?>")  # fmt: skip
_SAID = re.compile(r"""\b(?:descr|title|name|author|initials|alt|userId)=(?:"([^"]*)"|'([^']*)')""")
_LINK = re.compile(r"<Relationship\b[^>]*>")
_TARGET = re.compile(r"""\bTarget=(?:"([^"]*)"|'([^']*)')""")
# A document's properties are elements side by side, each its own text.
_PROPERTIES = re.compile(r"(?i)^(?:docProps|customXml)/")


class Unreadable(PreconditionError):
    """The file does not go. The message says why, never what is in it."""


@dataclass(frozen=True, slots=True)
class Read:
    text: str
    pictures: int = 0  # what no rule can read


def read(name: str, data: bytes) -> Read:
    """Every word in the file, or ``Unreadable``."""
    suffix = Path(name).suffix.lower()
    if suffix not in OFFICE | PICTURES | TEXT | {".pdf"}:
        raise Unreadable("only documents, data files and pictures are sent")
    if not data:
        raise Unreadable("it is empty")
    if len(data) > MAX_BYTES:
        raise Unreadable(f"it is over {MAX_BYTES // 1_000_000} MB")
    if data[:2] == b"MZ":
        raise Unreadable("it is a Windows program")
    if suffix in PICTURES:
        from vesper.capabilities.models.images import media_type

        if media_type(data) is None:
            raise Unreadable("it is not a picture by its bytes")
        return Read("", 1)
    if suffix == ".pdf":
        found = _pdf(data)
    elif suffix in OFFICE:
        found = _office(data)
    else:
        found = Read(_decoded(data))
    if len(found.text) > MAX_CHARS:
        raise Unreadable("it is too long to check")
    return found


def _decoded(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    return data.decode("utf-8-sig", "replace")


def _office(data: bytes) -> Read:
    texts, pictures = [], 0
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as parts:
            infos = parts.infolist()
            if sum(info.file_size for info in infos) > MAX_UNPACKED:
                raise Unreadable("it is too long to check")
            for info in infos:
                if info.filename.lower().endswith(_XML):
                    texts.append(_words(info.filename, _decoded(parts.read(info))))
                elif _PARTS.search(info.filename):
                    pictures += 1
                elif not _HARMLESS.search(info.filename):
                    raise Unreadable("there is something inside it that cannot be read")
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, OSError):
        raise Unreadable("it could not be read") from None
    return Read("\n".join(text for text in texts if text), pictures)


def _words(name: str, xml: str) -> str:
    """A part's text: the runs of a paragraph joined, paragraphs and cells apart; then what its
    attributes say (a picture's description, a sheet's name, a comment's author)."""
    if name.lower().endswith(".rels"):
        outside = (m[0] for m in _LINK.finditer(xml) if "External" in m[0])
        found = (m for tag in outside if (m := _TARGET.search(tag)))
        return "\n".join(html.unescape(m[1] or m[2] or "") for m in found)
    said = {html.unescape(m[1] or m[2] or "") for m in _SAID.finditer(xml)}
    between = "\n" if _PROPERTIES.match(name) else ""
    body = re.sub(r"<[^>]*>", between, _BREAK.sub("\n", xml))
    lines = [line for line in html.unescape(body).splitlines() if line.strip()]
    return "\n".join([*lines, *sorted(said - {""})])


def _pdf(data: bytes) -> Read:
    import pymupdf

    try:
        with pymupdf.open(stream=data, filetype="pdf") as made:
            if made.needs_pass:
                raise Unreadable("it has a password")
            if made.embfile_count():
                raise Unreadable("there is a file inside it")
            about = made.metadata or {}
            texts = [str(about.get(key) or "")
                     for key in ("title", "author", "subject", "keywords")]  # fmt: skip
            pictures, length = 0, 0
            for page in made:
                words = page.get_text()
                pictures += not words.strip()
                texts.append(words)
                texts += [str(link.get("uri") or "") for link in page.get_links()]
                for note in page.annots() or ():
                    if note.type[0] == pymupdf.PDF_ANNOT_FILE_ATTACHMENT:
                        raise Unreadable("there is a file inside it")
                    texts += [str(note.info.get(key) or "") for key in ("content", "title")]
                texts += [str(field.field_value or "") for field in page.widgets() or ()]
                length += len(words)
                if length > MAX_CHARS:
                    raise Unreadable("it is too long to check")
    except Unreadable:
        raise
    except Exception:  # noqa: BLE001 - any parser's failure: what cannot be read does not go
        raise Unreadable("it could not be read") from None
    return Read("\n".join(text for text in texts if text.strip()), pictures)
