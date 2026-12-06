"""`ask` end to end against fake providers: every request is traced correctly."""

import json
import statistics

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, status, vault_with_keys
from vesper.core import orchestrator
from vesper.core.orchestrator import REASK_WINDOW_S, SESSION_GAP_S, ask
from vesper.core.provider_config import GEMINI, GROQ
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.sensitivity import EgressGate


class Harness:
    def __init__(self, db_path, routes):
        self.vault = vault_with_keys()
        self.gate = EgressGate(self.vault.redactor())
        self.recorder = Recorder(routes)
        self.writer = TraceWriter(db_path, redactor=self.gate.redactor)
        self.store = TraceStore(db_path)
        self.client = self.recorder.client()
        self.now = 1_800_000_000.0

    def ask(self, text, on_text=None, advance=0.0, **options):
        self.now += advance
        shown = []
        outcome = ask(
            text,
            providers=[GEMINI, GROQ],
            writer=self.writer,
            store=self.store,
            vault=self.vault,
            gate=self.gate,
            client=self.client,
            on_text=on_text or shown.append,
            clock=lambda: self.now,
            **options,
        )
        self.writer.flush()
        return outcome, "".join(shown)

    def close(self):
        self.client.close()
        self.writer.close()
        self.store.close()


@pytest.fixture
def harness(db_path):
    h = Harness(
        db_path, {GEMINI_HOST: ok("A B-tree ", "is a balanced tree."), GROQ_HOST: ok("groq")}
    )
    yield h
    h.close()


def test_answered_request_is_fully_traced(harness):
    outcome, shown = harness.ask("what is a b-tree")
    assert outcome.status == "answered" and shown == "A B-tree is a balanced tree."

    parent = harness.store.get(outcome.trace_id)
    assert parent["entry_point"] == "cli"
    assert parent["parent_id"] is None
    assert parent["raw_text"] == "what is a b-tree"
    assert parent["executed"] == "gemini/gemini-3.5-flash-lite"
    assert parent["tier"] == "hosted"
    assert (parent["tokens_in"], parent["tokens_out"], parent["cost_usd"]) == (5, 7, 0.0)
    assert parent["output_text"] == "A B-tree is a balanced tree."
    assert parent["output_preview"] == "A B-tree is a balanced tree."
    assert parent["output_hash"] and parent["text_hash"]
    assert parent["propensity"] == 1.0
    assert parent["resolution_path"] == "none"
    assert parent["sensitivity"] == parent["retention_class"] == "NORMAL"
    assert parent["error"] is None
    assert set(parent["latency_by_stage"]) == {
        "4_sensitivity", "5_session", "11_cost", "13_execution", "13_first_word",
    }  # fmt: skip
    assert parent["route"] == "model"
    assert parent["cost_detail"]["estimates_usd"] == {
        "gemini/gemini-3.5-flash-lite": 0.0, "groq/openai/gpt-oss-120b": 0.0,
    }  # fmt: skip
    assert parent["cost_detail"]["refused"] == []

    (attempt,) = harness.store.children(outcome.trace_id)
    assert attempt["executed"] == "gemini/gemini-3.5-flash-lite"
    assert attempt["error"] is None
    assert attempt["tokens_in"] is None and attempt["cost_usd"] is None  # no double counting


def test_failover_records_every_attempt(db_path):
    h = Harness(db_path, {GEMINI_HOST: status(429), GROQ_HOST: ok("from groq")})
    try:
        outcome, shown = h.ask("what is a b-tree")
        assert shown == "from groq"
        assert h.store.get(outcome.trace_id)["executed"] == "groq/openai/gpt-oss-120b"
        attempts = h.store.children(outcome.trace_id)
        assert [a["executed"].split("/")[0] for a in attempts] == ["gemini", "groq"]
        assert "429" in attempts[0]["error"] and attempts[1]["error"] is None
        # The circuit breaker reads the kind of each failure from these rows.
        assert attempts[0]["params_json"] == {"error_kind": "http_429", "emitted_chars": 0}
        assert attempts[1]["params_json"]["error_kind"] is None
    finally:
        h.close()


