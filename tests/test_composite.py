"""COMPOSITE execution: validate everything first, run in order, resume after failure.

Steps are real sandboxed tools from ``executor_tools``: an extractor that writes a
file, and a word counter that reads it.
"""

import json
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from capability_fixtures import composite, tool
from vesper.capabilities.registry import Registry
from vesper.capabilities.spec import CapabilityClass, CapabilitySpec, Handler
from vesper.core.composite import CompositeRunner, CompositeStatus, plan_composite
from vesper.core.enums import Sensitivity, SideEffectLevel
from vesper.core.executor import Executor
from vesper.core.orchestrator import run_capability, run_job
from vesper.core.workspace import Workspace
from vesper.memory.traces import TraceRecord, TraceStore, TraceWriter
from vesper.safety.sandbox.passthrough import PassThroughBackend
from vesper.verify import contract

TESTS_DIR = Path(__file__).parent
FILE_PATH = {"type": "string", "format": "file-path", "must_exist": True}
CHECKPOINT_KEY = "33" * 32


def tool_spec(
    capability_id, function, inputs, outputs, *, verifier=("output_matches_schema",), **extra
):
    data = tool(
        id=capability_id,
        input_schema={"type": "object", "required": list(inputs), "properties": inputs},
        output_schema={"type": "object", "properties": outputs},
        preconditions=[],
        verifier=list(verifier),
        **extra,
    )
    spec = CapabilitySpec.from_mapping(data, source=f"{capability_id}.yaml")
    return replace(spec, handler=Handler(entrypoint=f"executor_tools:{function}", sandbox=True))


EXTRACT = tool_spec(
    "demo.extract",
    "extract",
    {"source_path": FILE_PATH},
    {"artifact": {"type": "file"}},
    verifier=("output_matches_schema", "file_exists", "output_non_empty"),
)
COUNT = tool_spec(
    "demo.count",
    "count_words",
    {"text_path": FILE_PATH},
    {"words": {"type": "integer"}},
    side_effects="FILESYSTEM_READ",
)


DEFAULT_STEPS = [
    {
        "id": "extract",
        "capability": "demo.extract",
        "params": {"source_path": "$source_path"},
        "produces": ["text_file"],
    },
    {
        "id": "count",
        "capability": "demo.count",
        "params": {"text_path": "$text_file"},
        "produces": ["words"],
    },
]


def step(step_id, capability, produces, **params):
    return {"id": step_id, "capability": capability, "params": params, "produces": [produces]}


def pipeline(steps=None, **overrides):
    fields = {
        "id": "demo.pipeline",
        "input_schema": {
            "type": "object",
            "required": ["source_path"],
            "properties": {"source_path": FILE_PATH},
        },
        "output_schema": {"type": "object", "properties": {"words": {"type": "integer"}}},
        "verifier": ["output_matches_schema"],
        "side_effects": "FILESYSTEM_WRITE",
        "steps": steps or DEFAULT_STEPS,
    } | overrides
    return CapabilitySpec.from_mapping(composite(**fields), source="pipeline.yaml")


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "input" / "notes.txt"
    path.parent.mkdir()
    path.write_text("one two three four", encoding="utf-8")
    return path


def runner_for(tmp_path, *specs, checkpoint_key=None):
    backend = PassThroughBackend(allowed_packages=("executor_tools",), extra_sys_path=(TESTS_DIR,))
    return CompositeRunner(
        executor=Executor(backends=[backend]),
        registry=Registry([EXTRACT, COUNT, *specs]),
        tasks_root=tmp_path / "tasks",
        checkpoint_key=checkpoint_key,
    )


# ------------------------------------------------------------------ running
def test_a_composite_runs_its_steps_and_passes_values_between_them(tmp_path, source):
    run = runner_for(tmp_path).run(pipeline(), {"source_path": str(source)}, task_id="t1")

    assert run.status is CompositeStatus.SUCCEEDED, run.reason
    assert run.result == {"words": 4}
    assert [step.step_id for step in run.steps] == ["extract", "count"]
    assert not any(step.reused for step in run.steps)
    assert run.aggregate_side_effects is SideEffectLevel.FILESYSTEM_WRITE
    # Every file the steps made lives inside the task directory.
    extracted = Workspace.load(run.task_directory).artifacts["text_file"].value
    assert Path(extracted).is_relative_to(run.task_directory)


