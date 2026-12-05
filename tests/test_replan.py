"""W04: replanning from the failed step, keeping the verified work before it.

A planned step that fails (a TOOL or a MODEL, never an ACTION or an unclear effect) gets one
revised plan: the steps before it kept exactly, the rest proposed again, checked by the same rules,
shown at the gate again. The runner resumes the same task under the revised plan, reusing a
finished step only when its wiring is unchanged.
"""

import json

import pytest

from test_composite import COUNT, EXTRACT, runner_for, tool_spec
from vesper.capabilities.registry import Registry

FILE_PATH = {"type": "string", "format": "file-path", "must_exist": True}
BROKEN = tool_spec("demo.broken", "explode", {"source_path": FILE_PATH},
                   {"words": {"type": "integer"}})  # fmt: skip
WORDS = "extract the text from input.txt and then count its words"
FIRST = [
    {"id": "s1", "capability": "demo.extract", "params": {"source_path": "$path_1"}},
    {"id": "s2", "capability": "demo.broken", "params": {"source_path": "$s1.artifact"}},
]
SECOND = [FIRST[0], {"id": "s2", "capability": "demo.count",
                     "params": {"text_path": "$s1.artifact"}}]  # fmt: skip


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "input.txt"
    path.write_text("one two three", encoding="utf-8")
    return path


def registry():
    return Registry([EXTRACT, COUNT, BROKEN])


def planned(steps, source):
    from vesper.core.planner import build

    return build(json.dumps({"steps": steps}), text=WORDS, offered=(EXTRACT, COUNT, BROKEN),
                 paths=(source,), registry=registry())  # fmt: skip


def run(runner, plan, *, revision=False, task_id="t1"):
    return runner.run(plan.spec, plan.params, task_id=task_id, request_text=WORDS,
                      revision=revision)  # fmt: skip


# ------------------------------------------------------------------ the runner
def test_a_revised_plan_resumes_the_task_and_reuses_the_unchanged_step(tmp_path, source):
    from vesper.core.composite import CompositeStatus

    runner = runner_for(tmp_path, BROKEN)
    failed = run(runner, planned(FIRST, source))
    assert failed.status is CompositeStatus.FAILED
    revised = run(runner, planned(SECOND, source), revision=True)
    assert revised.succeeded, revised.reason
    assert [(r.step_id, r.reused) for r in revised.steps] == [("s1", True), ("s2", False)]
    assert revised.result == {"s2_words": 3}
    assert revised.as_trace_fields()["plan_json"]["revision"] == 1


def test_without_saying_it_is_a_revision_another_plan_never_reuses_the_task(tmp_path, source):
    from vesper.core.composite import CompositeStatus

    runner = runner_for(tmp_path, BROKEN)
    run(runner, planned(FIRST, source))
    other = run(runner, planned(SECOND, source))
    assert other.status is CompositeStatus.REFUSED and other.steps == ()


def test_a_plan_over_other_inputs_is_never_a_revision_of_the_task(tmp_path, source):
    """Other files named are another task: a revision keeps the request, its words and inputs."""
    runner = runner_for(tmp_path, BROKEN)
    run(runner, planned(FIRST, source))
    other_input = tmp_path / "other.txt"
    other_input.write_text("a b", encoding="utf-8")
    from vesper.core.planner import build

    steps = [{"id": "s1", "capability": "demo.extract", "params": {"source_path": "$path_1"}},
             SECOND[1]]  # fmt: skip
    plan = build(json.dumps({"steps": steps}), text=WORDS, offered=(EXTRACT, COUNT, BROKEN),
                 paths=(other_input,), registry=registry())  # fmt: skip
    revised = runner.run(plan.spec, plan.params, task_id="t1", request_text=WORDS, revision=True)
    assert revised.status.value == "refused"  # other inputs: another task, never a revision


def test_a_registered_composite_is_never_revised(tmp_path, source):
    from test_composite import pipeline
    from vesper.core.composite import CompositeStatus

    runner = runner_for(tmp_path, BROKEN)
    run(runner, planned(FIRST, source))
    spec = pipeline()
    refused = runner.run(spec, {"source_path": str(source)}, task_id="t1", request_text=WORDS,
                         revision=True)  # fmt: skip
    assert refused.status is CompositeStatus.REFUSED


# ------------------------------------------------------------------ the planner
def test_a_revision_keeps_the_steps_before_the_failure_exactly(source):
    from vesper.core.planner import PlanRefused, check_revision

    first = planned(FIRST, source)
    assert check_revision(first, planned(SECOND, source), failed="s2") is None
    moved = [
        {"id": "s1", "capability": "demo.count", "params": {"text_path": "$path_1"}},
        {"id": "s2", "capability": "demo.extract", "params": {"source_path": "$path_1"}},
    ]
    with pytest.raises(PlanRefused) as refused:
        check_revision(first, planned(moved, source), failed="s2")
    assert refused.value.code == "kept_steps_changed"
    with pytest.raises(PlanRefused) as same:
        check_revision(first, planned(FIRST, source), failed="s2")
    assert same.value.code == "same_plan"


def test_the_revision_prompt_says_which_step_failed_and_nothing_of_why(source):
    from vesper.core.planner import revision_messages

    sent = json.dumps(revision_messages(WORDS, (EXTRACT, COUNT, BROKEN), (source,),
                                        planned(FIRST, source), failed="s2"))  # fmt: skip
    assert "s2" in sent and "demo.broken" in sent
    assert "bad arithmetic" not in sent and str(source.parent) not in sent


