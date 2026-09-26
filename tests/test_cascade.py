"""Provider fallback: switch before the first word, never after."""

import dataclasses
import time

import httpx

from fakes import (
    GEMINI_HOST,
    GROQ_HOST,
    InMemoryBackend,
    Recorder,
    ok,
    sse,
    status,
    vault_with_keys,
)
from vesper.core.cascade import Check, TraceBreaker, run_cascade, run_verified
from vesper.core.provider_config import GEMINI, GROQ
from vesper.safety.redaction import Redactor
from vesper.safety.secrets import SecretsVault
from vesper.safety.sensitivity import EgressGate

GATE = EgressGate(Redactor())
QUESTION = [{"role": "user", "content": "what is a b-tree"}]


def cascade(recorder, providers=(GEMINI, GROQ), vault=None, messages=QUESTION):
    shown = []
    with recorder.client() as client:
        result = run_cascade(
            providers, messages, vault=vault or vault_with_keys(), gate=GATE,
            client=client, on_text=shown.append,
        )  # fmt: skip
    return result, "".join(shown)


def test_primary_answers():
    result, shown = cascade(Recorder({GEMINI_HOST: ok("answer"), GROQ_HOST: ok("unused")}))
    assert result.answered and result.completion.provider == "gemini"
    assert shown == "answer"
    assert [a.error_kind for a in result.attempts] == [None]


def test_rate_limited_primary_falls_back():
    recorder = Recorder({GEMINI_HOST: status(429), GROQ_HOST: ok("from groq")})
    result, shown = cascade(recorder)
    assert result.completion.provider == "groq"
    assert shown == "from groq"
    assert [(a.provider, a.error_kind) for a in result.attempts] == [
        ("gemini", "http_429"),
        ("groq", None),
    ]


def test_missing_key_skips_to_the_next_provider():
    vault = SecretsVault(InMemoryBackend())
    vault.set("groq_api_key", "fake-groq-key-000222")
    recorder = Recorder({GEMINI_HOST: ok("unused"), GROQ_HOST: ok("from groq")})
    result, _ = cascade(recorder, vault=vault)
    assert result.completion.provider == "groq"
    assert result.attempts[0].error_kind == "missing_secret"
    assert recorder.hosts() == [GROQ_HOST]


def test_slow_primary_falls_back_before_printing_anything():
    def slow(request):
        def body():
            for _ in range(50):
                time.sleep(0.02)
                yield b": keep-alive\n\n"

        return httpx.Response(200, content=body())

    fast_timeout = dataclasses.replace(GEMINI, first_token_timeout_s=0.1)
    result, shown = cascade(
        Recorder({GEMINI_HOST: slow, GROQ_HOST: ok("quick")}), (fast_timeout, GROQ)
    )
    assert result.completion.provider == "groq"
    assert shown == "quick"
    assert result.attempts[0].error_kind == "timeout"


def test_never_falls_back_after_text_was_shown():
    events = [{"choices": [{"delta": {"content": "Half "}}]}, {"error": {"message": "overloaded"}}]
    recorder = Recorder(
        {
            GEMINI_HOST: lambda r: httpx.Response(200, content=sse(*events, done=False)),
            GROQ_HOST: ok("a second, different answer"),
        }
    )
    result, shown = cascade(recorder)
    assert not result.answered
    assert shown == "Half "
    assert result.partial_text == "Half "
    assert recorder.hosts() == [GEMINI_HOST]  # groq was never called


def test_all_providers_failing_reports_every_error():
    recorder = Recorder({GEMINI_HOST: status(503, b"down"), GROQ_HOST: status(500, b"broken")})
    result, _ = cascade(recorder)
    assert not result.answered
    assert "gemini" in result.error and "groq" in result.error
    assert len(result.attempts) == 2


def test_content_above_every_ceiling_is_never_sent():
    recorder = Recorder({GEMINI_HOST: ok("x"), GROQ_HOST: ok("y")})
    result, _ = cascade(
        recorder, messages=[{"role": "user", "content": "card 4111 1111 1111 1111"}]
    )
    assert result.blocked is not None
    assert result.attempts == ()
    assert recorder.requests == []


# ------------------------------------------------------------------ circuit breaker
class FakeRecent:
    def __init__(self, rows):
        self.rows = rows  # newest first

    def __call__(self, executed, limit):
        return [r for r in self.rows if r["executed"] == executed][:limit]


def failed(ts, executed="gemini/gemini-3.5-flash-lite", kind="http_503"):
    return {"executed": executed, "ts": ts, "error": "down", "params_json": {"error_kind": kind}}


def test_breaker_opens_after_three_failures_and_skips_without_sending():
    now = time.time()
    breaker = TraceBreaker(FakeRecent([failed(now - 5), failed(now - 10), failed(now - 20)]))
    recorder = Recorder({GEMINI_HOST: ok("unused"), GROQ_HOST: ok("from groq")})
    shown = []
    with recorder.client() as client:
        result = run_cascade(
            (GEMINI, GROQ), QUESTION, vault=vault_with_keys(), gate=GATE, client=client,
            on_text=shown.append, breaker=breaker,
        )  # fmt: skip
    assert result.completion.provider == "groq"
    assert recorder.hosts() == [GROQ_HOST]  # gemini was never called
    assert result.attempts[0].error_kind == "circuit_open"
    assert "circuit open" in result.attempts[0].error


