"""The stronger model for hard requests (top-tier B6, documents/stronger-model.md).

The owner's Q2 (2026-11-27): a paid model with a low hard cap, NORMAL content only, chosen by
measurement, its key the owner's to store. Asking vesper to think hard routes a request for
reasoning to a model; once the owner has chosen a strong model at a terminal, that model answers
first and the free ladder after it. Providers are recorded fakes; nothing is sent anywhere.
"""

import json
from types import SimpleNamespace

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, status, vault_with_keys
from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.core import strongmodel
from vesper.core.enums import Route, Sensitivity, Tier
from vesper.core.executor import Executor
from vesper.core.governor import Budget, Governor
from vesper.core.model_registry import MODELS, ModelStatus, ladder, record_for
from vesper.core.orchestrator import ModelAnswerer, run_request
from vesper.core.provider_config import DEFAULT_ORDER, PROVIDERS
from vesper.core.resolver import Resolution, Verdict
from vesper.core.router import THINK_REASON, decide_route
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate
from vesper.safety.side_effects import classify

OPENAI_HOST = "api.openai.com"
HARD = "think hard: why is the halting problem undecidable"


# ------------------------------------------------------------------ the candidates
def test_the_candidates_are_paid_priced_normal_only_and_never_in_the_ladder():
    assert set(strongmodel.CANDIDATES) == {"gemini-paid", "openai", "anthropic"}
    for name in strongmodel.CANDIDATES:
        config = PROVIDERS[name]
        assert not config.free_tier and not config.pricing.free  # the governor prices them
        assert config.tier is Tier.HOSTED and config.max_sensitivity is Sensitivity.NORMAL
        assert name not in DEFAULT_ORDER and config not in ladder()  # reached by name only
        record = record_for(config.executed_id)
        assert record is not None and record.status is ModelStatus.CANDIDATE
        assert config.answer_tokens and config.answer_tokens >= 4096  # room to think and answer
        assert config.secret_name.endswith("_api_key")
    assert {r.provider for r in MODELS} == set(PROVIDERS)


def test_each_candidate_is_priced_from_its_vendors_list_of_2026_12_06():
    prices = {name: PROVIDERS[name].pricing for name in strongmodel.CANDIDATES}
    assert (prices["gemini-paid"].input, prices["gemini-paid"].output) == (3.00, 15.00)
    assert (prices["openai"].input, prices["openai"].output) == (2.00, 10.00)
    assert (prices["anthropic"].input, prices["anthropic"].output) == (2.00, 10.00)
    assert PROVIDERS["gemini-paid"].model == "gemini-4-neon"
    assert PROVIDERS["openai"].model == "gpt-6.2-sol"
    assert PROVIDERS["anthropic"].model == "claude-sonnet-5-5"


def test_a_full_answer_from_any_candidate_fits_the_per_request_cap():
    # The governor prices the candidate's own bound: a reasoning model's thinking is output.
    governor = Governor(lambda since: 0.0)
    messages = [{"role": "user", "content": "x" * 4000}]
    for name in strongmodel.CANDIDATES:
        check = governor.check([PROVIDERS[name]], messages)
        assert check.allowed == (PROVIDERS[name],), name
        assert check.estimates_usd[PROVIDERS[name].executed_id] <= Budget().per_request_usd_cap


def test_the_governor_prices_a_candidates_own_answer_bound():
    governor = Governor(lambda since: 0.0)
    config = PROVIDERS["openai"]
    check = governor.check([config], [{"role": "user", "content": "hi"}])
    tokens_in = check.tokens_in_bound
    expected = config.pricing.cost(tokens_in, config.answer_tokens)
    assert check.estimates_usd[config.executed_id] == pytest.approx(expected)


# ------------------------------------------------------------------ the words
@pytest.mark.parametrize(
    "text",
    [
        "think hard: what is the time complexity of binary search",
        "think hard about why quicksort is worst case quadratic",
        "Think carefully and explain why the halting problem is undecidable",
        "take your time and compare raft and paxos",
        "explain why the halting problem is undecidable, think hard",
        "can you think it through: should a cache be write-through or write-back",
        "please reason step by step: how many ways can 8 rooks sit on a chessboard",
        "use your best model to explain transformers",
        "hey vesper, think really hard about this proof",
    ],
)
def test_asking_to_think_hard_is_read(text):
    assert strongmodel.asked(text)


