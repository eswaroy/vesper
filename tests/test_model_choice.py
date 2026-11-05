"""The selectable-model contract (2026-10-07, documents/local-models-decision.md, decision 3).

`model_registry.selectable()` is the web page's picker list; `run_request(model=...)` honours a
pick from `ui` / `ui_voice` only, for the answer only: one model, no fallback, never cached,
never past the egress gate, traced. Providers are recorded fakes; the local model a fake too.
"""

from types import SimpleNamespace

import pytest

import vesper.core.model_registry as registry_module
from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, status, vault_with_keys
from test_local_llm import FakeLocal
from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.core import local_llm
from vesper.core.enums import Sensitivity, Tier
from vesper.core.executor import Executor
from vesper.core.model_registry import PICKABLE_ENTRY_POINTS, ladder, pick, selectable
from vesper.core.orchestrator import ModelAnswerer, _answering, run_request
from vesper.core.policy import DETERMINISTIC
from vesper.core.provider_config import DEFAULT_ORDER, GROQ, PROVIDERS, ProviderConfig
from vesper.memory.cache import AnswerCache
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate

KEYS = {"id", "label", "model", "where", "rung", "status", "specialties", "accepts", "available",
        "why_unavailable"}  # fmt: skip
QUESTION = "what is the time complexity of binary search"
PERSONAL = "what should I do about my back pain"  # a personal health matter: HIGH (test_router)


# ------------------------------------------------------------------ the list
def test_the_list_is_every_provider_ladder_first_with_the_contracts_fields():
    entries = selectable()
    assert [e["id"] for e in entries[: len(DEFAULT_ORDER)]] == list(DEFAULT_ORDER)
    assert {e["id"] for e in entries} == set(PROVIDERS)
    assert all(set(e) == KEYS for e in entries)
    by = {e["id"]: e for e in entries}
    assert by["gemini"]["where"] == "hosted" and by["gemini"]["accepts"] == "NORMAL only"
    assert by["local-olmo2-1b"]["where"] == "local" and by["local-olmo2-1b"]["accepts"] == "any"
    assert by["local-olmo2-1b"]["specialties"] == ["math"]
    assert by["local-olmo2-1b"]["status"] == "candidate" and by["local"]["status"] == "production"
    assert by["gemini"]["label"] == "Gemini 3.5 Flash-Lite (Google, free tier)"


def test_the_list_says_why_a_model_cannot_be_picked_now(tmp_path, monkeypatch):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))  # no models/ folder here
    by = {e["id"]: e for e in selectable(offline=True)}
    assert not by["gemini"]["available"] and by["gemini"]["why_unavailable"] == "vesper is offline"
    assert by["local"]["why_unavailable"] == "its files are not in models/qwen3.5-gguf-local"
    family = local_llm.GEMMA3
    (tmp_path / "models" / family.folder).mkdir(parents=True)
    (tmp_path / "models" / family.folder / family.variants[0].file).write_bytes(b"x")
    keys = {"gemini_api_key"}
    by = {e["id"]: e for e in selectable(has_secret=keys.__contains__)}
    assert by["local-gemma3-1b"]["available"] and by["gemini"]["available"]
    assert by["groq"]["why_unavailable"] == "no key stored: vesper secrets set groq_api_key"


def test_a_provider_added_to_the_pins_appears_with_nothing_else_changed(monkeypatch):
    extra = ProviderConfig("newhost", "https://api.example.com/v1", "newhost_key", "m-1",
                           Tier.HOSTED, Sensitivity.NORMAL, True, label="New host")  # fmt: skip
    monkeypatch.setattr(registry_module, "PROVIDERS", {**PROVIDERS, "newhost": extra})
    entry = selectable()[-1]
    assert entry["id"] == "newhost" and entry["label"] == "New host"
    assert entry["status"] == "unregistered" and entry["rung"] is None


