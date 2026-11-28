"""Top-tier C1: the exact messages a model saw, kept and forgettable (the owner's Q1 yes).

Fine-tuning blocker 1 (`documents/fine-tuning-blockers.md`): a trace kept the person's words and
the answer, never the messages actually sent (persona, facts, excerpts, the conversation). Now:

- the messages live in ``trace_prompts`` inside the trace store (encrypted with it), never in an
  append-only column, because a prompt quotes other stored things (earlier turns, remembered
  facts) and forgetting one of those must reach every prompt that quoted it;
- one trigger removes a prompt with its own row and with any trace it quotes, so forget, purge
  and retention reach it without a list to keep in step;
- the row the ledger commits holds only the prompt's digest (``decision_detail.prompt``);
- secrets are redacted and CRITICAL values masked by the gate's rule, on the writer's thread;
- an image is a placeholder, never its bytes.

Each test names the change that would make it fail.
"""

import hashlib
import json

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
from test_router import QUESTION, registry, request, world  # noqa: F401  (fixtures)
from vesper.core.model_registry import ladder
from vesper.core.orchestrator import ModelAnswerer
from vesper.core.persona import PERSONA
from vesper.memory.traces import TraceRecord, TraceStore, TraceWriter
from vesper.safety import ledger

# A made-up card number of the shape every test card has (Luhn-valid, a test issuer): never real.
TEST_CARD = "4111 1111 1111 1111"


def stored(store: TraceStore, trace_id: str) -> dict | None:
    row = (
        store._conn()
        .execute("SELECT messages, cites FROM trace_prompts WHERE trace_id = ?", (trace_id,))
        .fetchone()
    )
    if row is None:
        return None
    return {"messages": json.loads(row[0]), "cites": json.loads(row[1] or "[]")}


def turn(text: str, **kw) -> TraceRecord:
    return TraceRecord(entry_point="ui", raw_text=text, route="model", outcome="answered",
                       executed="gemini/flash", tier="hosted", **kw)  # fmt: skip


# ------------------------------------------------------------------ the writer keeps it
def test_a_prompt_is_kept_beside_its_row_with_its_digest_on_the_row(tmp_path) -> None:
    """Fails if the writer drops a record's prompt, or the ledgered row has no digest of it."""
    messages = ({"role": "system", "content": "be brief"}, {"role": "user", "content": "hi"})
    record = turn("hi", prompt=messages)
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        writer.submit(record)
        writer.flush()
        kept = stored(store, record.id)
        row = store.get(record.id)
    assert kept["messages"] == [dict(m) for m in messages]
    canonical = json.dumps(kept["messages"], ensure_ascii=False, sort_keys=True)
    digest = row["decision_detail"]["prompt"]
    assert digest == {"sha256": hashlib.sha256(canonical.encode()).hexdigest(),
                      "messages": 2, "chars": 10}  # fmt: skip


def test_secrets_are_redacted_and_critical_values_masked_in_a_prompt(tmp_path) -> None:
    """Fails if a prompt reaches disk with a card number or a key in it (the local model sees the
    words unmasked; the store never may)."""
    key = "sk-" + "a1B2" * 12  # an API key's shape, made up here
    messages = ({"role": "user", "content": f"my card is {TEST_CARD} and the key is {key}"},)
    record = turn("x", prompt=messages)
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        writer.submit(record)
        writer.flush()
        text = stored(store, record.id)["messages"][0]["content"]
    assert "1111 1111" not in text and "[PII:payment_card]" in text
    assert key not in text and "openai_key" in text  # masked by kind (a credential is CRITICAL)


def test_an_image_part_is_a_placeholder_never_its_bytes(tmp_path) -> None:
    # image.ask's own shape (capabilities/models/images.py): OpenAI-style, a data: URL
    url = "data:image/png;base64," + "iVBORw0KGgo" * 50
    content = [{"type": "text", "text": "what is this"},
               {"type": "image_url", "image_url": {"url": url}}]  # fmt: skip
    record = turn("x", prompt=({"role": "user", "content": content},))
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        writer.submit(record)
        writer.flush()
        kept = stored(store, record.id)["messages"][0]["content"]
    assert kept[0] == {"type": "text", "text": "what is this"}
    assert "iVBORw0KGgo" not in json.dumps(kept)
    assert kept[1] == {"type": "image_url", "omitted_chars": len(json.dumps(content[1]))}