def test_a_provider_failing_three_times_running_is_skipped_on_the_next_ask(db_path):
    h = Harness(db_path, {GEMINI_HOST: status(503), GROQ_HOST: ok("from groq")})
    try:
        for _ in range(3):
            h.ask("what is a b-tree", advance=60 * 60)  # separate sessions, real failures
        before = len(h.recorder.requests)
        outcome, shown = h.ask("what is a heap", advance=60 * 60)
        assert shown == "from groq"
        assert h.recorder.hosts()[before:] == [GROQ_HOST]  # gemini skipped, nothing sent
        skipped = h.store.children(outcome.trace_id)[0]
        assert skipped["params_json"]["error_kind"] == "circuit_open"
    finally:
        h.close()


def test_critical_request_is_refused_masked_and_never_sent(harness, db_path):
    outcome, shown = harness.ask("is 4111 1111 1111 1111 still valid?")
    assert outcome.status == "blocked" and shown == ""
    assert harness.recorder.requests == []
    parent = harness.store.get(outcome.trace_id)
    assert parent["raw_text"] == "is [PII:payment_card] still valid?"
    assert parent["sensitivity"] == "CRITICAL"
    reason = parent["outcome_reason"]
    assert "gemini accepts NORMAL" in reason and "groq accepts NORMAL" in reason
    assert parent["outcome"] == "blocked" and parent["error"] is None  # a refusal, not a failure
    assert harness.store.children(outcome.trace_id) == []
    harness.writer.flush()
    assert b"4111 1111 1111 1111" not in db_path.read_bytes()


def test_high_request_is_refused_but_kept_locally(harness):
    outcome, _ = harness.ask("draft a reply to priya@example.com")
    assert outcome.status == "blocked"
    parent = harness.store.get(outcome.trace_id)
    assert parent["sensitivity"] == "HIGH"
    assert parent["raw_text"] == "draft a reply to priya@example.com"  # local disk only


def test_secret_in_a_question_never_leaves_or_lands_on_disk(harness, db_path):
    outcome, _ = harness.ask("why does fake-groq-key-000222 fail?")
    assert outcome.status == "blocked"
    assert harness.recorder.requests == []
    assert b"fake-groq-key-000222" not in db_path.read_bytes()


def test_follow_up_within_the_session_signals_the_previous_request(harness):
    first, _ = harness.ask("what is a b-tree")
    second, _ = harness.ask("how is it different from a binary tree", advance=90)
    assert second.session_id == first.session_id
    signals = harness.store.get(first.trace_id)["implicit_signals"]
    assert signals == {"next_request_after_s": 90.0}


def test_same_question_again_is_a_re_ask(harness):
    first, _ = harness.ask("What is a B-tree?")
    harness.ask("what is a  b-tree?", advance=REASK_WINDOW_S - 1)
    assert harness.store.get(first.trace_id)["implicit_signals"]["re_asked"] is True


def test_the_same_question_put_to_several_models_on_purpose_is_not_a_re_ask(harness):
    first, _ = harness.ask("what is a b-tree")
    second, _ = harness.ask("what is a b-tree", advance=5, signal_previous=False)
    assert second.session_id == first.session_id  # still one session
    assert harness.store.get(first.trace_id)["implicit_signals"] is None


def test_a_request_from_the_shell_is_traced_as_the_shell(harness):
    outcome, _ = harness.ask("what is a b-tree", entry_point="shell")
    assert harness.store.get(outcome.trace_id)["entry_point"] == "shell"


def test_one_front_door_does_not_signal_across_another(harness):
    """Typing at the shell after a typed command is not a follow-up to it: each surface
    keeps its own thread, so the signals stay about one conversation."""
    typed, _ = harness.ask("what is a b-tree")
    harness.ask("what is a b-tree", advance=5, entry_point="shell")
    assert harness.store.get(typed.trace_id)["implicit_signals"] is None


