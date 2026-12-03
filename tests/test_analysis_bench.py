"""The safe code interpreter's fixture tasks are scored by rule (top-tier D2)."""

import pytest

from vesper.eval import analysis_bench as bench


def test_the_slice_holds_answers_for_every_task_and_its_files():
    slice_ = bench.load_slice()
    assert len(slice_["tasks"]) == 15
    for task in slice_["tasks"]:
        assert task["file"] in slice_["files"]
        assert sum(k in task for k in ("number", "label", "chart")) == 1, task["id"]


@pytest.mark.parametrize(("task", "output", "ok"), [
    ({"number": 1815}, "Total units sold: 1,815\n", True),
    ({"number": 1815}, "Total units sold: 1816\n", False),
    ({"number": 19.2365}, "Average price: 19.24\n", True),
    ({"number": 0.0515, "tolerance": 0.01}, "correlation 0.05\n", True),
    ({"number": 0.0515, "tolerance": 0.01}, "correlation 0.2\n", False),
    ({"label": "South", "choices": ["North", "South"]}, "North 400\nSouth 500\nTop: South\n", True),
    ({"label": "South", "choices": ["North", "South"]}, "South 500\nNorth 400\n", False),
    ({"label": "South", "choices": ["North", "South"]}, "The region: South\n(units)\n", True),
    ({"label": "5", "choices": [str(m) for m in range(1, 13)]}, "Best month: 5\n", True),
    ({"label": "5", "choices": [str(m) for m in range(1, 13)]}, "Best month: 5.0 or 12\n", False),
])  # fmt: skip
def test_answers_are_scored_by_rule(task, output, ok):
    assert bench.passed(task, {"output": output, "error": "", "files": []}) is ok


def test_a_chart_needs_a_png_and_a_failed_run_never_passes():
    assert bench.passed({"chart": True}, {"output": "", "error": "", "files": ["a/units.png"]})
    assert not bench.passed({"chart": True}, {"output": "", "error": "", "files": []})
    assert not bench.passed({"number": 1}, {"output": "1", "error": "KeyError: 'x'", "files": []})
    assert not bench.passed({"number": 1}, None)


def test_the_run_paces_writes_the_files_and_keeps_going_after_a_failure():
    slice_ = {"files": {"a.csv": "x\n1\n"},
              "tasks": [{"id": "t1", "file": "a.csv", "asked": "q", "number": 1},
                        {"id": "t2", "file": "a.csv", "asked": "q", "number": 2}]}  # fmt: skip
    slept, seen = [], []

    def analyse(asked, path):
        seen.append(path.read_text(encoding="utf-8"))
        if len(seen) == 2:
            raise RuntimeError("boom")
        return {"output": "1\n", "error": "", "files": []}

    rows = bench.run(slice_, analyse, sleep=slept.append)
    assert seen == ["x\n1\n", "x\n1\n"] and slept == [bench.PACE_S]
    assert [(r["id"], r["passed"], r["why"]) for r in rows] == [
        ("t1", True, ""), ("t2", False, "RuntimeError")]  # fmt: skip
    assert "complete 1/2 (50%)" in bench.format_rows(rows, "h")
