"""``docx.append_text`` and ``docx.replace_text`` — Word files, at tier 1: Word never opens.

Added on the owner's written decision of 2026-09-25 (``documents/capability-expansion.md``),
built on ``python-docx``. The file is edited as a file, with the limits enforced in code:

- **Only ``.docx``.** ``.doc`` and macro-enabled ``.docm`` are refused.
- **A document open in Word is refused** (its ``~$`` lock file is next to it).
- **A document with tracked changes is refused.** Text inside a tracked insertion or deletion
  is invisible to the paragraph API, so an edit could miss it or misread the document.
- **Replacing text edits plain runs only.** A match may span several runs (Word splits a
  sentence into runs wherever the formatting changes); the replacement takes the formatting of
  the run the match starts in. A match that reaches into a run holding a picture, a field, a
  footnote mark or a page break is refused, because rewriting that run would destroy it.
- **What vesper does not edit is counted, not skipped in silence**: text in hyperlinks, text
  boxes, headers and footers is not reached, and when the word is also there the plan says how
  many occurrences stay as they are.
- **Nothing is deleted by replacing it with nothing.** A replacement must have text.

Every edit is planned against the file's exact hash and applied through the journal's
``overwrite`` (a backup copy first, an atomic replace); ``vesper undo`` restores the previous
version and refuses to overwrite anything saved since.
"""

import io
import re
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from vesper.capabilities.actions.filesystem import FileAction, FilePlan, PlanError

UNSAFE_PARTS = (
    ("word/vbaProject.bin", "macros"),
    ("word/embeddings/", "embedded objects"),
    ("word/activeX/", "ActiveX controls"),
)
_TRACKED_CHANGES = re.compile(rb"<w:(?:ins|del|moveFrom|moveTo)[ >/]")
MAX_APPEND_CHARS = 20_000
MAX_FIND_CHARS = 500
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
# What a run may hold for its text to be rewritten safely. lastRenderedPageBreak is only a
# hint Word saves about where a page ended last time; Word recomputes it, so dropping it is safe.
_PLAIN_RUN_PARTS = frozenset({"rPr", "t", "tab", "br", "cr", "lastRenderedPageBreak"})


def refuse_unsafe_document(path: Path) -> None:
    """Raise PlanError, saying why, unless ``path`` is a document that is safe to rewrite."""
    if path.suffix.lower() != ".docx":
        raise PlanError(
            f"{path.name} is not a .docx document; vesper edits .docx files "
            "(.doc and macro-enabled .docm would lose data)"
        )
    lock = path.with_name(f"~${path.name}")
    if lock.exists():
        raise PlanError(f"{path.name} is open in Word; close it there first, then ask again")
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            body = archive.read("word/document.xml") if "word/document.xml" in names else b""
    except (zipfile.BadZipFile, OSError) as error:
        raise PlanError(f"{path.name} is not a readable .docx document ({error})") from error
    found = sorted({label for prefix, label in UNSAFE_PARTS for n in names if n.startswith(prefix)})
    if found:
        raise PlanError(
            f"{path.name} holds {', '.join(found)}, which vesper would not carry safely; "
            "edit it in Word instead"
        )
    if _TRACKED_CHANGES.search(body):
        raise PlanError(
            f"{path.name} has tracked changes; accept or reject them in Word first, "
            "because vesper cannot see text inside them"
        )


def load_document(path: Path) -> Any:
    import docx

    refuse_unsafe_document(path)
    try:
        return docx.Document(str(path))
    except Exception as error:  # noqa: BLE001  python-docx raises many types for a damaged file
        raise PlanError(f"{path.name} could not be read as a document ({error})") from error


def document_bytes(document: Any) -> bytes:
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def body_paragraphs(document: Any) -> Iterator[Any]:
    """Every paragraph in the body, tables and nested tables included, each once.

    A merged table cell is reached from several positions; the paragraph is yielded once.
    """
    # The elements themselves, never id(): an lxml proxy is freed when nothing holds it, and
    # Python reuses the id, so a different paragraph could look "already seen" (a table cell was
    # skipped this way). Holding the element keeps the proxy alive and its identity stable.
    seen: set[Any] = set()

    def walk(container: Any) -> Iterator[Any]:
        for paragraph in container.paragraphs:
            element = paragraph._p  # noqa: SLF001  python-docx exposes no other handle
            if element not in seen:
                seen.add(element)
                yield paragraph
        for table in container.tables:
            for row in table.rows:
                for cell in row.cells:
                    yield from walk(cell)

    yield from walk(document)


def run_text(paragraph: Any) -> str:
    """The text of a paragraph's own runs (not its hyperlinks): the text an edit can reach."""
    return "".join(run.text for run in paragraph.runs)


def anywhere_count(document: Any, find: str) -> int:
    """How many times ``find`` appears in any paragraph's text, wherever it sits in the body
    (hyperlinks and text boxes included): what the document holds, not what vesper can edit."""
    total = 0
    for paragraph in document.element.body.iter(f"{_W}p"):
        text = "".join(node.text or "" for node in paragraph.iter(f"{_W}t"))
        total += text.count(find)
    return total


