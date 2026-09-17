"""doc.convert end to end: the real spec, the real executor, real engines.

Integration tests start LibreOffice and run pdf2docx and pandoc, so they are skipped
on a machine without them. The document checks and the error paths run everywhere.
"""

import importlib.util
import zipfile
from pathlib import Path

import pytest

from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools import documents
from vesper.core import services
from vesper.core.binaries import BinaryUnavailableError, resolve_binary
from vesper.core.executor import ExecutionStatus, Executor
from vesper.verify.checks import documents as document_checks
from vesper.verify.contract import CheckContext

FIXTURES = Path(__file__).parent / "fixtures"


def _office_installed() -> bool:
    try:
        resolve_binary("soffice")
        resolve_binary("office_python")
    except BinaryUnavailableError:
        return False
    return True


needs_office = pytest.mark.skipif(not _office_installed(), reason="LibreOffice not in tools/")
needs_pdf2docx = pytest.mark.skipif(
    importlib.util.find_spec("pdf2docx") is None, reason="pdf2docx not installed"
)


@pytest.fixture(scope="module")
def spec():
    return Registry.load().get("doc.convert")


@pytest.fixture
def executor(tmp_path):
    return Executor(runs_root=tmp_path / "runs")


def convert(executor, spec, name, target, **extra):
    return executor.execute(
        spec, {"source_path": str(FIXTURES / name), "target_format": target, **extra}
    )


# ------------------------------------------------------------------ engines, end to end
@needs_office
def test_word_to_pdf_through_the_listener_keeps_every_page(executor, spec):
    run = convert(executor, spec, "report.docx", "pdf")
    assert run.status is ExecutionStatus.SUCCEEDED, run.reason
    assert run.result["engine"] == "libreoffice-listener"
    assert Path(run.result["artifact"]).read_bytes().startswith(b"%PDF-")
    assert "page(s)" in run.verification.diagnosis() or run.verification.passed


@needs_office
@needs_pdf2docx
def test_pdf_to_word_keeps_the_table(executor, spec):
    # The reason pdf2docx exists in this project: LibreOffice turns this table into
    # positioned text boxes.
    import docx

    run = convert(executor, spec, "three_page.pdf", "docx")
    assert run.status is ExecutionStatus.SUCCEEDED, run.reason
    assert run.result["engine"] == "pdf2docx"
    document = docx.Document(run.result["artifact"])
    assert len(document.tables) >= 1
    cells = {cell.text.strip() for row in document.tables[0].rows for cell in row.cells}
    assert {"Region", "North", "South"} <= cells


@needs_office
def test_markdown_to_html_is_a_whole_document(executor, spec):
    # pandoc writes a fragment unless told otherwise; the verifier caught that.
    run = convert(executor, spec, "notes.md", "html")
    assert run.status is ExecutionStatus.SUCCEEDED, run.reason
    assert run.result["engine"] == "pandoc"
    assert "<html" in Path(run.result["artifact"]).read_text(encoding="utf-8").lower()


@needs_office
def test_a_spreadsheet_converts_to_xlsx(executor, spec):
    run = convert(executor, spec, "sheet.csv", "xlsx")
    assert run.status is ExecutionStatus.SUCCEEDED, run.reason
    with zipfile.ZipFile(run.result["artifact"]) as archive:
        assert "xl/workbook.xml" in archive.namelist()


@needs_office
def test_output_name_is_honoured_and_stays_in_the_run(executor, spec):
    run = convert(executor, spec, "report.docx", "pdf", output_name="final.pdf")
    assert run.succeeded, run.reason
    artifact = Path(run.result["artifact"])
    assert artifact.name == "final.pdf"
    assert artifact.is_relative_to(run.run_directory)


@needs_office
def test_without_the_listener_it_falls_back_to_a_cold_start(tmp_path, monkeypatch):
    # Called in process so the pipe name can point at nothing. ~4 s: a real LibreOffice start.
    monkeypatch.setattr(services, "OFFICE_PIPE", "vesper_no_such_listener")
    monkeypatch.chdir(tmp_path)
    result = documents.convert(str(FIXTURES / "report.docx"), "txt")
    assert result["engine"] == "libreoffice"
    assert "Quarterly report" in (tmp_path / "report.txt").read_text(encoding="utf-8-sig")


