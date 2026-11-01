"""W04's task contract preserves intent without becoming an execution permission."""

import json
import math
from dataclasses import replace
from pathlib import Path

import pytest

from test_composite import COUNT, EXTRACT, pipeline, runner_for
from vesper.core.enums import Sensitivity


def contract(**kwargs):
    from vesper.core.task_contract import for_composite

    return for_composite(
        pipeline(),
        (EXTRACT, COUNT),
        input_names=("source_path",),
        original_request="count the words in the selected file",
        sensitivity=Sensitivity.NORMAL,
        **kwargs,
    )


def test_contract_keeps_the_request_goal_inputs_outputs_and_real_checks():
    task = contract()
    assert task.original_request == "count the words in the selected file"
    assert task.goal.requirements[0].id == "capability:demo.pipeline"
    assert task.selected_inputs == ("source_path",)
    assert [(output.name, output.type) for output in task.required_outputs] == [
        ("words", "integer")
    ]
    assert task.completion_checks == ("output_matches_schema",)
    assert task.authority.approval == "per_effect"
    assert task.authority.capabilities == ("demo.extract@1.2.0", "demo.count@1.2.0")


def test_contract_round_trips_and_rejects_an_unknown_version():
    from vesper.core.task_contract import TaskContract, TaskContractError

    task = contract()
    document = json.loads(json.dumps(task.as_document()))
    assert TaskContract.from_document(document) == task
    document["version"] = 99
    with pytest.raises(TaskContractError, match="version"):
        TaskContract.from_document(document)


def test_contract_trace_detail_never_copies_the_request_or_question():
    task = replace(contract(), unresolved_questions=("which private document did you mean?",))
    detail = task.as_trace_detail()
    text = json.dumps(detail)
    assert task.original_request not in text
    assert task.unresolved_questions[0] not in text
    assert detail["unresolved_questions"] == 1
    assert len(detail["sha256"]) == 64
    assert task.original_request not in repr(task)


@pytest.mark.parametrize(
    "values",
    [
        {"max_steps": 0},
        {"max_steps": True},
        {"max_steps": 1.5},
        {"max_seconds": -1},
        {"max_seconds": math.inf},
        {"max_seconds": math.nan},
        {"max_cost_usd": -1},
        {"max_cost_usd": math.nan},
        {"max_cost_usd": True},
    ],
)
def test_task_bounds_reject_invalid_or_unbounded_values(values):
    from vesper.core.task_contract import TaskBounds, TaskContractError

    with pytest.raises(TaskContractError):
        TaskBounds(**values)


def test_zero_cost_is_a_valid_bound_and_approval_is_never_remembered():
    from vesper.core.task_contract import TaskAuthority, TaskBounds, TaskContractError

    assert TaskBounds(max_cost_usd=0).max_cost_usd == 0
    with pytest.raises(TaskContractError, match="per_effect"):
        replace(contract().authority, approval="pre_approved")
    with pytest.raises(TaskContractError):
        TaskAuthority((), contract().authority.side_effects)


def test_effect_only_goals_can_have_no_output_artifacts():
    task = replace(contract(), required_outputs=())
    assert task.goal.requirements and task.completion_checks
    assert task.as_trace_detail()["required_outputs"] == 0


def test_contract_identity_changes_with_intent_but_not_a_step_version():
    task = contract()
    changed = replace(task, original_request="count only the second paragraph")
    assert changed.intent_sha256 != task.intent_sha256
    newer = replace(task.authority, capabilities=("demo.extract@2.0.0", "demo.count@1.2.0"))
    assert replace(task, authority=newer).intent_sha256 == task.intent_sha256
    assert replace(task, authority=newer).sha256 != task.sha256


def test_contract_document_rejects_unknown_fields_and_empty_completion_checks():
    from vesper.core.task_contract import TaskContract, TaskContractError

    document = contract().as_document() | {"shell": "run something"}
    with pytest.raises(TaskContractError):
        TaskContract.from_document(document)
    with pytest.raises(TaskContractError, match="completion"):
        replace(contract(), completion_checks=())


