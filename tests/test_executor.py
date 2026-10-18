"""The tool execution layer: every way a call can go, and what the person is told.

Sandboxed tests run real child processes through the pass-through backend, allowed
to import ``executor_tools`` from this directory. Nothing is mocked between the
executor and the handler.
"""

from dataclasses import replace
from pathlib import Path

import pytest

from capability_fixtures import composite, tool
from vesper.capabilities.spec import CapabilityClass, CapabilitySpec, Handler, Status
from vesper.core import binaries
from vesper.core.enums import Tier
from vesper.core.executor import (
    ExecutionStatus,
    Executor,
    ParameterError,
    check_preconditions,
    validate_params,
)
from vesper.memory.traces import TraceRecord
from vesper.safety.sandbox.passthrough import PassThroughBackend
from vesper.verify import contract

TESTS_DIR = Path(__file__).parent
VERIFIER = [
    "output_matches_schema",
    "file_exists",
    "output_non_empty",
    "output_differs_from_source",
]


def spec_for(function, *, sandbox=True, timeout_s=20.0, **overrides) -> CapabilitySpec:
    data = tool(
        id="demo.convert",
        input_schema={
            "type": "object",
            "required": ["source_path"],
            "properties": {
                "source_path": {"type": "string", "format": "file-path", "must_exist": True},
                "text": {"type": "string", "default": "converted"},
            },
        },
        output_schema={"type": "object", "properties": {"artifact": {"type": "file"}}},
        preconditions=[{"file_exists": "{source_path}"}],
        verifier=VERIFIER,
        **overrides,
    )
    spec = CapabilitySpec.from_mapping(data, source="demo.yaml")
    # The spec meta-schema only allows sandboxed handlers under vesper.capabilities.;
    # tests swap in a test module the backend below is allowed to import.
    return replace(
        spec,
        handler=Handler(
            entrypoint=f"executor_tools:{function}", sandbox=sandbox, timeout_s=timeout_s
        ),
    )


def in_process_spec(function, timeout_s=5.0) -> CapabilitySpec:
    data = tool(
        id="demo.facts",
        input_schema={
            "type": "object",
            "required": ["query"],
            "properties": {"query": {"type": "string"}},
        },
        output_schema={"type": "object", "properties": {"answer": {"type": "string"}}},
        preconditions=[],
        side_effects="FILESYSTEM_READ",
        verifier=["output_matches_schema"],
    )
    spec = CapabilitySpec.from_mapping(data, source="facts.yaml")
    return replace(
        spec,
        handler=Handler(
            entrypoint=f"executor_tools:{function}", sandbox=False, timeout_s=timeout_s
        ),
    )


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "input" / "report.pdf"
    path.parent.mkdir()
    path.write_bytes(b"%PDF-1.7 three pages")
    return path


@pytest.fixture
def executor(tmp_path):
    backend = PassThroughBackend(allowed_packages=("executor_tools",), extra_sys_path=(TESTS_DIR,))
    return Executor(runs_root=tmp_path / "runs", backends=[backend])


# ------------------------------------------------------------------ the happy path
def test_a_tool_runs_in_the_sandbox_and_is_verified(executor, source):
    run = executor.execute(spec_for("write_text"), {"source_path": str(source)})

    assert run.status is ExecutionStatus.SUCCEEDED, run.reason
    assert run.succeeded
    (attempt,) = run.attempts
    assert attempt.backend == "passthrough"
    assert attempt.timeout_enforced
    artifact = Path(run.result["artifact"])
    assert artifact.is_absolute() and artifact.is_file()
    assert artifact.parent == run.run_directory / "attempt-1"
    assert run.verification.passed


def test_literal_defaults_are_filled_and_passed_to_the_handler(executor, source):
    run = executor.execute(spec_for("write_text"), {"source_path": str(source)})
    assert run.params == {"source_path": str(source), "text": "converted"}
    assert Path(run.result["artifact"]).read_text(encoding="utf-8") == "converted"


# ------------------------------------------------------------------ verification and repair
def test_a_repairable_failure_is_retried_twice_then_surfaced(executor, source):
    run = executor.execute(spec_for("write_empty"), {"source_path": str(source)})

    assert run.status is ExecutionStatus.VERIFICATION_FAILED
    assert len(run.attempts) == 3  # one try plus two repairs, never a fourth
    assert len({attempt.directory for attempt in run.attempts}) == 3  # fresh directory each
    assert "0 bytes" in run.reason
    assert run.result is None


def test_a_failure_that_clears_on_retry_succeeds_and_is_marked_repaired(executor, source):
    run = executor.execute(spec_for("empty_once"), {"source_path": str(source)})
    assert run.status is ExecutionStatus.SUCCEEDED, run.reason
    assert len(run.attempts) == 2
    assert run.as_trace_fields()["repaired"] is True


