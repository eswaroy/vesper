"""project.scaffold_docs: outline (TOOL) -> draft (MODEL) -> write new files (ACTION, mid-chain).

No network: the provider is a MockTransport. No real Recycle Bin: the journal's trash is a
folder. The project is a temporary copy of ``tests/fixtures/sample_project``.
"""

import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from capability_fixtures import composite
from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
from test_request_path import RealisticEmbedder
from vesper.capabilities.actions.create import plan_write_files
from vesper.capabilities.actions.filesystem import PreconditionError
from vesper.capabilities.models.project_docs import (
    cited_paths,
    compose_project_docs,
    egress,
    outline_paths,
)
from vesper.capabilities.registry import Registry
from vesper.capabilities.spec import CapabilitySpec
from vesper.capabilities.tools.code import outline
from vesper.core.cascade import TraceBreaker
from vesper.core.composite import CompositeRunner, CompositeStatus
from vesper.core.executor import ExecutionStatus, Executor
from vesper.core.governor import Governor
from vesper.core.model_registry import ladder
from vesper.core.model_runtime import ModelRuntime
from vesper.core.orchestrator import ModelAnswerer, run_request
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.confirm import decide
from vesper.safety.sensitivity import EgressGate
from vesper.safety.side_effects import assess
from vesper.safety.undo import UndoJournal
from vesper.verify.checks.actions import written_files_match_request
from vesper.verify.checks.authoring import project_docs_are_grounded

SAMPLE = Path(__file__).parent / "fixtures" / "sample_project"

GOOD = """<<<FILE README.md>>>
# Sample project

A tiny project. The entry point is `main` in `src/main.py`; settings are in `src/config.py`.
<<<END>>>
<<<FILE ARCHITECTURE.md>>>
# Architecture

Everything lives under `src/`. `src/main.py` defines `main()`, which returns a greeting.
Python `3.12` is not stated anywhere in the outline.
<<<END>>>
<<<FILE skills.md>>>
# Working in this repository

Read `README.md` first, then `ARCHITECTURE.md`. Keep `.gitignore` up to date.
<<<END>>>
"""
INVENTED = GOOD.replace("`src/config.py`", "`src/settings/loader.py`")


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def project(tmp_path):
    folder = tmp_path / "my project ñ"  # a space and a non-ASCII letter, as real paths have
    shutil.copytree(SAMPLE, folder)
    return folder


@pytest.fixture
def journal(tmp_path):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    with UndoJournal(tmp_path / "undo", trash=lambda p: p.rename(bin_ / p.name)) as opened:
        yield opened


def outline_of(project, tmp_path):
    work = tmp_path / "outline-run"
    work.mkdir()
    cwd = Path.cwd()
    import os

    os.chdir(work)
    try:
        result = outline(str(project))
    finally:
        os.chdir(cwd)
    return work / result["artifact"], result


# ------------------------------------------------------------------ code.outline
def test_the_outline_has_names_and_paths_but_no_code(project, tmp_path):
    (project / "src" / "tool.py").write_text(
        'class Parser:\n    """Reads the input."""\n\n    def run(self, text):\n'
        '        secret_logic = 42\n        return secret_logic\n',
        encoding="utf-8",
    )  # fmt: skip
    path, result = outline_of(project, tmp_path)
    text = path.read_text(encoding="utf-8")
    assert result["files"] == 5 and result["symbols"] == 2
    assert "- src/tool.py" in text and "class `Parser`: Reads the input. (methods: run)" in text
    assert "def `main()`" in text and "Sample project" in text  # the README's opening
    assert "secret_logic" not in text and "return" not in text  # no bodies
    assert ".env" not in text  # credentials are never listed, let alone read


def test_a_big_project_outline_fits_every_rung(project, tmp_path):
    # Files and About first; symbols fill what is left of the budget, and the rest is counted.
    from vesper.capabilities.tools.code import MAX_OUTLINE_CHARS

    for i in range(120):
        body = "".join(f'def f{j}(a, b):\n    """Does thing {j} of module {i}."""\n'
                       for j in range(12))  # fmt: skip
        (project / "src" / f"module_{i:03}.py").write_text(body, encoding="utf-8")
    path, result = outline_of(project, tmp_path)
    text = path.read_text(encoding="utf-8")
    assert len(text) <= MAX_OUTLINE_CHARS + 100
    assert "- src/module_119.py" in text  # every file is listed before any symbol
    assert 0 < result["symbols"] < 120 * 12
    assert f"and {120 * 12 + 1 - result['symbols']} more symbols, not listed" in text
    assert "src/module_119.py" in outline_paths(text)


