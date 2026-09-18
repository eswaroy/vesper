"""Document conversion: ``doc.convert``.

One capability, several engines, chosen by measurement (Week 0 spike and
2026-09-17), never by preference:

- **PDF → DOCX: pdf2docx.** LibreOffice imports PDFs as positioned text boxes and
  loses tables.
- **Markdown → DOCX, HTML, ODT: pandoc** (inside ``.venv``), 69 ms, tables preserved.
- **Office formats to each other, and to PDF: the LibreOffice listener**, ~340 ms
  warm against ~3,900 ms for starting ``soffice`` on every call.

The listener is started by the executor's ``service_available: office`` precondition
before this handler runs (see ``core/services.py``). If it has gone away since, the
conversion falls back to a cold ``soffice --convert-to`` rather than failing, and the
result says which engine ran.

Outputs are written into the working directory, which the executor sets to this
attempt's run directory.
"""

import shutil
import subprocess
from pathlib import Path

from vesper.capabilities.errors import CapabilityError, PreconditionError

# LibreOffice families: what each source family can become, and the export filter.
_WRITER = {"doc", "docx", "odt", "rtf", "txt", "html", "htm"}
_CALC = {"xls", "xlsx", "ods", "csv"}
_IMPRESS = {"ppt", "pptx", "odp"}
_FILTERS = {
    "writer": {
        "pdf": "writer_pdf_Export",
        "docx": "MS Word 2007 XML",
        "odt": "writer8",
        "rtf": "Rich Text Format",
        "txt": "Text (encoded)",
        "html": "HTML (StarWriter)",
    },
    "calc": {
        "pdf": "calc_pdf_Export",
        "xlsx": "Calc MS Excel 2007 XML",
        "ods": "calc8",
        "csv": "Text - txt - csv (StarCalc)",
    },
    "impress": {
        "pdf": "impress_pdf_Export",
        "pptx": "Impress MS PowerPoint 2007 XML",
        "odp": "impress8",
    },
}
# Export options: plain UTF-8 text; CSV as comma, double quote, UTF-8, first sheet.
_OPTIONS = {"txt": "UTF8", "csv": "44,34,76,1"}
_PANDOC_TARGETS = {"docx", "html", "odt"}
_MARKDOWN = {"md", "markdown"}

SUPPORTED_TARGETS = (
    "pdf",
    "docx",
    "odt",
    "rtf",
    "txt",
    "html",
    "xlsx",
    "ods",
    "csv",
    "pptx",
    "odp",
)


def convert(source_path: str, target_format: str, output_name: str | None = None) -> dict:
    source = Path(source_path)
    source_format = source.suffix.lower().lstrip(".")
    target = target_format.lower()
    name = output_name or f"{source.stem}.{target}"
    _check_output_name(name, target)

    if source_format == target or (source_format == "htm" and target == "html"):
        raise PreconditionError(f"{source.name} is already a .{target} file")

    output = Path(name)
    if source_format == "pdf":
        engine = _pdf(source, target, output)
    elif source_format in _MARKDOWN:
        engine = _markdown(source, target, output)
    else:
        engine = _office(source, source_format, target, output)
    return {"artifact": name, "engine": engine, "target_format": target}


def targets_for(source_format: str) -> tuple[str, ...]:
    """What a source format can be converted to. Used in error messages and specs."""
    source_format = source_format.lower()
    if source_format == "pdf":
        return ("docx",)
    if source_format in _MARKDOWN:
        return tuple(sorted(_PANDOC_TARGETS))
    family = _family(source_format)
    if family is None:
        return ()
    return tuple(sorted(t for t in _FILTERS[family] if t != source_format))


# ---------------------------------------------------------------------- engines
def _pdf(source: Path, target: str, output: Path) -> str:
    if target != "docx":
        raise PreconditionError(
            f"a PDF can be converted to docx, not {target}; to get its text, use pdf.extract_text"
        )
    from pdf2docx import Converter  # heavy: pulls PyMuPDF

    converter = Converter(str(source))
    try:
        converter.convert(str(output))
    except Exception as error:  # noqa: BLE001  pdf2docx raises bare exceptions on bad input
        raise CapabilityError(f"pdf2docx could not convert {source.name}: {error}") from None
    finally:
        converter.close()
    return "pdf2docx"


