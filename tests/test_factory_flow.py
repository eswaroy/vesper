"""The capability factory's flow (2026-10-18, feature 10 of the engineer features): proposing,
approving, rolling back, forgetting, and the factory in words.

The model is a recorded answer, the container a fake that answers as the runner would, the golden
set's delta and the final verification stand-ins, and "vesper's tree" a scratch folder: no test
writes into src/ or tests/, starts Docker, or reads the owner's stores.
"""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_factory import REQUESTS, FakeContainer, answer, passing
from vesper.factory import approve, generate, propose, store
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate


# ---------------------------------------------------------------------- stand-ins
class Traces:
    def __init__(self, rows):
        self.rows = {row["id"]: row for row in rows}

    def get(self, trace_id):
        return self.rows.get(trace_id)

    def vectors_for(self, ids):
        return {}


def rows(*texts, sensitivity="NORMAL"):
    return [{"id": f"t{n}", "raw_text": text, "sensitivity": sensitivity}
            for n, text in enumerate(texts)]  # fmt: skip


class Runtime:
    """A recorded model: each answer in turn, checked by the caller's own check."""

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def complete(self, messages, check, max_tokens=None):
        self.asked.append([dict(m) for m in messages])
        text = self.answers.pop(0)
        found = check(text)
        result = SimpleNamespace(
            value=found.value if found.passed else None, succeeded=found.passed,
            completion=SimpleNamespace(text=text) if found.passed else None,
            config=SimpleNamespace(name="gemini"), error=None if found.passed else found.reason,
            checks=(("gemini", "pass" if found.passed else found.reason),),
        )  # fmt: skip
        return SimpleNamespace(result=result, refused=None)


def registry():
    intent = SimpleNamespace(description="Convert files", triggers=())
    spec = SimpleNamespace(id="doc.convert", intent=intent)
    return SimpleNamespace(declared=[spec], by_id={"doc.convert": spec})


def reached(candidate):
    return lambda case: {"verdict": "dispatch", "chosen": candidate.id, "top": candidate.id,
                         "score": 0.9, "reached": True}  # fmt: skip


@pytest.fixture
def factory(tmp_path):
    with store.FactoryStore(tmp_path / "factory.sqlite") as kept:
        yield kept


def group(factory, ids=("t0", "t1", "t2"), conversations=3, suggested="TOOL", near=False):
    (made,) = factory.refresh([store.FoundGroup(tuple(ids), conversations, ("words",),
                                                suggested, "doc.convert", 0.6, near)])  # fmt: skip
    return made


def proposing(factory, group_id, runtime, traces, *, container=None, confirm=True, **extra):
    asked = []
    outcome = propose.propose(
        group_id, factory=factory, traces=traces, registry=registry(), runtime=runtime,
        gate=EgressGate(Redactor()), route_factory=reached, backend=container or FakeContainer(),
        confirm=lambda question: asked.append(question) or confirm, **extra,
    )  # fmt: skip
    return outcome, asked


# ---------------------------------------------------------------------- proposing
def test_a_proposal_is_written_validated_and_waits_for_the_owner(factory):
    made = group(factory)
    runtime = Runtime(answer())
    outcome, asked = proposing(factory, made.id, runtime, Traces(rows(*REQUESTS)),
                               hosts=["generativelanguage.googleapis.com"])  # fmt: skip
    assert outcome.status == store.VALIDATED, outcome.said
    proposal = factory.proposal(outcome.proposal_id)
    assert proposal.capability_id == "made.word_count" and proposal.attempts == 1
    assert proposal.hashes == generate.hashes_of(Path(proposal.folder))
    assert factory.group(made.id).status == store.PROPOSED
    assert "vesper factory show" in outcome.said
    (question,) = asked
    assert all(request in question for request in REQUESTS)
    assert "generativelanguage.googleapis.com" in question and "Docker sandbox" in question
    assert all(request in runtime.asked[0][1]["content"] for request in REQUESTS)


def test_nothing_is_sent_without_the_owners_yes(factory):
    made = group(factory)
    runtime = Runtime(answer())
    outcome, _ = proposing(factory, made.id, runtime, Traces(rows(*REQUESTS)), confirm=False)
    assert outcome.status == "declined" and runtime.asked == [] and factory.proposals() == []


def test_only_normal_requests_leave_and_the_rest_are_counted(factory):
    made = group(factory, ids=("t0", "t1", "t2", "h0"))
    traces = Traces([*rows(*REQUESTS), {"id": "h0", "raw_text": "count the words in my "
                                       "divorce papers", "sensitivity": "HIGH"}])  # fmt: skip
    runtime = Runtime(answer())
    outcome, (question,) = proposing(factory, made.id, runtime, traces)
    assert "divorce" not in question and "1 more stay here" in question
    assert "divorce" not in json.dumps(runtime.asked)


