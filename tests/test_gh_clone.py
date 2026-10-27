"""gh.clone: a queued, journalled ACTION. No network: GitHub's facts are a fake, and the network
step of git is stood in for; the local git checks run on a real repository made with MinGit."""

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.actions import clone as clone_module
from vesper.capabilities.actions.clone import Cancelled, CloneAction, ClonePlan
from vesper.capabilities.actions.filesystem import PlanError
from vesper.capabilities.registry import Registry
from vesper.core.binaries import resolve_binary
from vesper.core.executor import Executor
from vesper.core.orchestrator import run_job, run_request
from vesper.core.resolver import Resolver, Verdict
from vesper.jobs.queue import JobStore
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate
from vesper.safety.undo import UndoJournal
from vesper.verify.checks.actions import clone_is_the_repo_asked

REPO = "octocat/Hello-World"
GIT = resolve_binary("git")  # the repository's own MinGit, found before any test moves the home


def facts(repo, size_kb=40, name=None):
    return {"id": name or repo, "size_kb": size_kb, "default_branch": "master"}


@pytest.fixture
def home(tmp_path, monkeypatch):
    from vesper.core import binaries

    monkeypatch.setenv("VESPER_HOME", str(tmp_path / "home"))
    monkeypatch.setitem(binaries.KNOWN_BINARIES, "git", lambda: GIT)
    (tmp_path / "home").mkdir()
    return tmp_path


@pytest.fixture
def folder(tmp_path):
    target = tmp_path / "my code"
    target.mkdir()
    return target


def fake_git(commit="7fd1a60b01f91b314f59955a4e4d4e80d8edf11d"):
    """Stands in for git's network step: makes the clone a real local repository."""
    git = resolve_binary("git")

    def run(git_path, url, staging, work, should_stop):
        env = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": str(work / "empty")}
        (work / "empty").write_text("", encoding="utf-8")
        for args in (["init", "-q", str(staging)],):
            subprocess.run([str(git), *args], check=True, env=env, capture_output=True)
        (staging / "README").write_text("Hello World!\n", encoding="utf-8")
        for args in (
            ["-C", str(staging), "remote", "add", "origin", url],
            ["-C", str(staging), "add", "README"],
            ["-C", str(staging), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
             "commit", "-q", "-m", "first"],
        ):  # fmt: skip
            subprocess.run([str(git), *args], check=True, env=env, capture_output=True)

    return run


# ------------------------------------------------------------------ the plan (read-only)
def test_the_plan_names_the_repository_its_size_and_the_new_folder(folder):
    plan = CloneAction(repo_info=facts).plan(REPO, str(folder))
    assert plan.target == folder / "Hello-World" and not plan.target.exists()
    (change,) = plan.changes
    assert change.describe().startswith("clone github.com/octocat/Hello-World")
    again = ClonePlan.from_job(json.loads(json.dumps(plan.as_job())))  # the job row round trip
    assert again.target == plan.target and again.changes[0].describe() == change.describe()


def test_plan_refusals(folder, home):
    action = CloneAction(repo_info=facts)
    (folder / "Hello-World").mkdir()
    with pytest.raises(PlanError, match="already exists"):
        action.plan(REPO, str(folder))
    with pytest.raises(PlanError, match="owner/name"):
        action.plan("not a repo", str(folder))
    with pytest.raises(PlanError, match="does not exist"):
        action.plan(REPO, str(folder / "missing"))
    with pytest.raises(PlanError, match="over the"):
        CloneAction(repo_info=lambda r: facts(r, size_kb=5_000_000)).plan("a/b", str(folder))
    with pytest.raises(PlanError, match="renamed"):
        CloneAction(repo_info=lambda r: facts(r, name="other/name")).plan("a/b", str(folder))
    with pytest.raises(PlanError):
        action.plan(REPO, str(home / "home" / "data"))  # vesper's own folder: never


# ------------------------------------------------------------------ apply
def test_apply_clones_aside_then_places_it_with_one_journalled_move(folder, home, monkeypatch):
    monkeypatch.setattr(clone_module, "_run_git", fake_git())
    from vesper.capabilities.tools import web

    monkeypatch.setattr(web, "check_outgoing", lambda url, resolve=None: None)
    action = CloneAction(repo_info=facts)
    plan = action.plan(REPO, str(folder))
    with UndoJournal(home / "undo", trash=lambda p: None) as journal:
        result = action.apply(plan, journal=journal, trace_id="t" * 32)
        assert (folder / "Hello-World" / "README").is_file()
        assert result["files"] == 1 and len(result["applied"]) == 1
        check = clone_is_the_repo_asked(result, {"repo": REPO}, None)
        assert check.passed, check.reason
        journal.undo("t" * 32)
    assert not (folder / "Hello-World").exists()  # vesper undo takes it back, in one step