def test_queue_json_sensitivity_labels_keep_their_enum_meaning(tmp_path, source):
    run = runner_for(tmp_path).run(pipeline(), {"source_path": str(source)}, sensitivity="NORMAL")
    assert run.succeeded, run.reason
    assert run.checkpoint_protected is False


def test_steps_run_in_dependency_order_not_declared_order(tmp_path, source):
    reversed_steps = [
        {
            "id": "count",
            "capability": "demo.count",
            "params": {"text_path": "$text_file"},
            "produces": ["words"],
        },
        {
            "id": "extract",
            "capability": "demo.extract",
            "params": {"source_path": "$source_path"},
            "produces": ["text_file"],
        },
    ]
    run = runner_for(tmp_path).run(pipeline(reversed_steps), {"source_path": str(source)})
    assert run.succeeded, run.reason
    assert [step.step_id for step in run.steps] == ["extract", "count"]


def test_a_checkpoint_is_written_after_every_step(tmp_path, source):
    run = runner_for(tmp_path).run(pipeline(), {"source_path": str(source)}, task_id="t1")
    workspace = Workspace.load(run.task_directory)
    assert workspace.completed == ["extract", "count"]
    assert workspace.step_states == {"extract": "completed", "count": "completed"}
    assert set(workspace.artifacts) == {"source_path", "text_file", "words"}


# ------------------------------------------------------------------ resume, never restart
def marker_pipeline(marker):
    counter = tool_spec(
        "demo.count_marked",
        "count_words_after_marker",
        {"text_path": FILE_PATH, "marker_path": {"type": "string"}},
        {"words": {"type": "integer"}},
        side_effects="FILESYSTEM_READ",
    )
    steps = [
        {
            "id": "extract",
            "capability": "demo.extract",
            "params": {"source_path": "$source_path"},
            "produces": ["text_file"],
        },
        {
            "id": "count",
            "capability": "demo.count_marked",
            "params": {"text_path": "$text_file", "marker_path": str(marker)},
            "produces": ["words"],
        },
    ]
    return pipeline(steps), counter


def test_a_failed_task_resumes_from_the_failed_step(tmp_path, source):
    marker = tmp_path / "marker"
    spec, counter = marker_pipeline(marker)
    runner = runner_for(tmp_path, counter)

    first = runner.run(spec, {"source_path": str(source)}, task_id="resume")
    assert first.status is CompositeStatus.FAILED
    assert "step count" in first.reason and "resumes from this step" in first.reason
    assert Workspace.load(first.task_directory).completed == ["extract"]

    marker.touch()
    second = runner.run(spec, {"source_path": str(source)}, task_id="resume")
    assert second.status is CompositeStatus.SUCCEEDED, second.reason
    assert [(s.step_id, s.reused) for s in second.steps] == [("extract", True), ("count", False)]
    assert "1 step(s) reused" in second.reason


def test_a_step_whose_output_changed_runs_again_with_everything_after_it(tmp_path, source):
    marker = tmp_path / "marker"
    spec, counter = marker_pipeline(marker)
    runner = runner_for(tmp_path, counter)
    first = runner.run(spec, {"source_path": str(source)}, task_id="stale")

    extracted = Path(Workspace.load(first.task_directory).artifacts["text_file"].value)
    extracted.write_text("tampered with", encoding="utf-8")
    marker.touch()

    second = runner.run(spec, {"source_path": str(source)}, task_id="stale")
    assert second.succeeded, second.reason
    assert [s.reused for s in second.steps] == [False, False]
    assert second.result == {"words": 4}  # recomputed from the source, not the tampered file


def test_resuming_with_different_inputs_is_refused(tmp_path, source):
    marker = tmp_path / "marker"
    spec, counter = marker_pipeline(marker)
    runner = runner_for(tmp_path, counter)
    runner.run(spec, {"source_path": str(source)}, task_id="t")

    other = source.with_name("other.txt")
    other.write_text("five six", encoding="utf-8")
    run = runner.run(spec, {"source_path": str(other)}, task_id="t")
    assert run.status is CompositeStatus.REFUSED
    assert "different inputs" in run.reason


def test_resuming_after_the_input_file_changed_is_refused(tmp_path, source):
    marker = tmp_path / "marker"
    spec, counter = marker_pipeline(marker)
    runner = runner_for(tmp_path, counter)
    runner.run(spec, {"source_path": str(source)}, task_id="t")

    source.write_text("the source changed", encoding="utf-8")
    run = runner.run(spec, {"source_path": str(source)}, task_id="t")
    assert run.status is CompositeStatus.REFUSED
    assert "changed since the task started" in run.reason


