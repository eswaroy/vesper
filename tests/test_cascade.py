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
from vesper.core.cascade import run_cascade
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
