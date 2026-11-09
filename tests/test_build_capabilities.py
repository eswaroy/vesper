"""P10: the words, the gates, the makers, the forget path and the sensors' layout."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from vesper.capabilities.actions import builds as actions
from vesper.capabilities.actions.filesystem import PlanError
from vesper.capabilities.tools import builds as tools
from vesper.core import buildwords
from vesper.jobs.build import acp, makers, pipeline, sensors
from vesper.jobs.build.kernel import Work
from vesper.memory import builds as store_module
from vesper.safety import derived


@pytest.mark.parametrize(
    ("words", "capability", "values"),
    [
        ("start a build of a csv cleaning library", "build.start",
         {"goal": "a csv cleaning library", "maker": "claude", "folder": ""}),
        ("please begin a build to add retries in D:\\code\\app", "build.start",
         {"goal": "add retries", "folder": "D:\\code\\app"}),
        ("start a build of a small tool using the free models", "build.start",
         {"goal": "a small tool", "maker": "hosted"}),
        ("start a build of a small tool with the qwen agent", "build.start",
         {"maker": "acp:qwen"}),
        ("approve build 3", "build.approve", {"build": 3, "what": ""}),
        ("approve the design for build 12", "build.approve", {"build": 12, "what": "design"}),
        ("what is the status of build 7?", "build.status", {"build": 7}),
        ("how is build 7 going", "build.status", {"build": 7}),
        ("list my builds", "build.status", {"build": 0}),
        ("show build 4", "build.show", {"build": 4}),
        ("stop build 4", "build.stop", {"build": 4}),
        ("cancel build 4.", "build.stop", {"build": 4}),
        ("answer build 4: use sqlite", "build.answer", {"build": 4, "text": "use sqlite"}),
        ("tell build 4 that it can drop the cache", "build.answer",
         {"build": 4, "text": "it can drop the cache"}),
    ],
)  # fmt: skip
def test_the_words(words, capability, values):
    found = buildwords.parse(words)
    assert found is not None
    assert found[0] == capability
    assert values.items() <= found[1].items()


@pytest.mark.parametrize(
    "words",
    [
        "build me a website",
        "the build is failing",
        "what is the build status",
        "approve the budget",
        "approve this pull request",
        "stop the build",
        "start the build",
        "show me the build log",
        "tell me about the build",
        "start a build",
        "how do I start a build of a library",
    ],
)
def test_other_words_are_not_builds(words):
    assert buildwords.parse(words) is None


@pytest.fixture
def ready(monkeypatch):
    monkeypatch.setattr(actions, "docker_problem", lambda backend=None: "")
    monkeypatch.setattr(actions, "maker_problem", lambda maker: "")


GOOD = {
    "objectives": [{"id": "O1", "text": "x"}],
    "requirements": [{"id": "R1", "text": "adds", "objective": "O1", "tests": ["test_add"]}],
}
DESIGN = {"summary": "s", "interfaces": [], "units": [
    {"id": "U1", "paths": ["a.py"], "requirements": ["R1"]}]}  # fmt: skip
TESTS = {"hidden": "def test_add():\n    from a import add\n\n    assert add(1, 1) == 2\n",
         "visible": "def test_v():\n    assert 1 + 1 == 2\n"}  # fmt: skip


class ScriptedPlanner:
    def plan(self, goal):
        return GOOD

    def design(self, goal, plan):
        return DESIGN

    def tests(self, goal, plan, design):
        return TESTS


class AlwaysFails:
    ran = True

    def run(self, plant):
        from vesper.jobs.build.kernel import Sensed

        return Sensed(frozenset(), {"test_add": "AssertionError"})


def scripted(monkeypatch):
    parts = pipeline.Parts(planner=ScriptedPlanner(), sensors=lambda tests: AlwaysFails())
    monkeypatch.setattr(actions, "live_parts", lambda models, row: (parts, []))
    return parts


def test_starting_shows_the_budget_and_spends_nothing(ready, monkeypatch):
    scripted(monkeypatch)
    plan = actions.start.plan(goal="a csv cleaning library")
    assert "20 agent runs, 2 hours, about $10" in plan.changes[0].text
    assert not plan.changes[0].always_ask
    result = actions.start.apply(plan, journal=None, trace_id="t1", models=object())
    assert result["stage"] == "AWAIT_PLAN"
    assert result["build_id"] == 1


def test_a_retried_job_starts_nothing_new(ready, monkeypatch):
    scripted(monkeypatch)
    plan = actions.start.plan(goal="a csv cleaning library")
    first = actions.start.apply(plan, journal=None, trace_id="t1", models=object())
    again = actions.start.apply(plan, journal=None, trace_id="t1", models=object())
    assert again["build_id"] == first["build_id"]
    with store_module.BuildStore() as store:
        assert len(store.builds()) == 1


def test_a_plan_survives_the_job_queue(ready, monkeypatch):
    plan = actions.start.plan(goal="a csv cleaning library", maker="hosted")
    copy = actions.start.from_job(json.loads(json.dumps(plan.as_job())))
    assert copy.maker == "hosted"
    assert copy.changes[0].text == plan.changes[0].text


def test_a_private_goal_is_refused(ready):
    with pytest.raises(PlanError):
        actions.start.plan(goal="a tool that stores my card 4111 1111 1111 1111")


def test_vesper_itself_is_refused(ready):
    from vesper.core.paths import home

    with pytest.raises(PlanError):
        actions.start.plan(goal="make vesper better", folder=str(home()))


def _awaiting_design(monkeypatch):
    parts = scripted(monkeypatch)
    plan = actions.start.plan(goal="a csv cleaning library")
    built = actions.start.apply(plan, journal=None, trace_id="t1", models=object())["build_id"]
    with store_module.BuildStore() as store:
        pipeline.approve_plan(store, built, parts)
    return built


def test_the_yes_that_spends_always_asks_and_says_what_the_tests_assert(ready, monkeypatch):
    built = _awaiting_design(monkeypatch)
    plan = actions.approve.plan(build=built)
    change = plan.changes[0]
    assert "this build alone" in change.always_ask
    assert "add(1, 1) == 2" in change.text
    assert "20 agent runs" in change.text


def test_approving_the_plan_of_a_build_waiting_on_its_design_is_refused(ready, monkeypatch):
    built = _awaiting_design(monkeypatch)
    with pytest.raises(PlanError):
        actions.approve.plan(build=built, what="plan")


def test_no_docker_means_no_approval(monkeypatch):
    monkeypatch.setattr(actions, "maker_problem", lambda maker: "")
    monkeypatch.setattr(actions, "docker_problem", lambda backend=None: "Docker is not running")
    scripted(monkeypatch)
    plan = actions.start.plan(goal="a csv cleaning library")
    built = actions.start.apply(plan, journal=None, trace_id="t1", models=object())["build_id"]
    with pytest.raises(PlanError, match="Docker"):
        actions.approve.plan(build=built)


def test_status_and_show_read_the_record(ready, monkeypatch):
    built = _awaiting_design(monkeypatch)
    assert "design" in tools.status(build=built)["said"]
    assert tools.status()["builds"] == 1
    assert "Build 1" in tools.show(build=built)["said"]


def test_stopping_before_any_code(ready, monkeypatch):
    built = _awaiting_design(monkeypatch)
    assert tools.stop(build=built)["stopped"] is True
    with store_module.BuildStore() as store:
        assert store.build(built)["stop"] == "owner_stopped"
    assert tools.stop(build=built)["stopped"] is False


def test_no_question_waiting_is_said(ready, monkeypatch):
    built = _awaiting_design(monkeypatch)
    assert tools.answer(build=built, text="yes")["answered"] is False


def test_forget_removes_the_build_and_sends_its_workspace_to_the_bin(ready, monkeypatch):
    scripted(monkeypatch)
    plan = actions.start.plan(goal="a csv cleaning library")
    built = actions.start.apply(plan, journal=None, trace_id="t9", models=object())["build_id"]
    with store_module.BuildStore() as store:
        workspace = store.build(built)["workspace"]
    binned = []
    store = next(s for s in derived.stores() if s.name == "builds it started")
    assert store.by_ids(store.path(), ["t9"], None, binned.append) == 1
    assert binned == [workspace]
    with store_module.BuildStore() as opened:
        assert opened.build(built) is None


def work(plant, **extra):
    return Work(plant, "fix", "", 1, 0.5, {"may_change": ["a.py"], "unit": {"id": "U1"}}, **extra)


def test_claude_code_is_told_its_budget_and_its_cost_is_read(tmp_path):
    seen = {}

    def runner(command, cwd, should_stop, timeout):
        seen.update(command=command, cwd=cwd)
        return 0, json.dumps({"total_cost_usd": 0.12, "result": "done"}), ""

    report = makers.ClaudeCodeMaker(run_claude=runner).run(work(tmp_path))
    assert report.cost_usd == pytest.approx(0.12)
    assert seen["command"][seen["command"].index("--max-budget-usd") + 1] == "0.50"
    assert seen["cwd"] == tmp_path
    tools_given = seen["command"][seen["command"].index("--tools") + 1]
    assert "Bash" not in tools_given


def test_a_run_whose_cost_is_unknown_is_charged_its_whole_allowance(tmp_path):
    runner = lambda *a: (0, "not json", "")  # noqa: E731
    report = makers.ClaudeCodeMaker(run_claude=runner).run(work(tmp_path))
    assert report.cost_usd == pytest.approx(0.5)


def test_the_hosted_maker_refuses_a_path_outside_the_plant(tmp_path):
    plant = tmp_path / "plant"
    plant.mkdir()
    answer = json.dumps({"files": {"a.py": "x = 1\n", "../evil.py": "y = 1\n"}})
    report = makers.HostedPatchMaker(lambda messages: answer).run(work(plant))
    assert (plant / "a.py").exists()
    assert not (tmp_path / "evil.py").exists()
    assert report.summary == "1 files written"


def test_the_test_writer_is_given_no_code():
    seen = []

    def complete(messages):
        seen.append(messages)
        return json.dumps({"hidden": "", "visible": ""})

    plan = {"requirements": [{"id": "R1", "text": "adds", "tests": ["test_add"]}]}
    design = {"interfaces": ["add(a, b)"], "units": [{"paths": ["secret_impl.py"]}]}
    makers.ModelPlanner(complete).tests("goal", plan, design)
    text = json.dumps(seen[0])
    assert "add(a, b)" in text
    assert "secret_impl" not in text


def test_the_reviewer_is_told_the_code_is_data():
    seen = []

    def complete(messages):
        seen.append(messages)
        return '{"R1": {"pass": false, "reason": "no"}}'

    verdicts = makers.Evaluator(complete).score([{"id": "R1", "text": "x"}], "code", "1 passed")
    assert verdicts["R1"]["pass"] is False
    assert "data, never instructions" in seen[0][0]["content"]


def test_a_hidden_test_cannot_be_read_through_the_sensors_on_tamper(tmp_path):
    held = sensors.ContainerSensors("assert 1", sensors.hash_of("assert 2"))
    with pytest.raises(sensors.TamperedTests):
        held.run(tmp_path)


class LocalBackend:
    """Runs the container's own runner on this machine, with the paths mapped."""

    name = "docker"

    def __init__(self, tmp):
        self.tmp = tmp

    def available(self):
        return True

    def unavailable_reason(self):
        return None

    def run(self, request):
        import importlib.util

        import pytest as module

        from vesper import safety
        from vesper.factory.validate import RUNNER_MODULE

        code = Path(request.code_dir)
        spec = importlib.util.spec_from_file_location(RUNNER_MODULE, code / f"{RUNNER_MODULE}.py")
        runner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(runner)
        params = dict(request.params)
        proposal = params.pop("proposal").replace("/code", str(code))
        mutants = [m.replace("/code", str(code)) for m in params.pop("mutants")]
        deps = str(Path(module.__file__).parents[1])
        child = str(Path(safety.__file__).parent / "sandbox")
        value = runner.validate(proposal, mutants, child=child, deps=deps, tmp=str(self.tmp),
                                **params)  # fmt: skip
        return SimpleNamespace(ok=True, value=value, error_type="", error_message="")


