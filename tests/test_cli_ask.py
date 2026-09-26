"""`vesper ask` and `vesper rate` from the command line."""

import io
import sys

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, status, vault_with_keys
from vesper.cli import ask as ask_cli
from vesper.cli import secrets as secrets_cli
from vesper.cli.main import main
from vesper.memory.traces import TraceStore


@pytest.fixture
def home(monkeypatch, tmp_path):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    vault = vault_with_keys()
    monkeypatch.setattr(secrets_cli, "vault_factory", lambda: vault)
    return tmp_path


def use_providers(monkeypatch, routes):
    recorder = Recorder(routes)
    monkeypatch.setattr(ask_cli, "http_client_factory", recorder.client)
    return recorder


def latest(home):
    with TraceStore(home / "data" / "traces.sqlite") as store:
        return store.latest_request("cli")


def test_ask_streams_the_answer_and_summarises_on_stderr(home, monkeypatch, capsys):
    use_providers(
        monkeypatch, {GEMINI_HOST: ok("B-trees keep ", "data sorted."), GROQ_HOST: ok("x")}
    )
    assert main(["ask", "what", "is", "a", "b-tree"]) == 0
    out = capsys.readouterr()
    assert out.out == "B-trees keep data sorted.\n"
    assert "gemini/gemini-3.5-flash-lite" in out.err and "trace " in out.err
    assert latest(home)["raw_text"] == "what is a b-tree"


def test_question_can_come_from_stdin(home, monkeypatch, capsys):
    use_providers(monkeypatch, {GEMINI_HOST: ok("piped"), GROQ_HOST: ok("x")})
    fake_stdin = io.StringIO("summarise this text\n")
    fake_stdin.isatty = lambda: False
    monkeypatch.setattr(sys, "stdin", fake_stdin)
    assert main(["ask"]) == 0
    assert latest(home)["raw_text"] == "summarise this text"


def test_empty_question_is_a_usage_error(home, monkeypatch, capsys):
    fake_stdin = io.StringIO("")
    fake_stdin.isatty = lambda: True
    monkeypatch.setattr(sys, "stdin", fake_stdin)
    assert main(["ask"]) == 2
    assert "nothing to ask" in capsys.readouterr().err


def test_sensitive_question_exits_3_and_explains(home, monkeypatch, capsys):
    recorder = use_providers(monkeypatch, {GEMINI_HOST: ok("x"), GROQ_HOST: ok("y")})
    assert main(["ask", "mail", "priya@example.com"]) == 3
    err = capsys.readouterr().err
    assert "Not sent" in err and "email" in err and "human reviewers" in err
    assert recorder.requests == []


def test_all_providers_down_exits_1(home, monkeypatch, capsys):
    use_providers(monkeypatch, {GEMINI_HOST: status(503, b"down"), GROQ_HOST: status(500, b"x")})
    assert main(["ask", "hello"]) == 1
    assert "no provider answered" in capsys.readouterr().err


def test_provider_flag_uses_only_that_provider(home, monkeypatch, capsys):
    recorder = use_providers(monkeypatch, {GEMINI_HOST: ok("x"), GROQ_HOST: ok("groq says hi")})
    assert main(["ask", "--provider", "groq", "hello"]) == 0
    assert recorder.hosts() == [GROQ_HOST]
    assert capsys.readouterr().out == "groq says hi\n"


def test_rate_marks_the_latest_question(home, monkeypatch, capsys):
    use_providers(monkeypatch, {GEMINI_HOST: ok("answer"), GROQ_HOST: ok("x")})
    main(["ask", "what is a b-tree"])
    assert main(["rate", "bad"]) == 0
    assert latest(home)["explicit_feedback"] == -1
    assert "Rated bad" in capsys.readouterr().out


def test_rate_by_trace_prefix(home, monkeypatch, capsys):
    use_providers(monkeypatch, {GEMINI_HOST: ok("answer"), GROQ_HOST: ok("x")})
    main(["ask", "first question"])
    first_id = latest(home)["id"]
    main(["ask", "second question"])
    assert main(["rate", "good", "--trace", first_id[:8]]) == 0
    with TraceStore(home / "data" / "traces.sqlite") as store:
        assert store.get(first_id)["explicit_feedback"] == 1


@pytest.mark.parametrize("prefix", ["zz", "ffffffff"])
def test_rate_with_bad_or_unknown_prefix_fails(home, monkeypatch, capsys, prefix):
    use_providers(monkeypatch, {GEMINI_HOST: ok("answer"), GROQ_HOST: ok("x")})
    main(["ask", "a question"])
    assert main(["rate", "good", "--trace", prefix]) == 1


def test_rate_with_no_questions_yet_fails(home, capsys):
    assert main(["rate", "good"]) == 1
    assert "no matching question" in capsys.readouterr().err


def test_the_front_door_explores_and_shadows(home, monkeypatch, capsys):
    from vesper.core.policy import ModelPolicy

    class Always:
        def random(self):
            return 0.0

        def randrange(self, n):
            return 0

    recorder = use_providers(monkeypatch, {GEMINI_HOST: ok("gemini said"), GROQ_HOST: ok("groq")})
    monkeypatch.setattr(ask_cli, "policy_factory", lambda: ModelPolicy(0.05, rng=Always()))
    monkeypatch.setattr(ask_cli, "shadow_rate", 0.0)
    assert main(["ask", "what is a heap"]) == 0
    row = latest(home)
    assert row["propensity"] == 0.05 and row["executed"].startswith("groq/")

    monkeypatch.setattr(ask_cli, "policy_factory", lambda: ModelPolicy(0.0))
    monkeypatch.setattr(ask_cli, "shadow_rate", 1.0)
    assert main(["ask", "what is a trie"]) == 0
    with TraceStore(home / "data" / "traces.sqlite") as store:
        parent = store.latest_request("cli")
        shadows = [r for r in store.children(parent["id"]) if r["is_shadow"]]
    assert parent["propensity"] == 1.0
    assert len(shadows) == 1 and shadows[0]["executed"].startswith("groq/")
    assert recorder.hosts()[-2:] == [GEMINI_HOST, GROQ_HOST]