def test_the_outline_runs_sandboxed_and_verified(registry, project, tmp_path):
    run = Executor(runs_root=tmp_path / "runs").execute(
        registry.get("code.outline"), {"root_path": str(project)}
    )
    assert run.status is ExecutionStatus.SUCCEEDED, run.reason
    assert run.result["files"] == 4


def test_the_outline_is_step_only(registry):
    assert registry.get("code.outline").intent.step_only
    assert registry.get("model.compose_project_docs").intent.step_only
    assert registry.get("fs.write_files").intent.step_only


# ------------------------------------------------------------------ what the model is held to
def test_the_outlines_file_list_is_what_counts(project, tmp_path):
    (project / "README.md").write_text("# Sample\n\n- fast\n- src/fake.py\n", encoding="utf-8")
    path, _ = outline_of(project, tmp_path)
    known = outline_paths(path.read_text(encoding="utf-8"))
    assert {"src/main.py", "src", "src/", "README.md"} <= known
    assert "src/fake.py" not in known and "fast" not in known  # README list items are not files


@pytest.mark.parametrize(
    ("markdown", "paths"),
    [
        ("see `src/main.py` and `./README.md`", ["src/main.py", "README.md"]),
        ("line `src/main.py:12`", ["src/main.py"]),
        ("Python `3.12`, `Registry.load`, `vesper.core`", []),
        ("`main()`, `--fresh`, `https://x.org/a.py`, `src/*.py`, `data/<run id>/`", []),
        ("the `src/` folder", ["src/"]),
    ],
)
def test_what_counts_as_a_cited_path(markdown, paths):
    assert cited_paths(markdown) == paths


def grounded(files, outline_file):
    return project_docs_are_grounded({"files": files}, {"outline": str(outline_file)}, None)


def test_the_grounding_check(project, tmp_path):
    path, _ = outline_of(project, tmp_path)
    good = compose_project_docs.parse(GOOD, {})["files"]
    assert grounded(good, path).passed
    bad = grounded(compose_project_docs.parse(INVENTED, {})["files"], path)
    assert not bad.passed and bad.repairable and "src/settings/loader.py" in bad.reason
    # A real file named by its last parts is known; a name that ends no path is invented.
    tails = grounded({"README.md": "# S\n\n`main.py`, `src/main.py`, `config.py`\n"}, path)
    assert tails.passed, tails.reason
    tail_invented = grounded({"README.md": "# S\n\n`loader.py` and `settings/main.py`\n"}, path)
    assert not tail_invented.passed and "loader.py" in tail_invented.reason
    assert "settings/main.py" in tail_invented.reason
    untitled = grounded({"README.md": "Sample\n"}, path)
    assert not untitled.passed and "title" in untitled.reason


def test_parse_wants_every_file_and_nothing_else():
    with pytest.raises(ValueError, match="no block for skills.md"):
        compose_project_docs.parse(GOOD.split("<<<FILE skills.md>>>")[0], {})
    with pytest.raises(ValueError, match="not asked for"):
        compose_project_docs.parse(GOOD + "<<<FILE setup.py>>>\nx\n<<<END>>>\n", {})
    only = compose_project_docs.parse(GOOD, {"targets": ["README.md", "ARCHITECTURE.md",
                                                         "skills.md"]})  # fmt: skip
    assert list(only["files"]) == ["README.md", "ARCHITECTURE.md", "skills.md"]


def test_the_model_sees_the_outline_never_the_source(project, tmp_path):
    path, _ = outline_of(project, tmp_path)
    messages = compose_project_docs.messages({"outline": str(path)})
    assert messages[0]["role"] == "system" and "<<<FILE name>>>" in messages[0]["content"]
    assert "- src/main.py" in messages[-1]["content"]
    assert 'return "hello"' not in messages[-1]["content"]
    [(what, where)] = egress()
    assert "no source code" in what and GEMINI_HOST in where and GROQ_HOST in where


# ------------------------------------------------------------------ fs.write_files
def test_new_files_are_planned_and_existing_ones_left_alone(project):
    plan = plan_write_files(str(project), {"README.md": "# New\n", "skills.md": "# Skills\n"})
    assert [(c.operation, c.target.name) for c in plan.changes] == [("create", "skills.md")]
    assert plan.left_alone == [
        {"target": str(project / "README.md"), "reason": "already there; kept as it is"}
    ]


def test_when_every_file_exists_nothing_is_planned(project):
    with pytest.raises(PreconditionError, match="never overwrites"):
        plan_write_files(str(project), {"README.md": "# New\n"})