def _markdown(source: Path, target: str, output: Path) -> str:
    if target not in _PANDOC_TARGETS:
        raise PreconditionError(
            f"Markdown converts to {', '.join(sorted(_PANDOC_TARGETS))}, not {target}"
        )
    import pypandoc  # pandoc itself ships inside .venv

    # Without --standalone pandoc writes an HTML *fragment* (no <html> document), which
    # output_format_matches_extension rightly rejected the first time this ran.
    extra = ["--standalone", f"--metadata=title:{source.stem}"] if target == "html" else []
    try:
        pypandoc.convert_file(
            str(source), target, format="markdown", outputfile=str(output), extra_args=extra
        )
    except (RuntimeError, OSError) as error:
        raise CapabilityError(f"pandoc could not convert {source.name}: {error}") from None
    return "pandoc"


def _office(source: Path, source_format: str, target: str, output: Path) -> str:
    family = _family(source_format)
    if family is None:
        raise PreconditionError(
            f".{source_format} files are not supported; doc.convert reads pdf, md, "
            f"{', '.join(sorted(_WRITER | _CALC | _IMPRESS))}"
        )
    filter_name = _FILTERS[family].get(target)
    if filter_name is None:
        raise PreconditionError(
            f"a .{source_format} file converts to {', '.join(targets_for(source_format))}, "
            f"not {target}"
        )

    from vesper.core.services import OFFICE_PIPE, office_client

    result = office_client(
        "convert",
        OFFICE_PIPE,
        str(source),
        str(output.resolve()),
        filter_name,
        _OPTIONS.get(target, ""),
        timeout_s=110,
    )
    if result.returncode == 0:
        return "libreoffice-listener"
    if result.returncode != 2:  # 2 = no listener; anything else is a real failure
        raise CapabilityError(
            f"LibreOffice could not convert {source.name}: {result.stderr.strip()}"
        )
    _cold_convert(source, target, filter_name, output)
    return "libreoffice"


def _cold_convert(source: Path, target: str, filter_name: str, output: Path) -> None:
    """Start LibreOffice just for this file. ~3.9 s, used only when the listener is gone."""
    from vesper.core.binaries import resolve_binary
    from vesper.core.services import office_profile_url

    out_dir = output.resolve().parent / "_cold"
    out_dir.mkdir(exist_ok=True)
    filter_spec = f"{target}:{filter_name}"
    if target in _OPTIONS:
        filter_spec += f":{_OPTIONS[target]}"
    completed = subprocess.run(  # noqa: S603  absolute path from KNOWN_BINARIES, argument list
        [
            str(resolve_binary("soffice")),
            # Never the listener's profile: that would shut the listener down.
            f"-env:UserInstallation={office_profile_url(cold=True)}",
            "--headless",
            "--norestore",
            "--convert-to",
            filter_spec,
            "--outdir",
            str(out_dir),
            str(source),
        ],
        capture_output=True,
        text=True,
        timeout=110,
        check=False,
        stdin=subprocess.DEVNULL,
    )
    produced = out_dir / f"{source.stem}.{target}"
    if completed.returncode != 0 or not produced.is_file():
        detail = completed.stderr.strip() or "no output"
        raise CapabilityError(f"LibreOffice could not convert {source.name}: {detail}")
    shutil.move(str(produced), str(output.resolve()))


# ---------------------------------------------------------------------- helpers
def _family(source_format: str) -> str | None:
    if source_format in _WRITER:
        return "writer"
    if source_format in _CALC:
        return "calc"
    if source_format in _IMPRESS:
        return "impress"
    return None


def _check_output_name(name: str, target: str) -> None:
    candidate = Path(name)
    if candidate.name != name:
        raise PreconditionError(f"output_name must be a plain file name, not {name!r}")
    if candidate.suffix.lower() != f".{target}":
        raise PreconditionError(f"output_name {name!r} must end in .{target}")
