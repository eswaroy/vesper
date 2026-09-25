"""TraceRecord: validation at construction, redaction before storage."""

import pytest

from vesper.core.enums import Sensitivity, Tier
from vesper.memory.traces import (
    OUTPUT_PREVIEW_CHARS,
    TraceRecord,
    normalize_request,
    request_hash,
)
from vesper.safety.redaction import Redactor

GROQ = "gsk_" + "c" * 40


@pytest.mark.parametrize(
    "entry_point",
    [
        "cli",
        "shell",
        "voice",
        "hotkey",
        "api",
        "schedule",
        "trigger:downloads.new_pdf",
        "import:claude",
    ],
)
def test_valid_entry_points(entry_point):
    TraceRecord(entry_point=entry_point)


@pytest.mark.parametrize("entry_point", ["", "web", "trigger:", "import:", "Trigger:x", "cli "])
def test_invalid_entry_points_raise(entry_point):
    with pytest.raises(ValueError, match="entry_point"):
        TraceRecord(entry_point=entry_point)


def test_enum_fields_are_coerced_and_validated():
    record = TraceRecord(entry_point="cli", tier="hosted", sensitivity="HIGH")
    assert record.tier is Tier.HOSTED
    assert record.sensitivity is Sensitivity.HIGH
    with pytest.raises(ValueError):
        TraceRecord(entry_point="cli", tier="gpu-cluster")


@pytest.mark.parametrize(
    "kwargs",
    [
        {"propensity": 1.01},
        {"propensity": -0.01},
        {"verifier_score": 2.0},
        {"cost_usd": -0.001},
        {"tokens_out": -1},
        {"explicit_feedback": 5},
    ],
)
def test_out_of_range_values_raise(kwargs):
    with pytest.raises(ValueError):
        TraceRecord(entry_point="cli", **kwargs)


def test_ids_are_unique_and_32_hex():
    ids = {TraceRecord(entry_point="cli").id for _ in range(1000)}
    assert len(ids) == 1000
    assert all(len(i) == 32 and int(i, 16) >= 0 for i in ids)


def test_normalization_ignores_case_width_and_spacing():
    assert normalize_request("  Convert   REPORT.pdf\tto Word ") == "convert report.pdf to word"
    assert normalize_request("ＡＢＣ") == "abc"  # full-width characters (NFKC)


def test_request_hash_is_stable_and_never_hashes_secrets():
    redactor = Redactor()
    assert request_hash("Explain B-trees", redactor) == request_hash(" explain  b-trees", redactor)
    assert request_hash("Explain B-trees", redactor) != request_hash("Explain heaps", redactor)
    assert request_hash(f"use {GROQ}", redactor) == request_hash(
        "use [REDACTED:groq_key]", redactor
    )


def test_to_row_redacts_every_text_and_json_field():
    record = TraceRecord(
        entry_point="cli",
        raw_text=f"call groq with {GROQ}",
        params_json={"api_key": GROQ},
        plan_json=[{"step": GROQ}],
        verifier_detail={"stderr": GROQ},
        implicit_signals={"copied": GROQ},
        error=f"Traceback: request(key={GROQ!r})",
        output_preview=GROQ,
        escalation_reason=GROQ,
    )
    row = record.to_row(Redactor())
    assert all(GROQ not in str(value) for value in row.values())
    assert "[REDACTED:groq_key]" in row["error"]


def test_to_row_encodes_types_for_sqlite():
    record = TraceRecord(entry_point="cli", raw_text="hi", is_shadow=True, tier=Tier.TOOL)
    record.add_stage_latency("3_triage", 18.23456)
    row = record.to_row(Redactor())
    assert row["is_shadow"] == 1
    assert row["undone"] == 0
    assert row["tier"] == "tool"
    assert row["latency_by_stage"] == '{"3_triage": 18.235}'
    assert row["text_hash"] == request_hash("hi", Redactor())


def test_output_preview_is_truncated_after_redaction():
    # A key straddling the cut must be redacted whole, never leak a partial prefix.
    text = "x" * (OUTPUT_PREVIEW_CHARS - 10) + GROQ
    preview = TraceRecord(entry_point="cli", output_preview=text).to_row(Redactor())[
        "output_preview"
    ]
    assert len(preview) == OUTPUT_PREVIEW_CHARS
    assert "gsk_" not in preview