def test_a_pick_comes_only_from_the_page_and_names_a_known_model():
    # the page, typed or spoken into on the laptop, or typed into on the paired phone (2026-10-18)
    # or spoken into it with push-to-talk (2026-10-19)
    assert {"ui", "ui_voice", "ui_remote", "ui_remote_voice"} == PICKABLE_ENTRY_POINTS
    assert pick("local-olmo2-1b", "ui_voice") is PROVIDERS["local-olmo2-1b"]
    assert pick("groq", "ui_remote") is PROVIDERS["groq"]
    assert pick("groq", "ui_remote_voice") is PROVIDERS["groq"]
    for door in ("cli", "shell", "voice", "hotkey", "api", "trigger:x"):
        with pytest.raises(ValueError, match="web page only"):
            pick("gemini", door)
    with pytest.raises(ValueError, match="not a model vesper knows"):
        pick("gpt-5", "ui")


def test_a_pick_narrows_the_answerer_to_that_one_model_and_nothing_else():
    ladder_answerer = ModelAnswerer(ladder(), vault_with_keys(), None, print)
    same, why = _answering(ladder_answerer, ladder_answerer, None, offline=None)
    assert same is ladder_answerer and why == ""
    picked, why = _answering(ladder_answerer, ladder_answerer, GROQ, offline=None)
    assert picked.providers == (GROQ,) and picked.policy is DETERMINISTIC and picked.shadow is None
    assert why == "" and picked.vault is ladder_answerer.vault
    nobody, why = _answering(None, ladder_answerer, GROQ, offline="forced")
    assert nobody is None and "offline" in why
    local = PROVIDERS["local-gemma3-1b"]
    offline_local, why = _answering(None, ladder_answerer, local, offline="forced")
    assert offline_local.providers == (local,) and why == ""


# ------------------------------------------------------------------ the request path
@pytest.fixture(scope="module")
def caps():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def world(tmp_path):
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        yield SimpleNamespace(writer=writer, store=store, tmp=tmp_path)


def ask(world, caps, text, recorder, *, model=None, entry_point="ui", offline=False, cache=False,
        now=None):  # fmt: skip
    clock = (lambda: now) if now is not None else __import__("time").time
    outcome = run_request(
        text, registry=caps, embedder=RealisticEmbedder(),
        executor=Executor(runs_root=world.tmp / "runs"), writer=world.writer, store=world.store,
        gate=EgressGate(Redactor()), cwd=world.tmp, entry_point=entry_point, clock=clock,
        answerer=ModelAnswerer(ladder(), vault_with_keys(), recorder.client(), lambda p: None),
        cache=AnswerCache(world.store, clock=clock) if cache else None, offline=offline,
        model=model,
    )  # fmt: skip
    world.writer.flush()
    return outcome, world.store.get(outcome.trace_id)


def both_up():
    return Recorder({GEMINI_HOST: ok("gemini says"), GROQ_HOST: ok("groq says")})


def test_without_a_pick_the_page_gets_the_ladder(world, caps):
    calls = both_up()
    outcome, row = ask(world, caps, QUESTION, calls)
    assert outcome.status == "answered" and calls.hosts() == [GEMINI_HOST]
    assert "model_choice" not in row["decision_detail"]


def test_a_picked_model_answers_alone_and_the_trace_says_the_person_chose(world, caps):
    calls = both_up()
    outcome, row = ask(world, caps, QUESTION, calls, model="groq")
    assert outcome.status == "answered" and calls.hosts() == [GROQ_HOST]
    assert row["decision_detail"]["model_choice"] == {
        "picked": "groq", "by": "person", "route": "model", "refused": None}  # fmt: skip
    assert row["executed"].startswith("groq/")
    assert row["propensity"] == 1.0  # the person's choice, not an exploration


def test_the_explorer_explains_a_pick_from_its_row(world, caps):
    from vesper.memory import explorer
    from vesper.memory import sqlite as db

    outcome, _ = ask(world, caps, QUESTION, both_up(), model="groq")
    conn = db.connect(world.store.db_path, read_only=True)
    try:
        text = explorer.explain(explorer.tree(conn, explorer.find(conn, outcome.trace_id[:8])),
                                show_text=False)  # fmt: skip
    finally:
        conn.close()
    assert "groq, picked by the person (route model)" in text


