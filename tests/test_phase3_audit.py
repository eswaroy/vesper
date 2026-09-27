"""The second Phase 3 audit (2026-09-27): each defect it found, pinned by a test.

1. A provider that failed *after* accepting a call (HTTP 200) billed it; vesper charged $0.
2. The parameter extractor accepted any enum member, even one the request never names.
3. The per-request cap and the month were checked per provider, not across the rungs a
   request may try in turn (a failover or an escalation spends on top).
4. A streamed answer sent no ``max_tokens``, so on a paid provider the governor's output bound
   was not a bound at all.
5. ``hf.search`` sent words no model name contains ("models"), and found nothing.
6. ``vesper cost`` listed a composite's model step by capability, not by the model paid.

Every provider is a mock; nothing here reaches the network or a real store.
"""

import dataclasses
import json

import httpx
import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, sse, status, vault_with_keys
from vesper.cli import cost as cost_cli
from vesper.core.cascade import Check, run_cascade, run_verified
from vesper.core.extractor import grounded
from vesper.core.governor import Budget, Governor, costs_by_model, verified_cost
from vesper.core.orchestrator import ask
from vesper.core.provider_config import GEMINI, GROQ, Pricing
from vesper.core.providers import ProviderError, stream_chat
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate

GATE = EgressGate(Redactor())
QUESTION = [{"role": "user", "content": "what is a b-tree"}]
PAID_A = dataclasses.replace(GEMINI, free_tier=False, pricing=Pricing(1.0, 0.1, 5.0))
PAID_B = dataclasses.replace(GROQ, free_tier=False, pricing=Pricing(3.0, 0.3, 15.0))


def broken_after_acceptance(request: httpx.Request) -> httpx.Response:
    """HTTP 200, then an error event before any answer text: the provider generated, and billed."""
    body = sse({"error": {"message": "overloaded mid-stream"}}, done=False)
    return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})


# ------------------------------------------------------------------ 1. billed failures
def test_a_failure_after_acceptance_is_marked_billed_and_a_refusal_is_not():
    vault = vault_with_keys()
    key = vault.require(["gemini_api_key"])["gemini_api_key"]
    for handler, billed in ((broken_after_acceptance, True), (status(429), False)):
        with Recorder({GEMINI_HOST: handler}).client() as client, pytest.raises(ProviderError) as e:
            stream_chat(GEMINI, QUESTION, api_key=key, gate=GATE, client=client,
                        on_text=lambda piece: None)  # fmt: skip
        assert e.value.billed is billed


def test_a_billed_failure_is_charged_its_estimate_and_a_refusal_nothing():
    recorder = Recorder({GEMINI_HOST: broken_after_acceptance, GROQ_HOST: ok("answer")})
    with recorder.client() as client:
        result = run_cascade([PAID_A, PAID_B], QUESTION, vault=vault_with_keys(), gate=GATE,
                             client=client, on_text=lambda piece: None)  # fmt: skip
    assert result.answered and [a.billed for a in result.attempts] == [True, False]
    estimates = {PAID_A.executed_id: 0.01, PAID_B.executed_id: 0.02}
    by_model = costs_by_model([(PAID_B, result.completion)], result.attempts, estimates)
    assert by_model[PAID_A.executed_id] == 0.01  # the broken stream, at its estimate
    assert by_model[PAID_B.executed_id] > 0  # the answer, at its usage

    refused = Recorder({GEMINI_HOST: status(503), GROQ_HOST: ok("answer")})
    with refused.client() as client:
        again = run_cascade([PAID_A, PAID_B], QUESTION, vault=vault_with_keys(), gate=GATE,
                            client=client, on_text=lambda piece: None)  # fmt: skip
    assert PAID_A.executed_id not in costs_by_model(
        [(PAID_B, again.completion)], again.attempts, estimates
    )