def test_an_unrepairable_failure_is_not_retried(executor, source):
    run = executor.execute(spec_for("copy_source"), {"source_path": str(source)})
    assert run.status is ExecutionStatus.VERIFICATION_FAILED
    assert len(run.attempts) == 1
    assert "byte-identical" in run.reason


def test_a_broken_check_leaves_the_output_unverified_and_unusable(executor, source, monkeypatch):
    monkeypatch.setattr(contract, "_REGISTRY", dict(contract._REGISTRY))

    @contract.check("explodes_in_check")
    def explodes(result, params, context):
        raise RuntimeError("bug in the check")

    spec = spec_for("write_text")
    spec = replace(spec, verifier=("file_exists", "explodes_in_check"))
    run = executor.execute(spec, {"source_path": str(source)})
    assert run.status is ExecutionStatus.UNVERIFIED
    assert len(run.attempts) == 1  # our bug; retrying the tool cannot fix it
    assert run.result is None  # an unchecked output is never handed out
    assert "could not be verified" in run.reason


# ------------------------------------------------------------------ handler failures
def test_a_tool_may_not_report_an_output_outside_its_run(executor, source):
    run = executor.execute(spec_for("escape"), {"source_path": str(source)})
    assert run.status is ExecutionStatus.FAILED
    assert "outside its run directory" in run.reason


def test_a_precondition_raised_inside_the_sandbox_is_not_retried(executor, source):
    run = executor.execute(spec_for("cannot_run"), {"source_path": str(source)})
    assert run.status is ExecutionStatus.PRECONDITION_FAILED
    assert len(run.attempts) == 1
    assert "password-protected" in run.reason


def test_an_exception_is_reported_with_its_type(executor, source):
    run = executor.execute(spec_for("explode"), {"source_path": str(source)})
    assert run.status is ExecutionStatus.FAILED
    assert "ValueError: bad arithmetic inside the tool" in run.reason


def test_a_slow_tool_is_stopped_at_its_timeout(executor, source):
    run = executor.execute(spec_for("slow", timeout_s=0.5), {"source_path": str(source)})
    assert run.status is ExecutionStatus.TIMED_OUT
    assert run.attempts[0].timeout_enforced
    assert run.duration_ms < 10_000


def test_a_result_that_is_not_a_mapping_fails(executor, source):
    run = executor.execute(spec_for("not_a_mapping"), {"source_path": str(source)})
    assert run.status is ExecutionStatus.FAILED
    assert "not a mapping" in run.reason


def test_generated_code_is_refused_without_running(tmp_path, source):
    spec = replace(
        spec_for("write_text"),
        handler=Handler(entrypoint="vesper.capabilities.generated.cluster1:convert", sandbox=True),
    )
    run = Executor(runs_root=tmp_path / "runs").execute(spec, {"source_path": str(source)})
    assert run.status is ExecutionStatus.REFUSED
    assert "runs only inside the Docker sandbox" in run.reason


def test_the_factorys_approved_tools_run_under_the_guard_and_no_others(tmp_path, source):
    from vesper.safety.sandbox import Isolation, SandboxRefusedError

    seen = []

    class Recording:
        name, isolation = "recording", Isolation.PROCESS
        enforced = PassThroughBackend.enforced

        def available(self):
            return True

        def refusal(self, request):
            return None

        def run(self, request):
            seen.append((request.entrypoint, request.confine_writes))
            raise SandboxRefusedError("recorded, not run")

    runner = Executor(runs_root=tmp_path / "runs", backends=[Recording()])
    made = replace(
        spec_for("write_text"),
        handler=Handler(entrypoint="vesper.capabilities.made.word_count:run", sandbox=True),
    )
    runner.execute(made, {"source_path": str(source)})
    runner.execute(spec_for("write_text"), {"source_path": str(source)})
    assert seen == [
        ("vesper.capabilities.made.word_count:run", True),
        ("executor_tools:write_text", False),
    ]


def test_a_run_id_is_never_reused(executor, source):
    first = executor.execute(spec_for("write_text"), {"source_path": str(source)}, run_id="fixed")
    second = executor.execute(spec_for("write_text"), {"source_path": str(source)}, run_id="fixed")
    assert first.succeeded
    assert second.status is ExecutionStatus.REFUSED
    assert "already exists" in second.reason


# ------------------------------------------------------------------ class and status gates
def test_an_action_is_refused_until_the_undo_journal_exists(executor, source):
    action = replace(spec_for("write_text"), capability_class=CapabilityClass.ACTION)
    run = executor.execute(action, {"source_path": str(source)})
    assert run.status is ExecutionStatus.REFUSED
    assert "undo journal" in run.reason
    assert run.attempts == ()