@pytest.mark.parametrize(
    ("files", "message"),
    [
        ({"../outside.md": "# x"}, "not a plain file name"),
        ({"docs/inside.md": "# x"}, "not a plain file name"),
        ({"run.bat": "echo"}, "not a document"),
        ({"notes.md": "   "}, "no text"),
        ({}, "no files"),
        ({f"f{i}.md": "# x" for i in range(11)}, "at most 10"),
    ],
)
def test_what_write_files_refuses(project, files, message):
    with pytest.raises(PreconditionError, match=message):
        plan_write_files(str(project), files)


def write(registry, journal, tmp_path, folder, files):
    spec = registry.get("fs.write_files")
    executor = Executor(runs_root=tmp_path / "runs")
    planned = executor.plan_action(spec, {"folder": str(folder), "files": files})
    assert planned.planned, planned.reason
    return executor.execute(spec, {"folder": str(folder), "files": files}, journal=journal,
                            trace_id="t1", plan=planned.plan)  # fmt: skip


def test_write_files_verified_and_undone(registry, journal, project, tmp_path):
    files = {"README.md": "# New\n", "skills.md": "# Skills ñ\n", "NOTES.txt": "one\n"}
    run = write(registry, journal, tmp_path, project, files)
    assert run.status is ExecutionStatus.SUCCEEDED, run.reason
    assert run.result["created"] == 2 and len(run.result["left_alone"]) == 1
    assert (project / "skills.md").read_text(encoding="utf-8") == "# Skills ñ\n"
    assert (project / "README.md").read_text(encoding="utf-8").startswith("# Sample project")
    journal.undo("t1")
    assert not (project / "skills.md").exists() and not (project / "NOTES.txt").exists()
    assert (project / "README.md").exists()  # never touched, so never undone


def test_the_written_files_check_catches_a_wrong_file(project):
    target = project / "skills.md"
    target.write_text("something else\n", encoding="utf-8")
    applied = [{"operation": "create", "target": str(target)}]
    params = {"folder": str(project), "files": {"skills.md": "# Skills\n", "x.md": "# x\n"}}
    result = written_files_match_request({"applied": applied}, params, None)
    assert not result.passed and not result.repairable
    assert "does not hold the text" in result.reason and "x.md was neither" in result.reason


# ------------------------------------------------------------------ an ACTION step, mid-chain
def writer_composite(registry):
    fields = {
        "id": "demo.write",
        "input_schema": {"type": "object", "required": ["folder", "files"], "properties": {
            "folder": {"type": "string", "format": "dir-path", "must_exist": True},
            "files": {"type": "object"}}},
        "output_schema": {"type": "object", "properties": {"created": {"type": "integer"}}},
        "verifier": ["output_matches_schema"],
        "side_effects": "FILESYSTEM_WRITE",
        "steps": [{"id": "save", "capability": "fs.write_files",
                   "params": {"folder": "$folder", "files": "$files"}, "produces": ["created"]}],
    }  # fmt: skip
    spec = CapabilitySpec.from_mapping(composite(**fields), source="demo.yaml")
    return spec, Registry([registry.get("fs.write_files")])


def runner(registry, tmp_path):
    composite_spec, steps = writer_composite(registry)
    return composite_spec, CompositeRunner(
        Executor(runs_root=tmp_path / "runs"), steps, tasks_root=tmp_path / "tasks"
    )


def test_an_action_step_is_shown_its_exact_changes_and_asked(registry, journal, project, tmp_path):
    spec, run_composite = runner(registry, tmp_path)
    shown = []

    def confirm_step(step_spec, params, action_plan):
        shown.append((step_spec.id, [c.target.name for c in action_plan.changes]))
        return True

    params = {"folder": str(project), "files": {"skills.md": "# S\n"}}
    run = run_composite.run(
        spec, params, journal=journal, trace_id="req-1", confirm_step=confirm_step
    )
    assert run.status is CompositeStatus.SUCCEEDED, run.reason
    assert shown == [("fs.write_files", ["skills.md"])]
    assert [e.trace_id for e in journal.entries("req-1")] == ["req-1"]  # under the request


def test_a_declined_step_changes_nothing_and_resumes(registry, journal, project, tmp_path):
    spec, run_composite = runner(registry, tmp_path)
    params = {"folder": str(project), "files": {"skills.md": "# S\n"}}
    run = run_composite.run(spec, params, task_id="t", journal=journal, trace_id="r",
                            confirm_step=lambda *a: False)  # fmt: skip
    assert run.status is CompositeStatus.DECLINED and "not approved" in run.reason
    assert not (project / "skills.md").exists() and journal.entries("r") == []
    again = run_composite.run(spec, params, task_id="t", journal=journal, trace_id="r2",
                              confirm_step=lambda *a: True)  # fmt: skip
    assert again.status is CompositeStatus.SUCCEEDED and (project / "skills.md").exists()