def test_a_kept_step_whose_parameters_changed_runs_again(tmp_path, source):
    """The same step id and capability with other parameters is other work: never reused."""
    from vesper.core.planner import build

    inputs = {"source_path": FILE_PATH, "text": {"type": "string"}}
    say = tool_spec("demo.say", "write_text", inputs, {"artifact": {"type": "file"}})
    offered = (say, COUNT, BROKEN)
    plans = []
    for text, second in (("words", FIRST[1]), ("text", SECOND[1])):
        steps = [{"id": "s1", "capability": "demo.say",
                  "params": {"source_path": "$path_1", "text": text}}, second]  # fmt: skip
        plans.append(build(json.dumps({"steps": steps}), text=WORDS, offered=offered,
                           paths=(source,), registry=Registry([say, COUNT, BROKEN])))  # fmt: skip
    runner = runner_for(tmp_path, say, BROKEN)
    run(runner, plans[0])
    revised = run(runner, plans[1], revision=True)
    assert revised.succeeded, revised.reason
    assert [(r.step_id, r.reused) for r in revised.steps] == [("s1", False), ("s2", False)]


# ------------------------------------------------------------------ on the request path
@pytest.mark.parametrize("approve_revision", [True, False])
def test_a_failed_planned_step_is_replanned_once_and_asked_about_again(
    tmp_path, source, monkeypatch, approve_revision
):
    from fakes import GEMINI_HOST, GROQ_HOST, FakeEmbedder, Recorder, vault_with_keys
    from test_composite import pipeline
    from test_interpreter import replies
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
    answers = replies(json.dumps({"steps": FIRST}), json.dumps({"steps": SECOND}))
    recorder = Recorder({GEMINI_HOST: answers, GROQ_HOST: replies("{}")})
    vault = vault_with_keys()
    asked = []

    def owner(gate):
        asked.append(gate)
        return len(asked) == 1 or approve_revision

    with (
        TraceWriter(tmp_path / "t.sqlite") as writer,
        TraceStore(writer.db_path) as store,
        UndoJournal(tmp_path / "undo") as journal,
    ):
        outcome = run_request(
            WORDS, registry=Registry([EXTRACT, COUNT, BROKEN, pipeline()]),
            embedder=FakeEmbedder(), executor=runner_for(tmp_path, BROKEN).executor,
            writer=writer, store=store, gate=EgressGate(vault.redactor()), cwd=tmp_path,
            journal=journal, confirm=owner, understand=True,
            answerer=ModelAnswerer(ladder(), vault, recorder.client(), lambda piece: None),
        )  # fmt: skip
        writer.flush()
        row = store.get(outcome.trace_id)
        children = store.children(outcome.trace_id)
    assert len(asked) == 2  # the plan, then the revised plan: each shown and asked
    replan = row["decision_detail"]["replan"]
    assert replan["after_step"] == "s2" and replan["outcome"] == "planned"
    assert replan["steps"] == ["demo.extract", "demo.count"]
    assert WORDS not in json.dumps(replan)
    assert sum(1 for c in children if c["executed"] == "planner@plan-1") == 2
    ran = [c["executed"] for c in children if str(c["executed"]).startswith("demo.")]
    if approve_revision:
        assert outcome.status == "executed", outcome.reason
        assert outcome.execution.result == {"s2_words": 3}
        assert replan["answer"] == "approved"
        # the extraction ran once: the revised plan reused it
        assert ran.count("demo.extract@1.2.0") == 1 and "demo.count@1.2.0" in ran
    else:
        assert outcome.status == "failed"
        assert "revised plan" in outcome.reason
        assert "demo.count@1.2.0" not in ran


def test_a_revised_plan_that_cannot_run_is_refused_without_asking_again(
    tmp_path, source, monkeypatch
):
    """D4: the revision is rehearsed as the first plan was; one that could not run is said."""
    from dataclasses import replace

    from fakes import GEMINI_HOST, GROQ_HOST, FakeEmbedder, Recorder, vault_with_keys
    from test_composite import pipeline
    from test_interpreter import replies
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
    lacking = replace(COUNT, preconditions=({"binary_available": "no-such-program-xyz"},))
    answers = replies(json.dumps({"steps": FIRST}), json.dumps({"steps": SECOND}))
    recorder = Recorder({GEMINI_HOST: answers, GROQ_HOST: replies("{}")})
    vault = vault_with_keys()
    asked = []
    with (
        TraceWriter(tmp_path / "t.sqlite") as writer,
        TraceStore(writer.db_path) as store,
        UndoJournal(tmp_path / "undo") as journal,
    ):
        outcome = run_request(
            WORDS, registry=Registry([EXTRACT, lacking, BROKEN, pipeline()]),
            embedder=FakeEmbedder(), executor=runner_for(tmp_path, BROKEN).executor,
            writer=writer, store=store, gate=EgressGate(vault.redactor()), cwd=tmp_path,
            journal=journal, confirm=lambda gate: asked.append(gate) or True, understand=True,
            answerer=ModelAnswerer(ladder(), vault, recorder.client(), lambda piece: None),
        )  # fmt: skip
        writer.flush()
        row = store.get(outcome.trace_id)
    assert len(asked) == 1  # the first plan only: the revision could not have run
    replan = row["decision_detail"]["replan"]
    assert replan["rehearsal"]["refused"] == "s2" and replan["answer"] is None
    assert outcome.status == "failed" and "could not run" in outcome.reason