def test_a_model_capability_runs_only_with_a_model_runtime(executor, source):
    model = replace(spec_for("write_text"), capability_class=CapabilityClass.MODEL)
    run = executor.execute(model, {"source_path": str(source)})
    assert run.status is ExecutionStatus.REFUSED and "model runtime" in run.reason


def test_a_composite_is_sent_to_the_composite_runner(executor):
    spec = CapabilitySpec.from_mapping(composite(), source="c.yaml")
    run = executor.execute(spec, {"repo_path": "C:/x"})
    assert run.status is ExecutionStatus.REFUSED
    assert "CompositeRunner" in run.reason


def test_a_deprecated_capability_is_not_run(executor, source):
    old = replace(spec_for("write_text"), status=Status.DEPRECATED)
    assert executor.execute(old, {"source_path": str(source)}).status is ExecutionStatus.REFUSED


def test_an_in_process_handler_may_not_declare_file_outputs(executor, source):
    spec = spec_for("write_text", sandbox=False)
    run = executor.execute(spec, {"source_path": str(source)})
    assert run.status is ExecutionStatus.REFUSED
    assert "cannot be confined" in run.reason


# ------------------------------------------------------------------ in-process handlers
def test_an_in_process_handler_runs_and_is_verified(executor):
    run = executor.execute(in_process_spec("facts"), {"query": "venv"})
    assert run.status is ExecutionStatus.SUCCEEDED, run.reason
    assert run.result == {"answer": "facts about venv"}
    assert run.attempts[0].backend == "in-process"


def test_an_in_process_timeout_says_the_work_could_not_be_killed(executor):
    run = executor.execute(in_process_spec("facts_slow", timeout_s=0.2), {"query": "x"})
    assert run.status is ExecutionStatus.TIMED_OUT
    assert not run.attempts[0].timeout_enforced
    assert "cannot be killed" in run.reason


def test_an_in_process_precondition_error_is_recognised(executor):
    run = executor.execute(in_process_spec("facts_cannot"), {"query": "x"})
    assert run.status is ExecutionStatus.PRECONDITION_FAILED
    assert "no interpreter is active" in run.reason


# ------------------------------------------------------------------ parameters
def params_problems(spec, params):
    with pytest.raises(ParameterError) as raised:
        validate_params(spec, params)
    return " | ".join(raised.value.problems)


def test_a_relative_path_is_refused_never_guessed():
    problem = params_problems(spec_for("write_text"), {"source_path": "report.pdf"})
    assert "must be a full path" in problem


def test_every_parameter_problem_is_reported_together(tmp_path):
    problem = params_problems(spec_for("write_text"), {"text": 5, "colour": "blue"})
    assert "unknown parameter(s) colour" in problem
    assert "missing required parameter source_path" in problem
    assert "text should be string, got int" in problem


def test_a_path_that_must_exist_is_checked(tmp_path):
    missing = tmp_path / "nope.pdf"
    assert "no such file" in params_problems(spec_for("write_text"), {"source_path": str(missing)})


def test_a_derived_default_is_left_for_the_handler(source):
    data = tool()  # output_path defaults to '<source>.docx'
    spec = CapabilitySpec.from_mapping(data, source="t.yaml")
    clean = validate_params(spec, {"source_path": str(source)})
    assert "output_path" not in clean
    assert clean["preserve_layout"] is True


def test_the_executor_reports_invalid_params_without_running(executor):
    run = executor.execute(spec_for("write_text"), {"source_path": "relative.pdf"})
    assert run.status is ExecutionStatus.INVALID_PARAMS
    assert run.attempts == () and run.run_directory is None


# ------------------------------------------------------------------ preconditions
def test_an_unknown_program_is_named_with_what_is_known(source, tmp_path):
    spec = replace(spec_for("write_text"), preconditions=({"binary_available": "wkhtmltopdf"},))
    (problem,) = check_preconditions(
        spec, {"source_path": str(source)}, offline=False, secrets_present=[], disk_root=tmp_path
    )
    assert "not a known program" in problem and "soffice" in problem


def test_a_known_program_that_is_missing_says_where_it_was_expected(source, tmp_path, monkeypatch):
    monkeypatch.setitem(
        binaries.KNOWN_BINARIES, "soffice", lambda: tmp_path / "missing" / "soffice.com"
    )
    spec = replace(spec_for("write_text"), preconditions=({"binary_available": "soffice"},))
    (problem,) = check_preconditions(
        spec, {"source_path": str(source)}, offline=False, secrets_present=[], disk_root=tmp_path
    )
    assert "expected it at" in problem


def test_disk_space_is_checked_before_running(source, tmp_path):
    spec = replace(spec_for("write_text"), preconditions=({"disk_free_mb": 10**12},))
    (problem,) = check_preconditions(
        spec, {"source_path": str(source)}, offline=False, secrets_present=[], disk_root=tmp_path
    )
    assert "MB free" in problem


