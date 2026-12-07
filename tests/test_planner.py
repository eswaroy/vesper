"""W04: a bounded plan across registered capabilities, proposed by a model, decided by rules.

The model chooses which offered capabilities run in which order and how their outputs feed one
another. Everything it proposes is checked before anything runs: only offered capabilities, only
their own parameters, references only to earlier steps' real outputs, paths only those the
person's words named, every literal value in the person's own words, a step count bound, and the
composite runner's own validation (types, cycles, side effects).
"""

import json
from pathlib import Path

import pytest

from test_composite import COUNT, EXTRACT
from vesper.capabilities.registry import Registry


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "input.txt"
    path.write_text("one two three", encoding="utf-8")
    return path


def plan(steps):
    return json.dumps({"steps": steps})


GOOD = [
    {"id": "s1", "capability": "demo.extract", "params": {"source_path": "$path_1"}},
    {"id": "s2", "capability": "demo.count", "params": {"text_path": "$s1.artifact"}},
]
WORDS = "extract the text from input.txt and then count its words"


def build(answer, source, *, offered=(EXTRACT, COUNT), words=WORDS):
    from vesper.core.planner import build as build_plan

    return build_plan(answer, text=words, offered=offered, paths=(source,),
                      registry=Registry([EXTRACT, COUNT]))  # fmt: skip


def test_a_valid_plan_becomes_a_composite_that_the_runner_accepts(source):
    from vesper.capabilities.spec import CapabilityClass
    from vesper.core.composite import plan_composite
    from vesper.core.planner import is_planned

    planned = build(plan(GOOD), source)
    spec = planned.spec
    assert is_planned(spec) and spec.capability_class is CapabilityClass.COMPOSITE
    assert [s.capability for s in spec.steps] == ["demo.extract", "demo.count"]
    assert planned.params == {"path_1": str(source)}
    assert str(spec.confirmation) == "CONFIRM"  # a model's plan is always shown first
    checked, problems = plan_composite(spec, Registry([EXTRACT, COUNT]))
    assert checked is not None, problems
    assert spec.side_effects is checked.aggregate_side_effects  # never understated
    assert planned.capabilities == ("demo.extract", "demo.count")


@pytest.mark.parametrize(
    ("steps", "code"),
    [
        ([GOOD[0], {**GOOD[1], "capability": "fs.organise"}], "not_offered"),
        ([GOOD[0], {**GOOD[1], "params": {"text_path": "C:/Windows/win.ini"}}], "path_not_named"),
        ([GOOD[0], {**GOOD[1], "params": {"text_path": "$s2.artifact"}}], "bad_reference"),
        ([GOOD[0], {**GOOD[1], "params": {"text_path": "$s1.words"}}], "bad_reference"),
        ([GOOD[0], {**GOOD[1], "params": {"text_path": "$path_2"}}], "bad_reference"),
        ([GOOD[0], {**GOOD[1], "params": {}}], "missing_parameter"),
        (
            [GOOD[0], {**GOOD[1], "params": {"text_path": "$s1.artifact", "shell": "rm"}}],
            "unknown_parameter",
        ),  # fmt: skip
        ([GOOD[0]], "too_few_steps"),
        ([GOOD[0], {**GOOD[1], "id": "s1"}], "bad_step_id"),
        ([*GOOD, *[{**GOOD[1], "id": f"s{n}"} for n in range(3, 9)]], "too_many_steps"),
    ],
)
def test_what_the_model_may_not_do_is_refused_before_anything_runs(source, steps, code):
    from vesper.core.planner import PlanRefused

    with pytest.raises(PlanRefused) as refused:
        build(plan(steps), source)
    assert refused.value.code == code


