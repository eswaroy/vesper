"""Information-flow labels for composite and planned work (top-tier D1).

What a step reads from outside the request (a page, mail, a document, an MCP answer) is labelled
in the workspace, the label follows whatever is made from it, and a labelled value never reaches
a step that sends, keeps or changes something without the gate naming it and asking.
"""

from types import SimpleNamespace

import pytest

from test_composite import (
    COUNT,
    EXTRACT,
    FILE_PATH,
    pipeline,
    runner_for,
    step,
    tool_spec,
)
from vesper.core import flow
from vesper.core.composite import CompositeStatus
from vesper.core.enums import Sensitivity, SideEffectLevel
from vesper.core.workspace import ArtifactType, Workspace
from vesper.safety import confirm


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "input" / "notes.txt"
    path.parent.mkdir()
    path.write_text("one two three four", encoding="utf-8")
    return path


KEEP = tool_spec(
    "demo.keep",
    "facts",
    {"query": {"type": "integer"}},
    {"answer": {"type": "string"}},
    side_effects="FILESYSTEM_READ",
    undo_note="It is kept in vesper's own notes; vesper notes delete removes it.",
)
CHAIN = [
    step("extract", "demo.extract", "text_file", source_path="$source_path"),
    step("count", "demo.count", "words", text_path="$text_file"),
    step("keep", "demo.keep", "answer", query="$words"),
]


def keep_pipeline(steps=CHAIN, *, composite_id="planned.p0d1flow", **inputs):
    """A model's plan by default (the id the planner gives one): its flows are asked about."""
    properties = {"source_path": FILE_PATH} | inputs
    return pipeline(
        id=composite_id,
        steps=steps,
        input_schema={
            "type": "object",
            "required": ["source_path", *inputs],
            "properties": properties,
        },  # fmt: skip
        output_schema={"type": "object", "properties": {"answer": {"type": "string"}}},
    )


# ------------------------------------------------------------------ the rules
def spec(**fields):
    base = {"capability_class": "TOOL", "requires_network": False, "reads_images": False,
            "undo_note": None, "input_schema": {"properties": {}}}  # fmt: skip
    return SimpleNamespace(**(base | fields))


@pytest.mark.parametrize(("fields", "outside"), [
    ({"requires_network": True}, True),
    ({"input_schema": {"properties": {"source_path": {"format": "file-path"}}}}, True),
    ({"input_schema": {"properties": {"folder": {"format": "dir-path"}}}}, True),
    ({"input_schema": {"properties": {"url": {"format": "url"}}}}, True),
    ({"input_schema": {"properties": {"paper": {"format": "pdf"}}}}, True),
    ({"reads_images": True}, True),
    ({"input_schema": {"properties": {"text": {"type": "string"}}}}, False),
    ({"capability_class": "MODEL"}, False),
    ({"capability_class": "MODEL", "requires_network": True}, False),  # asks a model, reads none
    ({"capability_class": "MODEL",
      "input_schema": {"properties": {"image": {"format": "file-path"}}}}, True),
    # An ACTION's own result is what it did, not content it read, unless it asked a server.
    ({"capability_class": "ACTION",
      "input_schema": {"properties": {"folder": {"format": "dir-path"}}}}, False),
    ({"capability_class": "ACTION", "requires_network": True}, True),
])  # fmt: skip
def test_what_reads_outside_the_request_is_decided_by_rule(fields, outside):
    assert flow.reads_outside(spec(**fields)) is outside


@pytest.mark.parametrize(("fields", "acts"), [
    ({"capability_class": "ACTION"}, True),
    ({"requires_network": True}, True),
    ({"undo_note": "Kept in vesper's notes."}, True),
    ({}, False),
    ({"capability_class": "MODEL"}, False),
    ({"capability_class": "MODEL", "requires_network": True}, False),
])  # fmt: skip
def test_what_acts_is_decided_by_rule(fields, acts):
    assert bool(flow.acts(spec(**fields))) is acts


# ------------------------------------------------------------------ the workspace keeps the label
def test_the_label_survives_a_checkpoint(tmp_path):
    workspace = Workspace("t", tmp_path / "t")
    workspace.bind("page", "words", artifact_type=ArtifactType.TEXT, produced_by="web.fetch_clean",
                   step_id="s1", sensitivity=Sensitivity.NORMAL,
                   outside=("web.fetch_clean",))  # fmt: skip
    workspace.bind("asked", "q", artifact_type=ArtifactType.TEXT, produced_by="input",
                   step_id=None, sensitivity=Sensitivity.NORMAL)  # fmt: skip
    workspace.checkpoint()
    loaded = Workspace.load(tmp_path / "t")
    assert loaded.artifacts["page"].outside == ("web.fetch_clean",)
    assert loaded.artifacts["asked"].outside == ()


