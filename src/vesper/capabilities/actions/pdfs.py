"""``pdf.index_and_rename`` — catalogue a PDF and give it its title as its name (Phase 4 exit).

The plan's Phase 4 exit: "a new PDF in Downloads gets indexed and renamed without you doing
anything" (sections 7 and 36; the action of the ``downloads.new_pdf`` trigger).

**What "indexed" means before Phase 5** (decided 2026-09-27, recorded in the Phase 4 handover):
the personal corpus index (chunks, embeddings, FTS, retrieval) is Phase 5 and is not built
early. Here a PDF is **catalogued**: its title and where the title came from, its page count,
how much text its text layer holds, and its content hash, all recorded in the request's trace
row (``plan_json.catalogue`` from the read-only plan, and the result). That is what Phase 5's
indexer will read to find every PDF that arrived, and the hash lets it recognise a file after a
rename. Nothing is copied or embedded now.

**Renamed** by rules, never a model (technology table: a title in a PDF is metadata or layout,
not judgment):

1. the PDF's own metadata title, unless it is empty, a file name, "untitled" or a word
   processor's placeholder ("Microsoft Word - x.docx");
2. otherwise the largest text on page 1, when it is clearly larger than the body text (a
   heading, not a paragraph), a few words long, and not a page header;
3. otherwise no rename: a scanned PDF (no text layer) or a PDF with no clear title keeps its
   name, and the catalogue still records what was read.

The new name is the title made safe for Windows (no ``<>:"/\\|?*``, no control characters, no
reserved device names, at most ``MAX_STEM`` characters), with ``.pdf``. **Never an overwrite**:
a name already taken gets `` (2)`` ... `` (9)``; ten taken names is a refusal. A name that is
already the title is nothing to do. The rename is a journalled move (``FilePlan.rename``), so
`vesper undo` puts the old name back.

Planning reads the PDF and changes nothing, so a NOTIFY_ONLY trigger's dry run can say exactly
what the new name would be.
"""

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vesper.capabilities.actions.filesystem import FileAction, FilePlan, PlanError

MAX_STEM = 80  # Windows' 260-character path limit: a Downloads path plus a long title
MAX_TEXT_PAGES = 20  # how many pages are read to measure the text layer
TITLE_RATIO = 1.25  # page 1's largest text must be this much bigger than its body text
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_RESERVED = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{n}" for n in range(1, 10)}
    | {f"lpt{n}" for n in range(1, 10)}
)
_PLACEHOLDER = re.compile(
    r"^(?:untitled|document\d*|microsoft (?:word|powerpoint|excel)\b|slide \d+|page \d+)",
    re.IGNORECASE,
)
_FILE_NAME = re.compile(r"\.(?:pdf|docx?|pptx?|xlsx?|tex|dvi|ps|txt|md|odt|rtf)$", re.IGNORECASE)
_PAGE_HEADER = re.compile(r"^(?:page\s+)?\d+(?:\s+of\s+\d+)?$", re.IGNORECASE)


@dataclass(slots=True)
class DocumentPlan(FilePlan):
    """A file plan that also carries what planning read about the document."""

    catalogue: dict[str, Any] = field(default_factory=dict)

    def as_trace_detail(self) -> dict[str, Any]:
        return FilePlan.as_trace_detail(self) | {"catalogue": dict(self.catalogue)}


def plan_index_and_rename(source_path: str) -> DocumentPlan:
    """Catalogue ``source_path`` and plan its rename to its title. Changes nothing."""
    path = Path(source_path)
    if path.suffix.lower() != ".pdf":
        raise PlanError(f"{path.name} is not a PDF")
    if not path.is_file():
        raise PlanError(f"{path} is not a file that exists")
    catalogue = read_catalogue(path)
    plan = DocumentPlan(catalogue=catalogue)
    stem = safe_stem(catalogue.get("title") or "")
    if not stem:
        catalogue["renamed"] = False
        catalogue["why_not"] = (
            "no text layer and no title in its metadata"
            if not catalogue.get("text_layer")
            else "no clear title in its metadata or on its first page"
        )
        return plan
    if stem.lower() == path.stem.lower():
        catalogue["renamed"] = False
        catalogue["why_not"] = "its name is already its title"
        return plan
    name = _free_name(path, stem)
    plan.rename(path, name)
    catalogue["renamed"] = True
    catalogue["new_name"] = name
    return plan