@pytest.mark.parametrize(("setup", "why"), [
    ({"conversations": 2}, "2 conversations"),
    ({"suggested": "ACTION"}, "an ACTION"),
    ({"near": True}, "near miss"),
])  # fmt: skip
def test_proposing_refuses_before_any_call(factory, setup, why):
    made = group(factory, **setup)
    runtime = Runtime(answer())
    outcome, asked = proposing(factory, made.id, runtime, Traces(rows(*REQUESTS)))
    assert outcome.status == "refused" and why in outcome.said
    assert runtime.asked == [] and asked == []


def test_a_near_miss_is_written_only_when_the_owner_says_anyway(factory):
    made = group(factory, near=True)
    outcome, _ = proposing(factory, made.id, Runtime(answer()), Traces(rows(*REQUESTS)),
                           anyway=True)  # fmt: skip
    assert outcome.status == store.VALIDATED


def test_no_sandbox_no_group_or_nothing_that_may_leave_is_refused(factory):
    class Down(FakeContainer):
        def unavailable_reason(self):
            return "Docker Desktop is not running: start it"

    made = group(factory)
    outcome, _ = proposing(factory, made.id, Runtime(answer()), Traces(rows(*REQUESTS)),
                           container=Down())  # fmt: skip
    assert outcome.status == "refused" and "without the sandbox" in outcome.said
    assert proposing(factory, 99, Runtime(), Traces([]))[0].said.startswith("there is no")
    private = Traces(rows(*REQUESTS, sensitivity="HIGH"))
    outcome, _ = proposing(factory, made.id, Runtime(answer()), private)
    assert outcome.status == "refused" and "may leave this machine" in outcome.said


def test_one_waiting_proposal_at_a_time(factory):
    made = group(factory)
    proposing(factory, made.id, Runtime(answer()), Traces(rows(*REQUESTS)))
    outcome, _ = proposing(factory, made.id, Runtime(answer()), Traces(rows(*REQUESTS)))
    assert outcome.status == "refused" and "waiting for you" in outcome.said


def test_a_failed_validation_gets_one_regeneration_with_reasons_then_stops(factory):
    made = group(factory)
    weak = FakeContainer([lambda r: passing(r, killed=False), lambda r: passing(r, killed=False)])
    runtime = Runtime(answer(), answer())
    outcome, _ = proposing(factory, made.id, runtime, Traces(rows(*REQUESTS)), container=weak)
    assert outcome.status == store.FAILED and len(runtime.asked) == 2
    regeneration = runtime.asked[1]
    assert regeneration[-2]["role"] == "assistant" and "failed vesper's validation" in (
        regeneration[-1]["content"])  # fmt: skip
    assert factory.proposal(outcome.proposal_id).attempts == 2
    assert factory.group(made.id).status == store.OPEN  # nothing waits for the owner


def test_a_regeneration_that_passes_is_kept(factory):
    made = group(factory)
    container = FakeContainer([lambda r: passing(r, killed=False), passing])
    outcome, _ = proposing(factory, made.id, Runtime(answer(), answer()),
                           Traces(rows(*REQUESTS)), container=container)  # fmt: skip
    assert outcome.status == store.VALIDATED and factory.proposal(outcome.proposal_id).attempts == 2


def test_the_models_refusal_writes_nothing(factory):
    made = group(factory)
    outcome, _ = proposing(factory, made.id, Runtime('{"refuse": "it needs a browser"}'),
                           Traces(rows(*REQUESTS)))  # fmt: skip
    assert outcome.status == store.REFUSED and "it needs a browser" in outcome.said
    assert factory.proposals() == []


# ---------------------------------------------------------------------- approving
@pytest.fixture
def validated(factory, tmp_path, monkeypatch):
    monkeypatch.setattr(store, "proposals_dir", lambda: tmp_path / "proposals")
    made = group(factory)
    outcome, _ = proposing(factory, made.id, Runtime(answer()), Traces(rows(*REQUESTS)))
    assert outcome.status == store.VALIDATED
    root = tmp_path / "tree"
    root.mkdir()
    return factory.proposal(outcome.proposal_id), root


def approving(factory, proposal, root, *, typed="made.word_count", delta=None, verify=None,
              trashed=None):  # fmt: skip
    return approve.approve(
        proposal.id, factory=factory, registry=registry(), root=root,
        delta=lambda candidate: delta or {"newly_wrong": [], "routing_before": 0.94,
                                          "routing_after": 0.94},
        typed=lambda question: typed, verify=verify or (lambda where, tree: None),
        trash=(trashed if trashed is not None else []).append,
    )  # fmt: skip


