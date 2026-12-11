"""deck.compose: a MODEL step writes the markdown, a TOOL builds the deck, both are verified.

No network: the provider is a MockTransport. pandoc runs for real (it is in .venv).
"""

import json
import re
from types import SimpleNamespace

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
from test_request_path import RealisticEmbedder
from vesper.capabilities.models.slides import compose_slides, egress
from vesper.capabilities.registry import Registry
from vesper.core.cascade import TraceBreaker
from vesper.core.executor import ExecutionStatus, Executor
from vesper.core.governor import Governor
from vesper.core.model_registry import ladder
from vesper.core.model_runtime import ModelRuntime
from vesper.core.orchestrator import ModelAnswerer, run_request
from vesper.core.parameters import _topic
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.sensitivity import EgressGate
from vesper.verify import verify

GOOD = """# Renewable Energy

## What it is
- Energy from sources that replenish
- Sun, wind, water, heat

## Why it matters
- Lower emissions
- Energy security

## Solar power
- Panels turn sunlight into electricity
- Costs have fallen sharply

## Wind power
- Turbines on land and at sea
- Output varies with the weather
"""


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


# ------------------------------------------------------------------ the handler and its check
def test_the_prompt_puts_stable_instructions_first_and_the_topic_last():
    messages = compose_slides.messages({"topic": "renewable energy"})
    assert messages[0]["role"] == "system" and "Markdown" in messages[0]["content"]
    assert messages[-1] == {"role": "user", "content": "Topic: renewable energy"}


def test_parse_unwraps_one_fence_and_refuses_a_preamble():
    assert compose_slides.parse("```markdown\n" + GOOD + "```", {})["markdown"].startswith("# ")
    with pytest.raises(ValueError, match="before the"):
        compose_slides.parse("Sure! Here is your deck:\n" + GOOD, {})
    with pytest.raises(ValueError, match="no '# ' title"):
        compose_slides.parse("just some words", {})


def spec(registry, capability_id):
    return registry.get(capability_id)


@pytest.mark.parametrize(
    ("markdown", "topic", "passes"),
    [
        (GOOD, "renewable energy", True),
        ("# Title\n\n## Only one\n- a point\n", "renewable energy", False),  # too few slides
        (GOOD, "the history of chess", False),  # a deck about something else
    ],
)
def test_the_outline_check(registry, markdown, topic, passes):
    verification = verify(spec(registry, "model.compose_slides"), {"markdown": markdown},
                          {"topic": topic})  # fmt: skip
    assert verification.passed is passes
    if not passes:
        assert verification.repairable


def test_what_leaves_is_the_topic_to_the_ladders_hosts():
    ((what, where),) = egress(topic="renewable energy")
    assert "renewable energy" in what
    assert where == "api.groq.com, generativelanguage.googleapis.com"


# ------------------------------------------------------------------ a step never requested
def test_the_model_step_is_never_offered_to_a_request(registry):
    step = spec(registry, "model.compose_slides")
    assert step.intent.step_only and not step.resolvable
    assert step not in registry.available()


def test_a_step_only_capability_may_not_have_triggers():
    from vesper.capabilities.spec import CapabilitySpec, SpecError

    data = {
        "id": "x.y", "version": "1.0.0", "class": "MODEL", "status": "ACTIVE",
        "intent": {"description": "d", "examples": ["a", "b", "c"], "step_only": True,
                   "triggers": [{"regex": "x"}]},
        "input_schema": {"type": "object", "properties": {}},
        "output_schema": {"type": "object", "properties": {}},
        "side_effects": "NONE", "reversible": True, "confirmation": "AUTO",
        "cost_model": {"money_usd": 0.0}, "verifier": [],
        "handler": {"entrypoint": "vesper.capabilities.models.slides:compose_slides"},
    }  # fmt: skip
    with pytest.raises(SpecError, match="step_only capability cannot have triggers"):
        CapabilitySpec.from_mapping(data)


