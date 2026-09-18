"""pdf.extract_text: text, form fields with their pages, and honest refusals."""

from pathlib import Path

import pymupdf
import pytest

from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools import pdf
from vesper.core.executor import ExecutionStatus, Executor
from vesper.verify.checks.extraction import extraction_matches_its_summary
from vesper.verify.contract import CheckContext

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def spec():
    return Registry.load().get("pdf.extract_text")


@pytest.fixture
def executor(tmp_path):
    return Executor(runs_root=tmp_path / "runs")


def test_text_and_form_fields_are_extracted_with_their_pages(executor, spec):
    run = executor.execute(spec, {"source_path": str(FIXTURES / "three_page.pdf")})
    assert run.status is ExecutionStatus.SUCCEEDED, run.reason
    assert run.result["page_count"] == 3
    assert run.result["scanned_pages"] == []
    assert run.result["form_fields"] == [
        {"name": "registration_number", "value": "N12345", "page": 2, "type": "Text"}
    ]
    text = Path(run.result["artifact"]).read_text(encoding="utf-8")
    assert text.count("\f") == 2  # three pages, two separators
    assert "Page 3 of the sample report" in text.split("\f")[2]


def test_fields_can_be_left_out(executor, spec):
    run = executor.execute(
        spec, {"source_path": str(FIXTURES / "three_page.pdf"), "include_fields": False}
    )
    assert run.succeeded and run.result["form_fields"] == []


def test_a_scan_is_refused_with_the_reason_and_when_it_will_work(executor, spec):
    run = executor.execute(spec, {"source_path": str(FIXTURES / "scanned.pdf")})
    assert run.status is ExecutionStatus.PRECONDITION_FAILED
    assert "looks scanned" in run.reason and "Phase 4" in run.reason
    assert len(run.attempts) == 1  # never retried: another try cannot read a scan


def test_a_partly_scanned_pdf_succeeds_and_names_the_scanned_pages(tmp_path, monkeypatch):
    path = tmp_path / "mixed.pdf"
    document = pymupdf.open()
    document.new_page().insert_text((72, 72), "A page with text")
    document.new_page().draw_rect(pymupdf.Rect(72, 72, 300, 300), color=(0, 0, 0))
    document.save(path)
    document.close()

    monkeypatch.chdir(tmp_path)
    result = pdf.extract_text(str(path))
    assert result["scanned_pages"] == [2]
    assert result["page_count"] == 2


def test_a_password_protected_pdf_is_refused(tmp_path):
    path = tmp_path / "locked.pdf"
    document = pymupdf.open()
    document.new_page().insert_text((72, 72), "secret")
    document.save(
        path, encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner-x", user_pw="user-x"
    )
    document.close()
    with pytest.raises(PreconditionError, match="password-protected"):
        pdf.extract_text(str(path))


def test_a_file_that_is_not_a_pdf_is_refused(tmp_path):
    path = tmp_path / "fake.pdf"
    path.write_text("not a pdf at all", encoding="utf-8")
    with pytest.raises(PreconditionError, match="not a readable PDF"):
        pdf.extract_text(str(path))


# ------------------------------------------------------------------ the summary check
def run_check(spec, tmp_path, text, **summary):
    path = tmp_path / "out.txt"
    path.write_text(text, encoding="utf-8")
    result = {"artifact": str(path), "page_count": 2, "characters": len(text),
              "scanned_pages": [], "form_fields": []} | summary  # fmt: skip
    return extraction_matches_its_summary(result, {}, CheckContext(spec=spec))


def test_a_consistent_summary_passes(spec, tmp_path):
    assert run_check(spec, tmp_path, "one\ftwo").passed


@pytest.mark.parametrize(
    ("text", "summary", "message"),
    [
        ("one\ftwo", {"characters": 99}, "reports 99 characters, the file has 7"),
        ("one\ftwo", {"page_count": 3}, "reports 3 page(s), the file separates 2"),
        ("one\f  ", {"scanned_pages": []}, "the blank pages are [2]"),
        ("one\ftwo", {"form_fields": [{"name": "x", "page": 5}]}, "'x' is on page 5, out of range"),
    ],
)
def test_a_summary_that_disagrees_with_the_file_fails(spec, tmp_path, text, summary, message):
    result = run_check(spec, tmp_path, text, **summary)
    assert not result.passed and message in result.reason
    assert not result.repairable