def test_approval_writes_only_the_factorys_places_with_lf_and_a_manifest(factory, validated):
    proposal, root = validated
    outcome = approving(factory, proposal, root)
    assert outcome.approved, outcome.said
    assert sorted(outcome.written) == sorted([
        "src/vesper/capabilities/made/word_count.py",
        "src/vesper/capabilities/specs/made/made_word_count.yaml",
        "tests/made/test_made_word_count.py",
        "manifests/capabilities/made.word_count.json",
    ])  # fmt: skip
    for path in outcome.written:
        assert approve.inside_allowed(root / path, root)
        assert b"\r\n" not in (root / path).read_bytes()
    spec = (root / "src/vesper/capabilities/specs/made/made_word_count.yaml").read_text("utf-8")
    assert "status: ACTIVE" in spec and "approved by the owner" in spec
    tests = (root / "tests/made/test_made_word_count.py").read_text("utf-8")
    assert "from vesper.capabilities.made.word_count import run" in tests
    manifest = json.loads((root / "manifests/capabilities/made.word_count.json").read_text("utf-8"))
    assert manifest["approved_by"] == "user" and manifest["proposal"] == proposal.id
    assert "trace_ids" not in json.dumps(manifest) and "t0" not in json.dumps(manifest)
    assert factory.proposal(proposal.id).status == store.APPROVED
    assert factory.group(proposal.group_id).status == store.CLOSED
    assert "git add" in outcome.said


def test_the_spec_written_on_approval_is_one_vesper_loads(factory, validated):
    from vesper.capabilities.loader import load_spec_file

    proposal, root = validated
    approving(factory, proposal, root)
    spec = load_spec_file(root / "src/vesper/capabilities/specs/made/made_word_count.yaml")
    assert spec.id == "made.word_count" and spec.status.value == "ACTIVE"
    assert spec.handler.entrypoint == "vesper.capabilities.made.word_count:run"


@pytest.mark.parametrize(("kwargs", "why"), [
    ({"typed": "yes"}, "not approved: nothing was written"),
    ({"delta": {"newly_wrong": ["neg-12"], "routing_before": 0.94, "routing_after": 0.93}},
     "decides neg-12 wrongly"),
])  # fmt: skip
def test_approval_needs_the_typed_id_and_no_new_wrong_decision(factory, validated, kwargs, why):
    proposal, root = validated
    outcome = approving(factory, proposal, root, **kwargs)
    assert not outcome.approved and why in outcome.said
    assert not any(root.rglob("*.py")) and factory.proposal(proposal.id).status == store.VALIDATED


def test_approval_refuses_what_changed_since_validation(factory, validated):
    proposal, root = validated
    tool = Path(proposal.folder) / "tool.py"
    tool.write_text(tool.read_text("utf-8") + "\n# one more line\n", encoding="utf-8")
    outcome = approving(factory, proposal, root)
    assert not outcome.approved and "changed since" in outcome.said


def test_approval_refuses_a_proposal_that_did_not_pass_or_a_taken_place(factory, validated):
    proposal, root = validated
    taken = root / "src/vesper/capabilities/made/word_count.py"
    taken.parent.mkdir(parents=True)
    taken.write_text("# the owner's own\n", encoding="utf-8")
    outcome = approving(factory, proposal, root)
    assert not outcome.approved and "already exists" in outcome.said
    assert taken.read_text("utf-8") == "# the owner's own\n"
    factory.update_proposal(proposal.id, status=store.FAILED)
    assert "only one that passed" in approving(factory, proposal, root).said


def test_a_failed_verification_takes_everything_back(factory, validated):
    proposal, root = validated
    trashed = []

    def failing(where, tree):
        return "its tests did not pass on this machine"

    outcome = approving(factory, proposal, root, trashed=trashed, verify=failing)
    assert not outcome.approved and "taken back" in outcome.said
    assert len(trashed) == 4 and factory.proposal(proposal.id).status == store.VALIDATED


def test_rollback_keeps_the_files_under_versions_and_reopens_the_group(factory, validated):
    proposal, root = validated
    approving(factory, proposal, root)
    outcome = approve.rollback("made.word_count", factory=factory, root=root, trash=[].append)
    assert outcome.approved and len(outcome.written) == 4
    assert not (root / "src/vesper/capabilities/made/word_count.py").exists()
    kept = list((root / "manifests/capabilities/.versions").glob("made.word_count-1.0.0-*"))
    assert len(kept) == 1 and (kept[0] / "word_count.py").is_file()
    assert factory.proposal(proposal.id).status == store.ROLLED_BACK
    assert factory.group(proposal.group_id).status == store.OPEN
    assert not approve.rollback("made.nothing", factory=factory, root=root).approved


