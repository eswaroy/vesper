"""P10: the rules that judge a plan, a design and the protocol agents are held to."""

import pytest

from vesper.jobs.build import acp, plans

PLAN = {
    "objectives": [{"id": "O1", "text": "dates parse"}],
    "requirements": [
        {"id": "R1", "text": "parses iso", "objective": "O1", "tests": ["test_iso"]},
        {"id": "R2", "text": "reads well", "objective": "O1", "manual": True},
    ],
    "non_goals": ["time zones"],
    "risks": [],
    "assumptions": [],
    "questions": [],
}
DESIGN = {
    "summary": "one module",
    "decisions": ["stdlib only"],
    "interfaces": ["parse(text) -> date"],
    "test_strategy": "unit tests",
    "units": [{"id": "U1", "title": "parser", "paths": ["dates.py"], "requirements": ["R1"]}],
}
TESTS = {"hidden": "def test_iso():\n    assert 1 == 2\n", "visible": ""}


def edited(base, **changes):
    return {**base, **changes}


def test_a_sound_plan_has_no_problems():
    assert plans.plan_problems(PLAN) == []


def test_an_objective_without_a_requirement_is_a_problem():
    plan = edited(PLAN, objectives=[*PLAN["objectives"], {"id": "O2", "text": "x"}])
    assert any("O2" in p for p in plans.plan_problems(plan))


def test_a_requirement_without_a_check_is_a_problem():
    row = {"id": "R3", "text": "x", "objective": "O1"}
    plan = edited(PLAN, requirements=[*PLAN["requirements"], row])
    assert any("R3" in p for p in plans.plan_problems(plan))


@pytest.mark.parametrize("word", ["TODO", "TBD", "lorem ipsum", "to be decided"])
def test_a_placeholder_is_a_problem(word):
    plan = edited(PLAN, risks=[f"{word} later"])
    assert any("placeholder" in p for p in plans.plan_problems(plan))


def test_a_sound_design_has_no_problems():
    assert plans.design_problems(DESIGN, PLAN, TESTS) == []


def test_a_cycle_is_a_problem():
    units = [
        {"id": "A", "paths": ["a.py"], "requirements": ["R1"], "depends": ["B"]},
        {"id": "B", "paths": ["b.py"], "requirements": [], "depends": ["A"]},
    ]
    assert any(
        "cycle" in p for p in plans.design_problems(edited(DESIGN, units=units), PLAN, TESTS)
    )


def test_an_unassigned_requirement_is_a_problem():
    units = [{"id": "U1", "paths": ["a.py"], "requirements": []}]
    found = plans.design_problems(edited(DESIGN, units=units), PLAN, TESTS)
    assert any("R1" in p for p in found)


def test_a_named_test_that_was_not_written_is_a_problem():
    found = plans.design_problems(DESIGN, PLAN, {"hidden": "def test_other():\n    pass\n"})
    assert any("test_iso" in p for p in found)


@pytest.mark.parametrize("path", ["../x.py", "/etc/x", "a b.py"])
def test_an_unsafe_path_is_a_problem(path):
    units = [{"id": "U1", "paths": [path], "requirements": ["R1"]}]
    assert any(
        "unsafe" in p for p in plans.design_problems(edited(DESIGN, units=units), PLAN, TESTS)
    )


@pytest.mark.parametrize("path", ["conftest.py", "tests/conftest.py", "pytest.ini"])
def test_a_unit_may_not_own_a_file_that_controls_the_tests(path):
    units = [{"id": "U1", "paths": [path], "requirements": ["R1"]}]
    assert any("test" in p for p in plans.design_problems(edited(DESIGN, units=units), PLAN, TESTS))


def test_order_puts_dependencies_first():
    units = [{"id": "B", "depends": ["A"]}, {"id": "A"}]
    assert [u["id"] for u in plans.order(units)] == ["A", "B"]


def test_the_owner_is_shown_what_the_tests_assert():
    code = "def test_iso():\n    value = parse('x')\n    assert value == 3\n"
    assert plans.what_tests_assert(code) == ["test_iso: value == 3"]


def test_the_skeleton_stubs_each_planned_module():
    files = plans.skeleton(DESIGN | {"units": [{"id": "U", "paths": ["pkg/a.py", "b/*"]}]})
    assert set(files) == {"pkg/a.py", "pkg/__init__.py"}
    namespace = {}
    exec(files["pkg/a.py"], namespace)  # noqa: S102 - the file this module writes, in this test
    assert namespace["__getattr__"]("anything")() is None


def test_a_plan_renders_with_its_budget():
    text = plans.render_plan("goal", PLAN, {"attempts": 20, "wall_s": 7200, "money_usd": 10})
    assert "R1" in text
    assert "20 agent runs, 2 hours" in text


def permission(kind, *paths):
    return {
        "toolCall": {"kind": kind, "locations": [{"path": p} for p in paths]},
        "options": [
            {"optionId": "yes", "kind": "allow_once"},
            {"optionId": "always", "kind": "allow_always"},
            {"optionId": "no", "kind": "reject_once"},
        ],
    }


def chosen(answer):
    return answer["outcome"].get("optionId")


def test_acp_allows_an_edit_inside_the_unit_once():
    answer = acp.permission_answer(permission("edit", "C:/w/a.py"), "C:/w", ["a.py"])
    assert chosen(answer) == "yes"


@pytest.mark.parametrize(
    "request_",
    [
        permission("edit", "C:/w/b.py"),
        permission("edit", "C:/other/a.py"),
        permission("edit", "C:/w/../a.py"),
        permission("edit", "C:/w/a.py", "C:/w/b.py"),
        permission("edit"),
        permission("execute", "C:/w/a.py"),
        permission("read", "C:/w/a.py"),
    ],
)
def test_acp_rejects_everything_else(request_):
    assert chosen(acp.permission_answer(request_, "C:/w", ["a.py"])) == "no"


def test_acp_never_answers_always():
    for kind in ("edit", "execute"):
        assert (
            chosen(acp.permission_answer(permission(kind, "C:/w/a.py"), "C:/w", ["*"])) != "always"
        )


class Script:
    def __init__(self, *incoming):
        self.incoming, self.sent = list(incoming), []

    def send(self, message):
        self.sent.append(message)

    def receive(self):
        return self.incoming.pop(0) if self.incoming else None


def test_a_prompt_runs_to_its_end_with_permissions_answered_by_rule():
    transport = Script(
        {"id": 1, "result": {"protocolVersion": 1}},
        {"id": 2, "result": {"sessionId": "s"}},
        {"id": 77, "method": "session/request_permission",
         "params": permission("edit", "C:/w/a.py")},
        {"id": 78, "method": "session/request_permission",
         "params": permission("execute", "C:/w/a.py")},
        {"id": 79, "method": "fs/read_text_file", "params": {"path": "C:/secret"}},
        {"id": 3, "result": {"stopReason": "end_turn"}},
    )  # fmt: skip
    session = acp.run_prompt(transport, "C:/w", ["a.py"], "do it")
    assert (session.allowed_edits, session.refused, session.stop_reason) == (1, 2, "end_turn")
    answers = {m["id"]: m for m in transport.sent if "id" in m and "method" not in m}
    assert answers[79]["error"]["code"] == -32601
    assert transport.sent[0]["params"]["clientCapabilities"]["terminal"] is False


def test_an_agent_that_refuses_to_start_is_an_error():
    transport = Script({"id": 1, "error": {"code": 1, "message": "no"}})
    with pytest.raises(acp.AcpError):
        acp.run_prompt(transport, "C:/w", ["a.py"], "x")