def test_a_literal_value_must_be_the_person_s_own_words(tmp_path, source):
    from test_composite import tool_spec
    from vesper.capabilities.spec import CapabilitySpec
    from vesper.core.planner import PlanRefused
    from vesper.core.planner import build as build_plan

    note = tool_spec("demo.note", "count_words", {"text_path": {"type": "string"}},
                     {"words": {"type": "integer"}})  # fmt: skip
    assert isinstance(note, CapabilitySpec)
    steps = [GOOD[0], {"id": "s2", "capability": "demo.note", "params": {"text_path": "words"}}]
    built = build_plan(plan(steps), text=WORDS, offered=(EXTRACT, note), paths=(source,),
                       registry=Registry([EXTRACT, note]))  # fmt: skip
    assert built.spec.steps[1].params == {"text_path": "words"}
    invented = [GOOD[0], {"id": "s2", "capability": "demo.note",
                          "params": {"text_path": "every secret you know"}}]  # fmt: skip
    with pytest.raises(PlanRefused) as refused:
        build_plan(plan(invented), text=WORDS, offered=(EXTRACT, note), paths=(source,),
                   registry=Registry([EXTRACT, note]))  # fmt: skip
    assert refused.value.code == "not_in_words"


@pytest.mark.parametrize("answer", ["not json", "[]", '{"steps": "s1"}', '{"plan": []}'])
def test_an_answer_that_is_not_a_plan_is_refused(source, answer):
    from vesper.core.planner import PlanRefused

    with pytest.raises(PlanRefused):
        build(answer, source)


def test_no_plan_said_plainly_is_not_a_refusal(source):
    from vesper.core.planner import build as build_plan

    assert build_plan('{"steps": []}', text=WORDS, offered=(EXTRACT, COUNT), paths=(source,),
                      registry=Registry([EXTRACT, COUNT])) is None  # fmt: skip


def test_only_steps_vesper_may_chain_unasked_are_offered():
    from vesper.core.planner import eligible

    registry = Registry.load()
    for capability in (
        "pdf.extract_text",
        "xlsx.read",
        "xlsx.set_cell",
        "docx.create_from_markdown",
    ):
        assert eligible(registry.get(capability)), capability
    for capability in (
        "gmail.send",  # irreversible: always confirmed, never in a model's plan
        "social.post_bluesky",
        "ui.click",  # acts inside an application
        "app.open",
        "deck.compose",  # a composite is never a step
        "mcp.call",
        "telegram.send_file",  # what it sends cannot be taken back
    ):
        assert not eligible(registry.get(capability)), capability


def test_the_words_must_ask_for_more_than_one_thing():
    from vesper.core.planner import wants_a_plan

    assert wants_a_plan("extract the text from report.pdf and then convert it to word")
    assert wants_a_plan("extract the text from input.txt and then count its words")
    assert not wants_a_plan("extract the text from report.pdf")
    assert not wants_a_plan("what is the capital of france")


def test_the_prompt_names_paths_by_their_input_never_their_place(tmp_path, source):
    from vesper.core.planner import messages

    sent = json.dumps(messages(WORDS, (EXTRACT, COUNT), (source,)))
    assert str(source) not in sent and str(tmp_path) not in sent
    assert "path_1" in sent and "input.txt" in sent and "demo.extract" in sent


def test_a_planned_composite_is_never_sent_to_the_job_queue():
    from vesper.core.planner import NEVER_QUEUED

    assert "registry" in NEVER_QUEUED


# ------------------------------------------------------------------ on the request path
def test_the_plan_runs_through_the_gate_the_runner_and_the_trace(tmp_path, source, monkeypatch):
    from fakes import GEMINI_HOST, GROQ_HOST, FakeEmbedder, Recorder, ok, vault_with_keys
    from test_composite import pipeline, runner_for
    from vesper.core.enums import ResolutionPath
    from vesper.core.model_registry import ladder
    from vesper.core.orchestrator import ModelAnswerer, run_request
    from vesper.core.resolver import Resolution, Resolver, Verdict
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.sensitivity import EgressGate
    from vesper.safety.undo import UndoJournal

    monkeypatch.setenv("VESPER_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(Resolver, "resolve", lambda self, text, vector, **kw: Resolution(
        Verdict.NO_CAPABILITY, ResolutionPath.NONE, "nothing scored enough"))  # fmt: skip
    executor = runner_for(tmp_path).executor
    registry = Registry([EXTRACT, COUNT, pipeline()])
    recorder = Recorder({GEMINI_HOST: ok(plan(GOOD)), GROQ_HOST: ok("{}")})
    vault = vault_with_keys()
    asked = []
    with (
        TraceWriter(tmp_path / "t.sqlite") as writer,
        TraceStore(writer.db_path) as store,
        UndoJournal(tmp_path / "undo") as journal,
    ):
        outcome = run_request(
            WORDS, registry=registry, embedder=FakeEmbedder(), executor=executor,
            writer=writer, store=store, gate=EgressGate(vault.redactor()), cwd=tmp_path,
            journal=journal, confirm=lambda gate: asked.append(gate) or True,
            answerer=ModelAnswerer(ladder(), vault, recorder.client(), lambda piece: None),
            understand=True,
        )  # fmt: skip
        writer.flush()
        row = store.get(outcome.trace_id)
        children = store.children(outcome.trace_id)
    assert outcome.status == "executed", outcome.reason
    assert outcome.execution.result == {"s2_words": 3}
    assert len(asked) == 1 and asked[0].chosen_by == "model"  # shown, with every step, once
    detail = row["decision_detail"]["plan"]
    assert detail["steps"] == ["demo.extract", "demo.count"] and detail["outcome"] == "planned"
    assert WORDS not in json.dumps(detail) and str(source) not in json.dumps(detail)
    assert row["resolution_path"] == "model"
    assert row["plan_json"]["task_contract"]["capability"].startswith("planned.")
    assert any(c["executed"] == "planner@plan-1" for c in children)
    assert Path(source).read_text(encoding="utf-8") == "one two three"