def test_a_free_tier_that_breaks_still_costs_nothing():
    recorder = Recorder({GEMINI_HOST: broken_after_acceptance, GROQ_HOST: ok("answer")})
    with recorder.client() as client:
        result = run_cascade([GEMINI, GROQ], QUESTION, vault=vault_with_keys(), gate=GATE,
                             client=client, on_text=lambda piece: None)  # fmt: skip
    estimates = Governor(lambda since: 0.0).check([GEMINI, GROQ], QUESTION).estimates_usd
    assert (
        sum(costs_by_model([(GROQ, result.completion)], result.attempts, estimates).values()) == 0
    )


def test_a_verified_call_counts_its_billed_failures():
    recorder = Recorder({GEMINI_HOST: broken_after_acceptance, GROQ_HOST: ok("fine")})
    with recorder.client() as client:
        result = run_verified([PAID_A, PAID_B], QUESTION, lambda text: Check(True, value=text),
                              vault=vault_with_keys(), gate=GATE, client=client)  # fmt: skip
    estimates = {PAID_A.executed_id: 0.01, PAID_B.executed_id: 0.02}
    assert verified_cost(result, estimates) > 0.01  # the broken rung and the answer


def test_the_request_row_holds_the_whole_cost_by_model(db_path):
    vault = vault_with_keys()
    recorder = Recorder({GEMINI_HOST: broken_after_acceptance, GROQ_HOST: ok("the answer")})
    with (
        TraceWriter(db_path, redactor=GATE.redactor) as writer,
        TraceStore(db_path) as store,
        recorder.client() as client,
    ):
        outcome = ask(
            "what is a b-tree", providers=[PAID_A, PAID_B], writer=writer, store=store,
            vault=vault, gate=GATE, client=client, on_text=lambda piece: None,
            governor=Governor(lambda since: 0.0),
        )  # fmt: skip
        writer.flush()
        row = store.get(outcome.trace_id)
    by_model = row["cost_detail"]["by_model"]
    assert set(by_model) == {PAID_A.executed_id, PAID_B.executed_id}
    assert row["cost_usd"] == pytest.approx(sum(by_model.values()))
    assert by_model[PAID_A.executed_id] == pytest.approx(
        row["cost_detail"]["estimates_usd"][PAID_A.executed_id]
    )


# ------------------------------------------------------------------ 2. enum values are read
@pytest.mark.parametrize(
    ("value", "request_text", "ok_"),
    [("excel", "open the budget in Excel", True), ("power_point", "show it in power point", True),
     ("word", "open budget.xlsx", False), ("excel", "open excellent.txt", False),
     ("pdf", "convert it", False)],
)  # fmt: skip
def test_an_enum_value_must_be_named_in_the_request(value, request_text, ok_):
    prop = {"type": "string", "enum": ["none", "excel", "word", "power_point", "pdf"]}
    assert (grounded(value, prop, request_text) is None) is ok_


# ------------------------------------------------------------------ 3. cumulative caps
def test_the_per_request_cap_covers_every_rung_a_request_may_try():
    budget = Budget(per_request_usd_cap=0.15)
    governor = Governor(lambda since: 0.0, budget)
    # Each rung alone fits the cap; trying the second after the first could not.
    one = governor.check([PAID_B], QUESTION, max_output_tokens=6000)
    assert one.allowed == (PAID_B,)
    both = governor.check([PAID_B, dataclasses.replace(PAID_B, name="b2")], QUESTION,
                          max_output_tokens=6000)  # fmt: skip
    assert [c.name for c in both.allowed] == ["groq"]
    assert "after $" in both.refused[0][1] and "per-request cap" in both.refused[0][1]


def test_the_month_covers_every_rung_too():
    governor = Governor(lambda since: 19.95, Budget(monthly_usd_cap=20.0))
    second = dataclasses.replace(PAID_B, name="b2")
    check = governor.check([PAID_B, second], QUESTION, max_output_tokens=2000)
    assert [c.name for c in check.allowed] == ["groq"]
    assert "of the month's budget is left" in check.refused[0][1]


def test_a_free_first_rung_adds_nothing_before_a_paid_one():
    check = Governor(lambda since: 0.0).check([GEMINI, PAID_B], QUESTION, max_output_tokens=6000)
    assert check.allowed == (GEMINI, PAID_B)


