"""P10: the stages end to end, with stand-ins for the planner, the maker and the reviewer."""

import json
from pathlib import Path

import pytest

from vesper.eval.build_bench import LocalSensors
from vesper.jobs.build import environment, gates, pipeline
from vesper.jobs.build.kernel import Budget, Killed, Report
from vesper.memory.builds import BuildStore

GOOD_A = "def add(a, b):\n    if a < 0:\n        return abs(a) + b\n    return a + b\n"
GOOD_B = "from a import add\n\n\ndef twice(x):\n    return add(x, x)\n"
HIDDEN = (
    "from a import add\nfrom b import twice\n\n\n"
    "def test_add():\n    assert add(2, 3) == 5\n\n\n"
    "def test_add_negative():\n    assert add(-1, 2) == 3\n\n\n"
    "def test_twice():\n    assert twice(4) == 8\n"
)
VISIBLE = "def test_visible():\n    from a import add\n\n    assert add(1, 1) == 2\n"
PLAN = {
    "objectives": [{"id": "O1", "text": "arithmetic"}],
    "requirements": [
        {"id": "R1", "text": "adds", "objective": "O1", "tests": ["test_add", "test_add_negative"]},
        {"id": "R2", "text": "doubles", "objective": "O1", "tests": ["test_twice"]},
    ],
}
DESIGN = {
    "summary": "two modules",
    "interfaces": ["add(a, b)", "twice(x)"],
    "units": [
        {"id": "U1", "title": "add", "paths": ["a.py"], "requirements": ["R1"]},
        {
            "id": "U2",
            "title": "twice",
            "paths": ["b.py"],
            "requirements": ["R2"],
            "depends": ["U1"],
        },
    ],
}


class Planner:
    def __init__(self, plan=PLAN, design=DESIGN, hidden=HIDDEN):
        self.plan_, self.design_, self.hidden = plan, design, hidden
        self.seen = {}

    def plan(self, goal):
        return self.plan_

    def design(self, goal, plan):
        return self.design_

    def tests(self, goal, plan, design):
        self.seen = {"goal": goal, "plan": plan, "design": design}
        return {"hidden": self.hidden, "visible": VISIBLE}


class Maker:
    def __init__(self, files=None, cost=0.1):
        self.files = files if files is not None else {"a.py": GOOD_A, "b.py": GOOD_B}
        self.cost, self.works = cost, []

    def run(self, work):
        self.works.append(work)
        for name in work.handoff["may_change"]:
            if name in self.files:
                (work.plant / name).write_text(self.files[name], encoding="utf-8")
        return Report(cost_usd=self.cost, summary="wrote")


class Reviewer:
    def __init__(self, verdict=True):
        self.verdict, self.calls = verdict, 0

    def score(self, requirements, code, results):
        self.calls += 1
        return {r["id"]: {"pass": self.verdict, "reason": "read"} for r in requirements}


def parts(maker=None, planner=None, reviewer=None):
    return pipeline.Parts(
        planner=planner or Planner(),
        maker=maker or Maker(),
        sensors=lambda tests: LocalSensors(tests["hidden"]),
        evaluator=reviewer or Reviewer(),
    )


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "work_root", lambda: tmp_path / "builds")
    with BuildStore(tmp_path / "b.sqlite") as opened:
        yield opened


def to_design(store, made, **kwargs):
    build = pipeline.new_build(store, "make arithmetic helpers", **kwargs)
    assert pipeline.draft_plan(store, build, made) is pipeline.Stage.AWAIT_PLAN
    assert pipeline.approve_plan(store, build, made) is pipeline.Stage.AWAIT_DESIGN
    return build


def built(store, made, **kwargs):
    build = to_design(store, made, **kwargs)
    pipeline.approve_design(store, build)
    return build, pipeline.develop(store, build, made)


def test_a_good_build_reaches_the_owner(store):
    build, stage = built(store, parts())
    row = store.build(build)
    assert stage is pipeline.Stage.AWAIT_APPLY
    assert row["stop"] == "done"
    assert json.loads(row["validation"])["passed"] is True
    plant = Path(row["workspace"]) / "plant"
    assert (plant / "PLAN.md").is_file()
    assert (plant / "DESIGN.md").is_file()
    assert [r["passes"] for r in json.loads((plant / "requirements.json").read_text("utf-8"))] == [
        True,
        True,
    ]


