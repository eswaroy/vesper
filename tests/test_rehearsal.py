"""D4: a model's plan rehearsed before the gate asks about it.

Every step whose inputs are already known is checked as it would be when it runs (its
parameters, its preconditions, an ACTION's read-only plan), so the question shows what would
really change and a plan that cannot run is refused before anyone is asked. A step fed by an
earlier step's output is checked for what does not depend on it. Nothing runs, nothing is
started, and the trace keeps states and codes, never a path or a word.
"""

import json
from dataclasses import dataclass, field, replace
from types import SimpleNamespace

import pytest

from capability_fixtures import tool
from test_composite import COUNT, EXTRACT, FILE_PATH
from vesper.capabilities.registry import Registry
from vesper.capabilities.spec import CapabilitySpec, Step
from vesper.core.executor import ActionPlan, ExecutionStatus


def spec_from(data, **changes):
    return replace(CapabilitySpec.from_mapping(data, source="test.yaml"), **changes)


def needs(capability_id, *, preconditions=(), secrets=(), network=False, inputs=None):
    inputs = inputs or {"source_path": FILE_PATH}
    data = tool(
        id=capability_id,
        input_schema={"type": "object", "required": list(inputs), "properties": inputs},
        output_schema={"type": "object", "properties": {"artifact": {"type": "file"}}},
        preconditions=list(preconditions), requires_secrets=list(secrets),
        requires_network=network,
    )  # fmt: skip
    if network:
        data["egress"] = "vesper.capabilities.tools.lookup:arxiv_egress"
    return spec_from(data)


MOVE = spec_from(tool(
    id="demo.move", **{"class": "ACTION"}, side_effects="FILESYSTEM_WRITE", confirmation="CONFIRM",
    input_schema={"type": "object", "required": ["source_path"],
                  "properties": {"source_path": FILE_PATH}},
    output_schema={"type": "object", "properties": {"moved": {"type": "integer"}}},
    preconditions=[], verifier=["output_matches_schema"],
    handler={"type": "python", "entrypoint": "vesper.capabilities.actions.files:organise",
             "sandbox": False},
))  # fmt: skip


@dataclass
class Change:
    text: str
    operation: str = "move"

    def describe(self):
        return self.text


@dataclass
class FakeExecutor:
    offline: bool = False
    secrets_present: set = field(default_factory=set)
    runs_root: object = None
    answer: object = None
    planned: list = field(default_factory=list)

    def plan_action(self, spec, params, **kwargs):
        self.planned.append((spec.id, dict(params)))
        if self.answer is not None:
            return self.answer
        plan = SimpleNamespace(changes=(Change(f"move {params['source_path']} to Archive"),))
        return ActionPlan(ExecutionStatus.SUCCEEDED, "planned", plan, dict(params))


def plan_of(*steps):
    return SimpleNamespace(steps=[Step(*step) for step in steps])


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "input.txt"
    path.write_text("one two three", encoding="utf-8")
    return path


def rehearse(plan, params, specs, executor=None):
    from vesper.core.rehearsal import rehearse as run

    return run(plan, params, Registry(list(specs)), executor or FakeExecutor())


def test_a_step_with_known_inputs_is_checked_and_one_fed_by_an_earlier_step_waits(source):
    plan = plan_of(("s1", "demo.extract", {"source_path": "$path_1"}, ("s1_artifact",)),
                   ("s2", "demo.count", {"text_path": "$s1_artifact"}, ("s2_words",)))  # fmt: skip
    found = rehearse(plan, {"path_1": str(source)}, [EXTRACT, COUNT])
    assert [(s.step, s.state) for s in found.steps] == [("s1", "ready"), ("s2", "after")]
    assert found.steps[1].waits_on == ("s1",)
    assert found.refused is None


def test_a_missing_input_file_refuses_the_plan_before_anyone_is_asked(source, tmp_path):
    plan = plan_of(("s1", "demo.extract", {"source_path": "$path_1"}, ("s1_artifact",)),
                   ("s2", "demo.count", {"text_path": "$s1_artifact"}, ("s2_words",)))  # fmt: skip
    gone = tmp_path / "gone.txt"
    found = rehearse(plan, {"path_1": str(gone)}, [EXTRACT, COUNT])
    assert found.refused is not None and found.refused.step == "s1"
    assert found.refused.code == "parameters"
    assert "gone.txt" in found.said() and "demo.extract" in found.said()


@pytest.mark.parametrize(
    ("kind", "made", "executor", "code"),
    [
        ("program", {"preconditions": [{"binary_available": "no-such-program-xyz"}]},
         FakeExecutor(), "program"),
        ("secret", {"secrets": ["github_token"]}, FakeExecutor(secrets_present=set()), "secret"),
        ("offline", {"network": True}, FakeExecutor(offline=True), "offline"),
    ],
)  # fmt: skip
def test_what_this_machine_lacks_refuses_the_plan(source, kind, made, executor, code):
    step = needs("demo.needs", **made)
    plan = plan_of(("s1", "demo.extract", {"source_path": "$path_1"}, ("s1_artifact",)),
                   ("s2", "demo.needs", {"source_path": "$path_1"}, ("s2_artifact",)))  # fmt: skip
    found = rehearse(plan, {"path_1": str(source)}, [EXTRACT, step], executor)
    assert found.refused is not None and found.refused.step == "s2"
    assert found.refused.code == code
    assert found.steps[0].state == "ready"