def read_catalogue(path: Path) -> dict[str, Any]:
    """What the PDF says about itself: title and its source, pages, text layer, hash."""
    import pymupdf

    data = path.read_bytes()
    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except Exception as error:  # pymupdf raises its own types for damaged files
        raise PlanError(f"{path.name} cannot be read as a PDF ({error})") from None
    try:
        if document.needs_pass:
            raise PlanError(f"{path.name} is password-protected; vesper does not open it")
        characters = sum(
            len(document[number].get_text("text").strip())
            for number in range(min(document.page_count, MAX_TEXT_PAGES))
        )
        title, source = _title(document)
        return {
            "title": title,
            "title_source": source,
            "pages": document.page_count,
            "characters": characters,
            "characters_pages": min(document.page_count, MAX_TEXT_PAGES),
            "text_layer": characters > 0,
            "sha256": hashlib.sha256(data).hexdigest(),
            "bytes": len(data),
        }
    finally:
        document.close()


def safe_stem(title: str) -> str:
    """A title as a Windows file name without its extension; "" when nothing usable is left."""
    cleaned = _BAD_CHARS.sub(" ", title)
    cleaned = " ".join(cleaned.split())[:MAX_STEM].strip(" .")
    if len(re.findall(r"[^\W\d_]", cleaned)) < 3:  # fewer than three letters: not a title
        return ""
    if cleaned.lower() in _RESERVED or cleaned.lower().split(".")[0] in _RESERVED:
        return ""
    return cleaned


def _title(document: Any) -> tuple[str | None, str | None]:
    stated = " ".join(((document.metadata or {}).get("title") or "").split())
    if _usable(stated):
        return stated, "metadata"
    laid_out = _largest_on_first_page(document)
    if _usable(laid_out):
        return laid_out, "layout"
    return None, None


def _usable(title: str | None) -> bool:
    if not title or not 4 <= len(title) <= 200:
        return False
    if _PLACEHOLDER.match(title) or _FILE_NAME.search(title) or _PAGE_HEADER.match(title):
        return False
    return len(re.findall(r"[^\W\d_]", title)) >= 3


def _largest_on_first_page(document: Any) -> str | None:
    """Page 1's largest text, if it stands out from the body: at most three lines of it."""
    if document.page_count == 0:
        return None
    lines: list[tuple[float, str]] = []
    for block in document[0].get_text("dict")["blocks"]:
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            if abs(line.get("dir", (1.0, 0.0))[0] - 1.0) > 0.01:
                continue  # rotated text: a side stamp, not a title
            spans = [span for span in line["spans"] if span["text"].strip()]
            if spans:
                size = max(span["size"] for span in spans)
                lines.append((round(size, 1), " ".join("".join(s["text"] for s in spans).split())))
    if not lines:
        return None
    weights: dict[float, int] = {}
    for size, text in lines:
        weights[size] = weights.get(size, 0) + len(text)
    body = max(weights, key=weights.get)  # the size most of the text is set in
    largest = max(size for size, _ in lines)
    if largest < body * TITLE_RATIO:
        return None
    title = [text for size, text in lines if size == largest][:3]
    return " ".join(" ".join(title).split())


def _free_name(path: Path, stem: str) -> str:
    for number in range(1, 10):
        name = f"{stem}.pdf" if number == 1 else f"{stem} ({number}).pdf"
        if not path.with_name(name).exists():
            return name
    raise PlanError(f"{stem}.pdf and nine numbered versions are all taken; nothing was renamed")


def _summary(plan: FilePlan, applied: list, skipped: list) -> dict[str, Any]:
    renamed = [a.change for a in applied if a.change.operation == "move"]
    return {
        "catalogue": dict(getattr(plan, "catalogue", {})),
        "renamed_to": str(renamed[0].target) if renamed else None,
    }


index_and_rename = FileAction(plan_index_and_rename, _summary)