@pytest.mark.parametrize(
    "text",
    [
        "I think hard problems are the fun ones",
        "think about my week",
        "how do I think more carefully",
        "what does take your time mean",
        "which model is best for code",
        "my friends think hard work pays off",
        "",
    ],
)
def test_other_thinking_words_are_not(text):
    assert not strongmodel.asked(text)


# ------------------------------------------------------------------ the router
def nothing_fits():
    return Resolution(Verdict.NO_CAPABILITY, "none", "no capability scored 0.76 or more")


@pytest.mark.parametrize(
    "text",
    [
        "think hard about why quicksort is worst case quadratic",
        "think carefully and explain why the halting problem is undecidable",
        "take your time and compare raft and paxos",
        "use your best model to explain transformers",
        # a word that writes, inside a question, is not an instruction to write
        "think it through: should rows be deduplicated before or after the train test split",
        # a word problem: a statement, then its question, typed without a question mark
        "reason step by step: a tank holds 90 litres and drains 4 a minute, when is it empty",
        "think hard about it and then explain why the proof fails",
    ],
)
def test_asking_to_think_hard_is_a_request_for_a_models_reasoning(text):
    decision = decide_route(nothing_fits(), classify(text), text)
    assert decision.route is Route.MODEL and decision.reason == THINK_REASON


@pytest.mark.parametrize(
    "text",
    [
        "think hard and then delete my temporary files",  # a write: never a model's to do
        "take your time and install pandas for me",
        # the side-effect rules read these at NONE: an instruction all the same
        "think hard and email bob the notes",
        "take your time and book a table for two",
        "think carefully: email bob the notes, when is he free",
        "think hard about it and then email bob the notes",
    ],
)
def test_thinking_hard_never_turns_a_change_into_a_paragraph(text):
    assert decide_route(nothing_fits(), classify(text), text).route is Route.WISH


def test_a_dispatch_and_a_close_call_are_never_overridden():
    spec = SimpleNamespace(id="x.y", capability_class="TOOL")
    dispatched = Resolution(Verdict.DISPATCH, "x.y", "fits", capability=spec)
    text = "think hard and convert notes.md to pdf"
    assert decide_route(dispatched, classify(text), text).route is Route.TOOL
    close = Resolution(Verdict.UNAVAILABLE, "x.y", "fits but cannot run")
    assert decide_route(close, classify(text), text).route is Route.WISH


# ------------------------------------------------------------------ the owner's choice
def keys(*names):
    return set(names).__contains__


def test_nothing_is_chosen_until_the_owner_chooses(tmp_path):
    assert strongmodel.chosen(tmp_path / "strong.json") is None


def test_choosing_keeps_only_a_known_candidate_with_its_key_stored(tmp_path):
    path = tmp_path / "models" / "strong.json"
    with pytest.raises(strongmodel.StrongModelError, match="not one of"):
        strongmodel.choose("gemini", has_secret=keys("gemini_api_key"), path=path)  # a free rung
    with pytest.raises(strongmodel.StrongModelError, match="not one of"):
        strongmodel.choose("local", has_secret=keys(), path=path)
    with pytest.raises(strongmodel.StrongModelError, match="vesper secrets set openai_api_key"):
        strongmodel.choose("openai", has_secret=keys(), path=path)
    assert not path.exists()
    config = strongmodel.choose("openai", has_secret=keys("openai_api_key"), path=path)
    assert config is PROVIDERS["openai"] and strongmodel.chosen(path) is config
    assert json.loads(path.read_text(encoding="utf-8")) == {"provider": "openai"}
    assert strongmodel.clear(path) is True and strongmodel.chosen(path) is None
    assert strongmodel.clear(path) is False


def test_a_setting_that_names_anything_else_chooses_nothing(tmp_path):
    path = tmp_path / "strong.json"
    for written in ('{"provider": "gemini"}', '{"provider": "nope"}', "not json", "[]"):
        path.write_text(written, encoding="utf-8")
        assert strongmodel.chosen(path) is None


# ------------------------------------------------------------------ the request path
@pytest.fixture(scope="module")
def caps():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def world(tmp_path):
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        yield SimpleNamespace(writer=writer, store=store, tmp=tmp_path)


def strong_vault():
    vault = vault_with_keys()
    vault.set("openai_api_key", "fake-openai-key-000333")
    return vault


