import json
from pathlib import Path

import pytest

from test_codeagent import Agent, git, ordinary_edit
from test_codeagent import claude as _claude
from test_codeagent import repo as _repo
from vesper.capabilities.actions import codeagent
from vesper.core import code_acceptance
from vesper.memory import agentruns
from vesper.safety.sandbox.contract import Enforcement, Isolation, Outcome, SandboxResult

repo, claude = _repo, _claude


class Container:
    def __init__(self, passed=1, failed=0):
        self.passed, self.failed, self.requests = passed, failed, []

    def run(self, request):
        self.requests.append(request)
        return SandboxResult(
            request.run_id,
            Outcome.OK,
            {
                "exit_code": int(bool(self.failed)),
                "passed": self.passed,
                "failed": self.failed,
                "skipped": 0,
                "collected": self.passed + self.failed,
            },
            None,
            None,
            "",
            "",
            0,
            10,
            "docker",
            Isolation.CONTAINER,
            Enforcement(True, True, True, True, True),
        )


def handoff(repo, claude, monkeypatch, tmp_path, *, test_plan=True):
    checks = repo / "checks"
    checks.mkdir()
    (checks / "test_acceptance.py").write_text(
        "from src.app import sub\ndef test_sub():\n    assert sub(5, 3) == 2\n"
    )
    git(repo, "add", "checks/test_acceptance.py")
    git(repo, "commit", "--quiet", "-m", "owner acceptance")
    path = tmp_path / "acceptance.json"
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "allowed_paths": ["src/*", "tests/*"],
                "tests": ["checks/test_acceptance.py"],
                "min_passed": 1,
                "timeout_s": 60,
                "constraints": ["Preserve addition; add subtraction; no network or dependencies"],
            }
        )
    )
    monkeypatch.setattr(codeagent, "launch", Agent(edit=ordinary_edit))
    plan = codeagent.delegate.plan(
        task="add a sub function", folder=str(repo), acceptance=str(path) if test_plan else ""
    )
    result = codeagent.delegate.apply(plan, journal=None, trace_id="handoff")
    return result["agent_run_id"], path


def test_an_agents_done_message_is_not_acceptance(repo, claude, monkeypatch, tmp_path):
    number, _ = handoff(repo, claude, monkeypatch, tmp_path)
    before = (repo / "src/app.py").read_bytes()
    with pytest.raises(Exception, match="validated|acceptance"):
        codeagent.plan_apply(run=number)
    assert (repo / "src/app.py").read_bytes() == before


def test_validation_uses_trusted_tests_and_container_limits_and_stale_code_is_refused(
    repo, claude, monkeypatch, tmp_path
):
    number, _ = handoff(repo, claude, monkeypatch, tmp_path)
    backend = Container()
    monkeypatch.setattr(code_acceptance, "backend_factory", lambda: backend)
    report = code_acceptance.validate(number, output=tmp_path / "validation")
    assert report["state"] == "passed" and len(backend.requests) == 1
    request = backend.requests[0]
    assert (
        request.trust.value == "untrusted" and request.confine_writes and not request.limits.network
    )
    assert (request.code_dir / "acceptance/checks/test_acceptance.py").is_file()
    codeagent.plan_apply(run=number)
    with agentruns.AgentStore() as store:
        copy = Path(store.get(number).copy)
    (copy / "src/app.py").write_text("raise RuntimeError('changed after testing')")
    with pytest.raises(Exception, match="changed|stale"):
        codeagent.plan_apply(run=number)


def test_zero_tests_or_failed_tests_never_qualify_for_apply(repo, claude, monkeypatch, tmp_path):
    number, _ = handoff(repo, claude, monkeypatch, tmp_path)
    monkeypatch.setattr(code_acceptance, "backend_factory", lambda: Container(passed=0))
    assert code_acceptance.validate(number, output=tmp_path / "empty")["state"] == "failed"
    with pytest.raises(Exception, match="acceptance|validated"):
        codeagent.plan_apply(run=number)


def test_no_container_never_falls_back_to_host_execution(repo, claude, monkeypatch, tmp_path):
    from vesper.safety.sandbox.contract import SandboxRefusedError

    number, _ = handoff(repo, claude, monkeypatch, tmp_path)

    class Unavailable:
        def run(self, request):
            raise SandboxRefusedError("no container")

    monkeypatch.setattr(code_acceptance, "backend_factory", Unavailable)
    assert code_acceptance.validate(number, output=tmp_path / "blocked")["state"] == "unavailable"


def test_failed_or_pending_acceptance_cannot_claim_the_coding_goal_complete():
    from vesper.verify.checks.experiments import coding_acceptance_passed

    for state in ("pending", "failed", "unavailable"):
        found = coding_acceptance_passed({"acceptance": state}, {}, None)
        assert found and found[0].holds is not True and found[0].over_to_you
    assert coding_acceptance_passed({"state": "passed"}, {}, None)[0].holds is True


def test_ignored_candidate_inputs_cannot_make_an_unapplied_file_pass_acceptance(
    repo, claude, monkeypatch, tmp_path
):
    (repo / ".gitignore").write_text("src/hidden.py\n")
    git(repo, "add", ".gitignore")
    git(repo, "commit", "--quiet", "-m", "ignore generated input")
    number, _ = handoff(repo, claude, monkeypatch, tmp_path)
    with agentruns.AgentStore() as store:
        copy = Path(store.get(number).copy)
    (copy / "src/hidden.py").write_text("value = 'not part of the saved patch'\n")
    backend = Container()
    monkeypatch.setattr(code_acceptance, "backend_factory", lambda: backend)
    with pytest.raises(ValueError, match="ignored|patch"):
        code_acceptance.validate(number, output=tmp_path / "unreviewable")
    assert not backend.requests
