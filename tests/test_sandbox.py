"""Sandbox: invariant 7 enforced in code, and honest about what the pass-through enforces."""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from vesper.safety import sandbox
from vesper.safety.sandbox import (
    DEFAULT_LIMITS,
    CodeTrust,
    Enforcement,
    Isolation,
    Outcome,
    ResourceLimits,
    SandboxRefusedError,
    SandboxRequest,
)
from vesper.safety.sandbox.passthrough import STREAM_LIMIT, PassThroughBackend

TESTS_DIR = Path(__file__).parent


@pytest.fixture
def backend():
    return PassThroughBackend(allowed_packages=("sandbox_tools",), extra_sys_path=(TESTS_DIR,))


def request(function, trust=CodeTrust.REVIEWED, **kwargs):
    params = kwargs.pop("params", {})
    return SandboxRequest(
        entrypoint=f"sandbox_tools:{function}", params=params, trust=trust, **kwargs
    )


def run(backend, req):
    return sandbox.run_in_sandbox(req, [backend])


class FakeContainerBackend:
    name = "fake-container"
    isolation = Isolation.CONTAINER
    enforced = Enforcement(timeout=True, memory=True, cpu=True, network=True, filesystem=True)

    def __init__(self, up=True):
        self.up = up
        self.ran = []

    def available(self):
        return self.up

    def refusal(self, req):
        return None

    def run(self, req):
        self.ran.append(req.entrypoint)
        return "container-result"


# ----------------------------------------------------------------- contract
def test_default_limits_match_the_plan():
    assert (
        ResourceLimits(timeout_s=120.0, memory_mb=2048, cpus=2.0, network=False) == DEFAULT_LIMITS
    )


@pytest.mark.parametrize("entrypoint", ["", "no_colon", "a:b:c", "1bad:fn", "pkg.:fn", "pkg:fn()"])
def test_malformed_entrypoints_are_rejected(entrypoint, backend):
    with pytest.raises(ValueError, match="entrypoint"):
        run(backend, SandboxRequest(entrypoint=entrypoint, params={}, trust=CodeTrust.REVIEWED))


def test_params_must_be_json(backend):
    with pytest.raises(ValueError, match="JSON"):
        run(backend, request("add", params={"a": object(), "b": 1}))


def test_missing_output_dir_is_rejected(backend, tmp_path):
    with pytest.raises(ValueError, match="output_dir"):
        run(backend, request("add", params={"a": 1, "b": 2}, output_dir=tmp_path / "missing"))


# --------------------------------------------------- invariant 7: refusal policy
def test_untrusted_code_is_refused_without_executing_anything(backend, monkeypatch):
    def no_process(*args, **kwargs):
        raise AssertionError("a process was started for untrusted code")

    monkeypatch.setattr(subprocess, "Popen", no_process)
    with pytest.raises(SandboxRefusedError, match="runs only inside the Docker sandbox"):
        run(backend, request("add", trust=CodeTrust.UNTRUSTED, params={"a": 1, "b": 2}))


def test_generated_package_is_untrusted_whatever_the_caller_claims(monkeypatch):
    permissive = PassThroughBackend(allowed_packages=("vesper.capabilities.",))
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("must not run"))
    req = SandboxRequest(
        entrypoint="vesper.capabilities.generated.cluster17:convert",
        params={},
        trust=CodeTrust.REVIEWED,
    )
    assert sandbox.required_isolation(req) is Isolation.CONTAINER
    with pytest.raises(SandboxRefusedError, match="generated code needs CONTAINER"):
        sandbox.run_in_sandbox(req, [permissive])


@pytest.mark.parametrize(
    "entrypoint", ["os:system", "builtins:eval", "subprocess:run", "shutil:rmtree"]
)
def test_modules_outside_the_allowlist_are_refused(entrypoint, monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("must not run"))
    req = SandboxRequest(entrypoint=entrypoint, params={}, trust=CodeTrust.REVIEWED)
    with pytest.raises(SandboxRefusedError, match="outside the allowed packages"):
        sandbox.run_in_sandbox(req, [PassThroughBackend()])