def test_a_step_result_from_before_the_labels_is_taken_as_outside(tmp_path):
    import json

    workspace = Workspace("t", tmp_path / "t")
    workspace.bind("old", "x", artifact_type=ArtifactType.TEXT, produced_by="demo.extract",
                   step_id="s1", sensitivity=Sensitivity.NORMAL)  # fmt: skip
    path = workspace.checkpoint()
    document = json.loads(path.read_text(encoding="utf-8"))
    for record in document["artifacts"]:
        record.pop("outside", None)
    path.write_text(json.dumps(document), encoding="utf-8")
    assert Workspace.load(tmp_path / "t").artifacts["old"].outside == (flow.UNKNOWN,)


# ------------------------------------------------------------------ the gate names it
def test_the_gate_names_an_outside_value_and_asks():
    assessment = SimpleNamespace(level=SideEffectLevel.FILESYSTEM_READ, signals=(), raised=False,
                                 predicted=SideEffectLevel.FILESYSTEM_READ)  # fmt: skip
    gate = confirm.decide(KEEP, assessment, {"query": 4},
                          untrusted={"query": ("demo.extract", "demo.count")})  # fmt: skip
    assert gate.required and not gate.always  # a question, as a model's reading is (W02)
    assert any("query" in r and "demo.extract" in r for r in gate.reasons)
    assert gate.as_trace_detail("yes")["untrusted"] == {"query": ["demo.extract", "demo.count"]}
    plain = confirm.decide(KEEP, assessment, {"query": 4})
    assert not plain.required and "untrusted" not in plain.as_trace_detail("yes")


# ------------------------------------------------------------------ the runner
def test_outside_content_reaching_a_step_that_keeps_is_asked_about_and_named(tmp_path, source):
    asked = []

    def confirm_step(step_spec, params, plan, *, untrusted=None):
        asked.append((step_spec.id, plan, dict(untrusted or {})))
        return True

    run = runner_for(tmp_path, KEEP).run(keep_pipeline(), {"source_path": str(source)},
                                         task_id="t1", confirm_step=confirm_step)  # fmt: skip
    assert run.status is CompositeStatus.SUCCEEDED, run.reason
    assert asked == [("demo.keep", None, {"query": ("demo.count", "demo.extract")})]


def test_declined_the_keeping_step_never_runs(tmp_path, source):
    run = runner_for(tmp_path, KEEP).run(
        keep_pipeline(), {"source_path": str(source)}, task_id="t2",
        confirm_step=lambda *a, **k: False,
    )  # fmt: skip
    assert run.status is CompositeStatus.DECLINED
    assert [r.step_id for r in run.steps] == ["extract", "count"]


def test_with_nobody_to_ask_the_step_is_refused_and_nothing_is_kept(tmp_path, source):
    run = runner_for(tmp_path, KEEP).run(keep_pipeline(), {"source_path": str(source)},
                                         task_id="t3")  # fmt: skip
    assert run.status is CompositeStatus.REFUSED
    assert "demo.extract" in run.reason and "keep" in run.reason
    assert [r.step_id for r in run.steps] == ["extract", "count"]


def test_the_requests_own_values_are_not_asked_about(tmp_path, source):
    asked = []
    steps = [step("extract", "demo.extract", "text_file", source_path="$source_path"),
             step("keep", "demo.keep", "answer", query="$n")]  # fmt: skip
    run = runner_for(tmp_path, KEEP).run(
        keep_pipeline(steps, n={"type": "integer"}), {"source_path": str(source), "n": 3},
        task_id="t4", confirm_step=lambda *a, **k: asked.append(a) or True,
    )  # fmt: skip
    assert run.status is CompositeStatus.SUCCEEDED, run.reason
    assert asked == []


def test_a_step_that_only_reads_runs_without_asking(tmp_path, source):
    run = runner_for(tmp_path).run(pipeline(), {"source_path": str(source)}, task_id="t5")
    assert run.status is CompositeStatus.SUCCEEDED, run.reason


def test_the_labels_are_kept_in_the_runs_workspace(tmp_path, source):
    runner = runner_for(tmp_path, KEEP)
    runner.run(keep_pipeline(), {"source_path": str(source)}, task_id="t6",
               confirm_step=lambda *a, **k: True)  # fmt: skip
    saved = Workspace.load(tmp_path / "tasks" / "t6")
    assert saved.artifacts["source_path"].outside == ()
    assert saved.artifacts["text_file"].outside == ("demo.extract",)
    assert saved.artifacts["words"].outside == ("demo.count", "demo.extract")
    assert saved.artifacts["answer"].outside == ("demo.count", "demo.extract")