def test_a_row_without_a_prompt_keeps_none_and_has_no_digest(tmp_path) -> None:
    record = turn("convert a.pdf")
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        writer.submit(record)
        writer.flush()
        assert stored(store, record.id) is None
        assert "prompt" not in (store.get(record.id)["decision_detail"] or {})


# ------------------------------------------------------------------ forgetting reaches it
def test_forgetting_a_row_forgets_its_prompt(tmp_path) -> None:
    record = turn("hi", prompt=({"role": "user", "content": "hi"},))
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        writer.submit(record)
        writer.flush()
        store.forget(record.id)
        assert stored(store, record.id) is None


def test_forgetting_a_turn_forgets_every_prompt_that_quoted_it(tmp_path) -> None:
    """Fails if an earlier turn's words survive in a later prompt after the turn is forgotten
    (the reason the prompt is not an append-only column)."""
    earlier = turn("my sister's name is Asha")
    later = turn("what did I say?", prompt=(
        {"role": "user", "content": "my sister's name is Asha"},
        {"role": "user", "content": "what did I say?"},
    ), prompt_cites=(earlier.id,))  # fmt: skip
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        for record in (earlier, later):
            writer.submit(record)
        writer.flush()
        assert stored(store, later.id)["cites"] == [earlier.id]
        store.forget(earlier.id)
        assert stored(store, later.id) is None
        assert store.get(later.id) is not None  # the later request itself is kept


def test_the_ledger_still_verifies_with_prompts_kept_and_forgotten(tmp_path) -> None:
    """Fails if the prompt table were written or deleted in a way S1 reads as tampering."""
    earlier = turn("first")
    later = turn("second", prompt=({"role": "user", "content": "second"},),
                 prompt_cites=(earlier.id,))  # fmt: skip
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        for record in (earlier, later):
            writer.submit(record)
        writer.flush()
        assert not ledger.verify(store._conn(), ledger.TRACES).problems
        store.forget(earlier.id)
        assert not ledger.verify(store._conn(), ledger.TRACES).problems


# ------------------------------------------------------------------ on the request path
def test_a_model_answer_keeps_the_messages_the_cascade_sent(world, registry) -> None:  # noqa: F811
    """Fails if the answer path stops handing its assembled messages to the row."""
    recorder = Recorder({GEMINI_HOST: ok("O(log n)."), GROQ_HOST: ok("x")})
    answering = ModelAnswerer(ladder(), vault_with_keys(), recorder.client(), [].append)
    outcome, _ = request(world, registry, QUESTION, answering)
    kept = stored(world.store, outcome.trace_id)["messages"]
    assert kept[0] == {"role": "system", "content": PERSONA}
    assert kept[-1] == {"role": "user", "content": QUESTION}
    sent = json.loads(recorder.requests[0].content)  # what Gemini was actually sent
    assert QUESTION in json.dumps(sent) and PERSONA[:40] in json.dumps(sent)


def test_a_helper_model_call_keeps_its_messages(tmp_path) -> None:
    """The interpreter, the extractor, the splitter, the planner: `model_call_records` rows."""
    from types import SimpleNamespace

    from vesper.core.model_runtime import ModelCall
    from vesper.core.orchestrator import model_call_records

    parent = turn("x")
    cost = SimpleNamespace(estimates_usd={}, as_trace_detail=dict, reason="no budget")
    messages = ({"role": "system", "content": "read it"}, {"role": "user", "content": "x"})
    call = ModelCall(cost, None, messages)
    rows = model_call_records(parent, executed="interpreter@interpret-3", call=call,
                              duration_ms=1.0, params={})  # fmt: skip
    assert rows[0].prompt == messages


@pytest.mark.parametrize("why", ["a failing prompt write never loses its trace row"])
def test_a_prompt_that_cannot_be_kept_never_costs_the_trace_row(tmp_path, monkeypatch, why) -> None:
    from vesper.memory import traces

    monkeypatch.setattr(traces, "_PROMPT_SQL", "INSERT INTO no_such_table VALUES (?, ?, ?, ?)")
    record = turn("hi", prompt=({"role": "user", "content": "hi"},))
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        writer.submit(record)
        writer.flush()
        assert store.get(record.id) is not None
