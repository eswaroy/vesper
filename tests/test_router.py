"""The router: a tool, an action, a model, a question back, or the wish list.

Phase 3's exit criterion is this choice, made without being told which; `vesper eval` scores
it on the golden set (route accuracy). These tests pin the rules and the request path.
"""

import time
from types import SimpleNamespace

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.core.enums import Route
from vesper.core.executor import Executor
from vesper.core.model_registry import ladder
from vesper.core.orchestrator import ModelAnswerer, run_request
from vesper.core.resolver import Resolution, Verdict
from vesper.core.router import decide_route
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.sensitivity import EgressGate
from vesper.safety.side_effects import classify


def nothing_fits():
    return Resolution(Verdict.NO_CAPABILITY, "none", "no capability scored 0.76 or more")


def spec(klass):
    return SimpleNamespace(id="x.y", capability_class=klass)


# ------------------------------------------------------------------ the rules
@pytest.mark.parametrize(
    "text",
    [
        "what is the capital of France",
        "explain the difference between a process and a thread",
        "write me a haiku about autumn",
        "give me the whole corrected code in one block",
        "summarise this pdf in five bullet points",  # reads a file the model cannot see: it says so
    ],
)
def test_questions_and_requests_for_text_go_to_a_model(text):
    assert decide_route(nothing_fits(), classify(text)).route is Route.MODEL


@pytest.mark.parametrize(
    "text",
    [
        "install pandas for me",  # irreversible: never answered with a paragraph about how
        "delete all the temporary files in my downloads folder",
        "email this report to my manager",
        "book a table at an italian restaurant",
        "write a short report about sales and save it as a text file",  # text, and a write
    ],
)
def test_instructions_nothing_does_go_to_the_wish_list_never_a_model(text):
    assert decide_route(nothing_fits(), classify(text)).route is Route.WISH


def test_pasted_material_with_no_request_is_the_cautious_reading():
    # Unclear grammar reads as an instruction everywhere; here that means the wish list.
    assert decide_route(nothing_fits(), classify("```\nx = 1\n```")).route is Route.WISH


def test_a_dispatch_routes_by_the_capabilitys_class():
    words = classify("convert report.pdf to word")
    for klass, route in (("TOOL", Route.TOOL), ("ACTION", Route.ACTION),
                         ("COMPOSITE", Route.COMPOSITE), ("MODEL", Route.MODEL)):  # fmt: skip
        resolution = Resolution(Verdict.DISPATCH, "embedding", "", capability=spec(klass))
        assert decide_route(resolution, words).route is route


def test_a_close_call_is_asked_and_an_unavailable_capability_is_never_a_model():
    words = classify("what does this page say")
    assert decide_route(Resolution(Verdict.CLARIFY, "clarify", ""), words).route is Route.CLARIFY
    unavailable = Resolution(Verdict.UNAVAILABLE, "unavailable", "offline")
    assert decide_route(unavailable, words).route is Route.WISH


def test_the_router_is_deterministic_and_fits_its_budget():
    words = classify("what is the time complexity of binary search")
    started = time.perf_counter()
    for _ in range(1000):
        decision = decide_route(nothing_fits(), words)
    assert decision.propensity == 1.0
    assert (time.perf_counter() - started) / 1000 * 1000 < 1.0  # well under 1 ms each


# ------------------------------------------------------------------ the request path
@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def world(tmp_path):
    with (
        TraceWriter(tmp_path / "traces.sqlite") as writer,
        TraceStore(writer.db_path) as store,
    ):
        yield SimpleNamespace(writer=writer, store=store, tmp=tmp_path)


def request(world, registry, text, answerer=None, dry_run=False):
    outcome = run_request(
        text, registry=registry, embedder=RealisticEmbedder(),
        executor=Executor(runs_root=world.tmp / "runs"), writer=world.writer, store=world.store,
        gate=EgressGate(vault_with_keys().redactor()), cwd=world.tmp, dry_run=dry_run,
        answerer=answerer,
    )  # fmt: skip
    world.writer.flush()
    return outcome, world.store.get(outcome.trace_id)


def answerer(recorder, shown):
    return ModelAnswerer(ladder(), vault_with_keys(), recorder.client(), shown.append)


QUESTION = "what is the time complexity of binary search"


