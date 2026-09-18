"""Writing documents from text: ``docx.create_from_markdown``.

Distinct from ``doc.convert``, which needs a *file* on disk. Most of the requests
this answers end "...and give it to me as a Word document", where the markdown was
just written in the conversation and never became a file. Making the caller save a
scratch ``.md`` first is a step that exists only to satisfy a signature.

pandoc (inside ``.venv``) does the rendering: measured at 69 ms in the Week 0 spike,
and it keeps tables, headings and lists, which a hand-rolled python-docx writer
would have to reimplement badly.
"""

from pathlib import Path

from vesper.capabilities.errors import CapabilityError, PreconditionError


def create_from_markdown(markdown: str, file_name: str = "document.docx") -> dict:
    if not markdown.strip():
        raise PreconditionError("there is no markdown to put in the document")
    _check_file_name(file_name)

    import pypandoc  # pandoc itself ships inside .venv

    output = Path(file_name)
    try:
        pypandoc.convert_text(
            markdown, "docx", format="markdown", outputfile=str(output), extra_args=["--standalone"]
        )
    except (RuntimeError, OSError) as error:
        raise CapabilityError(f"pandoc could not write {file_name}: {error}") from None

    return {
        "artifact": output.name,
        "words": len(markdown.split()),
        "headings": len(source_headings(markdown)),
    }


def source_headings(markdown: str) -> list[str]:
    """The ATX headings of a markdown source, in order, ignoring fenced code blocks.

    Shared with the verifier: both sides must read the source the same way, or a
    correct document fails its own check.
    """
    headings: list[str] = []
    fence = ""
    for line in markdown.splitlines():
        stripped = line.strip()
        if fence:
            if stripped.startswith(fence):
                fence = ""
            continue
        if stripped.startswith(("```", "~~~")):
            fence = stripped[:3]
            continue
        if stripped.startswith("#"):
            hashes = len(stripped) - len(stripped.lstrip("#"))
            text = stripped[hashes:].strip().rstrip("#").strip()
            if 1 <= hashes <= 6 and text:
                headings.append(text)
    return headings


def _check_file_name(file_name: str) -> None:
    candidate = Path(file_name)
    if candidate.name != file_name:
        raise PreconditionError(f"file_name must be a plain file name, not {file_name!r}")
    if candidate.suffix.lower() != ".docx":
        raise PreconditionError(f"file_name {file_name!r} must end in .docx")