def ask(world, caps, text, recorder, *, strong=None, entry_point="cli", model=None):
    outcome = run_request(
        text, registry=caps, embedder=RealisticEmbedder(),
        executor=Executor(runs_root=world.tmp / "runs"), writer=world.writer, store=world.store,
        gate=EgressGate(Redactor()), cwd=world.tmp, entry_point=entry_point,
        answerer=ModelAnswerer(ladder(), strong_vault(), recorder.client(), lambda p: None),
        strong=strong, model=model,
    )  # fmt: skip
    world.writer.flush()
    return outcome, world.store.get(outcome.trace_id)


def everyone_up():
    return Recorder({GEMINI_HOST: ok("gemini says"), GROQ_HOST: ok("groq says"),
                     OPENAI_HOST: ok("the strong model says")})  # fmt: skip


def test_without_a_strong_model_asking_to_think_hard_reaches_the_ladder(world, caps):
    calls = everyone_up()
    outcome, row = ask(world, caps, HARD, calls)
    assert outcome.status == "answered" and calls.hosts() == [GEMINI_HOST]
    assert row["route"] == "model" and "model_choice" not in row["decision_detail"]


def test_the_strong_model_answers_first_when_asked_to_think_hard(world, caps):
    calls = everyone_up()
    outcome, row = ask(world, caps, HARD, calls, strong=PROVIDERS["openai"])
    assert outcome.status == "answered" and calls.hosts() == [OPENAI_HOST]
    assert row["executed"] == "openai/gpt-6.2-sol"
    assert row["decision_detail"]["model_choice"] == {
        "picked": "openai", "by": "think_hard", "route": "model", "refused": None}  # fmt: skip
    body = json.loads(calls.requests[0].content)
    assert body["max_completion_tokens"] == PROVIDERS["openai"].answer_tokens
    assert "max_tokens" not in body


def test_when_the_strong_model_fails_the_ladder_answers(world, caps):
    calls = Recorder({GEMINI_HOST: ok("gemini says"), OPENAI_HOST: status(503)})
    outcome, _ = ask(world, caps, HARD, calls, strong=PROVIDERS["openai"])
    assert outcome.status == "answered" and calls.hosts() == [OPENAI_HOST, GEMINI_HOST]


def test_an_ordinary_question_never_reaches_the_strong_model(world, caps):
    calls = everyone_up()
    outcome, _ = ask(world, caps, "why is the halting problem undecidable", calls,
                     strong=PROVIDERS["openai"])  # fmt: skip
    assert outcome.status == "answered" and calls.hosts() == [GEMINI_HOST]


def test_a_personal_request_never_leaves_for_the_strong_model(world, caps):
    calls = everyone_up()
    outcome, _ = ask(world, caps, "think hard about what to do about my back pain", calls,
                     strong=PROVIDERS["openai"])  # fmt: skip
    assert OPENAI_HOST not in calls.hosts() and GEMINI_HOST not in calls.hosts()


def test_only_a_persons_own_front_door_reaches_the_strong_model(world, caps):
    for door in ("trigger:x", "schedule", "mcp", "api"):
        calls = everyone_up()
        ask(world, caps, HARD, calls, strong=PROVIDERS["openai"], entry_point=door)
        assert OPENAI_HOST not in calls.hosts(), door


def test_the_persons_own_pick_on_the_page_wins(world, caps):
    calls = everyone_up()
    outcome, row = ask(world, caps, HARD, calls, strong=PROVIDERS["openai"], entry_point="ui",
                       model="groq")  # fmt: skip
    assert calls.hosts() == [GROQ_HOST] and row["decision_detail"]["model_choice"]["by"] == "person"


def test_a_strong_answer_is_never_cached_or_served_from_the_cache(world, caps):
    from vesper.memory.cache import AnswerCache

    cache = AnswerCache(world.store)
    for _ in range(2):
        calls = everyone_up()
        outcome = run_request(
            HARD, registry=caps, embedder=RealisticEmbedder(),
            executor=Executor(runs_root=world.tmp / "runs"), writer=world.writer,
            store=world.store, gate=EgressGate(Redactor()), cwd=world.tmp, entry_point="cli",
            answerer=ModelAnswerer(ladder(), strong_vault(), calls.client(), lambda p: None),
            strong=PROVIDERS["openai"], cache=cache,
        )  # fmt: skip
        world.writer.flush()
        assert outcome.status == "answered" and calls.hosts() == [OPENAI_HOST]


# ------------------------------------------------------------------ the session and the terminal
def test_tests_never_read_the_owners_choice():
    assert "strong-home" in str(strongmodel.default_path())