# ------------------------------------------------------------------ 4. the bound is sent
def test_a_paid_provider_is_sent_the_output_bound_and_a_free_one_is_not():
    bodies = []

    def answer(request):
        bodies.append(json.loads(request.content))
        return ok("answer")(request)

    for config in (PAID_A, GEMINI):
        with Recorder({GEMINI_HOST: answer}).client() as client:
            run_cascade([config], QUESTION, vault=vault_with_keys(), gate=GATE, client=client,
                        on_text=lambda piece: None, paid_max_tokens=2048)  # fmt: skip
    assert bodies[0].get("max_tokens") == 2048  # paid: the governor's bound, enforced
    assert "max_tokens" not in bodies[1]  # free: answers never cut short to save nothing


# ------------------------------------------------------------------ 5. hf.search
def hub(listings: dict[str, list]):
    seen = []

    def handle(request: httpx.Request) -> httpx.Response:
        words = request.url.params.get("search", "")
        seen.append(words)
        return httpx.Response(200, json=listings.get(words, []))

    return seen, httpx.Client(transport=httpx.MockTransport(handle), follow_redirects=False)


MODEL = [{"id": "example-org/sentence-embedder", "downloads": 10, "likes": 1}]


def public(host, port):
    return ["93.184.216.34"]


def test_words_that_only_name_what_is_searched_are_dropped():
    from vesper.capabilities.tools.lookup import hf_search

    seen, client = hub({"sentence embedding": MODEL})
    with client:
        result = hf_search("sentence embedding models on hugging face", client=client,
                           resolve=public)  # fmt: skip
    assert seen == ["sentence embedding"] and result["count"] == 1
    assert result["matched"] == "sentence embedding"


def test_nothing_matching_every_word_backs_off_and_says_so():
    from vesper.capabilities.tools.lookup import MAX_BACKOFF, hf_search

    seen, client = hub({"multilingual sentence": MODEL})
    with client:
        result = hf_search("multilingual sentence embedding onnx", client=client, resolve=public)
    assert seen == ["multilingual sentence embedding onnx", "multilingual sentence embedding",
                    "multilingual sentence"]  # fmt: skip
    assert result["matched"] == "multilingual sentence" and result["count"] == 1
    seen, client = hub({})
    with client:
        empty = hf_search("a b c d e f", client=client, resolve=public)
    assert len(seen) == MAX_BACKOFF + 1 and empty["count"] == 0  # bounded, then honest


# ------------------------------------------------------------------ 6. cost by the model paid
def test_cost_is_reported_by_the_models_paid():
    now = 1_790_000_000.0
    rows = [
        {"ts": now, "tier": "hosted", "executed": "model.compose_slides@1.0.0", "cost_usd": 0.03,
         "is_shadow": 0, "tokens_in": 10, "tokens_out": 20,
         "cost_detail": json.dumps({"by_model": {"groq/openai/gpt-oss-120b": 0.03}})},
        {"ts": now, "tier": "hosted", "executed": "groq/openai/gpt-oss-120b", "cost_usd": 0.05,
         "is_shadow": 0, "tokens_in": 5, "tokens_out": 5,
         "cost_detail": {"by_model": {"gemini/x": 0.01, "groq/openai/gpt-oss-120b": 0.04}}},
        {"ts": now, "tier": "hosted", "executed": "gemini/old-row", "cost_usd": 0.0,
         "is_shadow": 0, "tokens_in": 1, "tokens_out": 1, "cost_detail": None},
    ]  # fmt: skip
    data = cost_cli.build(rows, now - 60, Budget()).as_dict()
    assert set(data["by_model"]) == {"groq/openai/gpt-oss-120b", "gemini/x", "gemini/old-row"}
    assert data["by_model"]["groq/openai/gpt-oss-120b"]["usd"] == pytest.approx(0.07)
    assert data["total"]["usd"] == pytest.approx(0.08)
    assert "model.compose_slides@1.0.0" not in data["by_model"]