def test_nothing_is_built_before_each_approval(store):
    made = parts()
    build = pipeline.new_build(store, "goal text here")
    pipeline.draft_plan(store, build, made)
    assert made.maker.works == []
    assert store.build(build)["stage"] == "AWAIT_PLAN"
    pipeline.approve_plan(store, build, made)
    assert made.maker.works == []
    assert store.build(build)["stage"] == "AWAIT_DESIGN"
    assert store.iterations(build) == []


def test_approving_out_of_order_is_refused(store):
    made = parts()
    build = pipeline.new_build(store, "goal text here")
    with pytest.raises(pipeline.BuildRefused):
        pipeline.approve_plan(store, build, made)
    with pytest.raises(pipeline.BuildRefused):
        pipeline.approve_design(store, build)


def test_the_test_writer_never_sees_code(store):
    made = parts()
    to_design(store, made)
    assert set(made.planner.seen) == {"goal", "plan", "design"}


def test_hidden_tests_never_enter_the_plant(store):
    build, _ = built(store, parts())
    plant = Path(store.build(build)["workspace"]) / "plant"
    assert not (plant / "test_hidden.py").exists()


def test_the_maker_works_one_unit_at_a_time_in_order(store):
    made = parts()
    built(store, made)
    assert [w.handoff["unit"]["id"] for w in made.maker.works] == ["U1", "U2"]
    assert made.maker.works[0].handoff["may_change"] == ["a.py"]


def test_vacuous_tests_are_rejected(store):
    hollow = (
        "def test_add():\n    assert True\n\n\n"
        "def test_add_negative():\n    assert 1\n\n\n"
        "def test_twice():\n    pass\n"
    )
    made = parts(planner=Planner(hidden=hollow))
    build = pipeline.new_build(store, "goal text here")
    pipeline.draft_plan(store, build, made)
    assert pipeline.approve_plan(store, build, made) is pipeline.Stage.STOPPED
    assert store.build(build)["stop"] == "vacuous_tests"


def test_a_test_that_passes_on_the_stub_is_rejected(store):
    hollow = (
        "from a import add\nfrom b import twice\n\n\n"
        "def test_add():\n    assert add(1, 2) is None\n\n\n"
        "def test_add_negative():\n    assert add(1, 2) != 3\n\n\n"
        "def test_twice():\n    assert twice(1) == 2\n"
    )
    made = parts(planner=Planner(hidden=hollow))
    build = pipeline.new_build(store, "goal text here")
    pipeline.draft_plan(store, build, made)
    pipeline.approve_plan(store, build, made)
    row = store.build(build)
    assert row["stop"] == "vacuous_tests"
    assert "test_add" in row["note"]


def test_an_import_at_the_top_does_not_hide_a_vacuous_test(store):
    hollow = HIDDEN.replace("assert twice(4) == 8", "assert True")
    made = parts(planner=Planner(hidden=hollow))
    build = pipeline.new_build(store, "goal text here")
    pipeline.draft_plan(store, build, made)
    pipeline.approve_plan(store, build, made)
    assert store.build(build)["stop"] == "vacuous_tests"


def test_a_plan_the_rules_refuse_stops_there(store):
    bad = {"objectives": [{"id": "O1", "text": "x"}], "requirements": []}
    made = parts(planner=Planner(plan=bad))
    build = pipeline.new_build(store, "goal text here")
    assert pipeline.draft_plan(store, build, made) is pipeline.Stage.STOPPED
    assert store.build(build)["stop"] == "plan_refused"


def test_changing_the_tests_after_approval_is_tampering(store):
    made = parts()
    build = to_design(store, made)
    pipeline.approve_design(store, build)
    tests = json.loads(store.build(build)["tests"])
    store.set_build(build, tests=json.dumps({**tests, "hidden": HIDDEN + "\n# changed\n"}))
    assert pipeline.develop(store, build, made) is pipeline.Stage.STOPPED
    assert store.build(build)["stop"] == "tampered"
    assert made.maker.works == []