def test_a_session_reads_the_owners_choice_each_time(monkeypatch):
    from vesper.cli import request as request_cli

    assert request_cli._strong() is None
    strongmodel.choose("openai", has_secret=keys("openai_api_key"))
    assert request_cli._strong() is PROVIDERS["openai"]


@pytest.fixture
def home(monkeypatch, tmp_path):
    from vesper.cli import secrets as secrets_cli

    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    vault = strong_vault()
    monkeypatch.setattr(secrets_cli, "vault_factory", lambda: vault)
    return vault


def at_a_terminal(monkeypatch):
    import io
    import sys

    stdin, stdout = io.StringIO(""), io.StringIO()
    stdin.isatty = stdout.isatty = lambda: True
    monkeypatch.setattr(sys, "stdin", stdin)
    monkeypatch.setattr(sys, "stdout", stdout)
    return stdout


def test_choosing_is_typed_at_a_terminal_only(home, capsys):
    from vesper.cli.main import main

    assert main(["models", "strong", "openai"]) == 2
    assert "typed at a terminal" in capsys.readouterr().out
    assert strongmodel.chosen() is None


def test_the_owner_chooses_and_switches_off_at_a_terminal(home, monkeypatch, capsys):
    from vesper.cli.main import main

    screen = at_a_terminal(monkeypatch)
    assert main(["models", "strong", "anthropic"]) == 1  # no key stored for it
    assert "vesper secrets set anthropic_api_key" in screen.getvalue()
    assert main(["models", "strong", "openai"]) == 0
    assert strongmodel.chosen() is PROVIDERS["openai"]
    monkeypatch.undo()
    assert main(["models", "strong", "off"]) == 0  # switching off loosens nothing: anywhere
    assert strongmodel.chosen() is None


def test_the_models_list_shows_the_stronger_models_and_the_choice(home, capsys):
    from vesper.cli.main import main

    strongmodel.choose("openai", has_secret=keys("openai_api_key"))
    assert main(["models"]) == 0
    out = capsys.readouterr().out
    assert "Stronger models" in out and "gpt-6.2-sol" in out and "claude-sonnet-5-5" in out
    assert "chosen: openai" in out
    assert "MISSING: vesper secrets set anthropic_api_key" in out
    assert main(["models", "strong"]) == 0
    assert "openai" in capsys.readouterr().out


# ------------------------------------------------------------------ every path keeps the bound
def test_a_verified_call_sends_the_bound_the_governor_priced():
    from vesper.core.cascade import Check, run_verified

    calls = everyone_up()
    result = run_verified(
        [PROVIDERS["openai"]], [{"role": "user", "content": "hi"}], lambda text: Check(True),
        vault=strong_vault(), gate=EgressGate(Redactor()), client=calls.client(),
        extra={"max_tokens": 500},
    )  # fmt: skip
    body = json.loads(calls.requests[0].content)
    assert result.succeeded and "max_tokens" not in body
    assert body["max_completion_tokens"] == PROVIDERS["openai"].answer_tokens


def test_no_reader_is_asked_before_the_model_that_answers(world, caps):
    calls = everyone_up()
    outcome = run_request(
        "take your time and compare raft and paxos", registry=caps, embedder=RealisticEmbedder(),
        executor=Executor(runs_root=world.tmp / "runs"), writer=world.writer, store=world.store,
        gate=EgressGate(Redactor()), cwd=world.tmp, entry_point="voice", understand=True,
        answerer=ModelAnswerer(ladder(), strong_vault(), calls.client(), lambda p: None),
        strong=PROVIDERS["openai"],
    )  # fmt: skip
    assert outcome.status == "answered" and calls.hosts() == [OPENAI_HOST]


def test_the_explorer_says_why_the_stronger_model_answered(world, caps):
    from vesper.memory import explorer

    _, row = ask(world, caps, HARD, everyone_up(), strong=PROVIDERS["openai"])
    assert "the words asked to think hard" in explorer.model_choice_line(row["decision_detail"])
    picked = {"model_choice": {"picked": "groq", "by": "person", "route": "model"}}
    assert "picked by the person" in explorer.model_choice_line(picked)


def test_connectors_lists_every_model_key():
    from vesper.core import connectors

    hosted = {config.secret_name for config in PROVIDERS.values() if config.secret_name}
    assert {secret for secret, _ in connectors.PROVIDERS} == hosted