def test_a_reviewed_composites_flows_are_recorded_not_asked(tmp_path, source):
    """A person reviewed the wiring (learn.add_paper keeps the paper it fetched): nothing
    asks mid-chain, and the flow is kept in the workspace's record."""
    asked = []
    run = runner_for(tmp_path, KEEP).run(
        keep_pipeline(composite_id="demo.reviewed"), {"source_path": str(source)}, task_id="t7",
        confirm_step=lambda *a, **k: asked.append(a) or True,
    )  # fmt: skip
    assert run.status is CompositeStatus.SUCCEEDED, run.reason
    assert asked == []
    saved = Workspace.load(tmp_path / "tasks" / "t7")
    assert saved.metadata["untrusted_steps"] == {"keep": {"query": ["demo.count", "demo.extract"]}}


def test_every_tool_returning_a_record_id_is_classified():
    """A TOOL that returns a record's id either keeps something (an undo_note, or flow.KEEPS)
    or only reads (flow.READS): a new one must be placed before it can slip past the flow rule."""
    from vesper.capabilities.registry import Registry

    unplaced = []
    for found in Registry.load().specs:
        outputs = found.output_schema.get("properties", {})
        if str(found.capability_class) != "TOOL" or found.requires_network:
            continue
        if not any(name.endswith(("_id", "_ids")) for name in outputs):
            continue
        if found.undo_note or found.id in flow.KEEPS or found.id in flow.READS:
            continue
        unplaced.append(found.id)
    assert unplaced == []
    assert not (flow.KEEPS & flow.READS)


def test_a_plans_question_names_the_steps_that_will_ask_again():
    """Known from the plan's wiring before anything runs: the person sees, up front, which step
    will ask about what an earlier step read."""
    from vesper.capabilities.registry import Registry

    registry = Registry([EXTRACT, COUNT, KEEP])
    assert flow.asked_later(keep_pipeline(), registry) == ("demo.keep",)
    assert flow.asked_later(keep_pipeline(composite_id="demo.reviewed"), registry) == ()
    trusted = [step("extract", "demo.extract", "text_file", source_path="$source_path"),
               step("keep", "demo.keep", "answer", query="$n")]  # fmt: skip
    assert flow.asked_later(keep_pipeline(trusted, n={"type": "integer"}), registry) == ()


# ------------------------------------------------------------------ a step that asks itself (D2)
ASKED = tool_spec(
    "demo.asked",
    "facts",
    {"query": {"type": "integer"}},
    {"answer": {"type": "string"}},
    side_effects="FILESYSTEM_READ",
    confirmation="CONFIRM",
)
ASKED_CHAIN = [
    step("extract", "demo.extract", "text_file", source_path="$source_path"),
    step("count", "demo.count", "words", text_path="$text_file"),
    step("asked", "demo.asked", "answer", query="$words"),
]


def test_a_step_that_asks_before_it_runs_is_asked_mid_chain_in_a_reviewed_composite(
    tmp_path, source
):
    """code.run_analysis (D2) is CONFIRM: what it runs exists only once the step before has
    written it, so the gate asks there, with what it will run, even in a reviewed composite."""
    asked = []

    def confirm_step(step_spec, params, plan, **kwargs):
        asked.append((step_spec.id, dict(params), plan))
        return True

    run = runner_for(tmp_path, ASKED).run(
        keep_pipeline(ASKED_CHAIN, composite_id="demo.reviewed"), {"source_path": str(source)},
        task_id="a1", confirm_step=confirm_step,
    )  # fmt: skip
    assert run.status is CompositeStatus.SUCCEEDED, run.reason
    assert asked == [("demo.asked", {"query": 4}, None)]


def test_declined_the_asking_step_never_runs(tmp_path, source):
    run = runner_for(tmp_path, ASKED).run(
        keep_pipeline(ASKED_CHAIN, composite_id="demo.reviewed"), {"source_path": str(source)},
        task_id="a2", confirm_step=lambda *a, **k: False,
    )  # fmt: skip
    assert run.status is CompositeStatus.DECLINED
    assert [r.step_id for r in run.steps] == ["extract", "count"]
    assert "demo.asked" in run.reason


def test_with_nobody_to_ask_the_asking_step_is_refused(tmp_path, source):
    run = runner_for(tmp_path, ASKED).run(
        keep_pipeline(ASKED_CHAIN, composite_id="demo.reviewed"), {"source_path": str(source)},
        task_id="a3",
    )  # fmt: skip
    assert run.status is CompositeStatus.REFUSED
    assert [r.step_id for r in run.steps] == ["extract", "count"]
    assert "asks before it runs" in run.reason