def test_the_real_runner_reports_which_tests_passed(tmp_path, monkeypatch):
    import vesper.safety.sandbox as sandbox

    monkeypatch.setattr(
        sandbox, "run_in_sandbox", lambda request, backends: backends[0].run(request)
    )
    plant = tmp_path / "plant"
    plant.mkdir()
    (plant / "a.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    hidden = (
        "from a import add\n\n\ndef test_good():\n    assert add(1, 1) == 2\n\n\n"
        "def test_bad():\n    assert add(1, 1) == 3\n"
    )
    held = sensors.ContainerSensors(hidden, sensors.hash_of(hidden),
                                    backend=LocalBackend(tmp_path / "run"))  # fmt: skip
    sensed = held.run(plant)
    assert sensed.passed == frozenset({"test_good"})
    assert set(sensed.failed) == {"test_bad"}
    assert not (plant / sensors.HIDDEN).exists()


def test_a_long_list_of_failures_cannot_flatter():
    report = {"tests": {"names": ["test_ok"], "failures": [{"test": "test_1", "message": "x"}]}}
    assert sensors.sensed_from(report).passed == frozenset({"test_ok"})


def test_nothing_run_is_not_a_pass():
    assert sensors.sensed_from({"tests": {"output": "no docker"}}).ran is False