def test_long_gap_starts_a_new_session_without_signals(harness):
    first, _ = harness.ask("what is a b-tree")
    second, _ = harness.ask("what is a b-tree", advance=SESSION_GAP_S + 1)
    assert second.session_id != first.session_id
    assert harness.store.get(first.trace_id)["implicit_signals"] is None


def test_ctrl_c_mid_answer_keeps_partial_text_and_signal(harness):
    def interrupt_after_first_piece(piece):
        raise KeyboardInterrupt

    outcome, _ = harness.ask("what is a b-tree", on_text=interrupt_after_first_piece)
    assert outcome.status == "cancelled"
    parent = harness.store.get(outcome.trace_id)
    assert parent["outcome"] == "cancelled" and parent["outcome_reason"] == "cancelled by user"
    assert parent["error"] is None
    assert parent["implicit_signals"] == {"cancelled": True}


def test_session_lookup_fits_the_stage_5_budget(harness):
    for i in range(6):
        harness.ask(f"question number {i}", advance=5)
    rows = (
        harness.store._conn()
        .execute("SELECT latency_by_stage FROM traces WHERE parent_id IS NULL ORDER BY ts")
        .fetchall()
    )
    import json

    session_ms = [json.loads(row[0])["5_session"] for row in rows[1:]]  # skip the first
    assert statistics.median(session_ms) < 5, session_ms


# ------------------------------------------------------------------ persona (2026-10-03)
def test_every_answer_carries_vespers_persona_first(harness):
    harness.ask("what is a b-tree")
    body = json.loads(harness.recorder.requests[0].content)
    assert body["messages"][0] == {"role": "system", "content": orchestrator.PERSONA}
    assert body["messages"][-1] == {"role": "user", "content": "what is a b-tree"}


def test_what_vesper_can_do_follows_the_persona(db_path):
    from vesper.memory.traces import TraceRecord

    h = Harness(db_path, {GEMINI_HOST: ok("short"), GROQ_HOST: ok("x")})
    try:
        answerer = orchestrator.ModelAnswerer(
            providers=[GEMINI, GROQ], vault=h.vault, client=h.client, on_text=lambda piece: None
        )
        orchestrator._answer_with_model(
            TraceRecord(entry_point="cli"), "can you read my mail",
            h.gate.classify("can you read my mail"), answerer, h.store, h.gate,
            abilities="vesper's own tools can read your Gmail.",
        )  # fmt: skip
        body = json.loads(h.recorder.requests[0].content)
        assert body["messages"][0]["content"] == orchestrator.PERSONA
        assert body["messages"][1]["content"] == "vesper's own tools can read your Gmail."
        assert body["messages"][-1]["content"] == "can you read my mail"
    finally:
        h.close()


def test_a_spoken_answer_carries_both_system_messages_in_order(db_path):
    """`entry_point = voice` routes here with ``spoken=True`` (orchestrator.py's router call);
    driving the shared helper directly is the precise seam for the message order itself."""
    from vesper.memory.traces import TraceRecord

    h = Harness(db_path, {GEMINI_HOST: ok("short"), GROQ_HOST: ok("x")})
    try:
        record = TraceRecord(entry_point="voice")
        answerer = orchestrator.ModelAnswerer(
            providers=[GEMINI, GROQ], vault=h.vault, client=h.client, on_text=lambda piece: None
        )
        orchestrator._answer_with_model(
            record, "what is a b-tree", h.gate.classify("what is a b-tree"), answerer, h.store,
            h.gate, spoken=True,
        )  # fmt: skip
        body = json.loads(h.recorder.requests[0].content)
        roles = [m["role"] for m in body["messages"]]
        assert roles == ["system", "system", "user"]
        assert body["messages"][0]["content"] == orchestrator.PERSONA
        assert body["messages"][1]["content"] == orchestrator.SPOKEN_ANSWER
    finally:
        h.close()