@pytest.mark.parametrize("broken", ["goal_field", "goal_list", "constraint_list", "output_list"])
def test_nested_contract_shapes_are_validated_too(broken):
    from vesper.core.task_contract import TaskContract, TaskContractError

    document = contract().as_document()
    if broken == "goal_field":
        document["goal"]["requirements"][0]["approve_everything"] = True
    elif broken == "goal_list":
        document["goal"]["requirements"] = {}
    elif broken == "constraint_list":
        document["constraints"] = {}
    else:
        document["required_outputs"] = {}
    with pytest.raises(TaskContractError):
        TaskContract.from_document(document)


def test_composite_persists_a_contract_and_traces_only_its_summary(tmp_path):
    from vesper.core.workspace import Workspace

    source = tmp_path / "input.txt"
    source.write_text("one two three", encoding="utf-8")
    words = "count the words from this file, keeping the original intent"
    run = runner_for(tmp_path).run(
        pipeline(), {"source_path": str(source)}, task_id="contract", request_text=words
    )
    assert run.succeeded, run.reason
    saved = Workspace.load(run.task_directory).metadata["task_contract"]
    assert saved["original_request"] == words
    detail = run.as_trace_fields()["plan_json"]["task_contract"]
    assert words not in json.dumps(detail)
    assert detail["required_outputs"] == 1


def test_private_contract_text_uses_the_existing_protected_workspace(tmp_path):
    from vesper.core.workspace import Workspace

    source = tmp_path / "input.txt"
    source.write_text("one two three", encoding="utf-8")
    words = "private contract marker for the original sensitive request"
    key = "55" * 32
    run = runner_for(tmp_path, checkpoint_key=key).run(
        pipeline(),
        {"source_path": str(source)},
        request_text=words,
        sensitivity=Sensitivity.CRITICAL,
    )
    assert run.succeeded, run.reason
    assert words.encode() not in (run.task_directory / "checkpoint.json").read_bytes()
    assert (
        Workspace.load(run.task_directory, key=key).metadata["task_contract"]["original_request"]
        == words
    )


def test_request_path_passes_the_original_words_into_the_task_contract(tmp_path, monkeypatch):
    from fakes import FakeEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.core.orchestrator import Preset, run_request
    from vesper.core.workspace import Workspace
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    monkeypatch.setenv("VESPER_HOME", str(tmp_path / "home"))
    source = tmp_path / "input.txt"
    source.write_text("one two three", encoding="utf-8")
    spec = pipeline()
    words = "count all the words in my selected file"
    runner = runner_for(tmp_path)
    with TraceWriter(tmp_path / "traces.sqlite") as writer, TraceStore(writer.db_path) as store:
        result = run_request(
            words,
            registry=Registry([spec, EXTRACT, COUNT]),
            embedder=FakeEmbedder(),
            executor=runner.executor,
            writer=writer,
            store=store,
            gate=EgressGate(Redactor()),
            preset=Preset(spec, {"source_path": str(source)}, "test selection", {}),
            understand=False,
            confirm=lambda gate: True,
        )
        writer.flush()
        assert result.status == "executed", result.reason
        saved = Workspace.load(result.execution.task_directory).metadata["task_contract"]
        assert saved["original_request"] == words
        assert words not in json.dumps(store.get(result.trace_id)["plan_json"]["task_contract"])


def test_resume_refuses_changed_intent_before_reusing_work(tmp_path):
    from vesper.core.composite import CompositeStatus

    source = tmp_path / "input.txt"
    source.write_text("one two three", encoding="utf-8")
    runner = runner_for(tmp_path)
    first = runner.run(
        pipeline(), {"source_path": str(source)}, task_id="intent", request_text="count all words"
    )
    assert first.succeeded
    changed = runner.run(
        pipeline(), {"source_path": str(source)}, task_id="intent", request_text="count nouns only"
    )
    assert changed.status is CompositeStatus.REFUSED
    assert "task contract changed" in changed.reason