def test_a_step_fed_by_an_earlier_output_is_still_checked_for_what_does_not_depend_on_it(source):
    step = needs("demo.needs", secrets=["github_token"],
                 preconditions=[{"file_exists": "{source_path}"}])  # fmt: skip
    plan = plan_of(
        ("s1", "demo.extract", {"source_path": "$path_1"}, ("s1_artifact",)),
        ("s2", "demo.needs", {"source_path": "$s1_artifact"}, ("s2_artifact",)),
    )
    missing_secret = rehearse(plan, {"path_1": str(source)}, [EXTRACT, step])
    assert missing_secret.refused is not None and missing_secret.refused.code == "secret"
    present = rehearse(plan, {"path_1": str(source)}, [EXTRACT, step],
                       FakeExecutor(secrets_present={"github_token"}))  # fmt: skip
    assert present.refused is None  # the file its input names does not exist yet: never asked
    assert present.steps[1].state == "after"


def test_a_service_a_step_needs_is_never_started_by_a_rehearsal(source, monkeypatch):
    from vesper.core import executor as executor_module

    def started(name):
        raise AssertionError("a rehearsal started a service")

    monkeypatch.setattr(executor_module, "ensure_service", started)
    step = needs("demo.office", preconditions=[{"service_available": "office"}])
    plan = plan_of(("s1", "demo.extract", {"source_path": "$path_1"}, ("s1_artifact",)),
                   ("s2", "demo.office", {"source_path": "$path_1"}, ("s2_artifact",)))  # fmt: skip
    found = rehearse(plan, {"path_1": str(source)}, [EXTRACT, step])
    assert found.refused is None and found.steps[1].state == "ready"


def test_an_action_with_known_inputs_is_planned_read_only_and_its_changes_shown(source):
    executor = FakeExecutor()
    plan = plan_of(("s1", "demo.count", {"text_path": "$path_1"}, ("s1_words",)),
                   ("s2", "demo.move", {"source_path": "$path_1"}, ("s2_moved",)))  # fmt: skip
    found = rehearse(plan, {"path_1": str(source)}, [COUNT, MOVE], executor)
    assert executor.planned == [("demo.move", {"source_path": str(source)})]
    assert found.steps[1].state == "planned"
    assert found.shown() == (("demo.move", (f"move {source} to Archive",)),)
    detail = found.as_trace_detail()
    assert detail["steps"][1] == {"id": "s2", "capability": "demo.move", "state": "planned",
                                  "changes": 1}  # fmt: skip
    assert str(source) not in json.dumps(detail)


def test_an_action_whose_read_only_plan_refuses_refuses_the_plan(source):
    executor = FakeExecutor(answer=ActionPlan(
        ExecutionStatus.PRECONDITION_FAILED, "demo.move cannot run: the workbook is open in Excel",
        None, {}))  # fmt: skip
    plan = plan_of(("s1", "demo.count", {"text_path": "$path_1"}, ("s1_words",)),
                   ("s2", "demo.move", {"source_path": "$path_1"}, ("s2_moved",)))  # fmt: skip
    found = rehearse(plan, {"path_1": str(source)}, [COUNT, MOVE], executor)
    assert found.refused is not None and found.refused.code == "plan"
    assert "open in Excel" in found.said()
    assert "open in Excel" not in json.dumps(found.as_trace_detail())


def test_an_action_with_nothing_to_change_is_said_not_refused(source):
    nothing = ActionPlan(ExecutionStatus.SUCCEEDED, "planned", SimpleNamespace(changes=()), {})
    plan = plan_of(("s1", "demo.count", {"text_path": "$path_1"}, ("s1_words",)),
                   ("s2", "demo.move", {"source_path": "$path_1"}, ("s2_moved",)))  # fmt: skip
    found = rehearse(plan, {"path_1": str(source)}, [COUNT, MOVE], FakeExecutor(answer=nothing))
    assert found.refused is None and found.steps[1].state == "nothing"
    assert found.shown() == (("demo.move", ("nothing to change, as things are now",)),)


def test_an_action_fed_by_an_earlier_output_is_not_planned_until_it_runs(source):
    executor = FakeExecutor()
    plan = plan_of(("s1", "demo.extract", {"source_path": "$path_1"}, ("s1_artifact",)),
                   ("s2", "demo.move", {"source_path": "$s1_artifact"}, ("s2_moved",)))  # fmt: skip
    found = rehearse(plan, {"path_1": str(source)}, [EXTRACT, MOVE], executor)
    assert executor.planned == [] and found.steps[1].state == "after"
    assert found.shown() == ()