# ------------------------------------------------------------------ the topic from the words
@pytest.mark.parametrize(
    ("text", "topic"),
    [
        ("make me a presentation about renewable energy", "renewable energy"),
        ("create a slide deck on the history of the internet", "the history of the internet"),
        ("build a short presentation covering the basics of git", "the basics of git"),
        ('make a presentation about "quantum computing" please', "quantum computing"),
        ("make a deck about cats and save it on my desktop", "cats"),
        ("make a presentation about the water cycle for my class", "the water cycle"),
        ("make me a presentation", None),
    ],
)
def test_the_topic_is_read_never_guessed(text, topic):
    assert _topic(text) == topic


# ------------------------------------------------------------------ the MODEL in the executor
def runtime(recorder, store):
    vault = vault_with_keys()
    return ModelRuntime(
        ladder(), vault, EgressGate(vault.redactor()), recorder.client(),
        Governor(store.spend_since), TraceBreaker(store.recent_provider_attempts),
    )  # fmt: skip


def test_a_model_capability_runs_verifies_and_escalates_one_rung(registry, db_path, tmp_path):
    # Rung 1 keeps answering with a preamble (repairable, repaired once, still wrong), so the
    # executor escalates exactly one rung, where the answer passes.
    recorder = Recorder({GEMINI_HOST: ok("Here you go:\n" + GOOD), GROQ_HOST: ok(GOOD)})
    with TraceStore(db_path) as store:
        executor = Executor(runs_root=tmp_path / "runs", models=runtime(recorder, store))
        run = executor.execute(
            spec(registry, "model.compose_slides"), {"topic": "renewable energy"}
        )
    assert run.status is ExecutionStatus.SUCCEEDED, run.reason
    assert run.result["markdown"].startswith("# Renewable Energy")
    assert recorder.hosts() == [GEMINI_HOST, GEMINI_HOST, GROQ_HOST]
    fields = run.as_trace_fields()
    assert fields["escalated"] is True and fields["tier"] == "hosted"
    assert fields["repaired"] is True and fields["cost_usd"] == 0.0
    rows = run.attempt_records(SimpleNamespace(entry_point="cli", id="p", session_id="s",
                                               is_bootstrap=False, sensitivity="NORMAL",
                                               retention_class="NORMAL"))  # fmt: skip
    assert [r.executed.split("/")[0] for r in rows] == ["gemini", "gemini", "groq"]
    assert rows[0].params_json["error_kind"] is None


def test_a_repaired_call_is_charged_for_every_output_it_received(registry, db_path, tmp_path):
    # A paid rung whose first answer is rejected and repaired: both outputs were billed, so
    # both are in the cost and the tokens (the first version counted only the accepted one).
    import dataclasses

    from vesper.core.provider_config import GEMINI, Pricing

    paid = dataclasses.replace(GEMINI, pricing=Pricing(input=1.0, cached_input=0.1, output=2.0))
    recorder = Recorder({GEMINI_HOST: replies("Here you go:\n" + GOOD, GOOD)})
    vault = vault_with_keys()
    with TraceStore(db_path) as store:
        models = ModelRuntime(
            [paid], vault, EgressGate(vault.redactor()), recorder.client(),
            Governor(store.spend_since), TraceBreaker(store.recent_provider_attempts),
        )  # fmt: skip
        run = Executor(runs_root=tmp_path / "runs", models=models).execute(
            spec(registry, "model.compose_slides"), {"topic": "renewable energy"}
        )
    assert run.status is ExecutionStatus.SUCCEEDED and run.model["repaired"]
    one_call = paid.pricing.cost(5, 7)  # the fake usage: 5 tokens in, 12 total
    fields = run.as_trace_fields()
    assert fields["cost_usd"] == pytest.approx(2 * one_call)
    assert (fields["tokens_in"], fields["tokens_out"]) == (10, 14)


def replies(*texts):
    queue = [ok(text) for text in texts]
    return lambda request: queue.pop(0)(request)


# ------------------------------------------------------------------ the whole request
@pytest.fixture
def world(tmp_path):
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        yield SimpleNamespace(writer=writer, store=store, tmp=tmp_path)