def test_legacy_resume_does_not_invent_the_missing_original_intent(tmp_path):
    from vesper.core.composite import CompositeStatus

    source = tmp_path / "input.txt"
    source.write_text("one two three", encoding="utf-8")
    runner = runner_for(tmp_path)
    run = runner.run(pipeline(), {"source_path": str(source)}, task_id="legacy")
    path = run.task_directory / "checkpoint.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    document["metadata"].pop("task_contract")
    path.write_text(json.dumps(document), encoding="utf-8")
    resumed = runner.run(pipeline(), {"source_path": str(source)}, task_id="legacy")
    assert resumed.status is CompositeStatus.REFUSED
    assert "legacy checkpoint" in resumed.reason


def test_a_contract_with_open_questions_or_too_few_steps_runs_nothing(tmp_path):
    from vesper.core.composite import CompositeStatus
    from vesper.core.task_contract import TaskBounds

    source = tmp_path / "input.txt"
    source.write_text("one two three", encoding="utf-8")
    runner = runner_for(tmp_path)
    waiting = replace(contract(), unresolved_questions=("Which file?",))
    run = runner.run(pipeline(), {"source_path": str(source)}, task=waiting, task_id="waiting")
    assert run.status is CompositeStatus.WAITING
    assert run.steps == ()
    bounded = replace(contract(), bounds=TaskBounds(max_steps=1))
    stopped = runner.run(pipeline(), {"source_path": str(source)}, task=bounded, task_id="bound")
    assert stopped.status is CompositeStatus.REFUSED
    assert "step bound" in stopped.reason and stopped.steps == ()


def test_contract_cannot_change_the_registered_inputs_or_checks(tmp_path):
    from vesper.core.composite import CompositeStatus

    source = tmp_path / "input.txt"
    source.write_text("one two three", encoding="utf-8")
    for changed in (
        replace(contract(), selected_inputs=("invented_input",)),
        replace(contract(), completion_checks=("an_unregistered_check",)),
    ):
        run = runner_for(tmp_path).run(pipeline(), {"source_path": str(source)}, task=changed)
        assert run.status is CompositeStatus.REFUSED
        assert "does not match" in run.reason and run.steps == ()
    assert not (tmp_path / "tasks").exists()


def test_estimated_cost_bound_is_checked_before_any_step_or_checkpoint(tmp_path):
    from vesper.capabilities.registry import Registry
    from vesper.core.composite import CompositeStatus
    from vesper.core.task_contract import TaskBounds, for_composite

    source = tmp_path / "input.txt"
    source.write_text("one two three", encoding="utf-8")
    expensive = replace(COUNT, cost_model=replace(COUNT.cost_model, money_usd=0.01))
    runner = runner_for(tmp_path)
    runner.registry = Registry([EXTRACT, expensive])
    task = for_composite(
        pipeline(),
        (EXTRACT, expensive),
        input_names=("source_path",),
        original_request="count",
        sensitivity=Sensitivity.NORMAL,
        bounds=TaskBounds(max_cost_usd=0),
    )
    run = runner.run(pipeline(), {"source_path": str(source)}, task=task)
    assert run.status is CompositeStatus.REFUSED
    assert "estimated-cost bound" in run.reason
    assert not (tmp_path / "tasks").exists()


def test_static_plan_changes_without_a_version_bump_are_not_reused(tmp_path):
    from vesper.core.composite import CompositeStatus

    source = tmp_path / "input.txt"
    source.write_text("one two three", encoding="utf-8")
    runner = runner_for(tmp_path)
    assert runner.run(pipeline(), {"source_path": str(source)}, task_id="wiring").succeeded
    spec = pipeline()
    changed_extract = replace(spec.steps[0], params={"source_path": str(source)})
    changed = replace(spec, steps=(changed_extract, spec.steps[1]))
    resumed = runner.run(changed, {"source_path": str(source)}, task_id="wiring")
    assert resumed.status is CompositeStatus.REFUSED
    assert "task contract changed" in resumed.reason


def test_bounds_are_a_ceiling_not_part_of_the_intent():
    from vesper.core.task_contract import TaskBounds

    task = contract()
    tighter = replace(task, bounds=TaskBounds(max_steps=4, max_seconds=60, max_cost_usd=0.01))
    assert tighter.intent_sha256 == task.intent_sha256
    assert tighter.sha256 != task.sha256