def test_the_factory_never_writes_outside_its_places(tmp_path):
    root = tmp_path
    for allowed in approve.ALLOWED_PLACES:
        assert approve.inside_allowed(root / allowed / "x.py", root)
    for refused in ("src/vesper/core/router.py", "src/vesper/safety/x.py",
                    "src/vesper/capabilities/tools/x.py", "tests/test_x.py",
                    "src/vesper/capabilities/made/../../core/x.py"):  # fmt: skip
        assert not approve.inside_allowed(root / refused, root), refused


def test_the_approved_tests_import_the_tool_from_its_home():
    rewritten = approve.approved_tests("from tool import run\nimport tool\n", "word_count")
    assert rewritten == ("from vesper.capabilities.made.word_count import run\n"
                         "import vesper.capabilities.made.word_count as tool\n")  # fmt: skip


# ---------------------------------------------------------------------- forgetting
def test_vesper_forget_reaches_the_factory(factory, tmp_path):
    from vesper.safety import derived

    made = group(factory)
    folder = tmp_path / "proposals" / "1"
    folder.mkdir(parents=True)
    proposal = factory.add_proposal(made.id, folder, trace_id="t-propose")
    path = factory.path
    factory.close()
    found = next(s for s in derived.stores() if "wish-list groups" in s.name)
    trashed: list[str] = []
    removed = derived.remove_all([found.__class__(found.name, lambda: path, found.remove,
                                                  found.by_ids)],  # fmt: skip
                                 [json.dumps({"proposal_id": proposal.id})], None,
                                 trashed.append, ids=["t1"])  # fmt: skip
    assert removed == {found.name: 2} and trashed == [str(folder)]
    with store.FactoryStore(path) as again:
        assert again.groups() == [] and again.proposals() == []


# ---------------------------------------------------------------------- in words
@pytest.mark.parametrize(("text", "asked"), [
    ("what tools could you write for me", True),
    ("show me the proposed tools", True),
    ("what has the factory proposed", True),
    ("which capabilities have you proposed", True),
    ("what should you learn next", True),
    ("what tools do you have", False),
    ("what tools should I use for video editing", False),
    ("write a function that reverses a string", False),
    ("factory reset my phone", False),
    ("what are the best tools for woodworking", False),
])  # fmt: skip
def test_what_the_factory_holds_is_asked_in_its_own_words(text, asked):
    from vesper.core import factorywords

    assert (factorywords.proposals_asked(text) is not None) is asked


@pytest.mark.parametrize(("text", "teach"), [
    ("teach yourself to convert csv files", True),
    ("build yourself a tool for renaming photos", True),
    ("write a tool for vesper that counts words", True),
    ("add a new capability to vesper", True),
    ("write a python script that renames files", False),
    ("write a function that reverses a string", False),
    ("teach me how to convert csv files", False),
])  # fmt: skip
def test_asking_vesper_to_teach_itself_is_read_by_rule(text, teach):
    from vesper.core import factorywords, interpreter

    assert factorywords.teach_asked(text) is teach
    reply = interpreter.factory_reply(text)
    assert (reply is not None) is teach
    if teach:
        assert "three separate conversations" in reply and "approve" in reply


def test_a_teach_request_reaches_no_capability():
    from vesper.capabilities.registry import Registry
    from vesper.core.resolver import Resolver, Verdict

    resolution = Resolver(Registry.load()).resolve("teach yourself to convert csv files", None)
    assert resolution.verdict is Verdict.NO_CAPABILITY and "new capability" in resolution.reason