def test_an_action_effect_without_a_completed_checkpoint_is_not_applied_again(
    registry, journal, project, tmp_path, monkeypatch
):
    from vesper.core.workspace import Workspace

    class Stop(BaseException):
        pass

    spec, run_composite = runner(registry, tmp_path)
    params = {"folder": str(project), "files": {"skills.md": "# S\n"}}
    checkpoint = Workspace.checkpoint

    def stop_after_effect(workspace):
        if workspace.step_states.get("save") == "effect_observed":
            raise Stop()
        return checkpoint(workspace)

    monkeypatch.setattr(Workspace, "checkpoint", stop_after_effect)
    with pytest.raises(Stop):
        run_composite.run(
            spec,
            params,
            task_id="stopped",
            journal=journal,
            trace_id="r1",
            confirm_step=lambda *args: True,
        )
    assert (project / "skills.md").is_file()

    monkeypatch.setattr(Workspace, "checkpoint", checkpoint)
    asked = []
    resumed = run_composite.run(
        spec,
        params,
        task_id="stopped",
        journal=journal,
        trace_id="r2",
        confirm_step=lambda *args: asked.append(args) or True,
    )
    assert resumed.status is CompositeStatus.REFUSED
    assert "may already have changed" in resumed.reason
    assert asked == [] and len(journal.entries("r1")) == 1
    assert journal.entries("r2") == []


def test_an_action_step_never_runs_without_the_journal(registry, project, tmp_path):
    spec, run_composite = runner(registry, tmp_path)
    run = run_composite.run(spec, {"folder": str(project), "files": {"skills.md": "# S\n"}},
                            confirm_step=lambda *a: True)  # fmt: skip
    assert run.status is CompositeStatus.REFUSED and not (project / "skills.md").exists()


def test_an_action_step_that_cannot_be_planned_fails_before_asking(
    registry, journal, project, tmp_path
):
    spec, run_composite = runner(registry, tmp_path)
    asked = []
    run = run_composite.run(spec, {"folder": str(project), "files": {"README.md": "# S\n"}},
                            journal=journal, trace_id="r",
                            confirm_step=lambda *a: asked.append(a) or True)  # fmt: skip
    assert run.status is CompositeStatus.FAILED and "never overwrites" in run.reason
    assert asked == []


def test_the_upfront_gate_says_the_files_are_asked_about_later(registry, project):
    spec = registry.get("project.scaffold_docs")
    decision = decide(
        spec, assess("create skills.md for this project", spec.side_effects),
        {"repo_path": str(project)}, step_actions=("fs.write_files",),
    )  # fmt: skip
    assert decision.required and not decision.always
    assert any("then fs.write_files changes your files" in w for w in decision.writes)
    assert not any("nothing of yours changes" in w for w in decision.writes)
    assert "undo" in decision.undo


# ------------------------------------------------------------------ the MODEL step's repair
def replies(*texts):
    queue = [ok(text) for text in texts]
    return lambda request: queue.pop(0)(request)


def test_an_invented_path_is_repaired_on_the_same_rung(registry, project, db_path, tmp_path):
    path, _ = outline_of(project, tmp_path)
    recorder = Recorder({GEMINI_HOST: replies(INVENTED, GOOD), GROQ_HOST: ok("unused")})
    vault = vault_with_keys()
    with TraceStore(db_path) as store:
        models = ModelRuntime(
            ladder(), vault, EgressGate(vault.redactor()), recorder.client(),
            Governor(store.spend_since), TraceBreaker(store.recent_provider_attempts),
        )  # fmt: skip
        run = Executor(runs_root=tmp_path / "runs", models=models).execute(
            registry.get("model.compose_project_docs"), {"outline": str(path)}
        )
    assert run.status is ExecutionStatus.SUCCEEDED, run.reason
    assert recorder.hosts() == [GEMINI_HOST, GEMINI_HOST]  # repaired, not escalated
    repair = json.loads(recorder.requests[1].content)["messages"][-1]["content"]
    assert "src/settings/loader.py" in repair
    # Each provider call's row says what its output's check found: why it was repaired.
    parent = SimpleNamespace(entry_point="cli", id="p", session_id="s", is_bootstrap=False,
                             sensitivity="NORMAL", retention_class="NORMAL")  # fmt: skip
    checks = [row.params_json["check"] for row in run.attempt_records(parent)]
    assert "src/settings/loader.py" in checks[0] and checks[1] == "pass"