def test_the_stricter_of_two_bounds_wins_field_by_field():
    from vesper.core.task_contract import TaskBounds

    saved = TaskBounds(max_steps=10, max_seconds=600, max_cost_usd=0.02)
    asked = TaskBounds(max_steps=32, max_seconds=60, max_cost_usd=0.15)
    assert saved.tightest(asked) == TaskBounds(max_steps=10, max_seconds=60, max_cost_usd=0.02)
    assert asked.tightest(saved) == saved.tightest(asked)


def _bounded_run(runner, source, bounds, task_id):
    from vesper.core.task_contract import for_composite

    task = for_composite(
        pipeline(),
        (EXTRACT, COUNT),
        input_names=("source_path",),
        original_request="count all words",
        sensitivity=Sensitivity.NORMAL,
        bounds=bounds,
    )
    return runner.run(
        pipeline(), {"source_path": str(source)}, task=task, task_id=task_id,
        request_text="count all words",
    )  # fmt: skip


def test_a_resumed_task_is_never_widened_by_a_looser_policy(tmp_path):
    from vesper.core.task_contract import TaskBounds
    from vesper.core.workspace import Workspace

    source = tmp_path / "input.txt"
    source.write_text("one two three", encoding="utf-8")
    runner = runner_for(tmp_path)
    first = _bounded_run(runner, source, TaskBounds(max_cost_usd=0.02), "tight")
    assert first.succeeded, first.reason
    # The policy's default (no bounds given) is looser: the task keeps its own ceiling.
    resumed = runner.run(
        pipeline(), {"source_path": str(source)}, task_id="tight", request_text="count all words"
    )
    assert resumed.succeeded, resumed.reason
    assert resumed.task_contract.bounds.max_cost_usd == 0.02
    saved = Workspace.load(resumed.task_directory).metadata["task_contract"]["bounds"]
    assert saved["max_cost_usd"] == 0.02


def test_a_resumed_task_takes_a_stricter_policy_and_refuses_what_no_longer_fits(tmp_path):
    from vesper.capabilities.registry import Registry
    from vesper.core.composite import CompositeStatus
    from vesper.core.task_contract import TaskBounds
    from vesper.core.workspace import Workspace

    source = tmp_path / "input.txt"
    source.write_text("one two three", encoding="utf-8")
    runner = runner_for(tmp_path)
    assert _bounded_run(runner, source, TaskBounds(), "policy").succeeded
    tightened = _bounded_run(runner, source, TaskBounds(max_steps=5, max_cost_usd=0.05), "policy")
    assert tightened.succeeded, tightened.reason
    assert tightened.task_contract.bounds.max_steps == 5
    assert (
        Workspace.load(tightened.task_directory).metadata["task_contract"]["bounds"]["max_steps"]
        == 5
    )

    expensive = replace(COUNT, cost_model=replace(COUNT.cost_model, money_usd=0.01))
    runner.registry = Registry([EXTRACT, expensive])
    first = _bounded_run(runner, source, TaskBounds(max_cost_usd=0.02), "shrunk")
    assert first.succeeded, first.reason
    refused = _bounded_run(runner, source, TaskBounds(max_cost_usd=0.001), "shrunk")
    assert refused.status is CompositeStatus.REFUSED
    assert "estimated-cost bound" in refused.reason


class Clock:
    """A runner clock: every reading is ``step`` seconds after the one before."""

    def __init__(self, step):
        self.now, self.step = 0.0, step

    def __call__(self):
        self.now += self.step
        return self.now


def test_the_time_bound_stops_between_steps_and_a_rerun_continues(tmp_path):
    from vesper.core.composite import CompositeStatus
    from vesper.core.task_contract import TaskBounds

    source = tmp_path / "input.txt"
    source.write_text("one two three", encoding="utf-8")
    runner = runner_for(tmp_path)
    runner.clock = Clock(100.0)  # started at 100; 200 before the first step, 300 before the next
    stopped = _bounded_run(runner, source, TaskBounds(max_seconds=150), "slow")
    assert stopped.status is CompositeStatus.EXHAUSTED
    assert [run.step_id for run in stopped.steps] == ["extract"]
    assert "time bound" in stopped.reason and "again continues" in stopped.reason
    # A rerun is the owner asking again: a fresh window, and the finished step is reused.
    runner.clock = Clock(0.001)
    resumed = _bounded_run(runner, source, TaskBounds(max_seconds=150), "slow")
    assert resumed.succeeded, resumed.reason
    assert [run.reused for run in resumed.steps] == [True, False]


