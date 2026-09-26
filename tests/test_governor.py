"""The cost governor: estimates bound from above, caps enforced, degraded mode, one ledger."""

import dataclasses
import statistics
import time
from datetime import datetime

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
from vesper.core.governor import (
    Budget,
    Governor,
    HardStop,
    call_cost,
    estimate_input_tokens,
    period_start,
)
from vesper.core.orchestrator import ask
from vesper.core.provider_config import GEMINI, GROQ, Pricing, ProviderConfig
from vesper.core.providers import Completion
from vesper.memory.traces import TraceRecord, TraceStore, TraceWriter
from vesper.safety.sensitivity import EgressGate

MESSAGES = [{"role": "user", "content": "what is a b-tree"}]
PAID = dataclasses.replace(
    GROQ,
    name="paid",
    free_tier=False,
    pricing=Pricing(input=3.0, cached_input=0.3, output=15.0),
)


def governor(spent=0.0, **budget):
    return Governor(lambda since: spent, Budget(**budget))


# ------------------------------------------------------------------ pricing
def test_a_free_tier_costs_nothing():
    assert GEMINI.pricing.free and GROQ.pricing.free
    assert GEMINI.pricing.cost(10_000, 10_000) == 0.0


def test_cached_input_is_billed_at_the_cached_price():
    pricing = Pricing(input=3.0, cached_input=0.3, output=15.0)
    assert pricing.cost(1_000_000, 0) == pytest.approx(3.0)
    assert pricing.cost(1_000_000, 0, cached_in=1_000_000) == pytest.approx(0.3)
    assert pricing.cost(1_000_000, 1_000_000, cached_in=500_000) == pytest.approx(16.65)


def test_a_paid_provider_without_prices_is_refused_at_construction():
    with pytest.raises(ValueError, match="needs its prices"):
        dataclasses.replace(GROQ, free_tier=False)


def test_negative_prices_are_refused():
    with pytest.raises(ValueError):
        Pricing(input=-1.0)


# ------------------------------------------------------------------ estimates
def test_input_estimate_is_an_upper_bound_in_bytes():
    # A byte-level BPE token is at least one byte, so bytes bound tokens from above.
    text = "naïve café — 日本語"
    assert estimate_input_tokens([{"role": "user", "content": text}]) >= len(text.encode())


def test_output_bound_is_the_calls_own_max_tokens_when_it_sets_one():
    check = governor().check([PAID], MESSAGES, max_output_tokens=100)
    assert check.tokens_out_bound == 100
    assert check.estimates_usd["paid/openai/gpt-oss-120b"] == pytest.approx(
        PAID.pricing.cost(check.tokens_in_bound, 100)
    )


# ------------------------------------------------------------------ enforcement
def test_free_tiers_pass_whatever_the_month():
    check = governor(spent=25.0).check([GEMINI, GROQ], MESSAGES)
    assert check.allowed == (GEMINI, GROQ)
    assert check.degraded and check.warn


def test_paid_provider_is_off_once_the_month_is_spent():
    check = governor(spent=20.0).check([GEMINI, PAID], MESSAGES)
    assert check.allowed == (GEMINI,)
    assert "paid models are off" in dict(check.refused)["paid/openai/gpt-oss-120b"]


def test_refuse_mode_stops_every_model_call_including_free_ones():
    check = governor(spent=20.0, hard_stop_action=HardStop.REFUSE).check([GEMINI], MESSAGES)
    assert check.allowed == ()
    assert "model calls are off" in check.reason


def test_a_call_over_the_per_request_cap_is_refused():
    check = governor().check([PAID], MESSAGES, max_output_tokens=20_000)  # ~$0.30
    assert check.allowed == ()
    assert "per-request cap" in check.reason


def test_a_verified_call_is_budgeted_with_its_repair():
    # 6,000 tokens out at $15/M is $0.09: under the $0.15 cap alone, over it with the repair
    # run_verified may make on the same provider (whose input carries the first answer).
    one = governor().check([PAID], MESSAGES, max_output_tokens=6000)
    assert one.allowed == (PAID,)
    two = governor().check([PAID], MESSAGES, max_output_tokens=6000, calls_per_provider=2)
    assert two.allowed == () and "per-request cap" in two.reason
    single, both = one.estimates_usd[PAID.executed_id], two.estimates_usd[PAID.executed_id]
    assert both > 2 * single  # the repair's input is larger than the first call's
    assert governor().check([GEMINI], MESSAGES, calls_per_provider=2).allowed == (GEMINI,)


def test_the_model_runtime_budgets_the_answer_and_its_repair():
    from vesper.core.model_runtime import REPAIRS, ModelRuntime

    seen = {}

    class Recording(Governor):
        def check(self, providers, messages, **kwargs):
            seen.update(kwargs)
            return super().check(providers, messages, **kwargs)

    runtime = ModelRuntime([PAID], None, None, None, Recording(lambda since: 20.0))
    call = runtime.complete(MESSAGES, lambda text: None, max_tokens=100)
    assert call.result is None and seen["calls_per_provider"] == REPAIRS + 1