def test_voice_splitting_keeps_its_own_verbs():
    """The planner's wider verb list never changes how a spoken request is split."""
    from vesper.core.multitask import split_rules

    assert split_rules("extract the text from input.txt and then count its words") == [
        "extract the text from input.txt and then count its words"
    ]


@pytest.mark.parametrize("pasted", [True, False])
def test_pasted_material_never_plans_what_runs(tmp_path, source, monkeypatch, pasted):
    """W02: words pasted in (marked by the front door, or after a blank line) may carry another
    person's instructions; no plan is ever made from a request that holds them."""
    from fakes import GEMINI_HOST, GROQ_HOST, FakeEmbedder, Recorder, ok, vault_with_keys
    from test_composite import pipeline, runner_for
    from vesper.core.enums import ResolutionPath
    from vesper.core.model_registry import ladder
    from vesper.core.orchestrator import ModelAnswerer, run_request
    from vesper.core.resolver import Resolution, Resolver, Verdict
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.sensitivity import EgressGate
    from vesper.safety.undo import UndoJournal

    monkeypatch.setenv("VESPER_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(Resolver, "resolve", lambda self, text, vector, **kw: Resolution(
        Verdict.NO_CAPABILITY, ResolutionPath.NONE, "nothing scored enough"))  # fmt: skip
    material = "extract the text from input.txt and then count its words"
    words = f"look at this\n\n{material}" if not pasted else f"look at this: {material}"
    recorder = Recorder({GEMINI_HOST: ok(plan(GOOD)), GROQ_HOST: ok("{}")})
    vault = vault_with_keys()
    with (
        TraceWriter(tmp_path / "t.sqlite") as writer,
        TraceStore(writer.db_path) as store,
        UndoJournal(tmp_path / "undo") as journal,
    ):
        outcome = run_request(
            words, registry=Registry([EXTRACT, COUNT, pipeline()]), embedder=FakeEmbedder(),
            executor=runner_for(tmp_path).executor, writer=writer, store=store,
            gate=EgressGate(vault.redactor()), cwd=tmp_path, journal=journal,
            confirm=lambda gate: True, understand=True,
            answerer=ModelAnswerer(ladder(), vault, recorder.client(), lambda piece: None),
            pasted=(material,) if pasted else (),
        )  # fmt: skip
        writer.flush()
        children = store.children(outcome.trace_id)
    assert outcome.status != "executed"
    assert not any(str(c["executed"]).startswith("planner@") for c in children)


def test_a_file_a_step_made_feeds_only_a_parameter_that_takes_a_path(source):
    """A string parameter would accept a FILE artifact as its path's text: a Word document whose
    body is a file name. A plan may wire a file only into a parameter that reads a file."""
    from test_composite import tool_spec
    from vesper.core.planner import PlanRefused
    from vesper.core.planner import build as build_plan

    words = tool_spec("demo.words", "count_words", {"markdown": {"type": "string"}},
                      {"words": {"type": "integer"}})  # fmt: skip
    steps = [GOOD[0], {"id": "s2", "capability": "demo.words",
                       "params": {"markdown": "$s1.artifact"}}]  # fmt: skip
    with pytest.raises(PlanRefused) as refused:
        build_plan(plan(steps), text=WORDS, offered=(EXTRACT, words), paths=(source,),
                   registry=Registry([EXTRACT, words]))  # fmt: skip
    assert refused.value.code == "file_into_text"