def test_a_changed_step_version_invalidates_it_and_everything_after_it(tmp_path, source):
    marker = tmp_path / "marker"
    spec, counter = marker_pipeline(marker)
    first_runner = runner_for(tmp_path, counter)
    first = first_runner.run(spec, {"source_path": str(source)}, task_id="versions")
    assert first.status is CompositeStatus.FAILED
    marker.touch()

    changed_extract = replace(EXTRACT, version="9.0.0")
    backend = PassThroughBackend(allowed_packages=("executor_tools",), extra_sys_path=(TESTS_DIR,))
    second_runner = CompositeRunner(
        executor=Executor(backends=[backend]),
        registry=Registry([changed_extract, COUNT, counter]),
        tasks_root=tmp_path / "tasks",
    )
    second = second_runner.run(spec, {"source_path": str(source)}, task_id="versions")

    assert second.succeeded, second.reason
    assert [step.reused for step in second.steps] == [False, False]


def test_a_changed_composite_version_is_not_resumed(tmp_path, source):
    spec = pipeline()
    runner = runner_for(tmp_path)
    assert runner.run(spec, {"source_path": str(source)}, task_id="composite-version").succeeded

    changed = replace(spec, version="9.0.0")
    resumed = runner.run(changed, {"source_path": str(source)}, task_id="composite-version")
    assert resumed.status is CompositeStatus.REFUSED
    assert "composite version changed" in resumed.reason


def test_a_checkpoint_copied_from_another_task_is_not_resumed(tmp_path, source):
    runner = runner_for(tmp_path)
    first = runner.run(pipeline(), {"source_path": str(source)}, task_id="right-task")
    checkpoint = first.task_directory / "checkpoint.json"
    document = json.loads(checkpoint.read_text(encoding="utf-8"))
    document["task_id"] = "another-task"
    checkpoint.write_text(json.dumps(document), encoding="utf-8")

    resumed = runner.run(pipeline(), {"source_path": str(source)}, task_id="right-task")
    assert resumed.status is CompositeStatus.REFUSED
    assert "belongs to another task" in resumed.reason


@pytest.mark.parametrize("task_id", ["../escaped", "../../outside", "a/b"])
def test_a_task_id_cannot_write_outside_the_tasks_root(tmp_path, source, task_id):
    run = runner_for(tmp_path).run(pipeline(), {"source_path": str(source)}, task_id=task_id)
    assert run.status is CompositeStatus.REFUSED
    assert "plain identifier" in run.reason
    assert not (tmp_path / "tasks").exists()


def test_cancellation_between_steps_keeps_verified_progress_for_resume(tmp_path, source):
    runner = runner_for(tmp_path)
    task = tmp_path / "tasks" / "cancelled"

    def stop_after_extract():
        checkpoint = task / "checkpoint.json"
        if not checkpoint.is_file():
            return False
        return Workspace.load(task).completed == ["extract"]

    stopped = runner.run(
        pipeline(),
        {"source_path": str(source)},
        task_id="cancelled",
        should_stop=stop_after_extract,
    )
    assert stopped.status is CompositeStatus.CANCELLED
    assert "1 of 2" in stopped.reason and "extract" in stopped.reason
    assert Workspace.load(task).completed == ["extract"]

    resumed = runner.run(pipeline(), {"source_path": str(source)}, task_id="cancelled")
    assert resumed.succeeded, resumed.reason
    assert [(step.step_id, step.reused) for step in resumed.steps] == [
        ("extract", True),
        ("count", False),
    ]


# ------------------------------------------------------------------ validation before anything runs
def problems_for(spec, registry, **kwargs):
    plan, problems = plan_composite(spec, registry, **kwargs)
    assert plan is None
    return " | ".join(problems)


def test_an_invalid_plan_is_never_partially_executed(tmp_path, source):
    steps = [
        {
            "id": "extract",
            "capability": "demo.extract",
            "params": {"source_path": "$source_path"},
            "produces": ["text_file"],
        },
        {
            "id": "count",
            "capability": "demo.count",
            "params": {"text_path": "$nothing"},
            "produces": ["words"],
        },
    ]
    run = runner_for(tmp_path).run(pipeline(steps), {"source_path": str(source)}, task_id="bad")
    assert run.status is CompositeStatus.INVALID
    assert "$nothing is produced by nothing" in run.reason
    assert not (tmp_path / "tasks" / "bad").exists()  # the first step never ran