def test_a_call_that_would_overrun_the_month_is_refused():
    check = governor(spent=19.99).check([PAID], MESSAGES, max_output_tokens=2000)
    assert check.allowed == ()
    assert "of the month's budget is left" in check.reason


def test_warning_at_seventy_percent():
    assert not governor(spent=13.9).check([GEMINI], MESSAGES).warn
    assert governor(spent=14.0).check([GEMINI], MESSAGES).warn


def test_trace_detail_holds_numbers_only():
    detail = governor(spent=1.5).check([GEMINI, PAID], MESSAGES).as_trace_detail()
    assert detail["month_to_date_usd"] == 1.5
    assert detail["monthly_cap_usd"] == 20.0 and detail["refused"] == []
    assert "b-tree" not in str(detail)


def test_the_check_fits_the_stage_11_budget():
    g = governor()
    timings = []
    for _ in range(200):
        started = time.perf_counter()
        g.check([GEMINI, GROQ, PAID], MESSAGES)
        timings.append((time.perf_counter() - started) * 1000)
    assert statistics.median(timings) < 1.0


# ------------------------------------------------------------------ the budget month
def test_period_starts_at_local_midnight_on_the_reset_day():
    now = datetime(2026, 9, 26, 15, 30).timestamp()
    assert period_start(now, 1) == datetime(2026, 9, 1).timestamp()
    assert period_start(now, 28) == datetime(2026, 8, 28).timestamp()
    january = datetime(2026, 1, 3).timestamp()
    assert period_start(january, 5) == datetime(2025, 12, 5).timestamp()


def test_budget_rejects_a_reset_day_some_months_lack():
    with pytest.raises(ValueError):
        Budget(reset_day=31)


# ------------------------------------------------------------------ actual cost
def completion(tokens_in=1000, tokens_out=500, cached=None):
    return Completion("paid", "m", "x", tokens_in, tokens_out, 1.0, 2.0, "stop", cached)


def test_call_cost_uses_reported_usage_and_the_cached_price():
    assert call_cost(PAID, completion(cached=1000)) == pytest.approx(
        (1000 * 0.3 + 500 * 15.0) / 1_000_000
    )


def test_a_paid_call_without_usage_is_charged_its_estimate_never_zero():
    assert call_cost(PAID, completion(tokens_in=None), estimate=0.05) == 0.05
    assert call_cost(GEMINI, completion(tokens_in=None), estimate=0.05) == 0.0


# ------------------------------------------------------------------ one ledger
def test_spend_is_read_from_live_and_shadow_rows_never_imported(db_path):
    with TraceWriter(db_path) as writer:
        writer.submit(TraceRecord(entry_point="cli", ts=100.0, cost_usd=1.0))
        writer.submit(TraceRecord(entry_point="cli", ts=100.0, cost_usd=0.5, is_shadow=True))
        writer.submit(
            TraceRecord(entry_point="import:claude", ts=100.0, cost_usd=9.0, is_bootstrap=True)
        )
        writer.submit(TraceRecord(entry_point="cli", ts=10.0, cost_usd=4.0))  # last month
        writer.flush()
    with TraceStore(db_path) as store:
        assert store.spend_since(50.0) == pytest.approx(1.5)


def test_an_ask_the_budget_refuses_is_blocked_and_nothing_is_sent(db_path):
    vault = vault_with_keys()
    gate = EgressGate(vault.redactor())
    recorder = Recorder({GEMINI_HOST: ok("never"), GROQ_HOST: ok("never")})
    paid = ProviderConfig(
        name="paid", base_url=f"https://{GROQ_HOST}/v1", secret_name="groq_api_key",  # noqa: S106
        model="m", tier=GROQ.tier, max_sensitivity=GROQ.max_sensitivity, free_tier=False,
        pricing=Pricing(input=3.0, output=15.0),
    )  # fmt: skip
    with (
        TraceWriter(db_path, redactor=gate.redactor) as writer,
        TraceStore(db_path) as store,
        recorder.client() as client,
    ):
        outcome = ask(
            "what is a b-tree", providers=[paid], writer=writer, store=store, vault=vault,
            gate=gate, client=client, on_text=lambda piece: None,
            governor=Governor(lambda since: 20.0),
        )  # fmt: skip
        writer.flush()
        row = store.get(outcome.trace_id)
    assert outcome.status == "blocked"
    assert recorder.requests == []
    assert row["outcome"] == "blocked" and "paid models are off" in row["outcome_reason"]
    assert row["cost_detail"]["degraded"] is True
    assert row["cost_usd"] is None