def _plain(run: Any) -> bool:
    """True when rewriting the run's text cannot destroy anything but text."""
    for child in run._r:  # noqa: SLF001
        name = child.tag.split("}")[-1]
        if name not in _PLAIN_RUN_PARTS:
            return False
        if name == "br" and child.get(f"{_W}type") not in (None, "textWrapping"):
            return False  # a page or column break would be lost
    return True


def replace_in_paragraph(paragraph: Any, find: str, replace: str) -> int:
    """Replace every occurrence of ``find`` in the paragraph's runs; return how many.

    The replacement is written into the run the match starts in (so it keeps that run's
    formatting); the matched text is removed from any later run it reached into.
    """
    runs = paragraph.runs
    texts = [run.text for run in runs]
    full = "".join(texts)
    matches: list[tuple[int, int]] = []
    position = full.find(find)
    while position != -1:
        matches.append((position, position + len(find)))
        position = full.find(find, position + len(find))
    if not matches:
        return 0

    starts, offset = [], 0
    for text in texts:
        starts.append(offset)
        offset += len(text)

    def run_at(index: int) -> int:
        return max(i for i, start in enumerate(starts) if start <= index)

    for start, end in matches:
        for i in range(run_at(start), run_at(end - 1) + 1):
            if not _plain(runs[i]):
                raise PlanError(
                    f"{find!r} reaches into part of the document that holds a picture, a field or "
                    "a page break; edit that place in Word instead"
                )
    for start, end in reversed(matches):  # from the end, so earlier positions stay valid
        first, last = run_at(start), run_at(end - 1)
        head = texts[first][: start - starts[first]]
        tail = texts[last][end - starts[last] :]
        if first == last:
            runs[first].text = head + replace + tail
            texts[first] = runs[first].text
        else:
            runs[first].text = head + replace
            runs[last].text = tail
            for middle in range(first + 1, last):
                runs[middle].text = ""
            texts[first], texts[last] = runs[first].text, runs[last].text
            for middle in range(first + 1, last):
                texts[middle] = ""
    return len(matches)


def plan_append_text(document: str, text: str) -> FilePlan:
    """Add the text as new paragraphs at the end of an existing document."""
    path = _existing(document)
    body = str(text)
    if not body.strip():
        raise PlanError("there is no text to add; vesper does not add an empty paragraph")
    if len(body) > MAX_APPEND_CHARS:
        raise PlanError(
            f"the text is {len(body):,} characters; the most vesper adds is {MAX_APPEND_CHARS:,}"
        )
    lines = body.replace("\r\n", "\n").split("\n")
    doc = load_document(path)
    for line in lines:
        doc.add_paragraph(line)
    first = lines[0] if len(lines[0]) <= 40 else lines[0][:37] + "..."
    more = f" and {len(lines) - 1} more paragraph(s)" if len(lines) > 1 else ""
    plan = FilePlan()
    plan.edit_file(path, document_bytes(doc), note=f"add a paragraph at the end: {first!r}{more}")
    return plan


def plan_replace_text(document: str, find: str, replace: str) -> FilePlan:
    """Replace every occurrence of ``find`` in the body and its tables; say what stays."""
    path = _existing(document)
    if not find:
        raise PlanError("there is nothing to look for")
    if not replace:
        raise PlanError("there is nothing to replace it with; vesper does not delete text this way")
    if find == replace:
        raise PlanError("the text to find and its replacement are the same; nothing to change")
    if len(find) > MAX_FIND_CHARS or "\n" in find or "\n" in replace:
        raise PlanError("vesper replaces a single line of up to 500 characters at a time")
    doc = load_document(path)
    present = anywhere_count(doc, find)
    replaced = sum(replace_in_paragraph(p, find, replace) for p in body_paragraphs(doc))
    if replaced == 0:
        where = (
            f"{find!r} appears {present} time(s) in {path.name}, but only in places vesper does "
            "not edit (hyperlinks, text boxes, or split by a field)"
            if present
            else f"{find!r} is not in {path.name}"
        )
        raise PlanError(where)
    stays = present - replaced if find not in replace else 0
    note = f"replace {find!r} with {replace!r} in {replaced} place(s)"
    if stays > 0:
        note += f"; {stays} more sit in places vesper does not edit and stay as they are"
    plan = FilePlan()
    plan.edit_file(path, document_bytes(doc), note=note)
    return plan


def _existing(document: str) -> Path:
    path = Path(document)
    if not path.is_absolute():
        raise PlanError(f"{document} is not a full path; vesper never guesses where a file is")
    if not path.is_file():
        raise PlanError(f"{path} does not exist")
    return path


def _edited(plan: FilePlan, applied: list, skipped: list) -> dict[str, Any]:
    return {"edited": sum(1 for a in applied if a.change.operation == "edit")}


append_text = FileAction(plan_append_text, _edited)
replace_text = FileAction(plan_replace_text, _edited)