def test_the_check_notices_a_different_origin(folder, home, monkeypatch):
    monkeypatch.setattr(clone_module, "_run_git", fake_git())
    from vesper.capabilities.tools import web

    monkeypatch.setattr(web, "check_outgoing", lambda url, resolve=None: None)
    action = CloneAction(repo_info=facts)
    with UndoJournal(home / "undo", trash=lambda p: None) as journal:
        result = action.apply(action.plan(REPO, str(folder)), journal=journal, trace_id="u" * 32)
    assert not clone_is_the_repo_asked(result, {"repo": "someone/else"}, None).passed
    assert not clone_is_the_repo_asked(dict(result, commit="0" * 40), {"repo": REPO}, None).passed


def test_a_stop_request_kills_the_clone_and_places_nothing(folder, home, monkeypatch):
    """The real stop loop, with a child that would take 30 s: killed within a second or two."""
    real_popen = subprocess.Popen

    def sleeper(command, **kwargs):
        if not str(command[0]).lower().endswith("git.exe"):  # taskkill itself stays real
            return real_popen(command, **kwargs)
        return real_popen([sys.executable, "-c", "import time; time.sleep(30)"], **kwargs)

    monkeypatch.setattr(clone_module.subprocess, "Popen", sleeper)
    from vesper.capabilities.tools import web

    monkeypatch.setattr(web, "check_outgoing", lambda url, resolve=None: None)
    action = CloneAction(repo_info=facts)
    plan = action.plan(REPO, str(folder))
    started = time.monotonic()
    with (
        UndoJournal(home / "undo", trash=lambda p: None) as journal,
        pytest.raises(Cancelled),
    ):
        action.apply(plan, journal=journal, trace_id="v" * 32,
                     should_stop=lambda: time.monotonic() - started > 1)  # fmt: skip
    assert time.monotonic() - started < 10
    assert not (folder / "Hello-World").exists()


def test_git_is_started_with_the_network_locked_down(folder, home, monkeypatch):
    seen = {}

    class Done:
        returncode = 1
        stderr = None

        def poll(self):
            return 1

    def record(command, **kwargs):
        seen["command"], seen["env"] = command, kwargs["env"]
        return Done()

    monkeypatch.setattr(clone_module.subprocess, "Popen", record)
    from vesper.capabilities.tools import web

    monkeypatch.setattr(web, "check_outgoing", lambda url, resolve=None: None)
    action = CloneAction(repo_info=facts)
    with UndoJournal(home / "undo") as journal, pytest.raises(PlanError, match="could not clone"):
        action.apply(action.plan(REPO, str(folder)), journal=journal, trace_id="w" * 32)
    command = " ".join(seen["command"])
    for setting in ("protocol.allow=never", "protocol.https.allow=always",
                    "http.followRedirects=false", "credential.helper=", "--no-recurse-submodules",
                    "https://github.com/octocat/Hello-World.git"):  # fmt: skip
        assert setting in command
    assert seen["env"]["GIT_CONFIG_NOSYSTEM"] == "1" and seen["env"]["GIT_TERMINAL_PROMPT"] == "0"
    assert Path(seen["command"][0]) == resolve_binary("git")  # tools/git, never PATH


def test_the_address_passes_the_gate_before_git_starts(folder, home, monkeypatch):
    from vesper.capabilities.errors import PreconditionError

    started = []
    monkeypatch.setattr(clone_module, "_run_git", lambda *a: started.append(a))
    from vesper.capabilities.tools import web

    def refuse(url, resolve=None):
        raise PreconditionError("not a public address")

    monkeypatch.setattr(web, "check_outgoing", refuse)
    action = CloneAction(repo_info=facts)
    with UndoJournal(home / "undo") as journal, pytest.raises(PreconditionError):
        action.apply(action.plan(REPO, str(folder)), journal=journal, trace_id="x" * 32)
    assert started == []


# ------------------------------------------------------------------ queued, then run by a worker
@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