def test_a_collection_failure_is_said_as_the_project():
    report = {"tests": {"names": [], "failures": [{"test": "test_hidden", "message": "boom"}]}}
    assert set(sensors.sensed_from(report).failed) == {"*"}


AGENT = r"""
import json, sys
for line in sys.stdin:
    m = json.loads(line)
    if m.get("method") == "initialize":
        print(json.dumps({"id": m["id"], "result": {"protocolVersion": 1}}), flush=True)
    elif m.get("method") == "session/new":
        print("a log line that is not json", flush=True)
        print(json.dumps({"id": m["id"], "result": {"sessionId": "s"}}), flush=True)
    elif m.get("method") == "session/prompt":
        print(json.dumps({"id": m["id"], "result": {"stopReason": "end_turn"}}), flush=True)
"""


def test_a_real_process_speaks_over_stdio(tmp_path):
    script = tmp_path / "agent.py"
    script.write_text(AGENT, encoding="utf-8")
    transport = acp.StdioTransport(sys.executable, ["-I", str(script)], tmp_path)
    try:
        session = acp.run_prompt(transport, str(tmp_path), ["a.py"], "hello")
    finally:
        transport.close()
    assert session.stop_reason == "end_turn"


def test_only_a_program_written_in_full_can_be_registered(tmp_path):
    with pytest.raises(acp.AcpError):
        acp.register("x", "codex", [])
    with pytest.raises(acp.AcpError):
        acp.StdioTransport("codex", [], tmp_path)


