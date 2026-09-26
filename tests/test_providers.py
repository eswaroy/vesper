"""Streaming client: parses both providers, fails cleanly, and never skips the gate."""

import dataclasses
import json
import time

import httpx
import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, sse, status, text_events
from vesper.core.provider_config import GEMINI, GROQ
from vesper.core.providers import ProviderError, stream_chat
from vesper.safety.redaction import Redactor
from vesper.safety.secrets import SecretValue
from vesper.safety.sensitivity import EgressBlockedError, EgressGate

KEY = SecretValue("fake-key-0123456789")
GATE = EgressGate(Redactor())
QUESTION = [{"role": "user", "content": "what is a b-tree"}]


def call(recorder, config=GEMINI, messages=QUESTION):
    pieces = []
    with recorder.client() as client:
        completion = stream_chat(
            config, messages, api_key=KEY, gate=GATE, client=client, on_text=pieces.append
        )
    return completion, pieces


def test_streams_text_and_reports_usage():
    recorder = Recorder(
        {
            GEMINI_HOST: ok(
                "A B-tree ", "is balanced.", usage={"prompt_tokens": 8, "total_tokens": 76}
            )
        }
    )
    completion, pieces = call(recorder)
    assert pieces == ["A B-tree ", "is balanced."]
    assert completion.text == "A B-tree is balanced."
    assert (completion.tokens_in, completion.tokens_out) == (8, 68)  # hidden thinking counted
    assert completion.ttft_ms is not None and completion.finish_reason == "stop"


def test_request_shape_and_authorization():
    recorder = Recorder({GROQ_HOST: ok("hi")})
    call(recorder, GROQ)
    request = recorder.requests[0]
    assert str(request.url) == "https://api.groq.com/openai/v1/chat/completions"
    assert request.headers["authorization"] == f"Bearer {KEY.reveal()}"
    body = json.loads(request.content)
    assert body["model"] == GROQ.model
    assert body["stream"] is True
    assert body["stream_options"] == {"include_usage": True}
    assert body["reasoning_effort"] == "low"
    assert body["messages"] == QUESTION


def test_reasoning_text_is_never_shown_as_the_answer():
    events = [
        {
            "choices": [
                {"delta": {"reasoning": "The user wants a greeting.", "channel": "analysis"}}
            ]
        },
        {"choices": [{"delta": {"content": "hello"}}]},
    ]
    recorder = Recorder({GROQ_HOST: lambda r: httpx.Response(200, content=sse(*events))})
    completion, pieces = call(recorder, GROQ)
    assert pieces == ["hello"]
    assert "greeting" not in completion.text


def test_groq_usage_in_x_groq_is_read():
    body = sse(*text_events("ok", x_groq_usage={"prompt_tokens": 78, "total_tokens": 113}))
    recorder = Recorder({GROQ_HOST: lambda r: httpx.Response(200, content=body)})
    completion, _ = call(recorder, GROQ)
    assert (completion.tokens_in, completion.tokens_out) == (78, 35)


def test_prompt_cache_hits_are_read_from_usage():
    usage = {
        "prompt_tokens": 900, "total_tokens": 950, "prompt_tokens_details": {"cached_tokens": 768},
    }  # fmt: skip
    recorder = Recorder({GEMINI_HOST: ok("ok", usage=usage)})
    completion, _ = call(recorder)
    assert completion.cached_tokens_in == 768
    plain, _ = call(Recorder({GEMINI_HOST: ok("ok")}))
    assert plain.cached_tokens_in is None  # not reported is not zero


def test_per_call_fields_are_sent_but_never_replace_the_fixed_ones():
    recorder = Recorder({GROQ_HOST: ok("hi")})
    with recorder.client() as client:
        stream_chat(
            GROQ, QUESTION, api_key=KEY, gate=GATE, client=client, on_text=lambda p: None,
            extra={"max_tokens": 64, "model": "something-else", "stream": False},
        )  # fmt: skip
    body = json.loads(recorder.requests[0].content)
    assert body["max_tokens"] == 64
    assert body["model"] == GROQ.model and body["stream"] is True


def test_missing_usage_leaves_tokens_unknown_not_guessed():
    body = sse(*text_events("ok"))
    recorder = Recorder({GEMINI_HOST: lambda r: httpx.Response(200, content=body)})
    completion, _ = call(recorder)
    assert (completion.tokens_in, completion.tokens_out) == (None, None)


@pytest.mark.parametrize(
    ("code", "body", "fragment"),
    [
        (429, b'[{"error": {"code": 429, "message": "Resource exhausted"}}]', "Resource exhausted"),
        (401, b'{"error": {"message": "Invalid API Key"}}', "Invalid API Key"),
        (503, b"upstream unavailable", "upstream unavailable"),
    ],
)
def test_http_errors_become_provider_errors(code, body, fragment):
    recorder = Recorder({GEMINI_HOST: status(code, body)})
    with pytest.raises(ProviderError) as exc:
        call(recorder)
    assert exc.value.kind == f"http_{code}"
    assert fragment in str(exc.value)
    assert KEY.reveal() not in str(exc.value)


@pytest.mark.parametrize(
    ("error", "kind"),
    [(httpx.ReadTimeout, "timeout"), (httpx.ConnectError, "connection")],
)
def test_network_failures_become_provider_errors(error, kind):
    def raise_error(request):
        raise error("boom", request=request)

    with pytest.raises(ProviderError) as exc:
        call(Recorder({GEMINI_HOST: raise_error}))
    assert exc.value.kind == kind


def test_no_first_word_within_the_deadline_times_out():
    def slow_keepalives():
        for _ in range(50):
            time.sleep(0.02)
            yield b": keep-alive\n\n"

    config = dataclasses.replace(GEMINI, first_token_timeout_s=0.15)
    recorder = Recorder({GEMINI_HOST: lambda r: httpx.Response(200, content=slow_keepalives())})
    started = time.perf_counter()
    with pytest.raises(ProviderError) as exc:
        call(recorder, config)
    assert exc.value.kind == "timeout"
    assert time.perf_counter() - started < 0.6


def test_error_mid_stream_keeps_the_partial_text():
    events = [
        {"choices": [{"delta": {"content": "Half an "}}]},
        {"error": {"message": "overloaded"}},
    ]
    recorder = Recorder(
        {GEMINI_HOST: lambda r: httpx.Response(200, content=sse(*events, done=False))}
    )
    pieces = []
    with pytest.raises(ProviderError) as exc, recorder.client() as client:
        stream_chat(GEMINI, QUESTION, api_key=KEY, gate=GATE, client=client, on_text=pieces.append)
    assert exc.value.kind == "stream_error"
    assert exc.value.partial_text == "Half an "
    assert pieces == ["Half an "]


def test_empty_answer_is_an_error():
    events = [{"choices": [{"delta": {}, "finish_reason": "content_filter"}]}]
    recorder = Recorder({GEMINI_HOST: lambda r: httpx.Response(200, content=sse(*events))})
    with pytest.raises(ProviderError) as exc:
        call(recorder)
    assert exc.value.kind == "empty_response"
    assert "content_filter" in str(exc.value)


def test_gate_blocks_before_any_network_call():
    recorder = Recorder({GEMINI_HOST: ok("should never run")})
    with pytest.raises(EgressBlockedError):
        call(recorder, messages=[{"role": "user", "content": "email me at a@example.com"}])
    assert recorder.requests == []