def test_a_picked_model_that_fails_has_no_fallback(world, caps):
    calls = Recorder({GEMINI_HOST: ok("gemini says"), GROQ_HOST: status(503)})
    outcome, _ = ask(world, caps, QUESTION, calls, model="groq", entry_point="ui_voice")
    assert outcome.status == "failed" and GEMINI_HOST not in calls.hosts()


def test_a_picked_specialist_answers_on_this_machine(world, caps, monkeypatch):
    local = FakeLocal()
    monkeypatch.setattr(local_llm, "shared", lambda: local)
    calls = Recorder({"127.0.0.1": ok("Two odd numbers are 2a+1 and 2b+1."), GEMINI_HOST: ok("x")})
    question = "explain why the sum of two odd numbers is even"
    outcome, row = ask(world, caps, question, calls, model="local-olmo2-1b")
    assert outcome.status == "answered" and calls.hosts() == ["127.0.0.1"]
    assert local.models == ["olmo-2-0425-1b-instruct"]
    assert row["executed"] == "local-olmo2-1b/olmo-2-0425-1b-instruct"


def test_arithmetic_is_computed_exactly_whatever_model_is_picked(world, caps, monkeypatch):
    """W09: a calculation the rules read is calc.evaluate's; a picked model answers only what a
    model would have answered, and never substitutes a number."""
    local = FakeLocal()
    monkeypatch.setattr(local_llm, "shared", lambda: local)
    calls = Recorder({"127.0.0.1": ok("143"), GEMINI_HOST: ok("x")})
    outcome, row = ask(world, caps, "what is 12 times 12", calls, model="local-olmo2-1b")
    assert outcome.status == "executed" and calls.requests == [] and local.models == []
    assert outcome.execution.result["result"] == "144"


def test_a_hosted_pick_never_takes_a_personal_request_off_the_machine(world, caps):
    calls = both_up()
    outcome, _ = ask(world, caps, PERSONAL, calls, model="gemini")
    assert outcome.status == "blocked" and calls.requests == []
    assert "you picked Gemini 3.5 Flash-Lite" in outcome.reason


def test_offline_a_hosted_pick_is_refused_and_says_so(world, caps):
    calls = both_up()
    outcome, row = ask(world, caps, QUESTION, calls, model="gemini", offline=True)
    assert calls.requests == [] and outcome.status != "answered"
    assert "vesper is offline" in outcome.reason
    assert "offline" in row["decision_detail"]["model_choice"]["refused"]


def test_a_pick_from_another_front_door_is_refused_before_anything_runs(world, caps):
    calls = both_up()
    with pytest.raises(ValueError, match="web page only"):
        ask(world, caps, QUESTION, calls, model="groq", entry_point="cli")
    assert calls.requests == [] and world.store.latest_request("cli") is None


def test_a_picked_answer_is_never_served_from_or_into_the_cache(world, caps):
    calls, now = both_up(), 1_800_000_000.0
    ladders, _ = ask(world, caps, QUESTION, calls, cache=True, now=now)  # cached
    _, picked = ask(world, caps, QUESTION, calls, model="groq", cache=True, now=now + 3600)
    assert picked["route"] == "model" and calls.hosts()[-1] == GROQ_HOST  # not the cached one
    world.store.forget(ladders.trace_id)  # only the picked answer is left to serve
    _, later = ask(world, caps, QUESTION, calls, cache=True, now=now + 7200)
    assert later["route"] == "model" and calls.hosts()[-1] == GEMINI_HOST  # groq's not served
    _, again = ask(world, caps, QUESTION, calls, cache=True, now=now + 10800)
    assert again["route"] == "cache"  # the ladder's own answer is cached as before


def test_run_in_session_hands_the_pick_to_the_request_path(monkeypatch):
    from vesper.cli import request as request_cli

    seen = {}
    monkeypatch.setattr("vesper.core.orchestrator.run_request",
                        lambda text, **kwargs: seen.update(kwargs) or "outcome")  # fmt: skip
    session = SimpleNamespace(registry=None, embedder=None, executor=None, writer=None,
                              store=None, gate=None, journal=None, entry_point="ui")  # fmt: skip
    result = request_cli.run_in_session(session, "hello", answerer=object(), model="local")
    assert result == "outcome" and seen["model"] == "local"
