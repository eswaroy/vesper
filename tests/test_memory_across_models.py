"""One memory, whichever model answers (the owner, 2026-10-20: with keys for several models,
"like Claude and Codex", they "need to share the same memory ... changing LLMs should not make
any problem for memory, context").

Vesper builds a model's context once, before choosing which model answers (the persona, the facts
the person asked it to keep, the conversation so far, related earlier exchanges, then their
words), and hands the same messages to every rung it tries; conversation memory decides what may
go to a hosted model by its tier, never by which provider it is. These tests hold both, with a
stand-in for a paid frontier provider beside the two free ones, so adding Claude or an OpenAI
model later is a provider entry, never a second memory.
"""

import json
from dataclasses import dataclass

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, status, vault_with_keys
from vesper.core.enums import Sensitivity, Tier
from vesper.core.orchestrator import ModelAnswerer, _answer_with_model
from vesper.core.provider_config import GEMINI, GROQ, Pricing, ProviderConfig
from vesper.memory.conversation_memory import Turn
from vesper.memory.traces import TraceRecord, TraceStore
from vesper.safety.sensitivity import EgressGate

FRONTIER_HOST = "api.frontier.example"
FRONTIER_KEY_NAME = "frontier_api_key"  # the vault entry's name; the key itself is a fake below
FRONTIER = ProviderConfig(
    name="frontier", base_url=f"https://{FRONTIER_HOST}/v1", secret_name=FRONTIER_KEY_NAME,
    model="frontier-model-1", tier=Tier.FRONTIER, max_sensitivity=Sensitivity.NORMAL,
    free_tier=False, pricing=Pricing(input=3.0, cached_input=0.3, output=15.0),
)  # fmt: skip
FACT = "The owner writes Python on Windows."
EARLIER = "Earlier, in a related conversation: they asked how B-trees balance."


@dataclass
class Context:
    """The shape memory/conversation_memory.Context hands the orchestrator."""

    used: bool = True
    system: str = EARLIER
    pairs: tuple = (
        {"role": "user", "content": "what is a b-tree"},
        {"role": "assistant", "content": "A balanced search tree."},
    )
    current: tuple = ("t-1",)
    earlier: tuple = ("t-0",)


def test_every_model_tried_is_given_the_same_memory(db_path):
    """Gemini refuses, Groq fails, the paid frontier stand-in answers: all three were sent
    exactly the same messages, memory included, the person's words last."""
    recorder = Recorder({GEMINI_HOST: status(429), GROQ_HOST: status(503),
                         FRONTIER_HOST: ok("Keys live ", "in the leaves.")})  # fmt: skip
    vault = vault_with_keys()
    vault.set(FRONTIER_KEY_NAME, "fake-frontier-key-000333")
    gate = EgressGate(vault.redactor())
    store = TraceStore(db_path)
    client = recorder.client()
    try:
        answerer = ModelAnswerer(providers=[GEMINI, GROQ, FRONTIER], vault=vault,
                                 client=client, on_text=lambda piece: None)  # fmt: skip
        words = "and a b+ tree?"
        answer = _answer_with_model(
            TraceRecord(entry_point="ui", raw_text=words), words, gate.classify(words),
            answerer, store, gate, remembered=(FACT,), context=Context(),
        )  # fmt: skip
        assert answer.status == "answered"
        assert [r.url.host for r in recorder.requests] == [GEMINI_HOST, GROQ_HOST, FRONTIER_HOST]
        sent = [json.loads(r.content)["messages"] for r in recorder.requests]
        assert sent[0] == sent[1] == sent[2]
        system = "\n".join(m["content"] for m in sent[0] if m["role"] == "system")
        assert FACT in system and EARLIER in system
        assert sent[0][-3:] == [*Context.pairs, {"role": "user", "content": words}]
    finally:
        client.close()
        store.close()


def turn(tier: str, sensitivity: str = "NORMAL") -> Turn:
    return Turn(trace_id="t", ts=0.0, entry_point="ui", question="q", answer="a",
                sensitivity=sensitivity, route="model", outcome="answered",
                executed="some-provider/some-model", tier=tier)  # fmt: skip


@pytest.mark.parametrize("tier", ["hosted", "specialist", "frontier"])
def test_what_one_hosted_model_answered_may_go_to_another_whatever_its_provider(tier):
    """A Gemini answer may be context for Claude, and a Claude answer for Gemini or Groq: the
    rule is the tier and the sensitivity, never the provider's name."""
    assert turn(tier).left_already


def test_what_only_this_machine_saw_never_reaches_a_hosted_model():
    assert not turn("local").left_already
    assert not turn("frontier", sensitivity="HIGH").left_already
