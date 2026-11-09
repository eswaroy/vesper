"""P11: the documents a build leaves, the checks on them, templates, applying and proposals."""

import json
from pathlib import Path

import pytest

from vesper.capabilities.actions import builds as actions
from vesper.capabilities.actions.filesystem import PlanError
from vesper.capabilities.tools import builds as tools
from vesper.core import buildwords
from vesper.eval.build_bench import LocalSensors
from vesper.jobs.build import documents, pipeline, templates
from vesper.jobs.build.kernel import Report
from vesper.memory.builds import BuildStore
from vesper.safety.undo import UndoJournal

CODE = (
    '"""Adds."""\n\n\ndef add(a, b):\n    if a < 0:\n        return abs(a) + b\n    return a + b\n'
)
HIDDEN = (
    "from calc import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n\n\n"
    "def test_negative():\n    assert add(-1, 2) == 3\n"
)
VISIBLE = "def test_visible():\n    from calc import add\n\n    assert add(1, 1) == 2\n"
PLAN = {
    "objectives": [{"id": "O1", "text": "numbers can be added"}],
    "requirements": [
        {"id": "R1", "text": "adds", "objective": "O1", "tests": ["test_add", "test_negative"]},
        {"id": "R2", "text": "reads well", "objective": "O1", "manual": True},
    ],
    "non_goals": ["subtraction"],
}
DESIGN = {
    "summary": "one module", "decisions": ["standard library only"], "interfaces": ["add(a, b)"],
    "units": [{"id": "U1", "title": "add", "paths": ["calc.py"], "requirements": ["R1"]}],
}  # fmt: skip


class Planner:
    def plan(self, goal):
        return PLAN

    def design(self, goal, plan):
        return DESIGN

    def tests(self, goal, plan, design):
        return {"hidden": HIDDEN, "visible": VISIBLE}


class Maker:
    def run(self, work):
        (work.plant / "calc.py").write_text(CODE, encoding="utf-8")
        return Report(cost_usd=0.2, summary="wrote")


class Reviewer:
    def score(self, requirements, code, results):
        return {r["id"]: {"pass": True, "reason": ""} for r in requirements}


def parts():
    return pipeline.Parts(planner=Planner(), maker=Maker(), evaluator=Reviewer(),
                          sensors=lambda tests: LocalSensors(tests["hidden"]),
                          documenter=documents.write_and_check)  # fmt: skip


@pytest.fixture
def store(tmp_path):
    with BuildStore() as opened:
        yield opened


def finish(store, **kwargs):
    made = parts()
    build = pipeline.new_build(store, "a small adding library", **kwargs)
    pipeline.draft_plan(store, build, made)
    pipeline.approve_plan(store, build, made)
    pipeline.approve_design(store, build)
    assert pipeline.develop(store, build, made) is pipeline.Stage.AWAIT_APPLY
    return build, Path(store.build(build)["workspace"]) / "plant"


def test_a_build_leaves_every_document(store):
    _, plant = finish(store)
    for name in ("README.md", "ARCHITECTURE.md", "RESULTS.md", "CHANGELOG.md", "LIMITS.md",
                 "WALKTHROUGH.md", "EVIDENCE.json", "docs/decisions/0001.md"):  # fmt: skip
        assert (plant / name).is_file(), name


def test_every_number_in_the_results_has_its_evidence(store):
    _, plant = finish(store)
    evidence = json.loads((plant / "EVIDENCE.json").read_text("utf-8"))
    text = (plant / "RESULTS.md").read_text("utf-8")
    assert documents.number_problems(evidence, text, strict=True, name="RESULTS.md") == []
    assert "[E1]" in text


def test_architecture_is_read_from_the_code(store):
    _, plant = finish(store)
    text = (plant / "ARCHITECTURE.md").read_text("utf-8")
    assert "`calc.py`" in text
    assert "add(a, b)" in text
    assert "Adds." in text


def test_the_walkthrough_says_what_to_check_by_hand(store):
    _, plant = finish(store)
    text = (plant / "WALKTHROUGH.md").read_text("utf-8")
    assert "`calc.py`" in text
    assert "R2: reads well" in text
    assert "What to check by hand" in text


def test_limits_say_what_was_ruled_out(store):
    _, plant = finish(store)
    assert "subtraction" in (plant / "LIMITS.md").read_text("utf-8")


def clean_plant(store):
    _, plant = finish(store)
    return plant


def always_ok(plant, commands):
    return [(c, 0) for c in commands]


def test_a_clean_build_has_no_document_problems(store):
    plant = clean_plant(store)
    assert documents.problems_in(plant, LocalSensors(HIDDEN).commands) == []