@needs_office
def test_a_cold_conversion_does_not_shut_down_the_listener(tmp_path, monkeypatch):
    # Found by measurement: on the listener's own profile, `soffice --convert-to` handed
    # the job to the listener and then told it to exit.
    services.ensure_office()
    assert services.office_running()
    monkeypatch.chdir(tmp_path)
    documents._cold_convert(
        FIXTURES / "report.docx", "txt", "Text (encoded)", tmp_path / "report.txt"
    )
    assert (tmp_path / "report.txt").is_file()
    assert services.office_running(), "a cold conversion shut the shared listener down"


# ------------------------------------------------------------------ refusals with reasons
@pytest.mark.parametrize(
    ("name", "target", "message"),
    [
        ("three_page.pdf", "xlsx", "a PDF can be converted to docx, not xlsx"),
        ("notes.md", "pdf", "Markdown converts to docx, html, odt, not pdf"),
        ("report.docx", "docx", "already a .docx file"),
        ("sheet.csv", "docx", "a .csv file converts to ods, pdf, xlsx, not docx"),
    ],
)
def test_an_impossible_conversion_says_what_is_possible(
    tmp_path, monkeypatch, name, target, message
):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(PreconditionError, match=message):
        documents.convert(str(FIXTURES / name), target)


def test_an_unknown_source_format_is_named(tmp_path, monkeypatch):
    odd = tmp_path / "drawing.xyz"
    odd.write_text("x", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(PreconditionError, match=r"\.xyz files are not supported"):
        documents.convert(str(odd), "pdf")


@pytest.mark.parametrize(
    ("output_name", "message"),
    [("../escape.pdf", "plain file name"), ("report.docx", "must end in .pdf")],
)
def test_the_output_name_must_be_a_plain_name_with_the_right_extension(output_name, message):
    with pytest.raises(PreconditionError, match=message):
        documents.convert(str(FIXTURES / "report.docx"), "pdf", output_name)


def test_an_unsupported_target_is_refused_before_anything_runs(executor, spec):
    run = convert(executor, spec, "report.docx", "mp3")
    assert run.status is ExecutionStatus.INVALID_PARAMS
    assert "target_format must be one of pdf, docx" in run.reason


# ------------------------------------------------------------------ the document checks
def check(name, path, spec):
    function = getattr(document_checks, name)
    return function({"artifact": str(path)}, {}, CheckContext(spec=spec))


@pytest.mark.parametrize(
    ("file_name", "content", "message"),
    [
        ("fake.pdf", b"<html>an error page</html>", "does not start like a PDF"),
        ("fake.rtf", b"plain text", "does not start like RTF"),
        ("fragment.html", b"<h1>no document</h1>", "contains no HTML document"),
        ("binary.txt", b"abc\x00def", "binary data, not text"),
        ("thing.xyz", b"whatever", "no format signature is known"),
        ("notzip.docx", b"not a zip", "not a ZIP container"),
    ],
)
def test_contents_that_do_not_match_the_extension_fail(tmp_path, spec, file_name, content, message):
    path = tmp_path / file_name
    path.write_bytes(content)
    result = check("output_format_matches_extension", path, spec)
    assert not result.passed and message in result.reason
    assert not result.repairable


def test_a_zip_with_the_wrong_insides_is_not_a_docx(tmp_path, spec):
    path = tmp_path / "sheet_in_disguise.docx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("xl/workbook.xml", "<workbook/>")
    result = check("output_format_matches_extension", path, spec)
    assert not result.passed and "word/document.xml is missing" in result.reason


def test_an_opendocument_file_is_recognised_by_its_mimetype(tmp_path, spec):
    path = tmp_path / "text.odt"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/vnd.oasis.opendocument.spreadsheet")
    result = check("output_format_matches_extension", path, spec)
    assert not result.passed and "mimetype" in result.reason


def test_real_fixtures_pass_both_checks(spec):
    for name in ("report.docx", "three_page.pdf", "notes.md", "sheet.csv"):
        path = FIXTURES / name
        assert check("output_format_matches_extension", path, spec).passed, name
        assert check("document_opens", path, spec).passed, name


def test_a_pdf_that_does_not_open_is_repairable(tmp_path, spec):
    path = tmp_path / "broken.pdf"
    path.write_bytes(b"%PDF-1.7 and then nothing useful")
    result = check("document_opens", path, spec)
    assert not result.passed and result.repairable


def test_a_docx_with_no_content_does_not_count_as_opened(tmp_path, spec):
    import docx

    path = tmp_path / "empty.docx"
    document = docx.Document()
    body = document.element.body
    for child in list(body):
        if child.tag.endswith("}p"):
            body.remove(child)
    document.save(path)
    result = check("document_opens", path, spec)
    assert not result.passed and "no paragraphs or tables" in result.reason