def test_factory_proposals_says_counts_and_ids_never_words(factory, tmp_path):
    from vesper.capabilities.tools import factory as tool
    from vesper.verify.checks.factory import factory_proposals_hold
    from vesper.verify.contract import CheckContext

    empty = tool.proposals()
    assert "haven't grouped your wish list" in empty["said"] and empty["groups"] == []
    with store.FactoryStore() as kept:  # the conftest's scratch store, as the handler reads
        ready, waiting = kept.refresh([
            store.FoundGroup(("a", "b", "c"), 3, ("secretword",), "TOOL", None, None, False),
            store.FoundGroup(("x", "y", "z"), 3, ("other",), "TOOL", None, None, False),
        ])  # fmt: skip
        proposal = kept.add_proposal(waiting.id, tmp_path / "p", trace_id=None)
        kept.update_proposal(proposal.id, status=store.VALIDATED, capability_id="made.word_count")
        kept.set_status(waiting.id, store.PROPOSED)
    said = tool.proposals()
    assert said["ready"] == 1 and said["waiting"] == 1
    assert "1 ready for a tool" in said["said"] and "waiting for your review" in said["said"]
    assert any(f"vesper factory propose {ready.id}" in line for line in said["groups"])
    assert "made.word_count" in said["proposals"][0]
    assert "secretword" not in json.dumps(said)
    assert factory_proposals_hold(said, {}, CheckContext(spec=None)).passed
    lying = dict(said, ready=5)
    assert not factory_proposals_hold(lying, {}, CheckContext(spec=None)).passed


def test_factory_proposals_through_the_executor_with_its_checks(tmp_path):
    from vesper.capabilities.registry import Registry
    from vesper.core.executor import ExecutionStatus, Executor

    spec = Registry.load().get("factory.proposals")
    run = Executor(runs_root=tmp_path / "runs").execute(spec, {"request": "", "asked": "x"})
    assert run.status is ExecutionStatus.SUCCEEDED, run.reason


# ---------------------------------------------------------------------- the command
@pytest.mark.parametrize("command", [["factory", "propose", "1"], ["factory", "approve", "1"],
                                     ["factory", "rollback", "made.x"]])  # fmt: skip
def test_proposing_approving_and_rolling_back_need_a_terminal(command, capsys, monkeypatch):
    from vesper.cli import factory as cli
    from vesper.cli.main import main

    monkeypatch.setattr(cli, "_interactive", lambda: False)
    assert main(command) == 1
    assert "Typed by you at a terminal only" in capsys.readouterr().out


def test_the_status_says_docker_is_missing_and_what_the_factory_holds(capsys):
    from vesper.cli.main import main

    assert main(["factory"]) == 0
    out = capsys.readouterr().out
    assert "Docker is not installed" in out and "vesper factory gaps" in out


def test_gaps_groups_a_scratch_wish_list_and_keeps_its_words_back(tmp_path, monkeypatch,
                                                                 capsys):  # fmt: skip
    import time

    import numpy as np

    from vesper.cli.main import main
    from vesper.memory.traces import TraceRecord, TraceWriter
    from vesper.safety.redaction import Redactor

    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    rng = np.random.default_rng(1)
    base = np.zeros(384)
    base[7] = 1.0
    with TraceWriter(redactor=Redactor()) as writer:
        for n in range(4):
            vector = base + rng.normal(0, 0.01, 384)
            writer.submit(
                TraceRecord(
                    entry_point="cli",
                    raw_text=f"count the words in zeta{n}.txt",
                    ts=time.time(),
                    outcome="no_capability",
                    session_id=f"s{n}",
                ),  # fmt: skip
                vector=list(vector / np.linalg.norm(vector)),
                vector_model="bge-small",
            )
    assert main(["factory", "gaps"]) == 0
    out = capsys.readouterr().out
    assert "1 group(s), 1 ready for a tool" in out and "vesper factory propose" in out
    assert "zeta" not in out
    assert main(["factory", "gaps", "--show"]) == 0
    assert "zeta" in capsys.readouterr().out  # the owner's own words, at their terminal only


def test_the_briefing_says_what_the_factory_has_for_the_owner(tmp_path):
    from vesper.cli import briefing

    with store.FactoryStore(tmp_path / "factory" / store.FILENAME) as kept:
        ready, waiting = kept.refresh([
            store.FoundGroup(("a", "b", "c"), 3, (), "TOOL", None, None, False),
            store.FoundGroup(("x", "y", "z"), 3, (), "TOOL", None, None, False),
        ])  # fmt: skip
        proposal = kept.add_proposal(waiting.id, tmp_path / "p", trace_id=None)
        kept.update_proposal(proposal.id, status=store.VALIDATED)
        kept.set_status(waiting.id, store.PROPOSED)
    report = briefing.gather(0.0, db_path=tmp_path / "traces.sqlite", jobs_dir=tmp_path / "jobs",
                             triggers_dir=tmp_path / "triggers")  # fmt: skip
    assert (report.tools_ready, report.tools_waiting) == (1, 1)
    typed = briefing.render(report)
    assert "1 tool(s) I wrote waiting for your review (vesper factory list)" in typed
    assert "1 wish-list group(s) ready for a tool (vesper factory gaps)" in typed
    assert "vesper factory" not in briefing.render(report, spoken=True)