def test_breaker_half_opens_after_the_cooldown():
    now = time.time()
    rows = [failed(now - 200), failed(now - 210), failed(now - 220)]
    assert TraceBreaker(FakeRecent(rows)).why_open(GEMINI) is None


def test_one_success_among_the_last_three_keeps_it_closed():
    now = time.time()
    success = {"executed": "gemini/gemini-3.5-flash-lite", "ts": now - 7, "error": None,
               "params_json": {"error_kind": None}}  # fmt: skip
    rows = [failed(now - 5), success, failed(now - 10), failed(now - 20)]
    assert TraceBreaker(FakeRecent(rows)).why_open(GEMINI) is None


def test_missing_keys_and_skips_are_not_counted_as_provider_failures():
    now = time.time()
    rows = [failed(now - 1, kind="circuit_open"), failed(now - 2, kind="missing_secret"),
            failed(now - 5), failed(now - 10)]  # fmt: skip
    assert TraceBreaker(FakeRecent(rows)).why_open(GEMINI) is None  # only two real failures


def test_breaker_reads_the_trace_store(db_path):
    from vesper.memory.traces import TraceRecord, TraceStore, TraceWriter

    now = time.time()
    with TraceWriter(db_path) as writer:
        for offset in (5, 10, 20):
            writer.submit(TraceRecord(
                entry_point="cli", parent_id="p", ts=now - offset, error="down",
                executed="gemini/gemini-3.5-flash-lite", params_json={"error_kind": "timeout"},
            ))  # fmt: skip
        writer.flush()
    with TraceStore(db_path) as store:
        assert TraceBreaker(store.recent_provider_attempts).why_open(GEMINI) is not None
        plan = store._conn().execute(  # noqa: SLF001 - checking the query plan
            "EXPLAIN QUERY PLAN SELECT ts, error, params_json FROM traces WHERE executed = ? "
            "AND parent_id IS NOT NULL ORDER BY ts DESC LIMIT 12", ("x",)
        ).fetchall()  # fmt: skip
        assert "idx_traces_executed" in " ".join(row["detail"] for row in plan)


# ------------------------------------------------------------------ verified output
def verified(recorder, check, repairs=1, breaker=None):
    with recorder.client() as client:
        return run_verified(
            (GEMINI, GROQ), QUESTION, check, vault=vault_with_keys(), gate=GATE,
            client=client, repairs=repairs, breaker=breaker,
        )  # fmt: skip


def only(expected, repairable=False):
    def check(text):
        if text == expected:
            return Check(True, value=text.upper())
        return Check(False, f"got {text!r}", repairable=repairable)

    return check


def test_verified_output_accepted_at_the_first_rung():
    result = verified(Recorder({GEMINI_HOST: ok("good"), GROQ_HOST: ok("unused")}), only("good"))
    assert result.succeeded and result.value == "GOOD"
    assert not result.escalated and not result.repaired
    assert result.config == GEMINI


def test_a_repairable_failure_is_repaired_once_at_the_same_rung():
    answers = iter(["bad", "good"])
    recorder = Recorder({GEMINI_HOST: lambda r: ok(next(answers))(r), GROQ_HOST: ok("unused")})
    result = verified(recorder, only("good", repairable=True))
    assert result.succeeded and result.repaired and not result.escalated
    assert recorder.hosts() == [GEMINI_HOST, GEMINI_HOST]
    import json as _json

    repair_messages = _json.loads(recorder.requests[1].content)["messages"]
    assert "rejected: got 'bad'" in repair_messages[-1]["content"]


def test_an_unrepairable_failure_escalates_exactly_one_rung():
    recorder = Recorder({GEMINI_HOST: ok("bad"), GROQ_HOST: ok("good")})
    result = verified(recorder, only("good"))
    assert result.succeeded and result.escalated
    assert "gemini/gemini-3.5-flash-lite: got 'bad'" in result.escalation_reason
    assert result.config == GROQ
    assert recorder.hosts() == [GEMINI_HOST, GROQ_HOST]


def test_a_transport_failure_moves_on_without_counting_as_escalation():
    recorder = Recorder({GEMINI_HOST: status(503), GROQ_HOST: ok("good")})
    result = verified(recorder, only("good"))
    assert result.succeeded and not result.escalated


def test_nothing_passing_surfaces_the_diagnosis():
    recorder = Recorder({GEMINI_HOST: ok("bad"), GROQ_HOST: ok("worse")})
    result = verified(recorder, only("good"))
    assert not result.succeeded
    assert "passed its check" in result.error and "worse" in result.error
    assert [verdict for _, verdict in result.checks] == ["got 'bad'", "got 'worse'"]


def test_verified_output_respects_the_ceiling_and_sends_nothing():
    recorder = Recorder({GEMINI_HOST: ok("x"), GROQ_HOST: ok("y")})
    with recorder.client() as client:
        result = run_verified(
            (GEMINI, GROQ), [{"role": "user", "content": "card 4111 1111 1111 1111"}],
            only("x"), vault=vault_with_keys(), gate=GATE, client=client,
        )  # fmt: skip
    assert result.blocked is not None and recorder.requests == []