# ------------------------------------------------------------------ the whole request
@pytest.fixture
def world(tmp_path):
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        yield SimpleNamespace(writer=writer, store=store, tmp=tmp_path)


def request(world, registry, project, journal, recorder, confirm, monkeypatch):
    from vesper.core import resolver as resolver_module
    from vesper.core.enums import ResolutionPath

    target = registry.get("project.scaffold_docs")
    monkeypatch.setattr(
        resolver_module.Resolver, "resolve",
        lambda self, text, vector, **kw: resolver_module.Resolution(
            resolver_module.Verdict.DISPATCH, ResolutionPath.TRIGGER, "pinned", capability=target
        ),
    )  # fmt: skip
    vault = vault_with_keys()
    outcome = run_request(
        "create skills.md for this project", registry=registry, embedder=RealisticEmbedder(),
        executor=Executor(runs_root=world.tmp / "runs"), writer=world.writer, store=world.store,
        gate=EgressGate(vault.redactor()), cwd=project, journal=journal, confirm=confirm,
        answerer=ModelAnswerer(ladder(), vault, recorder.client(), lambda piece: None),
    )  # fmt: skip
    world.writer.flush()
    return outcome, world.store.get(outcome.trace_id)


def detail(row):
    value = row["side_effect_detail"]
    return json.loads(value) if isinstance(value, str) else value


def test_create_skills_md_end_to_end(world, registry, project, journal, monkeypatch):
    recorder = Recorder({GEMINI_HOST: ok(GOOD), GROQ_HOST: ok("unused")})
    asked = []
    outcome, row = request(world, registry, project, journal, recorder,
                           lambda gate: asked.append(gate) or True, monkeypatch)  # fmt: skip
    assert outcome.status == "executed", outcome.reason
    assert row["route"] == "composite" and row["executed"] == "project.scaffold_docs@1.0.0"
    # Asked twice: before the outline left (what is sent), and before any file was written.
    assert [gate.capability for gate in asked] == ["project.scaffold_docs", "fs.write_files"]
    assert asked[0].sends and "no source code" in asked[0].sends[0]
    assert sorted(Path(w.split(" ", 1)[-1].split(" (")[0]).name for w in asked[1].writes) == [
        "ARCHITECTURE.md", "skills.md"
    ]  # fmt: skip
    assert (project / "skills.md").read_text(encoding="utf-8").startswith("# Working in")
    assert (project / "README.md").read_text(encoding="utf-8").startswith("# Sample project")
    assert outcome.execution.result["created"] == 2
    sent = json.loads(recorder.requests[0].content)["messages"][-1]["content"]
    assert 'return "hello"' not in sent and "- src/main.py" in sent
    gates = detail(row)["step_gates"]
    assert [(g["step"], g["answer"]) for g in gates] == [("fs.write_files", "approved")]
    journal.undo(outcome.trace_id)  # the request's own trace id undoes the step's files
    assert not (project / "skills.md").exists() and not (project / "ARCHITECTURE.md").exists()


def test_saying_no_to_the_files_writes_nothing(world, registry, project, journal, monkeypatch):
    recorder = Recorder({GEMINI_HOST: ok(GOOD), GROQ_HOST: ok("unused")})
    answers = iter([True, False])
    outcome, row = request(world, registry, project, journal, recorder,
                           lambda gate: next(answers), monkeypatch)  # fmt: skip
    assert outcome.status == "declined" and row["outcome"] == "declined"
    assert row["error"] is None  # a no is an outcome, not a failure (migration 4)
    assert not (project / "skills.md").exists() and journal.entries(outcome.trace_id) == []
    assert detail(row)["step_gates"][0]["answer"] == "rejected"


def test_saying_no_up_front_sends_nothing(world, registry, project, journal, monkeypatch):
    recorder = Recorder({GEMINI_HOST: ok(GOOD), GROQ_HOST: ok(GOOD)})
    outcome, _ = request(world, registry, project, journal, recorder, lambda gate: False,
                         monkeypatch)  # fmt: skip
    assert outcome.status == "declined" and recorder.requests == []


def test_without_the_journal_nothing_runs(world, registry, project, monkeypatch):
    recorder = Recorder({GEMINI_HOST: ok(GOOD), GROQ_HOST: ok(GOOD)})
    with pytest.raises(ValueError, match="only with the journal"):
        request(world, registry, project, None, recorder, lambda gate: True, monkeypatch)
    assert recorder.requests == []