def test_an_unknown_secret_state_fails_closed(source, tmp_path):
    spec = replace(spec_for("write_text"), requires_secrets=("reader_api_key",))
    problems = check_preconditions(
        spec, {"source_path": str(source)}, offline=False, secrets_present=None, disk_root=tmp_path
    )
    assert problems == [
        "it needs the secret reader_api_key; add it with `vesper secrets set reader_api_key`"
    ]


def test_a_networked_tool_does_not_run_offline(source, tmp_path):
    spec = replace(spec_for("write_text"), requires_network=True)
    problems = check_preconditions(
        spec, {"source_path": str(source)}, offline=True, secrets_present=[], disk_root=tmp_path
    )
    assert problems == ["it needs the network and vesper is offline"]


def test_the_executor_stops_at_an_unmet_precondition(tmp_path, source):
    spec = replace(spec_for("write_text"), preconditions=({"binary_available": "wkhtmltopdf"},))
    run = Executor(runs_root=tmp_path / "runs").execute(spec, {"source_path": str(source)})
    assert run.status is ExecutionStatus.PRECONDITION_FAILED
    assert run.reason.startswith("demo.convert cannot run:")
    assert run.attempts == ()


# ------------------------------------------------------------------ traces
def test_trace_fields_fit_the_schema_for_success_and_failure(executor, source):
    for function in ("write_text", "write_empty", "explode"):
        run = executor.execute(spec_for(function), {"source_path": str(source)})
        parent = TraceRecord(entry_point="cli", raw_text="convert it", **run.as_trace_fields())
        assert parent.executed == "demo.convert@1.2.0"
        assert parent.tier is Tier.TOOL
        children = run.attempt_records(parent)
        assert len(children) == len(run.attempts)
        assert all(child.parent_id == parent.id for child in children)
        assert [child.params_json["attempt"] for child in children] == list(
            range(1, len(run.attempts) + 1)
        )


def test_a_success_records_its_output_and_verification(executor, source):
    fields = executor.execute(
        spec_for("write_text"), {"source_path": str(source)}
    ).as_trace_fields()
    assert fields["error"] is None
    assert fields["verifier_score"] == 1.0
    assert fields["verifier_detail"]["outcome"] == "passed"
    assert fields["output_hash"] and "artifact" in fields["output_text"]


def test_a_failure_records_its_reason_and_no_output(executor, source):
    fields = executor.execute(spec_for("explode"), {"source_path": str(source)}).as_trace_fields()
    assert "bad arithmetic" in fields["error"]
    assert "output_text" not in fields


# ------------------------------------------------------------------ enums, optional paths, services
def enum_spec():
    data = tool(
        id="demo.pick",
        input_schema={
            "type": "object",
            "required": ["mode"],
            "properties": {
                "mode": {"type": "string", "enum": ["fast", "careful"]},
                "base_path": {
                    "type": "string",
                    "format": "file-path",
                    "must_exist": True,
                    "default": "",
                },
            },
        },
        output_schema={"type": "object", "properties": {"answer": {"type": "string"}}},
        preconditions=[],
        verifier=["output_matches_schema"],
    )
    return CapabilitySpec.from_mapping(data, source="pick.yaml")


def test_a_value_outside_the_enum_is_refused():
    assert "mode must be one of fast, careful, not 'reckless'" in params_problems(
        enum_spec(), {"mode": "reckless"}
    )


def test_an_optional_path_left_empty_means_not_given():
    assert validate_params(enum_spec(), {"mode": "fast"}) == {"mode": "fast", "base_path": ""}


def test_an_optional_path_that_is_given_is_still_checked():
    assert "must be a full path" in params_problems(
        enum_spec(), {"mode": "fast", "base_path": "relative.txt"}
    )


def test_an_unknown_service_is_an_unmet_precondition(source, tmp_path):
    spec = replace(spec_for("write_text"), preconditions=({"service_available": "fax"},))
    (problem,) = check_preconditions(
        spec, {"source_path": str(source)}, offline=False, secrets_present=[], disk_root=tmp_path
    )
    assert "the fax service is unavailable" in problem and "not a known service" in problem


def test_a_service_that_cannot_start_is_an_unmet_precondition(source, tmp_path, monkeypatch):
    from vesper.core import services

    def refuse():
        raise services.ServiceUnavailableError("LibreOffice is not installed")

    monkeypatch.setitem(services.SERVICES, "office", refuse)
    spec = replace(spec_for("write_text"), preconditions=({"service_available": "office"},))
    (problem,) = check_preconditions(
        spec, {"source_path": str(source)}, offline=False, secrets_present=[], disk_root=tmp_path
    )
    assert problem == "the office service is unavailable: LibreOffice is not installed"
