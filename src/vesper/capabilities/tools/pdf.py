"""PDF reading: ``pdf.extract_text``.

Text and **form fields** — the certificate and form PDFs in the owner's recent work
carry their data in fields, which a plain text dump misses — with the page each
field sits on.

A PDF with no text layer at all is a scan. Nothing here can read it until OCR lands
(RapidOCR, Phase 4), so it is refused as a precondition with that reason, rather than
"succeeding" with an empty file. A PDF with *some* scanned pages succeeds and names
them, so a caller never mistakes a partial text for the whole document.

Pages are separated by a form feed (``\\f``) in the text file, the convention other
PDF-to-text tools use.
"""

from pathlib import Path

from vesper.capabilities.errors import CapabilityError, PreconditionError

PAGE_SEPARATOR = "\f"


def extract_text(source_path: str, include_fields: bool = True) -> dict:
    import pymupdf

    source = Path(source_path)
    try:
        document = pymupdf.open(source)
    except Exception as error:  # noqa: BLE001  PyMuPDF raises its own bare types on bad files
        raise PreconditionError(f"{source.name} is not a readable PDF: {error}") from None

    with document:
        if document.needs_pass:
            raise PreconditionError(f"{source.name} is password-protected")
        if document.page_count == 0:
            raise PreconditionError(f"{source.name} has no pages")

        pages: list[str] = []
        scanned: list[int] = []
        fields: list[dict] = []
        for number, page in enumerate(document, start=1):
            text = page.get_text("text")
            pages.append(text)
            if not text.strip():
                scanned.append(number)
            if include_fields:
                for widget in page.widgets() or ():
                    fields.append(
                        {
                            "name": widget.field_name or "",
                            "value": "" if widget.field_value is None else str(widget.field_value),
                            "page": number,
                            "type": widget.field_type_string or "",
                        }
                    )
        page_count = document.page_count

    if len(scanned) == page_count and not fields:
        raise PreconditionError(
            f"{source.name} has no text layer on any page; it looks scanned, and reading "
            "scans needs OCR, which arrives in Phase 4"
        )

    text = PAGE_SEPARATOR.join(pages)
    output = Path(f"{source.stem}.txt")
    try:
        output.write_text(text, encoding="utf-8")
    except OSError as error:
        raise CapabilityError(f"could not write the extracted text: {error}") from None

    return {
        "artifact": output.name,
        "page_count": page_count,
        "characters": len(text),
        "scanned_pages": scanned,
        "form_fields": fields,
    }
