"""Phase 0 egress gate: structured identifiers are caught; ordinary text is not."""

import statistics
import time

import pytest

from vesper.core.enums import Sensitivity
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressBlockedError, EgressGate, _verhoeff_valid, exceeds

GATE = EgressGate(Redactor())


def valid_aadhaar(first_eleven: str) -> str:
    return next(first_eleven + d for d in "0123456789" if _verhoeff_valid(first_eleven + d))


def level(text: str) -> Sensitivity:
    return GATE.classify(text).level


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("pay with 4111 1111 1111 1111 please", "payment_card"),
        ("card 5555-5555-5555-4444", "payment_card"),
        (f"my aadhaar is {valid_aadhaar('23456789012')}", "aadhaar"),
        ("PAN ABCPE1234F on file", "pan"),
        ("SSN 123-45-6789", "ssn"),
        ("key " + "gsk_" + "c" * 40, "credential:groq_key"),
    ],
)
def test_critical_identifiers(text, kind):
    result = GATE.classify(text)
    assert result.level is Sensitivity.CRITICAL
    assert kind in result.kinds


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("write to priya.sharma@example.co.in", "email"),
        ("call +91 98765 43210", "phone"),
        ("call 9876543210 tomorrow", "phone"),
        ("office (555) 123-4567", "phone"),
        ("reach +44 20 7946 0958", "phone"),
        # S7's leak test found these missed: an opening bracket right before the number
        ("renew it ((555) 123-4567) soon", "phone"),
        ("call me (555-123-4567) later", "phone"),
        ("numbers [(555) 123-4567]", "phone"),
    ],
)
def test_high_identifiers(text, kind):
    result = GATE.classify(text)
    assert result.level is Sensitivity.HIGH
    assert kind in result.kinds


@pytest.mark.parametrize(
    "text",
    [
        "In one sentence, what is a B-tree?",
        "card 4111 1111 1111 1112",  # fails the Luhn check
        "timestamp 1757923200000 in the log",  # millisecond epoch, not a card
        f"number {valid_aadhaar('23456789012')[:-1]}0x",  # not a 12-digit run
        "ABCXE1234F",  # 4th character is not a valid PAN entity type
        "000-12-3456",  # invalid SSN area
        "python 3.12.9 on 192.168.1.10",
        "released 2026-09-15 at 10:07",
        "admin@localhost",  # no top-level domain
        "task-management-dashboard-application",
        "order #20260915 shipped",
    ],
)
def test_ordinary_text_is_normal(text):
    assert level(text) is Sensitivity.NORMAL, GATE.classify(text).kinds


def test_invalid_aadhaar_checksum_is_normal():
    good = valid_aadhaar("23456789012")
    bad = good[:-1] + str((int(good[-1]) + 1) % 10)
    assert level(f"id {bad}") is Sensitivity.NORMAL


def test_known_vault_secret_is_critical():
    gate = EgressGate(Redactor({"custom_token": "custom-token-7f3k9q2m8x"}))
    assert "credential:custom_token" in gate.classify("use custom-token-7f3k9q2m8x").kinds


def test_highest_level_wins():
    result = GATE.classify("email a@b.com card 4111111111111111")
    assert result.level is Sensitivity.CRITICAL
    assert result.kinds == ["email", "payment_card"]


def test_mask_critical_hides_critical_values_but_keeps_high():
    text = "card 4111 1111 1111 1111 and mail a@example.com"
    masked = GATE.classify(text).mask_critical(text)
    assert masked == "card [PII:payment_card] and mail a@example.com"


def test_findings_and_errors_never_contain_the_values():
    text = "card 4111 1111 1111 1111"
    result = GATE.classify(text)
    assert "4111" not in repr(result)
    with pytest.raises(EgressBlockedError) as exc:
        GATE.check(text, destination="gemini/x", ceiling=Sensitivity.NORMAL)
    assert "4111" not in str(exc.value)
    assert "payment_card" in str(exc.value)


def test_check_allows_content_within_the_ceiling():
    assert (
        GATE.check("hello", destination="x", ceiling=Sensitivity.NORMAL).level is Sensitivity.NORMAL
    )
    GATE.check("mail a@example.com", destination="x", ceiling=Sensitivity.HIGH)


def test_level_ordering():
    assert exceeds(Sensitivity.CRITICAL, Sensitivity.HIGH)
    assert exceeds(Sensitivity.HIGH, Sensitivity.NORMAL)
    assert not exceeds(Sensitivity.NORMAL, Sensitivity.NORMAL)


def test_classification_fits_the_stage_4_budget():
    text = ("Explain how database indexes work with B-trees and write-ahead logs. " * 70)[:5000]
    runs = []
    for _ in range(7):
        start = time.perf_counter()
        GATE.classify(text)
        runs.append((time.perf_counter() - start) * 1000)
    assert statistics.median(runs) < 10, f"median {statistics.median(runs):.2f} ms for 5,000 chars"


def test_a_number_ending_a_sentence_is_still_caught():
    # Found by the synthetic measure: (?![\d.]) refused a card or Aadhaar number followed
    # by a full stop. Only a "." with a digit after it (a decimal) rules a match out now.
    for text in ("pay with 4111 1111 1111 1111.", "my aadhaar is 2345 6789 0124."):
        result = GATE.classify(text)
        assert result.level.value == "CRITICAL", text
    assert GATE.classify("the total was 1234.5678901234567").level.value == "NORMAL"


def test_the_synthetic_measure_catches_every_kind():
    from vesper.eval.sensitivity import score_sensitivity

    report = score_sensitivity(GATE)
    assert report.regressions == ()
    assert all(item.flagged <= 2 for item in report.lookalikes)


def test_a_number_glued_to_a_word_is_still_not_a_phone():
    assert "phone" not in GATE.classify("call f(555) 123-4567 in the code").kinds
