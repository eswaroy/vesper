"""W06: source privacy raises trace/artifact labels even for innocuous request words."""

from dataclasses import replace

from capability_fixtures import composite
from vesper.capabilities.registry import Registry
from vesper.capabilities.spec import CapabilitySpec
from vesper.core.composite import CompositeRunner
from vesper.core.enums import Sensitivity, Tier
from vesper.core.executor import Attempt, Execution, ExecutionStatus, Executor
from vesper.memory.contacts import ContactStore
from vesper.memory.traces import TraceRecord


def execution(level):
    return Execution(
        "contacts.lookup",
        "1.0.0",
        ExecutionStatus.SUCCEEDED,
        {},
        "run",
        None,
        (
            Attempt(
                1,
                ExecutionStatus.SUCCEEDED,
                1,
                None,
                value={"done": "Private contact information", "_sensitivity": level},
            ),
        ),
        "kept",
        tier=Tier.TOOL,
    )


def test_private_result_and_its_attempt_trace_are_labelled_high():
    run = execution("HIGH")
    fields = run.as_trace_fields()
    assert fields["sensitivity"] == "HIGH" and fields["retention_class"] == "HIGH"
    parent = TraceRecord(entry_point="cli", sensitivity="HIGH", retention_class="HIGH")
    assert all(row.sensitivity == Sensitivity.HIGH for row in run.attempt_records(parent))


def test_private_result_cannot_enter_an_unencrypted_composite_checkpoint(tmp_path):
    from test_request_path import RealisticEmbedder

    with ContactStore() as contacts:
        contacts.add("Rahul", ["rahul@example.com"])
    registry = Registry.load(embedder=RealisticEmbedder())
    spec = CapabilitySpec.from_mapping(
        composite(
            id="demo.contact",
            input_schema={
                "type": "object",
                "properties": {"query": {"type": "string", "default": "Rahul"}},
            },
            output_schema={"type": "object", "properties": {"done": {"type": "string"}}},
            steps=[
                {
                    "id": "find",
                    "capability": "contacts.lookup",
                    "params": {"query": "Rahul"},
                    "produces": ["done"],
                }
            ],
            side_effects="FILESYSTEM_READ",
        )
    )
    run = CompositeRunner(
        Executor(runs_root=tmp_path / "runs"), registry, tasks_root=tmp_path / "tasks"
    ).run(spec, {}, task_id="private")
    assert not run.succeeded
    assert "protected checkpoint key" in run.reason
    assert "rahul@example.com" not in (tmp_path / "tasks/private/checkpoint.json").read_text()


def test_source_privacy_never_lowers_a_critical_parent_trace():
    from vesper.core.result_privacy import trace_fields

    run = execution("HIGH")
    parent = TraceRecord(entry_point="cli", sensitivity="CRITICAL", retention_class="CRITICAL")
    fields = trace_fields(parent, run)
    assert fields["sensitivity"] == "CRITICAL" and fields["retention_class"] == "CRITICAL"
    invalid = replace(run, attempts=(replace(run.attempts[0], value={"_sensitivity": "INVALID"}),))
    assert trace_fields(parent, invalid)["sensitivity"] == "CRITICAL"


def test_private_artifact_cannot_reach_a_public_action_plan(tmp_path):
    from test_request_path import RealisticEmbedder
    from vesper.safety.undo import UndoJournal

    class GuardedExecutor(Executor):
        def plan_action(self, spec, params):
            raise AssertionError("private data reached a public ACTION plan")

    with ContactStore() as contacts:
        contacts.add("Rahul", ["rahul@example.com"])
    registry = Registry.load(embedder=RealisticEmbedder())
    spec = CapabilitySpec.from_mapping(
        composite(
            id="demo.private_post",
            input_schema={
                "type": "object",
                "properties": {"query": {"type": "string", "default": "Rahul"}},
            },
            output_schema={"type": "object", "properties": {"planned": {"type": "integer"}}},
            steps=[
                {
                    "id": "find",
                    "capability": "contacts.lookup",
                    "params": {"query": "Rahul"},
                    "produces": ["private=done"],
                },
                {
                    "id": "post",
                    "capability": "social.post_bluesky",
                    "params": {"text": "$private"},
                    "produces": ["planned"],
                },
            ],
            side_effects="IRREVERSIBLE",
            reversible=False,
            confirmation="ALWAYS_CONFIRM",
            requires_network=True,
            max_sensitivity="HIGH",
        )
    )
    runner = CompositeRunner(
        GuardedExecutor(runs_root=tmp_path / "runs"),
        registry,
        tasks_root=tmp_path / "tasks",
        checkpoint_key="33" * 32,
    )
    with UndoJournal(tmp_path / "undo", trash=lambda p: None) as journal:
        run = runner.run(
            spec,
            {},
            task_id="private-post",
            journal=journal,
            trace_id="f" * 32,
            confirm_step=lambda *a: True,
        )
    assert not run.succeeded and "HIGH" in run.reason