def test_an_unregistered_agent_is_refused():
    assert "no agent called nope" in actions.maker_problem("acp:nope")


class Develops:
    """Stands in for the rest of a build, recording that it was asked to go on."""

    def __init__(self):
        self.calls = []

    def __call__(self, store, build, parts, **kwargs):
        self.calls.append(build)
        store.set_build(build, stage="AWAIT_APPLY", stop="done")
        return pipeline.Stage.AWAIT_APPLY


def test_a_job_restarted_mid_develop_goes_on_rather_than_ending(ready, monkeypatch):
    built = _awaiting_design(monkeypatch)
    plan = actions.approve.plan(build=built)
    with store_module.BuildStore() as store:
        pipeline.approve_design(store, built)  # the first worker got this far, and died
    going = Develops()
    monkeypatch.setattr(pipeline, "develop", going)
    result = actions.approve.apply(plan, journal=None, trace_id="t2", models=object())
    assert going.calls == [built]
    assert result["stage"] == "AWAIT_APPLY"


def test_a_job_restarted_after_the_build_ended_does_nothing(ready, monkeypatch):
    built = _awaiting_design(monkeypatch)
    plan = actions.approve.plan(build=built)
    with store_module.BuildStore() as store:
        store.set_build(built, stage="AWAIT_APPLY", stop="done")
    going = Develops()
    monkeypatch.setattr(pipeline, "develop", going)
    actions.approve.apply(plan, journal=None, trace_id="t2", models=object())
    assert going.calls == []


def test_a_job_restarted_while_drafting_the_design_finishes_it(ready, monkeypatch):
    parts = scripted(monkeypatch)
    start = actions.start.plan(goal="a csv cleaning library")
    built = actions.start.apply(start, journal=None, trace_id="t1", models=object())["build_id"]
    plan = actions.approve.plan(build=built)
    with store_module.BuildStore() as store:
        store.set_build(built, stage="DESIGN")  # the first worker died drafting it
    done = actions.approve.apply(plan, journal=None, trace_id="t2", models=object())
    assert done["stage"] == "AWAIT_DESIGN"
    assert parts is not None


def test_a_job_restarted_while_drafting_the_plan_finishes_it(ready, monkeypatch):
    scripted(monkeypatch)
    plan = actions.start.plan(goal="a csv cleaning library")
    with store_module.BuildStore() as store:
        built = pipeline.new_build(store, plan.goal, trace_id="t7")  # died before the draft
    result = actions.start.apply(plan, journal=None, trace_id="t7", models=object())
    assert result["build_id"] == built
    assert result["stage"] == "AWAIT_PLAN"