def request(world, registry, text, recorder, dry_run=False):
    vault = vault_with_keys()
    outcome = run_request(
        text, registry=registry, embedder=RealisticEmbedder(),
        executor=Executor(runs_root=world.tmp / "runs"), writer=world.writer, store=world.store,
        gate=EgressGate(vault.redactor()), cwd=world.tmp, dry_run=dry_run,
        answerer=ModelAnswerer(ladder(), vault, recorder.client(), lambda piece: None),
    )  # fmt: skip
    world.writer.flush()
    return outcome, world.store.get(outcome.trace_id)


def test_make_me_a_presentation_end_to_end(world, registry, monkeypatch):
    from vesper.core import resolver as resolver_module
    from vesper.core.enums import ResolutionPath

    target = registry.get("deck.compose")
    real = resolver_module.Resolver.resolve

    def pinned(self, text, vector, **kwargs):
        return resolver_module.Resolution(
            resolver_module.Verdict.DISPATCH, ResolutionPath.TRIGGER, "pinned", capability=target
        )

    monkeypatch.setattr(resolver_module.Resolver, "resolve", pinned)
    recorder = Recorder({GEMINI_HOST: ok(GOOD), GROQ_HOST: ok("unused")})
    outcome, row = request(world, registry, "make me a presentation about renewable energy",
                           recorder)  # fmt: skip
    monkeypatch.setattr(resolver_module.Resolver, "resolve", real)
    assert outcome.status == "executed", outcome.reason
    assert row["route"] == "composite" and row["tier"] == "hosted"
    assert row["executed"] == "deck.compose@1.2.0"
    deck = outcome.execution.result["artifact"]
    assert deck.endswith(".pptx") and outcome.execution.result["slides"] >= 4
    body = json.loads(recorder.requests[0].content)
    assert body["messages"][-1]["content"] == "Topic: renewable energy"
    assert outcome.gate.sends and "renewable energy" in outcome.gate.sends[0]
    steps = world.store.children(outcome.trace_id)
    executed = [s["executed"] for s in steps]
    assert (
        "model.compose_slides@1.0.0" in executed and "pptx.create_from_markdown@1.1.0" in executed
    )
    model_step = next(s for s in steps if s["executed"].startswith("model.compose_slides"))
    calls = world.store.children(model_step["id"])
    assert [c["executed"] for c in calls] == ["gemini/gemini-3.5-flash-lite"]
    assert model_step["tier"] == "hosted" and model_step["verifier_score"] == 1.0


def test_a_personal_topic_never_leaves_and_nothing_runs(world, registry, monkeypatch):
    from vesper.core import resolver as resolver_module
    from vesper.core.enums import ResolutionPath

    target = registry.get("deck.compose")
    monkeypatch.setattr(
        resolver_module.Resolver, "resolve",
        lambda self, text, vector, **kw: resolver_module.Resolution(
            resolver_module.Verdict.DISPATCH, ResolutionPath.TRIGGER, "pinned", capability=target
        ),
    )  # fmt: skip
    recorder = Recorder({GEMINI_HOST: ok(GOOD), GROQ_HOST: ok(GOOD)})
    outcome, row = request(
        world, registry, "make me a presentation about my divorce settlement", recorder
    )
    assert recorder.requests == []
    assert outcome.status == "blocked" and row["outcome"] == "blocked"


@pytest.mark.parametrize(
    ("text", "by_rule"),
    [
        ("make me a presentation about b-trees", True),
        ("can you create a short slide deck on photosynthesis", True),
        ("make a presentation about this", False),
        ("make a presentation on my desktop", False),
        ("make a presentation about notes.md", False),
        ("make me a presentation about tides and email it to bob", False),
        ("how do I make a presentation about tides", False),
    ],
)
def test_a_presentation_about_something_is_read_by_rule(registry, text, by_rule):
    triggers = registry.get("deck.compose").intent.triggers
    assert any(re.search(t.regex, text) for t in triggers) is by_rule


def test_a_hyphenated_topic_is_found_in_its_slides(registry):
    slides = GOOD.replace("Renewable Energy", "B-Trees").replace("Energy", "Nodes")
    checked = verify(registry.get("model.compose_slides"), {"markdown": slides},
                     {"topic": "b-trees"})  # fmt: skip
    assert checked.passed, checked