def test_only_the_first_refusal_is_said_and_nothing_after_it_is_planned(source, tmp_path):
    executor = FakeExecutor()
    plan = plan_of(("s1", "demo.extract", {"source_path": "$path_2"}, ("s1_artifact",)),
                   ("s2", "demo.move", {"source_path": "$path_1"}, ("s2_moved",)))  # fmt: skip
    found = rehearse(plan, {"path_1": str(source), "path_2": str(tmp_path / "gone.txt")},
                     [EXTRACT, MOVE], executor)  # fmt: skip
    assert found.refused.step == "s1" and executor.planned == []
    assert [s.state for s in found.steps] == ["refused"]


# ------------------------------------------------------------------ the gate's question
def test_the_gate_shows_what_a_rehearsed_step_would_change_and_that_it_asks_again(source):
    from vesper.safety.confirm import decide
    from vesper.safety.side_effects import assess

    words = "count the words in input.txt and then move it"
    lines = (f"move {source} to Archive",)
    gate = decide(MOVE, assess(words, MOVE.side_effects), {}, step_actions=("demo.move",),
                  rehearsed=(("demo.move", lines),))  # fmt: skip
    assert f"then demo.move would move {source} to Archive" in gate.writes
    assert any("asked again before it changes anything" in w for w in gate.writes)
    assert not any("its exact changes are shown" in w for w in gate.writes)
    plain = decide(MOVE, assess(words, MOVE.side_effects), {}, step_actions=("demo.move",))
    assert any("its exact changes are shown" in w for w in plain.writes)  # unrehearsed: as ever


# ------------------------------------------------------------------ on the request path
def _planned_request(tmp_path, source, monkeypatch, count):
    from fakes import GEMINI_HOST, GROQ_HOST, FakeEmbedder, Recorder, ok, vault_with_keys
    from test_composite import pipeline, runner_for
    from test_planner import GOOD, WORDS, plan
    from vesper.core.enums import ResolutionPath
    from vesper.core.model_registry import ladder
    from vesper.core.orchestrator import ModelAnswerer, run_request
    from vesper.core.resolver import Resolution, Resolver, Verdict
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.sensitivity import EgressGate
    from vesper.safety.undo import UndoJournal

    monkeypatch.setenv("VESPER_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(Resolver, "resolve", lambda self, text, vector, **kw: Resolution(
        Verdict.NO_CAPABILITY, ResolutionPath.NONE, "nothing scored enough"))  # fmt: skip
    registry = Registry([EXTRACT, count, pipeline()])
    recorder = Recorder({GEMINI_HOST: ok(plan(GOOD)), GROQ_HOST: ok("{}")})
    vault = vault_with_keys()
    asked = []
    with (
        TraceWriter(tmp_path / "t.sqlite") as writer,
        TraceStore(writer.db_path) as store,
        UndoJournal(tmp_path / "undo") as journal,
    ):
        outcome = run_request(
            WORDS, registry=registry, embedder=FakeEmbedder(),
            executor=runner_for(tmp_path).executor, writer=writer, store=store,
            gate=EgressGate(vault.redactor()), cwd=tmp_path, journal=journal,
            confirm=lambda gate: asked.append(gate) or True,
            answerer=ModelAnswerer(ladder(), vault, recorder.client(), lambda piece: None),
            understand=True,
        )  # fmt: skip
        writer.flush()
        row = store.get(outcome.trace_id)
    return outcome, row, asked


def test_a_plan_this_machine_cannot_run_is_refused_before_the_gate_asks(
    tmp_path, source, monkeypatch
):
    lacking = replace(COUNT, preconditions=({"binary_available": "no-such-program-xyz"},))
    outcome, row, asked = _planned_request(tmp_path, source, monkeypatch, lacking)
    assert asked == []  # never asked: it could not have run
    assert outcome.status == "failed"
    assert "the plan cannot run: step 2 (demo.count)" in row["error"]
    detail = row["decision_detail"]["rehearsal"]
    assert detail["refused"] == "s2" and detail["steps"][1]["code"] == "program"
    assert str(source) not in json.dumps(detail)
    assert "10_rehearsal" in row["latency_by_stage"]


def test_a_plan_that_can_run_is_rehearsed_then_asked_and_runs_as_before(
    tmp_path, source, monkeypatch
):
    outcome, row, asked = _planned_request(tmp_path, source, monkeypatch, COUNT)
    assert outcome.status == "executed" and len(asked) == 1
    states = [s["state"] for s in row["decision_detail"]["rehearsal"]["steps"]]
    assert states == ["ready", "after"]


def test_with_no_list_of_stored_secrets_a_secret_is_not_taken_as_missing(source):
    """As the registry offers it (``secrets_present=None`` is unknown, not none stored); every
    front door hands its executor the vault's names (``cli/session.py``)."""
    step = needs("demo.needs", secrets=["github_token"],
                 preconditions=[{"secret_available": "other_token"}])  # fmt: skip
    plan = plan_of(("s1", "demo.extract", {"source_path": "$path_1"}, ("s1_artifact",)),
                   ("s2", "demo.needs", {"source_path": "$path_1"}, ("s2_artifact",)))  # fmt: skip
    unknown = rehearse(plan, {"path_1": str(source)}, [EXTRACT, step],
                       FakeExecutor(secrets_present=None))  # fmt: skip
    assert unknown.refused is None
