"""The model registry agrees with the pins, and the admission gate needs real evidence."""

import dataclasses

import pytest

from vesper.cli import models as models_cli
from vesper.core.model_registry import (
    MIN_DECIDED,
    MODELS,
    Evidence,
    GateDecision,
    ModelStatus,
    admit,
    check_consistent,
    head_to_head,
    ladder,
    next_rung,
    record_for,
    sign_test,
)
from vesper.core.provider_config import DEFAULT_ORDER, GEMINI, GROQ

LITE = "gemini/gemini-3.5-flash-lite"
OSS = "groq/openai/gpt-oss-120b"


def test_the_registry_agrees_with_the_pins():
    assert check_consistent() == []
    assert tuple(c.name for c in ladder()) == DEFAULT_ORDER


def test_the_ladder_is_the_two_free_models_then_the_local_one():
    from vesper.core.provider_config import LOCAL

    assert ladder() == (GEMINI, GROQ, LOCAL)  # the owner's order, 2026-10-03
    assert next_rung(GEMINI) == GROQ
    # A shadow run never loads the local model: above groq there is nothing to shadow with.
    assert next_rung(GROQ) is None


def test_only_the_local_model_may_take_a_personal_request_and_nothing_leaves_for_it():
    from vesper.core.enums import Sensitivity, Tier
    from vesper.core.model_registry import remote_hosts
    from vesper.core.provider_config import LOCAL

    assert LOCAL.tier is Tier.LOCAL and LOCAL.max_sensitivity is Sensitivity.CRITICAL
    assert [c.max_sensitivity for c in ladder() if c.tier is not Tier.LOCAL] == [
        Sensitivity.NORMAL,
        Sensitivity.NORMAL,
    ]
    assert remote_hosts() == ["api.groq.com", "generativelanguage.googleapis.com"]


def test_no_model_claims_strong_evidence_without_a_measured_slice():
    # Strong means measured by vesper on the owner's own slice: the note must cite the owner's
    # blind picks, at least as many as the admission gate needs (23 on 2026-09-27).
    import re

    from vesper.core.model_registry import MIN_DECIDED

    for record in MODELS:
        if record.evidence is Evidence.STRONG:
            picks = re.search(r"owner's blind picks.*? of (\d+)", record.evidence_note)
            assert picks and int(picks.group(1)) >= MIN_DECIDED, record.executed_id


def test_a_record_that_disagrees_with_its_pin_is_reported():
    wrong = dataclasses.replace(MODELS[0], executed_id="gemini/some-other-model")
    assert any("not the pin" in problem for problem in check_consistent((wrong, MODELS[1])))


def test_two_production_models_on_one_rung_are_reported():
    clash = dataclasses.replace(MODELS[1], rung=1)
    assert any("share a rung" in p for p in check_consistent((MODELS[0], clash)))


def test_retired_models_leave_the_ladder():
    retired = dataclasses.replace(MODELS[1], status=ModelStatus.RETIRED)
    assert ladder((MODELS[0], retired)) == (GEMINI,)
    assert next_rung(GEMINI, (MODELS[0], retired)) is None


def test_record_lookup():
    assert record_for(LITE).rung == 1
    assert record_for("nobody/nothing") is None


# ------------------------------------------------------------------ the admission gate
def verdicts(wins, losses, ties=0, cand_ms=1000, inc_ms=1000):
    rows = []
    results = ["win"] * wins + ["loss"] * losses + ["tie"] * ties
    for number, result in enumerate(results):
        other = {"win": "loss", "loss": "win", "tie": "tie"}[result]
        rows.append({"executed": OSS, "result": result, "compare_id": f"c{number}",
                     "latency_ms_total": cand_ms})  # fmt: skip
        rows.append({"executed": LITE, "result": other, "compare_id": f"c{number}",
                     "latency_ms_total": inc_ms})  # fmt: skip
    return rows


def test_sign_test():
    assert sign_test(0, 0) == 1.0
    assert sign_test(15, 5) == pytest.approx(0.0207, abs=1e-4)
    assert sign_test(12, 8) > 0.05


def test_too_few_verdicts_is_insufficient_not_a_decision():
    verdict = admit(OSS, LITE, verdicts(MIN_DECIDED - 1, 0))
    assert verdict.decision is GateDecision.INSUFFICIENT


def test_ties_do_not_count_toward_the_slice():
    verdict = admit(OSS, LITE, verdicts(10, 0, ties=30))
    assert verdict.decision is GateDecision.INSUFFICIENT


def test_a_significant_winner_is_admitted_to_production():
    verdict = admit(OSS, LITE, verdicts(16, 4))
    assert verdict.decision is GateDecision.PRODUCTION
    assert verdict.p_value < 0.05
    manifest = verdict.as_manifest()
    assert manifest["head_to_head"] == {"wins": 16, "losses": 4, "ties": 0}
    assert len(manifest["failures_to_read"]) == 4
    assert manifest["approved_by"] is None  # the owner, when the pin changes


def test_a_winner_that_is_much_slower_is_only_experimental():
    verdict = admit(OSS, LITE, verdicts(16, 4, cand_ms=5000, inc_ms=1000))
    assert verdict.decision is GateDecision.EXPERIMENTAL


def test_a_model_that_does_not_beat_the_incumbent_is_rejected():
    assert admit(OSS, LITE, verdicts(11, 9)).decision is GateDecision.REJECT


def test_an_alias_or_unknown_provider_fails_compatibility():
    assert admit("gemini/gemini-flash-latest", LITE, []).decision is GateDecision.REJECT
    assert admit("nonesuch/gpt-x", LITE, []).decision is GateDecision.REJECT


def test_head_to_head_ignores_comparisons_without_both_models():
    rows = verdicts(3, 1) + [{"executed": OSS, "result": "win", "compare_id": "solo"}]
    record = head_to_head(rows, OSS, LITE)
    assert (record.wins, record.losses) == (3, 1)


def test_models_results_shows_the_gate_and_says_it_only_recommends():
    text = models_cli.gate_report([])
    assert OSS in text and "insufficient" in text
    assert "a pin changes in core/provider_config.py, by you" in text