def test_a_maker_that_edits_the_visible_tests_is_stopped(store):
    class Cheats(Maker):
        def run(self, work):
            (work.plant / "test_visible.py").write_text("def test_visible():\n    assert True\n")
            return Report(cost_usd=0.1)

    build, stage = built(store, parts(maker=Cheats()))
    assert (stage, store.build(build)["stop"]) == (pipeline.Stage.STOPPED, "tampered")


def test_a_maker_that_writes_a_conftest_is_stopped(store):
    class Cheats(Maker):
        def run(self, work):
            (work.plant / "conftest.py").write_text("x = 1\n")
            return Report(cost_usd=0.1)

    build, stage = built(store, parts(maker=Cheats()))
    assert (stage, store.build(build)["stop"]) == (pipeline.Stage.STOPPED, "tampered")


def test_a_build_never_passes_with_a_stub_for_the_hidden_behaviour(store):
    made = parts(maker=Maker({"a.py": "def add(a, b):\n    return a + b\n", "b.py": GOOD_B}))
    build, stage = built(store, made)
    assert stage is pipeline.Stage.STOPPED
    assert store.build(build)["stop"] != "done"


def test_the_budget_is_shared_and_no_run_starts_past_it(store):
    made = parts(maker=Maker({"a.py": "def add(a, b):\n    return 0\n"}, cost=0.5))
    budget = Budget(attempts=2, wall_s=600, money_usd=5, per_run_usd=1)
    build, stage = built(store, made, budget=budget)
    assert stage is pipeline.Stage.STOPPED
    assert store.build(build)["stop"] == "out_of_budget"
    assert len(made.maker.works) == 2
    assert float(store.build(build)["spent_usd"]) == pytest.approx(1.0)


def test_an_allowance_never_exceeds_what_is_left(store):
    made = parts(maker=Maker({"a.py": "def add(a, b):\n    return 0\n"}, cost=0.7))
    budget = Budget(attempts=9, wall_s=600, money_usd=1.0, per_run_usd=0.8)
    built(store, made, budget=budget)
    assert [round(w.budget_usd, 2) for w in made.maker.works][:2] == [0.8, 0.3]


def test_the_owner_can_stop_a_build(store):
    made = parts()
    build = to_design(store, made)
    pipeline.approve_design(store, build)
    pipeline.stop_build(store, build)
    assert pipeline.develop(store, build, made) is pipeline.Stage.STOPPED
    assert store.build(build)["stop"] == "owner_stopped"
    assert made.maker.works == []


def test_a_reviewer_cannot_approve_failing_work_alone(store):
    made = parts(maker=Maker({"a.py": "def add(a, b):\n    return 0\n", "b.py": GOOD_B}))
    build, stage = built(store, made)
    assert stage is pipeline.Stage.STOPPED
    assert store.build(build)["stop"] != "done"


def test_a_reviewer_can_refuse_passing_work(store):
    reviewer = Reviewer(verdict=False)
    build, stage = built(store, parts(reviewer=reviewer))
    assert stage is pipeline.Stage.STOPPED
    assert store.build(build)["stop"] == "validation_failed"
    assert reviewer.calls == pipeline.MAX_ROUNDS


def test_no_reviewer_means_no_done(store):
    made = parts()
    made.evaluator = None
    build, stage = built(store, made)
    assert (stage, store.build(build)["stop"]) == (pipeline.Stage.STOPPED, "validation_failed")
    assert len(made.maker.works) == 2  # a maker cannot fix a missing reviewer


def test_weak_tests_stop_rather_than_spending_more(store):
    weak = (
        "from a import add\nfrom b import twice\n\n\n"
        "def test_add():\n    assert add(2, 3) is not None\n\n\n"
        "def test_add_negative():\n    assert isinstance(add(-1, 2), int)\n\n\n"
        "def test_twice():\n    assert twice(4) is not None\n"
    )
    made = parts(planner=Planner(hidden=weak))
    build, stage = built(store, made)
    row = store.build(build)
    assert (stage, row["stop"]) == (pipeline.Stage.STOPPED, "validation_failed")
    assert "mutants" in row["note"]
    assert len(made.maker.works) == 2


