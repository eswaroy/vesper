"""An interrupted dynamic plan uses W03's checkpoints without repeating verified work."""

import json

import pytest

from test_composite import COUNT, EXTRACT, runner_for
from vesper.capabilities.registry import Registry
from vesper.core.planner import build
from vesper.eval.trial_runner import Interrupted


def test_a_planned_task_resumes_after_interruption_without_repeating_the_first_step(
    tmp_path, monkeypatch
):
    source = tmp_path / "input.txt"
    source.write_text("one two three", encoding="utf-8")
    registry = Registry([EXTRACT, COUNT])
    plan = build(
        json.dumps(
            {
                "steps": [
                    {
                        "id": "s1",
                        "capability": "demo.extract",
                        "params": {"source_path": "$path_1"},
                    },
                    {
                        "id": "s2",
                        "capability": "demo.count",
                        "params": {"text_path": "$s1.artifact"},
                    },
                ]
            }
        ),
        text="extract input.txt and then count its words",
        offered=(EXTRACT, COUNT),
        paths=(source,),
        registry=registry,
    )
    runner = runner_for(tmp_path)
    real = runner.executor.execute

    def stopping(self, spec, params, **kwargs):
        if spec.id == "demo.count":
            raise Interrupted("process stopped before second step")
        return real(spec, params, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(type(runner.executor), "execute", stopping)
        with pytest.raises(Interrupted):
            runner.run(plan.spec, plan.params, task_id="planned-recovery", request_text="original")
    resumed = runner.run(
        plan.spec, plan.params, task_id="planned-recovery", request_text="original"
    )
    assert resumed.succeeded
    assert [(s.step_id, s.reused) for s in resumed.steps] == [("s1", True), ("s2", False)]
    assert resumed.result == {"s2_words": 3}