def test_backend_refuses_even_when_called_directly(backend):
    with pytest.raises(SandboxRefusedError):
        backend.run(request("add", trust=CodeTrust.UNTRUSTED, params={"a": 1, "b": 2}))


def test_untrusted_code_uses_a_container_backend_when_one_exists(backend):
    container = FakeContainerBackend()
    req = request("add", trust=CodeTrust.UNTRUSTED, params={"a": 1, "b": 2})
    assert sandbox.run_in_sandbox(req, [backend, container]) == "container-result"
    assert container.ran == ["sandbox_tools:add"]


def test_reviewed_code_uses_the_cheapest_sufficient_backend(backend):
    container = FakeContainerBackend()
    assert (
        sandbox.select_backend(request("add", params={"a": 1, "b": 2}), [container, backend])
        is backend
    )


def test_unavailable_backends_are_skipped(backend):
    down = FakeContainerBackend(up=False)
    with pytest.raises(SandboxRefusedError, match="not available"):
        sandbox.select_backend(request("add", trust=CodeTrust.UNTRUSTED), [backend, down])


def test_default_backends_today_cannot_run_generated_code():
    req = SandboxRequest(
        entrypoint="vesper.capabilities.generated.x:y", params={}, trust=CodeTrust.UNTRUSTED
    )
    with pytest.raises(SandboxRefusedError):
        sandbox.select_backend(req)


# ------------------------------------------------------- pass-through behaviour
def test_successful_call_returns_json_value(backend):
    result = run(backend, request("add", params={"a": 2, "b": 3}))
    assert result.ok and result.outcome is Outcome.OK
    assert result.value == {"sum": 5}
    assert result.exit_code == 0 and result.backend == "passthrough"
    assert result.isolation is Isolation.PROCESS


def test_result_is_honest_about_what_was_enforced(backend):
    result = run(backend, request("add", params={"a": 1, "b": 1}))
    assert result.enforced == Enforcement(
        timeout=True, memory=False, cpu=False, network=False, filesystem=False
    )


def test_exception_in_the_tool_is_captured(backend):
    result = run(backend, request("boom"))
    assert result.outcome is Outcome.RAISED
    assert (result.error_type, result.error_message) == ("ValueError", "the tool failed on purpose")


def test_non_json_return_value_is_an_error(backend):
    result = run(backend, request("returns_object"))
    assert result.outcome is Outcome.RAISED
    assert "not JSON-serialisable" in result.error_message


def test_hard_crash_is_contained(backend):
    result = run(backend, request("hard_crash"))
    assert result.outcome is Outcome.CRASHED
    assert result.exit_code == 7


def test_timeout_kills_the_call(backend):
    started = time.perf_counter()
    result = run(
        backend, request("sleepy", params={"seconds": 30}, limits=ResourceLimits(timeout_s=1))
    )
    assert result.outcome is Outcome.TIMEOUT
    assert time.perf_counter() - started < 10