def test_a_clone_is_confirmed_queued_and_applied_by_the_worker(registry, folder, home, monkeypatch):
    from vesper.capabilities import loader

    handler = CloneAction(repo_info=facts)
    monkeypatch.setattr(loader, "resolve_entrypoint", lambda spec: handler)
    import vesper.core.executor as executor_module

    monkeypatch.setattr(executor_module, "_action_handler", lambda spec: handler)
    monkeypatch.setattr(clone_module, "_run_git", fake_git())
    from vesper.capabilities.tools import web

    monkeypatch.setattr(web, "check_outgoing", lambda url, resolve=None: None)
    jobs = JobStore(home / "jobs")
    asked = []
    with (
        TraceWriter(home / "traces.sqlite", redactor=Redactor()) as writer,
        TraceStore(writer.db_path) as store,
        UndoJournal(home / "undo", trash=lambda p: None) as journal,
    ):
        outcome = run_request(
            f'clone {REPO} into "{folder}"', registry=registry, embedder=RealisticEmbedder(),
            executor=Executor(), writer=writer, store=store, gate=EgressGate(Redactor()),
            journal=journal, confirm=lambda gate: asked.append(gate) or True, jobs=jobs,
        )  # fmt: skip
        assert outcome.status == "queued", outcome.reason
        assert asked and "clone github.com/octocat/Hello-World" in asked[0].writes[0]
        assert not (folder / "Hello-World").exists()  # nothing until the worker runs it
        job = jobs.claim()
        done = run_job(job, registry=registry, executor=Executor(), writer=writer,
                       journal=journal)  # fmt: skip
        assert done.status == "executed", done.reason
        writer.flush()
        row = store.get(outcome.trace_id)
        assert row["outcome"] == "executed" and row["route"] == "action"
        assert row["plan_json"]["job"]["id"] == job.id
        assert (folder / "Hello-World" / ".git").is_dir()
        journal.undo(outcome.trace_id)
    assert not (folder / "Hello-World").exists()


def test_a_yes_given_long_before_the_job_runs_has_lapsed(registry, folder, home, monkeypatch):
    """W02: a queued job's confirmation is for now, not for whenever vesper next runs a worker."""
    from vesper.capabilities import loader
    from vesper.core.orchestrator import CONFIRMED_FOR_S

    handler = CloneAction(repo_info=facts)
    monkeypatch.setattr(loader, "resolve_entrypoint", lambda spec: handler)
    import vesper.core.executor as executor_module

    monkeypatch.setattr(executor_module, "_action_handler", lambda spec: handler)
    started = []
    monkeypatch.setattr(clone_module, "_run_git", lambda *a: started.append(a))
    jobs = JobStore(home / "jobs")
    with (
        TraceWriter(home / "traces.sqlite", redactor=Redactor()) as writer,
        TraceStore(writer.db_path) as store,
        UndoJournal(home / "undo", trash=lambda p: None) as journal,
    ):
        outcome = run_request(
            f'clone {REPO} into "{folder}"', registry=registry, embedder=RealisticEmbedder(),
            executor=Executor(), writer=writer, store=store, gate=EgressGate(Redactor()),
            journal=journal, confirm=lambda gate: True, jobs=jobs,
        )  # fmt: skip
        assert outcome.status == "queued", outcome.reason
        job = jobs.claim()
        later = job.created_at + CONFIRMED_FOR_S + 1
        done = run_job(job, registry=registry, executor=Executor(), writer=writer,
                       journal=journal, clock=lambda: later)  # fmt: skip
        writer.flush()
        row = store.get(outcome.trace_id)
    assert done.status == "needs_input" and "ask again" in done.reason
    assert started == [] and not (folder / "Hello-World").exists()
    assert row["outcome"] == "needs_input" and row["error"] is None
    assert row["decision_detail"]["scope"]["lapsed"] is True


# ------------------------------------------------------------------ "download", not only "clone"
# 1.1.0 (2026-10-04, the owner's report: "vesper still can't download repos from GitHub"):
# "clone" alone always triggered; "download" needed a repo-flavoured word or a github.com
# address, since a bare "download owner/name" is exactly as plausibly a Hugging Face model.
@pytest.mark.parametrize(
    "text",
    [
        "download the repository tensorflow/tensorflow to my code folder",
        "download github.com/pallets/flask into D:\\code",
        "download this github repo pallets/flask and save it in my documents",
    ],
)
def test_download_phrasing_dispatches_to_clone(registry, text):
    resolution = Resolver(registry).resolve(text, RealisticEmbedder().embed([text])[0])
    assert resolution.verdict is Verdict.DISPATCH and resolution.capability.id == "gh.clone"


@pytest.mark.parametrize(
    "text",
    [
        "download the model BAAI/bge-small-en-v1.5 from hugging face",
        "download sentence-transformers/all-MiniLM-L6-v2",
        "download arxiv paper 1706.03762 and save it to my downloads",
    ],
)
def test_download_phrasing_never_misroutes_to_clone(registry, text):
    resolution = Resolver(registry).resolve(text, RealisticEmbedder().embed([text])[0])
    assert resolution.capability is None or resolution.capability.id != "gh.clone"