@pytest.mark.parametrize(
    ("name", "old", "new", "expected"),
    [
        ("WALKTHROUGH.md", "`calc.py`", "`missing.py`", "does not exist"),
        ("RESULTS.md", "| 1/1 |", "| 3/3 |", "no evidence"),
        ("RESULTS.md", "[E1]", "[E999]", "not in the evidence"),
        ("LIMITS.md", "# Limits", "# Limits\n\nIt passed 500 tests.", "no evidence"),
    ],
)
def test_wrong_documents_are_caught(store, name, old, new, expected):
    plant = clean_plant(store)
    path = plant / name
    text = path.read_text("utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    found = documents.problems_in(plant, always_ok)
    assert any(expected in problem for problem in found), found


def test_a_wrong_total_is_caught_by_the_report_check(tmp_path):
    report = tmp_path / "RESULTS.md"
    report.write_text(
        "# Results\n\n| Unit | Spent (USD) | Evidence |\n| --- | --- | --- |\n"
        "| U1 | 0.20 | [E8] |\n| U2 | 0.10 | [E9] |\n| Total | 9.99 | [E6] |\n",
        encoding="utf-8",
    )
    assert any("disagree" in problem for problem in documents.report_problems(report))


def test_a_right_total_passes_the_report_check(tmp_path):
    report = tmp_path / "RESULTS.md"
    report.write_text(
        "# Results\n\n| Unit | Spent (USD) | Evidence |\n| --- | --- | --- |\n"
        "| U1 | 0.20 | [E8] |\n| U2 | 0.10 | [E9] |\n| Total | 0.30 | [E6] |\n",
        encoding="utf-8",
    )
    assert documents.report_problems(report) == []


def test_a_command_that_fails_is_caught(store):
    plant = clean_plant(store)
    found = documents.problems_in(plant, lambda p, cmds: [(c, 1) for c in cmds])
    assert any("ended with 1" in problem for problem in found)


def test_a_long_walkthrough_is_refused(store):
    plant = clean_plant(store)
    with (plant / "WALKTHROUGH.md").open("a", encoding="utf-8") as handle:
        handle.write(" word" * 800)
    found = documents.problems_in(plant, always_ok)
    assert any("over 700" in problem for problem in found)


def test_a_missing_document_is_caught(store):
    plant = clean_plant(store)
    (plant / "LIMITS.md").unlink()
    assert any("LIMITS.md was not written" in p for p in documents.problems_in(plant, always_ok))


def test_commands_are_read_from_console_blocks():
    text = "```console\n$ python -m pytest -q\n$ python tool.py\n```\n```\n$ not this\n```\n"
    assert documents.commands_in(text) == ["python -m pytest -q", "python tool.py"]


def test_a_document_problem_stops_the_build(store):
    made = parts()
    made.documenter = lambda s, b, sensors: ["a named path is missing"]
    build = pipeline.new_build(store, "a small adding library")
    pipeline.draft_plan(store, build, made)
    pipeline.approve_plan(store, build, made)
    pipeline.approve_design(store, build)
    assert pipeline.develop(store, build, made) is pipeline.Stage.STOPPED
    assert store.build(build)["stop"] == "documents_refused"


@pytest.mark.parametrize(
    ("words", "template"),
    [
        ("start a build of a date parser from the library template", "library"),
        ("start a build of a mail sorter from the ai agent template", "agent"),
        ("start a build of a churn model from the ml experiment template", "ml_experiment"),
        ("begin a build for a survey digest from the research report template", "research_report"),
    ],
)
def test_templates_by_name(words, template):
    found = buildwords.parse(words)
    assert found is not None
    assert found[1]["template"] == template
    assert "template" not in found[1]["goal"]


def test_every_template_is_well_formed():
    found = templates.available()
    assert set(found) == {"library", "agent", "ml_experiment", "research_report"}
    for data in found.values():
        assert data["must_cover"]
        assert data["instructions"].strip()


def test_a_template_adds_to_the_goal_after_the_owners_words():
    text = templates.goal_with("a date parser", "library")
    assert text.startswith("a date parser")
    assert "library" in text


def test_a_plan_that_misses_a_templates_concern_is_refused(store):
    class Narrow(Planner):
        def plan(self, goal):
            return PLAN

    made = parts()
    made.planner = Narrow()
    build = pipeline.new_build(store, "a mail sorter", template="agent")
    assert pipeline.draft_plan(store, build, made) is pipeline.Stage.STOPPED
    row = store.build(build)
    assert row["stop"] == "plan_refused"
    assert "agent build" in row["note"]


def test_a_plan_covering_the_concerns_passes(store):
    covered = {**PLAN, "requirements": [
        {"id": "R1", "text": "the public function returns a sum and raises on invalid input",
         "objective": "O1", "tests": ["test_add", "test_negative"]}]}  # fmt: skip

    class Good(Planner):
        def plan(self, goal):
            return covered

    made = parts()
    made.planner = Good()
    build = pipeline.new_build(store, "a sum library", template="library")
    assert pipeline.draft_plan(store, build, made) is pipeline.Stage.AWAIT_PLAN


# ------------------------------------------------------------------ applying
def journal(tmp_path):
    return UndoJournal(tmp_path / "undo", trash=lambda p: Path(p).unlink())


def test_applying_a_new_build_creates_its_files(store, tmp_path):
    built, _ = finish(store)
    target = tmp_path / "project"
    target.mkdir()
    plan = actions.apply_build.plan(build=built, folder=str(target))
    made = {c.target.name for c in plan.changes}
    assert {"calc.py", "README.md", "WALKTHROUGH.md"} <= made
    assert "requirements.json" not in made
    result = actions.apply_build.apply(plan, journal=journal(tmp_path), trace_id="t1")
    assert not result["skipped"]
    assert (target / "calc.py").read_text("utf-8") == CODE
    assert store.build(built)["stage"] == "APPLIED"


def test_applying_can_be_undone(store, tmp_path):
    built, _ = finish(store)
    target = tmp_path / "project"
    target.mkdir()
    opened = journal(tmp_path)
    actions.apply_build.apply(actions.apply_build.plan(build=built, folder=str(target)),
                              journal=opened, trace_id="t1")  # fmt: skip
    assert (target / "calc.py").exists()
    opened.undo("t1")
    assert not (target / "calc.py").exists()


def test_a_file_already_there_is_a_conflict_and_nothing_is_written(store, tmp_path):
    built, _ = finish(store)
    target = tmp_path / "project"
    target.mkdir()
    (target / "calc.py").write_text("mine = 1\n", encoding="utf-8")
    with pytest.raises(PlanError, match="conflict"):
        actions.apply_build.plan(build=built, folder=str(target))
    assert (target / "calc.py").read_text("utf-8") == "mine = 1\n"


def repo_of(tmp_path):
    from vesper.core import reposcan

    source = tmp_path / "source"
    source.mkdir()
    (source / "calc.py").write_text("old = 1\n", encoding="utf-8")
    identity = (["config", "user.email", "t@e.st"], ["config", "user.name", "t"])
    for command in (["init", "-q"], *identity, ["add", "calc.py"], ["commit", "-qm", "x"]):
        reposcan.git(source, *command)
    return source


def test_a_file_the_owner_changed_since_is_a_conflict(store, tmp_path):
    source = repo_of(tmp_path)
    built, _ = finish(store, folder=source)
    (source / "calc.py").write_text("changed since = 1\n", encoding="utf-8")
    with pytest.raises(PlanError, match="conflict"):
        actions.apply_build.plan(build=built, folder=str(source))


def test_applying_to_its_source_edits_the_file(store, tmp_path):
    source = repo_of(tmp_path)
    built, _ = finish(store, folder=source)
    plan = actions.apply_build.plan(build=built, folder=str(source))
    edits = [c for c in plan.changes if c.target.name == "calc.py"]
    assert edits[0].operation == "edit"
    actions.apply_build.apply(plan, journal=journal(tmp_path), trace_id="t1")
    assert (source / "calc.py").read_text("utf-8") == CODE


def test_vesper_itself_is_never_applied_to(store):
    from vesper.core.paths import home

    built, _ = finish(store)
    with pytest.raises(PlanError):
        actions.apply_build.plan(build=built, folder=str(home()))


def test_a_build_that_has_not_passed_cannot_be_applied(store, tmp_path):
    build = pipeline.new_build(store, "goal text here")
    with pytest.raises(PlanError):
        actions.apply_build.plan(build=build, folder=str(tmp_path))


def test_a_stub_no_unit_wrote_is_never_delivered(store, tmp_path):
    built, plant = finish(store)
    (plant / "leftover.py").write_text(pipeline.plans.STUB, encoding="utf-8")
    target = tmp_path / "project"
    target.mkdir()
    plan = actions.apply_build.plan(build=built, folder=str(target))
    assert "leftover.py" not in {c.target.name for c in plan.changes}


def test_a_folder_is_never_guessed(store):
    built, _ = finish(store)
    with pytest.raises(PlanError):
        actions.apply_build.plan(build=built, folder="project")


@pytest.mark.parametrize(
    "words",
    ["apply build 3 to D:\\projects\\foo", "please apply build 3 to D:\\projects\\foo"],
)
def test_apply_words(words):
    found = buildwords.parse(words)
    assert found == ("build.apply", {"build": 3, "folder": "D:\\projects\\foo", "asked": "apply"})


# ------------------------------------------------------------------ proposals
def test_a_proposal_waits_in_the_inbox_and_starts_nothing(store, tmp_path):
    made = tools.propose(folder=str(tmp_path), asked="propose")
    assert made["proposal"] == 1
    assert store.builds() == []
    rows = store.proposals()
    assert len(rows) == 1
    assert str(tmp_path) in rows[0]["goal"]
    assert "proposal" in tools.status()["said"]


def test_proposals_are_limited(store, tmp_path):
    for _ in range(store.MAX_PROPOSALS + 3):
        tools.propose(folder=str(tmp_path), asked="propose")
    assert len(store.proposals()) == store.MAX_PROPOSALS


def test_the_trigger_is_off_and_only_notifies():
    from vesper.triggers import spec

    path = Path(spec.__file__).parent / "specs" / "build_tests_failing.yaml"
    loaded = spec.parse(path.read_text("utf-8")) if hasattr(spec, "parse") else None
    text = path.read_text("utf-8")
    assert "enabled: false" in text
    assert "autonomy: NOTIFY_ONLY" in text
    assert "build.propose" in text
    assert loaded is None or loaded.enabled is False