@pytest.mark.skipif(sys.platform != "win32", reason="checks Windows process-tree kill")
def test_timeout_also_kills_processes_the_tool_started(backend, tmp_path):
    pid_file = tmp_path / "grandchild.pid"
    result = run(
        backend,
        request(
            "spawn_and_sleep",
            params={"pid_file": str(pid_file)},
            limits=ResourceLimits(timeout_s=3),
        ),
    )
    assert result.outcome is Outcome.TIMEOUT
    grandchild = pid_file.read_text(encoding="utf-8")
    time.sleep(0.5)
    tasklist = Path(os.environ["SYSTEMROOT"]) / "System32" / "tasklist.exe"
    listing = subprocess.run(
        [str(tasklist), "/FI", f"PID eq {grandchild}", "/NH"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    assert grandchild not in listing, "an orphaned process survived the timeout"


def test_output_dir_is_the_working_directory_and_outputs_are_listed(backend, tmp_path):
    # A folder of its own: tmp_path is also where the autouse fixtures point every scratch store
    # (conftest), so a store written there during the test (found 2026-11-22 in a slow full run:
    # an attention.sqlite) would be listed as an output the handler never made.
    output_dir = tmp_path / "out"
    output_dir.mkdir()
    result = run(
        backend,
        request("write_report", params={"name": "report.txt", "text": "hi"}, output_dir=output_dir),
    )
    assert result.ok
    assert result.outputs == (output_dir / "report.txt",)
    cwd = run(backend, request("working_directory", output_dir=output_dir)).value
    assert Path(cwd).resolve() == output_dir.resolve()


def test_streams_are_captured_and_truncated(backend):
    result = run(backend, request("noisy"))
    assert result.ok
    assert result.stdout.endswith("[truncated]") and len(result.stdout) <= STREAM_LIMIT + 20
    assert "warning on stderr" in result.stderr


def test_child_sees_only_a_minimal_environment(backend, monkeypatch):
    monkeypatch.setenv("VESPER_TEST_STRAY_TOKEN", "should-not-leak")
    keys = run(backend, request("environment_keys")).value
    assert "VESPER_TEST_STRAY_TOKEN" not in keys
    assert set(keys) <= {
        "SYSTEMROOT",
        "WINDIR",
        "TEMP",
        "TMP",
        "PATH",
        "VESPER_HOME",
        "PYTHONUTF8",
        "PYTHONIOENCODING",
    }


def test_child_script_stays_standard_library_only():
    # It runs as a plain script so a call does not import vesper packages (~30 ms saved).
    import ast

    from vesper.safety.sandbox import passthrough

    tree = ast.parse(passthrough._CHILD_SCRIPT.read_text(encoding="utf-8"))
    imported = {
        (node.module if isinstance(node, ast.ImportFrom) else alias.name).split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in node.names
    }
    assert imported <= sys.stdlib_module_names, imported - sys.stdlib_module_names


# ------------------------------------------------------------------ cancelling (Phase 4 jobs)
def test_a_stop_request_kills_the_call_well_before_its_timeout(backend):
    started = time.perf_counter()
    asked = {"n": 0}

    def should_stop():
        asked["n"] += 1
        return time.perf_counter() - started > 0.8

    result = run(
        backend,
        request("sleepy", params={"seconds": 30}, limits=ResourceLimits(timeout_s=60),
                should_stop=should_stop),
    )  # fmt: skip
    assert result.outcome is Outcome.CANCELLED
    assert result.error_type == "Cancelled"
    assert time.perf_counter() - started < 10 and asked["n"] >= 2


@pytest.mark.skipif(sys.platform != "win32", reason="checks Windows process-tree kill")
def test_a_stop_request_also_kills_processes_the_tool_started(backend, tmp_path):
    pid_file = tmp_path / "grandchild.pid"
    started = time.perf_counter()
    result = run(
        backend,
        request(
            "spawn_and_sleep",
            params={"pid_file": str(pid_file)},
            limits=ResourceLimits(timeout_s=60),
            should_stop=lambda: pid_file.exists() and time.perf_counter() - started > 1.5,
        ),
    )
    assert result.outcome is Outcome.CANCELLED
    grandchild = pid_file.read_text(encoding="utf-8")
    time.sleep(0.5)
    tasklist = Path(os.environ["SYSTEMROOT"]) / "System32" / "tasklist.exe"
    listing = subprocess.run(
        [str(tasklist), "/FI", f"PID eq {grandchild}", "/NH"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    assert grandchild not in listing, "an orphaned process survived the cancel"


def test_a_call_nobody_stops_finishes_normally(backend):
    result = run(backend, request("add", params={"a": 2, "b": 3}, should_stop=lambda: False))
    assert result.ok and result.value == {"sum": 5}