def test_every_plan_problem_is_reported_together():
    steps = [
        {"id": "a", "capability": "demo.missing", "params": {}, "produces": ["x"]},
        {
            "id": "b",
            "capability": "demo.count",
            "params": {"text_path": "$y", "colour": "red"},
            "produces": ["nope"],
        },
    ]
    problems = problems_for(pipeline(steps), Registry([EXTRACT, COUNT]))
    assert "no capability demo.missing" in problems
    assert "$y is produced by nothing" in problems
    assert "demo.count has no parameter colour" in problems
    assert "output 'words' is not produced" in problems


def test_a_reference_of_the_wrong_type_is_caught_before_running():
    numeric_input = tool_spec(
        "demo.double",
        "count_words",
        {"number": {"type": "integer"}},
        {"words": {"type": "integer"}},
        side_effects="NONE",
    )
    steps = [
        {
            "id": "extract",
            "capability": "demo.extract",
            "params": {"source_path": "$source_path"},
            "produces": ["text_file"],
        },
        {
            "id": "double",
            "capability": "demo.double",
            "params": {"number": "$text_file"},
            "produces": ["words"],
        },
    ]
    problems = problems_for(pipeline(steps), Registry([EXTRACT, numeric_input]))
    assert "number expects integer but $text_file is file" in problems


def test_a_cycle_is_refused():
    loop_a = tool_spec(
        "demo.loop_a", "count_words", {"text_path": FILE_PATH}, {"artifact": {"type": "file"}}
    )
    loop_b = tool_spec(
        "demo.loop_b", "count_words", {"text_path": FILE_PATH}, {"artifact": {"type": "file"}}
    )
    steps = [
        {
            "id": "a",
            "capability": "demo.loop_a",
            "params": {"text_path": "$from_b"},
            "produces": ["from_a"],
        },
        {
            "id": "b",
            "capability": "demo.loop_b",
            "params": {"text_path": "$from_a"},
            "produces": ["from_b"],
        },
    ]
    spec = pipeline(
        steps, output_schema={"type": "object", "properties": {"from_b": {"type": "file"}}}
    )
    assert "steps form a cycle" in problems_for(spec, Registry([loop_a, loop_b]))


def test_a_composite_may_not_understate_its_side_effects():
    spec = pipeline(side_effects="FILESYSTEM_READ")
    assert "may not understate what it does" in problems_for(spec, Registry([EXTRACT, COUNT]))


def test_a_composite_is_never_a_step_of_another():
    # ACTION steps run from Phase 3 (test_project_scaffold_docs.py); nesting stays refused.
    nested = replace(EXTRACT, capability_class=CapabilityClass.COMPOSITE)
    assert "composites run TOOL, MODEL and ACTION steps" in problems_for(
        pipeline(), Registry([nested, COUNT])
    )


def test_a_step_that_may_not_see_the_content_is_refused():
    networked = replace(EXTRACT, requires_network=True, max_sensitivity=Sensitivity.NORMAL)
    problems = problems_for(
        pipeline(), Registry([networked, COUNT]), sensitivity=Sensitivity.CRITICAL
    )
    assert "may not see CRITICAL content" in problems


def test_a_missing_required_step_parameter_is_caught():
    steps = [
        {"id": "extract", "capability": "demo.extract", "params": {}, "produces": ["text_file"]},
        {
            "id": "count",
            "capability": "demo.count",
            "params": {"text_path": "$text_file"},
            "produces": ["words"],
        },
    ]
    assert "needs source_path, which is not given" in problems_for(
        pipeline(steps), Registry([EXTRACT, COUNT])
    )


# ------------------------------------------------------------------ sensitivity and verification
def test_derived_artifacts_inherit_the_request_sensitivity(tmp_path, source):
    run = runner_for(tmp_path, checkpoint_key=CHECKPOINT_KEY).run(
        pipeline(), {"source_path": str(source)}, task_id="secret", sensitivity=Sensitivity.CRITICAL
    )
    assert run.succeeded, run.reason
    artifacts = Workspace.load(run.task_directory, key=CHECKPOINT_KEY).artifacts
    assert {a.sensitivity for a in artifacts.values()} == {Sensitivity.CRITICAL}


def test_sensitive_task_refuses_before_writing_a_plaintext_checkpoint(tmp_path, source):
    run = runner_for(tmp_path).run(
        pipeline(),
        {"source_path": str(source)},
        task_id="unprotected",
        sensitivity=Sensitivity.HIGH,
    )
    assert run.status is CompositeStatus.REFUSED
    assert "protected checkpoint key" in run.reason
    assert not (tmp_path / "tasks" / "unprotected" / "checkpoint.json").exists()


