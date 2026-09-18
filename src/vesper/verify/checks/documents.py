"""Checks over document outputs: is the file the format it claims, and does it open?

A converter can exit 0 and write a file with the right name and the wrong contents —
an HTML error page saved as ``report.pdf``, a half-written ZIP saved as ``.docx``.
``file_exists`` and ``output_non_empty`` both pass on those. These checks read the
bytes.

Office Open XML (docx, xlsx, pptx) and OpenDocument (odt, ods, odp) are ZIP files;
each is recognised by what is inside, not by the ZIP header alone, so a ``.docx``
that is really a spreadsheet fails.
"""

import zipfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check

_OOXML_PART = {
    "docx": "word/document.xml",
    "xlsx": "xl/workbook.xml",
    "pptx": "ppt/presentation.xml",
}
_ODF_MIMETYPE = {
    "odt": "application/vnd.oasis.opendocument.text",
    "ods": "application/vnd.oasis.opendocument.spreadsheet",
    "odp": "application/vnd.oasis.opendocument.presentation",
}
_TEXT_FORMATS = {"txt", "csv", "md", "markdown", "patch", "diff", "json"}
_SNIFF_BYTES = 8192


@check("output_format_matches_extension")
def output_format_matches_extension(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """Every file output's contents match its extension."""
    outputs = [path for path in context.file_outputs(result) if path.is_file()]
    if not outputs:
        return CheckResult.failed("no output files to inspect", repairable=False)
    for path in outputs:
        problem = _format_problem(path)
        if problem:
            return CheckResult.failed(problem, repairable=False)
    formats = ", ".join(sorted({path.suffix.lower().lstrip(".") for path in outputs}))
    return CheckResult.ok(f"{len(outputs)} output(s) match their format ({formats})")


@check("document_opens")
def document_opens(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """Every document output opens with a real reader and has content."""
    outputs = [path for path in context.file_outputs(result) if path.is_file()]
    if not outputs:
        return CheckResult.failed("no output files to open", repairable=False)
    details = []
    for path in outputs:
        detail = _open(path)
        if detail.startswith("!"):
            # A converter that writes an unreadable file may do better on a second try.
            return CheckResult.failed(f"{path.name} {detail[1:]}", repairable=True)
        details.append(f"{path.name}: {detail}")
    return CheckResult.ok("; ".join(details))


def _format_problem(path: Path) -> str | None:
    extension = path.suffix.lower().lstrip(".")
    head = path.read_bytes()[:_SNIFF_BYTES]
    if extension == "pdf":
        return None if head.startswith(b"%PDF-") else f"{path.name} does not start like a PDF"
    if extension == "rtf":
        return None if head.startswith(b"{\\rtf") else f"{path.name} does not start like RTF"
    if extension in _OOXML_PART or extension in _ODF_MIMETYPE:
        return _zip_problem(path, extension)
    if extension in {"html", "htm"}:
        lowered = head.lower()
        ok = b"<html" in lowered or b"<!doctype html" in lowered
        return None if ok else f"{path.name} contains no HTML document"
    if extension in _TEXT_FORMATS:
        if b"\x00" in head:
            return f"{path.name} contains binary data, not text"
        try:
            head.decode("utf-8")
        except UnicodeDecodeError as error:
            # A multi-byte character may be cut at the sniff boundary; only earlier bytes count.
            if error.start < len(head) - 4:
                return f"{path.name} is not valid UTF-8 text"
        return None
    return f"{path.name}: no format signature is known for .{extension}; add one to this check"


def _zip_problem(path: Path, extension: str) -> str | None:
    if not zipfile.is_zipfile(path):
        return f"{path.name} is not a valid .{extension} (not a ZIP container)"
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        if extension in _OOXML_PART:
            part = _OOXML_PART[extension]
            if part in names:
                return None
            return f"{path.name} is a ZIP but not a .{extension}: {part} is missing"
        mimetype = (
            archive.read("mimetype").decode("ascii", "replace") if "mimetype" in names else ""
        )
        if mimetype.strip() != _ODF_MIMETYPE[extension]:
            return f"{path.name} is a ZIP but not a .{extension} (mimetype {mimetype!r})"
    return None


def _open(path: Path) -> str:
    """A short description of what opened, or "!<reason>" when it did not."""
    extension = path.suffix.lower().lstrip(".")
    try:
        if extension == "pdf":
            import pymupdf

            with pymupdf.open(path) as document:
                if document.page_count == 0:
                    return "!has no pages"
                return f"{document.page_count} page(s)"
        if extension == "docx":
            import docx

            document = docx.Document(str(path))
            blocks = len(document.paragraphs) + len(document.tables)
            if blocks == 0:
                return "!opens but has no paragraphs or tables"
            return f"{len(document.paragraphs)} paragraph(s), {len(document.tables)} table(s)"
        if extension in _OOXML_PART or extension in _ODF_MIMETYPE:
            with zipfile.ZipFile(path) as archive:
                broken = archive.testzip()
            return f"!has a corrupt part {broken}" if broken else "container intact"
        if extension in _TEXT_FORMATS or extension in {"html", "htm", "rtf"}:
            text = path.read_text(encoding="utf-8", errors="replace")
            return f"{len(text)} character(s)" if text.strip() else "!is empty text"
    except Exception as error:  # noqa: BLE001  any reader failure means "does not open"
        return f"!does not open: {type(error).__name__}: {error}"
    return "!has no reader in document_opens; add one"