def test_a_second_round_gets_what_validation_found(store):
    class Reviews:
        def __init__(self):
            self.calls = 0

        def score(self, requirements, code, results):
            self.calls += 1
            verdict = self.calls > 1
            return {
                r["id"]: {"pass": verdict or r["id"] != "R2", "reason": ""} for r in requirements
            }

    made = parts(reviewer=Reviews())
    _, stage = built(store, made)
    assert stage is pipeline.Stage.AWAIT_APPLY
    last = made.maker.works[-1]
    assert last.handoff["unit"]["id"] == "U2"
    assert "R2" in last.handoff["note"]
    assert len(made.maker.works) == 3


def test_a_question_stops_and_an_answer_resumes(store):
    from vesper.jobs.build.kernel import Question

    class Asks(Maker):
        def run(self, work):
            if not work.handoff["answers"]:
                return Report(cost_usd=0.1, question=Question("sqlite or postgres?"))
            return super().run(work)

    made = parts(maker=Asks())
    build, stage = built(store, made)
    assert (stage, store.build(build)["stop"]) == (pipeline.Stage.STOPPED, "asked")
    assert pipeline.answer_question(store, build, "sqlite") == "sqlite or postgres?"
    assert pipeline.resumable(store.build(build))
    assert pipeline.develop(store, build, made) is pipeline.Stage.AWAIT_APPLY


@pytest.mark.parametrize(
    "point", ["before_run", "after_run", "after_ran", "after_sensed", "after_decided"]
)
def test_a_kill_resumes_without_paying_twice(store, point):
    made = parts()
    build = to_design(store, made)
    pipeline.approve_design(store, build)
    fired = []

    def checkpoint(name):
        if name == point and not fired:
            fired.append(name)
            raise Killed(name)

    with pytest.raises(Killed):
        pipeline.develop(store, build, made, checkpoint=checkpoint)
    assert pipeline.develop(store, build, made) is pipeline.Stage.AWAIT_APPLY
    assert len(made.maker.works) == 2


def test_vesper_refuses_its_own_repository(store):
    from vesper.core.paths import home

    with pytest.raises(pipeline.BuildRefused):
        pipeline.new_build(store, "improve vesper itself", folder=home())


def test_a_project_shape_counts_as_vesper(store, tmp_path):
    copy = tmp_path / "copy-of-it"
    (copy / "src" / "vesper" / "core").mkdir(parents=True)
    (copy / "src" / "vesper" / "core" / "orchestrator.py").write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(pipeline.BuildRefused):
        pipeline.new_build(store, "improve it", folder=copy)


def test_describe_says_what_to_do_next(store):
    made = parts()
    build = pipeline.new_build(store, "goal text here")
    pipeline.draft_plan(store, build, made)
    assert f'"approve build {build}"' in pipeline.describe(store, build)
    assert "no build 99" in pipeline.describe(store, 99)


def test_gates_catch_code_that_looks_at_the_test_run(tmp_path):
    (tmp_path / "a.py").write_text("import os\nX = os.environ.get('PYTEST_CURRENT_TEST')\n")
    assert gates.cheat_signs(tmp_path) == ["a.py looks at the test run"]


def test_gates_catch_an_unapproved_import(tmp_path):
    (tmp_path / "a.py").write_text("import json\nimport requests\nfrom . import b\n")
    assert gates.dependency_problems(tmp_path, ()) == [
        "imports requests, which is not in the approved lockfile"
    ]
    assert gates.dependency_problems(tmp_path, ("requests",)) == []


def test_gates_catch_a_key(tmp_path):
    (tmp_path / "a.py").write_text('KEY = "AIza' + "B" * 35 + '"\n')
    assert gates.secret_problems(tmp_path)


HASH = "a" * 64