def test_the_request_path_hands_protection_to_a_sensitive_composite(tmp_path, source, monkeypatch):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path / "home"))
    backend = PassThroughBackend(allowed_packages=("executor_tools",), extra_sys_path=(TESTS_DIR,))
    spec = pipeline()
    registry = Registry([EXTRACT, COUNT])
    run = run_capability(
        spec,
        {"source_path": str(source)},
        executor=Executor(backends=[backend]),
        registry=registry,
        sensitivity=Sensitivity.HIGH,
        checkpoint_key=CHECKPOINT_KEY,
        task_id="request-path",
    )
    assert run.succeeded, run.reason
    assert Workspace.load(run.task_directory, key=CHECKPOINT_KEY).completed == ["extract", "count"]


def test_a_cancelled_queued_composite_is_traced_as_cancelled(tmp_path, source, monkeypatch):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path / "home"))
    backend = PassThroughBackend(allowed_packages=("executor_tools",), extra_sys_path=(TESTS_DIR,))
    spec = pipeline()
    registry = Registry([EXTRACT, COUNT, spec])
    record = TraceRecord(
        id="a" * 32, entry_point="cli", raw_text="count this", sensitivity="NORMAL"
    )
    job = SimpleNamespace(
        id="job-1",
        attempts=1,
        created_at=0.0,
        capability=spec.id,
        version=spec.version,
        params={"source_path": str(source)},
        record=asdict(record),
        plan={},
    )
    with TraceWriter(tmp_path / "traces.sqlite") as writer:
        done = run_job(
            job,
            registry=registry,
            executor=Executor(backends=[backend]),
            writer=writer,
            should_stop=lambda: True,
            clock=lambda: 1.0,
        )
        writer.flush()
        with TraceStore(writer.db_path) as store:
            row = store.get(record.id)
    assert done.status == "cancelled"
    assert row["outcome"] == "cancelled" and row["error"] is None


def test_the_composites_own_result_is_verified(tmp_path, source, monkeypatch):
    # Every step passes its own checks; only the composite's promise fails.
    monkeypatch.setattr(contract, "_REGISTRY", dict(contract._REGISTRY))

    @contract.check("at_least_ten_words")
    def at_least_ten(result, params, context):
        if result["words"] >= 10:
            return contract.CheckResult.ok("enough words")
        return contract.CheckResult.failed(f"only {result['words']} words")

    spec = pipeline(verifier=["output_matches_schema", "at_least_ten_words"])
    run = runner_for(tmp_path).run(spec, {"source_path": str(source)}, task_id="v")
    assert all(step.succeeded for step in run.steps)
    assert run.status is CompositeStatus.FAILED
    assert "only 4 words" in run.reason
    assert run.result is None


# ------------------------------------------------------------------ traces
def test_trace_rows_cover_the_plan_its_steps_and_their_attempts(tmp_path, source):
    run = runner_for(tmp_path).run(pipeline(), {"source_path": str(source)}, task_id="tr")
    parent = TraceRecord(entry_point="cli", raw_text="count the words", **run.as_trace_fields())
    assert parent.executed == "demo.pipeline@0.1.0"
    assert [step["id"] for step in parent.plan_json["steps"]] == ["extract", "count"]

    rows = run.step_records(parent)
    steps = [row for row in rows if row.parent_id == parent.id]
    attempts = [row for row in rows if row.parent_id != parent.id]
    assert [row.executed for row in steps] == ["demo.extract@1.2.0", "demo.count@1.2.0"]
    assert len(attempts) == 2 and {a.parent_id for a in attempts} == {s.id for s in steps}


def test_a_reused_step_is_not_traced_again(tmp_path, source):
    marker = tmp_path / "marker"
    spec, counter = marker_pipeline(marker)
    runner = runner_for(tmp_path, counter)
    runner.run(spec, {"source_path": str(source)}, task_id="r")
    marker.touch()
    second = runner.run(spec, {"source_path": str(source)}, task_id="r")

    parent = TraceRecord(entry_point="cli", raw_text="x", **second.as_trace_fields())
    step_rows = [row for row in second.step_records(parent) if row.parent_id == parent.id]
    assert [row.executed for row in step_rows] == ["demo.count_marked@1.2.0"]
    assert parent.plan_json["steps"][0]["status"] == "reused"
