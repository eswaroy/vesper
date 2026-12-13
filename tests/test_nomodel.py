"""The first run with no key and no local model: a sentence, never the cascade's last error."""

from types import SimpleNamespace

import pytest

from vesper.core import nomodel


@pytest.fixture(autouse=True)
def no_local_model_installed(monkeypatch):
    """These tests are about a machine without the local model; this one may have it."""
    monkeypatch.setattr(nomodel, "_local_model_installed", lambda: False)


def cascade(*kinds):
    attempts = tuple(SimpleNamespace(error_kind=k) for k in kinds)
    return SimpleNamespace(completion=None, attempts=attempts, blocked=None, error="technical")


def test_no_key_and_no_local_model_is_said_plainly():
    said = nomodel.said(cascade("missing_secret", "missing_secret", "local_unavailable"))
    assert said is not None
    assert "vesper secrets set gemini_api_key" in said
    assert "vesper setup --local-model" in said
    assert "aistudio.google.com" in said
    assert "vesper demo" in said  # what works with no model, shown
    assert "technical" not in said


def test_an_installed_local_model_that_cannot_run_now_keeps_its_reason(monkeypatch):
    """Found running `vesper demo` on the owner's laptop: the memory floor refused the local
    model, and the sentence said no model was set up. Installed, it is never 'not set up'."""
    monkeypatch.setattr(nomodel, "_local_model_installed", lambda: True)
    assert nomodel.said(cascade("missing_secret", "local_unavailable")) is None


def test_a_private_question_is_told_only_the_local_model_can_answer_it():
    """Found drawing the README's picture of `vesper demo`: a card number with no model set up
    was told to add a Gemini key, which would never be sent it. Above NORMAL only the model on
    this machine may answer, so that is the one way said."""
    for level in ("HIGH", "CRITICAL"):
        said = nomodel.said(cascade("missing_secret", "local_unavailable"), sensitivity=level)
        assert said is not None
        assert "vesper setup --local-model" in said
        assert "gemini" not in said.lower() and "key" not in said.lower()
        assert "private" in said
    normal = nomodel.said(cascade("missing_secret", "local_unavailable"), sensitivity="NORMAL")
    assert normal == nomodel.SAID


def test_any_other_failure_keeps_the_real_error():
    assert nomodel.said(cascade("missing_secret", "timeout")) is None
    assert nomodel.said(cascade("rate_limited")) is None
    assert nomodel.said(cascade()) is None
    assert nomodel.said(None) is None


def test_an_answer_is_never_replaced():
    answered = cascade("missing_secret")
    answered.completion = object()
    assert nomodel.said(answered) is None


def test_a_refusal_by_the_gate_is_not_this():
    refused = cascade("missing_secret", "local_unavailable")
    refused.blocked = object()
    assert nomodel.said(refused) is None


def test_the_keyless_question_shows_the_sentence_and_sends_nothing(tmp_path):
    """End to end: an empty vault, the local model refused (conftest), a question asked."""
    from fakes import InMemoryBackend, Recorder
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.core.executor import Executor
    from vesper.core.model_registry import ladder
    from vesper.core.orchestrator import ModelAnswerer, run_request
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.redaction import Redactor
    from vesper.safety.secrets import SecretsVault
    from vesper.safety.sensitivity import EgressGate

    recorder = Recorder({})
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        outcome = run_request(
            "why is the sky blue", registry=Registry.load(embedder=RealisticEmbedder()),
            embedder=RealisticEmbedder(), executor=Executor(runs_root=tmp_path / "runs"),
            writer=writer, store=store, gate=EgressGate(Redactor()), cwd=tmp_path,
            answerer=ModelAnswerer(ladder(), SecretsVault(InMemoryBackend()), recorder.client(),
                                   lambda _: None),
        )  # fmt: skip
        writer.flush()
        row = store.get(outcome.trace_id)
    assert outcome.status == "failed"
    assert outcome.reason == nomodel.SAID
    assert recorder.requests == []  # nothing sent
    assert row["error"] and "gemini_api_key" in row["error"]  # the trace keeps the real error