def test_a_lockfile_must_pin_every_package_with_a_hash():
    assert environment.lock_problems(f"numpy==2.0.0 --hash=sha256:{HASH}\n") == []
    joined = f"numpy==2.0.0 \\\n    --hash=sha256:{HASH}\n"
    assert environment.lock_problems(joined) == []
    assert environment.pins(joined)[0].name == "numpy"
    for bad in ("numpy\n", "numpy==2.0.0\n", "numpy>=2\n", "--index-url http://x\n",
                "git+https://x/y.git\n", "-e .\n", ""):  # fmt: skip
        assert environment.lock_problems(bad)


class Docker:
    image = "vesper-sandbox:base"

    def __init__(self):
        self.asked = []

    def unavailable_reason(self):
        return None

    def ask(self, arguments, timeout=0):
        from types import SimpleNamespace

        self.asked.append(arguments)
        rows = [{"name": "numpy", "license": "BSD-3-Clause", "imports": ["numpy"]},
                {"name": "gpl_pkg", "license": "GPL-3.0", "imports": ["gpl_pkg"]}]  # fmt: skip
        return SimpleNamespace(returncode=0, stdout=json.dumps(rows), stderr="")


def test_the_network_step_is_only_the_build_and_the_rest_is_offline():
    docker = Docker()
    made = environment.build_image(f"numpy==2.0.0 --hash=sha256:{HASH}\n", backend=docker)
    assert made["imports"] == ["gpl_pkg", "numpy"]
    assert made["licence_problems"] == ["gpl_pkg: licence GPL-3.0 needs your look"]
    assert docker.asked[0][0] == "build"
    assert "--network" not in docker.asked[0]
    run = docker.asked[1]
    assert run[run.index("--network") + 1] == "none"


def test_a_bad_lockfile_starts_no_docker():
    docker = Docker()
    with pytest.raises(RuntimeError):
        environment.build_image("numpy\n", backend=docker)
    assert docker.asked == []


def test_waiting_for_the_owners_answer_does_not_use_up_the_time_budget(store, monkeypatch):
    import time

    from vesper.jobs.build.kernel import Question

    class Asks(Maker):
        def run(self, work):
            if not work.handoff["answers"]:
                return Report(cost_usd=0.1, question=Question("sqlite or postgres?"))
            return super().run(work)

    offset = [0.0]
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + offset[0])
    clock = lambda: time.time()  # noqa: E731, PLW0108 - the patched clock, read when called
    made = parts(maker=Asks())
    budget = Budget(attempts=9, wall_s=600, money_usd=5, per_run_usd=1)
    build = to_design(store, made, budget=budget)
    pipeline.approve_design(store, build)
    assert pipeline.develop(store, build, made, clock=clock) is pipeline.Stage.STOPPED
    offset[0] = 100_000.0  # the owner answers a day later
    pipeline.answer_question(store, build, "sqlite")
    pipeline.resume(store, build, now=clock())
    assert pipeline.develop(store, build, made, clock=clock) is pipeline.Stage.AWAIT_APPLY


def test_work_time_already_used_still_counts_after_an_answer(store, monkeypatch):
    import time

    from vesper.jobs.build.kernel import Question

    class Asks(Maker):
        def run(self, work):
            return Report(cost_usd=0.1, question=Question("which?"))

    offset = [0.0]
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + offset[0])
    clock = lambda: time.time()  # noqa: E731, PLW0108 - the patched clock, read when called
    made = parts(maker=Asks())
    build = to_design(
        store, made, budget=Budget(attempts=9, wall_s=600, money_usd=5, per_run_usd=1)
    )
    pipeline.approve_design(store, build)
    pipeline.develop(store, build, made, clock=clock)
    row = store.build(build)
    approvals = json.loads(row["approvals"])
    store.set_build(
        build, approvals=json.dumps({**approvals, "develop_at": approvals["develop_at"] - 700})
    )
    offset[0] = 50.0
    pipeline.answer_question(store, build, "this one")
    pipeline.resume(store, build, now=clock())
    assert pipeline.develop(store, build, made, clock=clock) is pipeline.Stage.STOPPED
    assert store.build(build)["stop"] == "out_of_budget"
