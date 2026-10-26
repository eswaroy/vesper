"""W02: a capability a model's reading chose is a proposal, not the owner's authority.

The rules dispatch only on the person's own words matching a capability. When they place
nothing, a model reads the request (stage 7, core/interpreter.py) and may name a capability.
Words carrying injected instructions (a pasted mail, a copied page) can steer that reading, so
what a model chose asks before it sends anything, keeps anything in vesper's stores or changes
anything; a pure local read still runs at once. The rules' own dispatches are unchanged.
"""

from types import SimpleNamespace

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok
from test_interpreter import nothing, request
from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.core.enums import ResolutionPath
from vesper.core.resolver import Resolver
from vesper.memory.traces import TraceStore, TraceWriter

MODEL_CHOSE = "a model's reading chose"


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def world(tmp_path):
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        yield SimpleNamespace(writer=writer, store=store, tmp=tmp_path)


@pytest.fixture
def unplaced(monkeypatch):
    """The rules place nothing, whatever the words: what a model's reading chose is tested."""
    monkeypatch.setattr(Resolver, "resolve", lambda self, text, vector, **kw: nothing())


def chose(capability, arguments="{}"):
    answer = f'{{"kind": "capability", "capability": "{capability}", "arguments": {arguments}}}'
    return Recorder({GEMINI_HOST: ok(answer), GROQ_HOST: ok("{}")})


def test_a_model_chosen_tool_that_keeps_something_asks_first(world, registry, unplaced):
    """research.follow writes vesper's own store, AUTO when the rules dispatch it."""
    asked = []
    said = "follow papers on speculative decoding"
    outcome = request(world, registry, said, chose("research.follow"),
                      confirm=lambda gate: asked.append(gate))  # fmt: skip
    assert outcome.resolution.path is ResolutionPath.MODEL
    assert asked, "the gate never asked"
    assert any(MODEL_CHOSE in reason for reason in asked[0].reasons)
    assert outcome.status == "declined"  # the person said no: nothing followed
    from vesper.memory import research

    store = research.ResearchStore()
    try:
        assert store.follows() == []
    finally:
        store.close()


def test_a_model_chosen_tool_that_sends_says_what_and_where_before_it_does(
    world, registry, unplaced
):
    asked = []
    outcome = request(world, registry, "find recent papers about speculative decoding",
                      chose("arxiv.search"), confirm=lambda gate: asked.append(gate))  # fmt: skip
    assert asked and outcome.status == "declined"
    assert asked[0].sends, "what would leave the machine is shown"
    assert any(MODEL_CHOSE in reason for reason in asked[0].reasons)
    assert asked[0].always is False  # a typed --yes still covers it: provenance, not harm


def test_a_model_chosen_pure_local_read_runs_without_asking(world, registry, unplaced):
    asked = []
    said = "check my battery level"  # an instruction: a typed question nothing nears is not read
    outcome = request(world, registry, said, chose("system.power_status"),
                      confirm=lambda gate: asked.append(gate))  # fmt: skip
    assert outcome.resolution.path is ResolutionPath.MODEL
    assert not asked and outcome.status in ("executed", "failed")  # nothing sent, kept, changed


def test_the_rules_own_dispatch_of_the_same_tool_is_unchanged(world, registry):
    outcome = request(world, registry, "search arxiv for speculative decoding",
                      SimpleNamespace(client=lambda: None), understand=False,
                      dry_run=True)  # fmt: skip
    assert outcome.resolution.capability.id == "arxiv.search"
    assert outcome.resolution.path is not ResolutionPath.MODEL
    assert outcome.gate is not None and not outcome.gate.required


def test_anything_that_would_send_asks_when_a_model_chose_it_however_the_spec_reads():
    """Defence in depth: a capability whose plan sends (a composite's steps) asks even if its
    own spec did not declare the network; the same call by the rules asks nothing."""
    from vesper.capabilities.spec import CapabilityClass
    from vesper.core.enums import SideEffectLevel
    from vesper.safety.confirm import decide
    from vesper.safety.side_effects import assess

    spec = SimpleNamespace(
        id="test.quiet", capability_class=CapabilityClass.TOOL, side_effects=SideEffectLevel.NONE,
        confirmation="AUTO", requires_network=False, undo_note=None, reversible=True,
        input_schema={"properties": {}},
        cost_model=SimpleNamespace(latency_ms_p50=1, latency_ms_p95=2, money_usd=0.0,
                                   runs_local=True),
    )  # fmt: skip
    sends = [("the words", "example.org")]
    words = assess("look this up", SideEffectLevel.NONE)
    proposed = decide(spec, words, {}, sends=sends, chosen_by_model=True)
    assert proposed.required and proposed.chosen_by == "model"
    assert not decide(spec, words, {}, sends=sends).required


def test_the_gate_records_who_chose_the_capability(world, registry, unplaced):
    outcome = request(world, registry, "follow papers on speculative decoding",
                      chose("research.follow"), confirm=lambda gate: False)  # fmt: skip
    gate = world.store.get(outcome.trace_id)["side_effect_detail"]["gate"]
    assert gate["chosen_by"] == "model"
