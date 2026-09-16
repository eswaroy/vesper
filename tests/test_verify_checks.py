"""The deterministic check library, against real files on disk.

Each check exists because a specific silent failure is possible without it:
a converter that exits 0 and writes nothing, one that leaves last week's output
in place, one that degrades into a copy, a handler that drifts from its spec.
"""

import os
import time

import pytest

from capability_fixtures import tool
from vesper.capabilities.spec import CapabilitySpec
from vesper.verify import verify
from vesper.verify.checks import files as file_checks
from vesper.verify.checks import schema as schema_checks
from vesper.verify.contract import CheckContext


def spec(**overrides) -> CapabilitySpec:
    return CapabilitySpec.from_mapping(tool(**overrides), source="test.yaml")


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "in.pdf"
    path.write_bytes(b"%PDF-1.7 three pages of content")
    # Backdate it so a freshly written output is unambiguously newer.
    old = time.time() - 60
    os.utime(path, (old, old))
    return path


def run(name, result, params, spec_=None):
    return file_checks.__dict__.get(name, schema_checks.__dict__.get(name))(
        result, params, CheckContext(spec=spec_ or spec())
    )


# ------------------------------------------------------------------ file_exists
def test_file_exists_passes_when_the_declared_output_is_there(tmp_path, source):
    out = tmp_path / "out.docx"
    out.write_bytes(b"PK\x03\x04 docx")
    result = run("file_exists", {"artifact": str(out)}, {"source_path": str(source)})
    assert result.passed


def test_file_exists_fails_when_the_handler_reported_a_path_it_never_wrote(tmp_path):
    result = run("file_exists", {"artifact": str(tmp_path / "ghost.docx")}, {})
    assert not result.passed
    assert result.repairable  # a rerun might actually write it
    assert "no such file exists" in result.reason


def test_file_exists_fails_when_the_handler_returned_no_path_at_all():
    result = run("file_exists", {"page_count": 3}, {})
    assert not result.passed
    assert not result.repairable
    assert "returned no path for artifact" in result.reason


def test_file_exists_refuses_to_be_vacuous_when_the_schema_declares_no_files():
    # The dangerous version of this check is the one that passes because it found
    # nothing to look at.
    no_files = spec(output_schema={"type": "object", "properties": {"count": {"type": "integer"}}})
    result = run("file_exists", {"count": 1}, {}, no_files)
    assert not result.passed
    assert "declares no 'type: file' field" in result.reason


def test_file_outputs_are_found_by_schema_type_not_by_field_name(tmp_path):
    renamed = spec(output_schema={"type": "object", "properties": {"written_to": {"type": "file"}}})
    out = tmp_path / "out.docx"
    out.write_bytes(b"x")
    assert run("file_exists", {"written_to": str(out)}, {}, renamed).passed


# ------------------------------------------------------------------ output_non_empty
def test_output_non_empty_catches_the_zero_byte_conversion(tmp_path):
    # soffice exits 0 and writes an empty file. Every other check passes.
    out = tmp_path / "out.docx"
    out.touch()
    result = run("output_non_empty", {"artifact": str(out)}, {})
    assert not result.passed
    assert result.repairable
    assert "0 bytes" in result.reason


def test_output_non_empty_reports_the_total_size(tmp_path):
    out = tmp_path / "out.docx"
    out.write_bytes(b"12345")
    result = run("output_non_empty", {"artifact": str(out)}, {})
    assert result.passed and "5 bytes" in result.reason


# ------------------------------------------------------------------ freshness
def test_output_newer_than_source_catches_a_leftover_file(tmp_path, source):
    stale = tmp_path / "out.docx"
    stale.write_bytes(b"last week")
    older = source.stat().st_mtime - 3600
    os.utime(stale, (older, older))

    result = run("output_newer_than_source", {"artifact": str(stale)}, {"source_path": str(source)})
    assert not result.passed
    assert result.repairable
    assert "did not write it this run" in result.reason