def test_money_spent_stays_spent_across_reruns_of_a_task(tmp_path):
    from vesper.capabilities.registry import Registry
    from vesper.core.composite import CompositeStatus
    from vesper.core.task_contract import TaskBounds, for_composite
    from vesper.core.workspace import Workspace

    source = tmp_path / "input.txt"
    source.write_text("one two three", encoding="utf-8")
    priced = [
        replace(s, cost_model=replace(s.cost_model, money_usd=0.01)) for s in (EXTRACT, COUNT)
    ]
    runner = runner_for(tmp_path)
    runner.registry = Registry(priced)
    task = for_composite(
        pipeline(), tuple(priced), input_names=("source_path",), original_request="count",
        sensitivity=Sensitivity.NORMAL, bounds=TaskBounds(max_cost_usd=0.02),
    )  # fmt: skip
    first = runner.run(pipeline(), {"source_path": str(source)}, task=task, task_id="paid")
    assert first.succeeded, first.reason
    assert first.spent_usd == pytest.approx(0.02)
    # The extracted text changes, so both steps would run again: $0.02 more than the bound allows.
    text = Path(Workspace.load(first.task_directory).artifacts["text_file"].value)
    text.write_text("one two three four", encoding="utf-8")
    again = runner.run(pipeline(), {"source_path": str(source)}, task=task, task_id="paid")
    assert again.status is CompositeStatus.EXHAUSTED
    assert "cost bound" in again.reason and again.steps == ()
    assert again.spent_usd == pytest.approx(0.02)


def test_the_budget_is_traced_as_numbers_only(tmp_path):
    source = tmp_path / "input.txt"
    source.write_text("one two three", encoding="utf-8")
    run = runner_for(tmp_path).run(pipeline(), {"source_path": str(source)}, task_id="traced")
    budget = run.as_trace_fields()["plan_json"]["budget"]
    assert set(budget) == {"spent_usd", "run_ms", "step_runs"}
    assert budget["step_runs"] == 2 and budget["spent_usd"] == 0


def test_a_bound_reached_is_put_to_the_owner_not_reported_as_a_failure(tmp_path, monkeypatch):
    from fakes import FakeEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.core import composite as composite_module
    from vesper.core.composite import CompositeStatus
    from vesper.core.orchestrator import Preset, run_request
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    monkeypatch.setenv("VESPER_HOME", str(tmp_path / "home"))
    real_run = composite_module.CompositeRunner.run

    def stopped(self, *args, **kwargs):  # the real run, then a bound reached at its end
        run = real_run(self, *args, **kwargs)
        return replace(run, status=CompositeStatus.EXHAUSTED, reason="the time bound was reached")

    monkeypatch.setattr(composite_module.CompositeRunner, "run", stopped)
    source = tmp_path / "input.txt"
    source.write_text("one two three", encoding="utf-8")
    spec = pipeline()
    runner = runner_for(tmp_path)
    with TraceWriter(tmp_path / "traces.sqlite") as writer, TraceStore(writer.db_path) as store:
        result = run_request(
            "count the words", registry=Registry([spec, EXTRACT, COUNT]),
            embedder=FakeEmbedder(), executor=runner.executor, writer=writer, store=store,
            gate=EgressGate(Redactor()),
            preset=Preset(spec, {"source_path": str(source)}, "test selection", {}),
            understand=False, confirm=lambda gate: True,
        )  # fmt: skip
        writer.flush()
        row = store.get(result.trace_id)
    assert result.status == "needs_input"
    assert result.question == "the time bound was reached"
    assert row["outcome"] == "needs_input" and row["error"] is None