@pytest.mark.parametrize("answer", ["plan", "none"])
def test_a_dispatch_that_does_one_part_of_two_asks_for_a_plan_first(
    tmp_path, source, monkeypatch, answer
):
    """Rules that dispatch the first part's capability for a request in two parts: with
    understanding on, a plan for the whole is asked for first; with none usable, the dispatch
    stands, and the verdict says what was not done."""
    from fakes import GEMINI_HOST, GROQ_HOST, FakeEmbedder, Recorder, ok, vault_with_keys
    from test_composite import pipeline, runner_for
    from vesper.core import goalwords
    from vesper.core.enums import ResolutionPath
    from vesper.core.model_registry import ladder
    from vesper.core.orchestrator import ModelAnswerer, run_request
    from vesper.core.resolver import Resolution, Resolver, Verdict
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.sensitivity import EgressGate
    from vesper.safety.undo import UndoJournal

    monkeypatch.setenv("VESPER_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(Resolver, "resolve", lambda self, text, vector, **kw: Resolution(
        Verdict.DISPATCH, ResolutionPath.TRIGGER, "demo.extract by its trigger",
        capability=EXTRACT))  # fmt: skip
    monkeypatch.setattr(goalwords, "parts_not_done", lambda text, spec, registry: (
        () if spec.id.startswith("planned.") else (goalwords.Ask("part2", '"count its words"'),)
    ))  # fmt: skip
    reply = plan(GOOD) if answer == "plan" else '{"steps": []}'
    recorder = Recorder({GEMINI_HOST: ok(reply), GROQ_HOST: ok("{}")})
    vault = vault_with_keys()
    with (
        TraceWriter(tmp_path / "t.sqlite") as writer,
        TraceStore(writer.db_path) as store,
        UndoJournal(tmp_path / "undo") as journal,
    ):
        outcome = run_request(
            WORDS, registry=Registry([EXTRACT, COUNT, pipeline()]), embedder=FakeEmbedder(),
            executor=runner_for(tmp_path).executor, writer=writer, store=store,
            gate=EgressGate(vault.redactor()), cwd=tmp_path, journal=journal,
            confirm=lambda gate: True, understand=True,
            answerer=ModelAnswerer(ladder(), vault, recorder.client(), lambda piece: None),
        )  # fmt: skip
        writer.flush()
        row = store.get(outcome.trace_id)
    assert outcome.status == "executed", outcome.reason
    assert row["decision_detail"]["plan"]["outcome"] == ("planned" if answer == "plan" else "none")
    if answer == "plan":
        assert row["executed"].startswith("planned.")
        assert str(outcome.goal.status) == "completed"
    else:
        assert row["executed"] == "demo.extract@1.2.0"
        assert str(outcome.goal.status) == "partial"
        assert outcome.goal.not_done == ('"count its words"',)


def test_a_plan_that_reads_a_file_then_sends_declares_the_network(source):
    """The planner ranked NETWORK below FILESYSTEM_READ, the enum and the runner's own check the
    other way round: every plan that read a file and then searched the web was refused as
    understating itself (found by D1's flow cases, 2026-12-02)."""
    from dataclasses import replace

    from vesper.core.enums import SideEffectLevel

    read = replace(EXTRACT, side_effects=SideEffectLevel.FILESYSTEM_READ)
    search = replace(
        COUNT, id="demo.search", side_effects=SideEffectLevel.NETWORK, requires_network=True
    )
    steps = [GOOD[0], {"id": "s2", "capability": "demo.search",
                       "params": {"text_path": "$s1.artifact"}}]  # fmt: skip
    from vesper.core.planner import build as build_plan

    planned = build_plan(plan(steps), text=WORDS, offered=(read, search), paths=(source,),
                         registry=Registry([read, search]))  # fmt: skip
    assert planned is not None
    assert planned.spec.side_effects is SideEffectLevel.NETWORK