def test_output_newer_than_source_passes_for_a_fresh_output(tmp_path, source):
    out = tmp_path / "out.docx"
    out.write_bytes(b"fresh")
    assert run(
        "output_newer_than_source", {"artifact": str(out)}, {"source_path": str(source)}
    ).passed


def test_output_newer_than_source_says_when_it_had_nothing_to_compare(tmp_path):
    out = tmp_path / "out.docx"
    out.write_bytes(b"fresh")
    result = run("output_newer_than_source", {"artifact": str(out)}, {})
    assert result.passed and "skipped by design" in result.reason


# ------------------------------------------------------------------ copies
def test_output_differs_from_source_catches_a_conversion_that_copied(tmp_path, source):
    copy = tmp_path / "out.docx"
    copy.write_bytes(source.read_bytes())
    result = run(
        "output_differs_from_source", {"artifact": str(copy)}, {"source_path": str(source)}
    )
    assert not result.passed
    assert not result.repairable  # retrying the same handler copies again
    assert "byte-identical" in result.reason


def test_output_differs_from_source_passes_for_a_real_conversion(tmp_path, source):
    out = tmp_path / "out.docx"
    out.write_bytes(b"PK\x03\x04 a genuinely different document")
    assert run(
        "output_differs_from_source", {"artifact": str(out)}, {"source_path": str(source)}
    ).passed


def test_same_size_but_different_content_is_not_a_copy(tmp_path, source):
    # Sizes are only a fast path: equal size still has to be settled by hashing.
    twin = tmp_path / "out.docx"
    twin.write_bytes(b"Q" * source.stat().st_size)
    result = run(
        "output_differs_from_source", {"artifact": str(twin)}, {"source_path": str(source)}
    )
    assert result.passed and "by content" in result.reason


def test_differing_sizes_are_settled_without_hashing(tmp_path, source):
    out = tmp_path / "out.docx"
    out.write_bytes(b"short")
    result = run("output_differs_from_source", {"artifact": str(out)}, {"source_path": str(source)})
    assert result.passed and "by size" in result.reason


# ------------------------------------------------------------------ output schema
def test_output_matches_schema_accepts_the_declared_shape():
    assert run("output_matches_schema", {"artifact": "out.docx", "page_count": 3}, {}).passed


def test_output_matches_schema_reports_every_problem_at_once():
    result = run("output_matches_schema", {"page_count": "three", "pages": 3}, {})
    assert not result.passed
    assert not result.repairable  # the handler and the spec disagree; a person decides
    assert "missing field(s) artifact" in result.reason
    assert "undeclared field(s) pages" in result.reason
    assert "page_count should be integer, got str" in result.reason


def test_a_boolean_is_not_an_integer():
    result = run("output_matches_schema", {"artifact": "out.docx", "page_count": True}, {})
    assert not result.passed and "page_count should be integer, got bool" in result.reason


def test_output_matches_schema_rejects_a_handler_that_returned_no_mapping():
    result = run("output_matches_schema", ["out.docx"], {})
    assert not result.passed and "not a mapping" in result.reason


# ------------------------------------------------------------------ end to end
def test_a_real_bundle_over_real_files(tmp_path, source):
    out = tmp_path / "out.docx"
    out.write_bytes(b"PK\x03\x04 converted")
    bundle = spec(
        verifier=[
            "output_matches_schema",
            "file_exists",
            "output_non_empty",
            "output_newer_than_source",
            "output_differs_from_source",
        ]
    )
    verification = verify(
        bundle, {"artifact": str(out), "page_count": 3}, {"source_path": str(source)}
    )
    assert verification.passed
    assert verification.score == 1.0
    assert len(verification.runs) == 5


def test_the_bundle_stops_at_the_empty_output_and_says_why(tmp_path, source):
    out = tmp_path / "out.docx"
    out.touch()
    bundle = spec(verifier=["file_exists", "output_non_empty", "output_differs_from_source"])
    verification = verify(
        bundle, {"artifact": str(out), "page_count": 0}, {"source_path": str(source)}
    )
    assert not verification.passed
    assert verification.repairable
    assert "0 bytes" in verification.diagnosis()
    assert verification.runs[-1].outcome.value == "skipped"