def test_a_question_is_answered_by_a_model_and_traced_as_one_request(world, registry):
    shown = []
    recorder = Recorder({GEMINI_HOST: ok("O(log n)."), GROQ_HOST: ok("x")})
    outcome, row = request(world, registry, QUESTION, answerer(recorder, shown))
    assert outcome.status == "answered" and "".join(shown) == "O(log n)."
    assert row["route"] == "model" and row["outcome"] == "answered"
    assert row["executed"] == "gemini/gemini-3.5-flash-lite" and row["tier"] == "hosted"
    assert row["propensity"] == 1.0  # a deterministic route x a deterministic model order
    assert row["output_text"] == "O(log n)."
    assert row["matched_capability"] is not None  # the resolver's candidate is still recorded
    assert "11_cost" in row["latency_by_stage"] and "6_resolution" in row["latency_by_stage"]
    attempts = world.store.children(outcome.trace_id)
    assert [a["executed"] for a in attempts] == ["gemini/gemini-3.5-flash-lite"]
    # The vector the resolver computed is stored with it, so it is searchable at once.
    assert world.store.nearest(RealisticEmbedder().embed([QUESTION])[0], k=1)[0][0] == row["id"]


def test_a_dry_run_says_a_model_would_answer_and_sends_nothing(world, registry):
    recorder = Recorder({GEMINI_HOST: ok("never"), GROQ_HOST: ok("never")})
    outcome, row = request(world, registry, QUESTION, answerer(recorder, []), dry_run=True)
    assert outcome.status == "dry_run" and recorder.requests == []
    assert row["route"] == "model" and "a model would answer" in row["outcome_reason"]


def test_a_personal_question_is_routed_to_a_model_but_never_leaves(world, registry):
    recorder = Recorder({GEMINI_HOST: ok("never"), GROQ_HOST: ok("never")})
    text = "what should I do about my back pain"  # a personal health matter: HIGH
    outcome, row = request(world, registry, text, answerer(recorder, []))
    assert recorder.requests == []
    assert row["route"] == "model" and row["outcome"] == "blocked"
    assert row["sensitivity"] == "HIGH" and "not sent" in row["outcome_reason"]


def test_an_instruction_is_noted_and_never_sent(world, registry):
    recorder = Recorder({GEMINI_HOST: ok("never"), GROQ_HOST: ok("never")})
    outcome, row = request(world, registry, "install pandas for me", answerer(recorder, []))
    assert recorder.requests == [] and outcome.status == "no_capability"
    assert row["route"] == "wish"
    assert [r["raw_text"] for r in world.store.unmet_requests()] == ["install pandas for me"]


def test_a_tool_request_never_reaches_a_model(world, registry):
    import shutil
    from pathlib import Path

    shutil.copy(Path(__file__).parent / "fixtures" / "three_page.pdf", world.tmp / "report.pdf")
    recorder = Recorder({GEMINI_HOST: ok("never"), GROQ_HOST: ok("never")})
    outcome, row = request(
        world, registry, "extract the text from report.pdf", answerer(recorder, [])
    )
    assert recorder.requests == []
    assert row["route"] == "tool" and outcome.status == "executed"


def test_a_model_answer_on_the_request_path_gets_its_shadow(world, registry):
    """The 5% shadow sample on a typed or spoken request (not only `vesper ask`): the answer's
    row, then a shadow row one rung up beneath it (2026-10-18: the owner's store held 1 shadow
    against 160 sampled answers, about 8 expected)."""
    from vesper.core.governor import Governor
    from vesper.core.shadow import ShadowRunner

    recorder = Recorder({GEMINI_HOST: ok("O(log n)."), GROQ_HOST: ok("logarithmic")})
    gate = EgressGate(vault_with_keys().redactor())
    shadow = ShadowRunner(vault=vault_with_keys(), gate=gate, client=recorder.client(),
                          writer=world.writer, governor=Governor(lambda since: 0.0), rate=1.0,
                          background=False)  # fmt: skip
    answering = ModelAnswerer(ladder(), vault_with_keys(), recorder.client(), [].append,
                              shadow=shadow)  # fmt: skip
    outcome, row = request(world, registry, QUESTION, answering)
    world.writer.flush()
    shadows = [r for r in world.store.children(outcome.trace_id) if r["is_shadow"]]
    assert outcome.status == "answered" and row["executed"].startswith("gemini/")
    assert len(shadows) == 1 and shadows[0]["executed"].startswith("groq/")
    # the draw is on the answer's own row, beside its other reasons (decision_detail.shadow)
    assert row["decision_detail"]["shadow"] == {
        "rate": 1.0, "rung_above": shadows[0]["executed"], "sampled": True}  # fmt: skip
    assert row["decision_detail"]["route_reason"]
