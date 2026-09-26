"""Parameter extractor v1: a model reads only what the rules missed, never a path, never a guess."""

import json
from types import SimpleNamespace

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.capabilities.spec import CapabilitySpec, SpecError
from vesper.core.cascade import TraceBreaker
from vesper.core.executor import Executor
from vesper.core.extractor import candidates, extract_with_model, grounded, model_extractable
from vesper.core.governor import Governor
from vesper.core.model_registry import ladder
from vesper.core.model_runtime import ModelRuntime
from vesper.core.orchestrator import ModelAnswerer, run_request
from vesper.core.parameters import extract
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.sensitivity import EgressGate

TEXT = {"type": "string"}
REQUEST = "create notes.txt in my documents and put the line remember to call the bank in it"


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


# ------------------------------------------------------------------ grounding
@pytest.mark.parametrize(
    ("value", "prop", "ok_"),
    [
        ("remember to call the bank", TEXT, True),
        ("Remember  to call the BANK", TEXT, True),  # case and spacing aside
        ("remember to phone the bank", TEXT, False),  # not the person's words
        (REQUEST, TEXT, False),  # the whole request
        # A known limit, stated: instruction words around the value, mid-request, pass the
        # grounding rules. The confirmation gate shows the exact text before it is written.
        ("put the line remember to call the bank in it", TEXT, True),
        ("create notes.txt in my documents", TEXT, False),  # the instruction, and a file name
        ("notes.txt", TEXT, False),  # where, not what
        ("", TEXT, False),
        (45, {"type": "integer"}, False),  # 45 is not written in REQUEST
    ],
)
def test_a_value_must_be_the_persons_own_words_and_only_the_value(value, prop, ok_):
    assert (grounded(value, prop, REQUEST) is None) is ok_


def test_numbers_and_enums():
    assert grounded(45, {"type": "integer"}, "make B3 equal 45") is None
    assert grounded(4.5, {"type": "integer"}, "make B3 equal 4.5") is not None
    # A number must be written as a number of its own, not inside another one or a name.
    assert grounded(1, {"type": "integer"}, "set B3 to 10 in report1.xlsx") is not None
    assert grounded(3, {"type": "integer"}, "make B3 equal 45") is not None
    assert grounded(2.5, {"type": "number"}, "make it 2.5.") is None
    assert grounded(2, {"type": "number"}, "make it 2.0") is None
    assert grounded(2, {"type": "number"}, "make it 2.5") is not None
    assert grounded("date", {"type": "string", "enum": ["type", "date"]}, "by date") is None
    assert grounded("size", {"type": "string", "enum": ["type", "date"]}, "by size") is not None


# ------------------------------------------------------------------ what a model may read
@pytest.mark.parametrize(
    "prop",
    [
        {"type": "string", "format": "file-path"},
        {"type": "string", "format": "dir-path"},
        {"type": "string", "format": "url"},
        {"type": "string", "source": "folder_in_request"},
        {"type": "string", "source": "new_path_in_request"},
        {"type": "array"},
    ],
)
def test_a_model_never_reads_a_path_a_folder_or_an_address(prop):
    assert not model_extractable(prop)


def test_the_spec_refuses_extract_on_a_path():
    data = {
        "id": "x.y", "version": "1.0.0", "class": "TOOL", "status": "ACTIVE",
        "intent": {"description": "d", "examples": ["a", "b", "c"]},
        "input_schema": {"type": "object", "required": ["p"], "properties": {
            "p": {"type": "string", "format": "file-path", "extract": "model"}}},
        "output_schema": {"type": "object", "properties": {}},
        "side_effects": "NONE", "reversible": True, "confirmation": "AUTO",
        "cost_model": {"money_usd": 0.0}, "verifier": [],
        "handler": {"entrypoint": "vesper.capabilities.tools.text:diff_and_merge"},
    }  # fmt: skip
    with pytest.raises(SpecError, match="may never read a path"):
        CapabilitySpec.from_mapping(data)


def test_only_opted_in_missing_and_unambiguous_parameters_are_candidates(registry):
    spec = registry.get("fs.write_text")
    extraction = extract(spec, REQUEST)
    assert candidates(spec, extraction) == ["content"]  # never "path"
    search = registry.get("fs.search")  # not opted in: its words stay on this machine
    assert candidates(search, extract(search, "look through my stuff")) == []


# ------------------------------------------------------------------ the model call
def runtime(recorder, store):
    vault = vault_with_keys()
    breaker = TraceBreaker(store.recent_provider_attempts)
    gate = EgressGate(vault.redactor())
    return ModelRuntime(
        ladder(), vault, gate, recorder.client(), Governor(store.spend_since), breaker
    )


def test_grounded_values_are_kept_and_a_made_up_one_is_repaired_then_escalated(registry, store):
    spec = registry.get("fs.write_text")
    invented = json.dumps({"content": "call the bank tomorrow"})
    right = json.dumps({"content": "remember to call the bank"})
    recorder = Recorder({GEMINI_HOST: ok(invented), GROQ_HOST: ok(right)})
    read = extract_with_model(spec, REQUEST, ["content"], runtime(recorder, store))
    assert read.found == {"content": "remember to call the bank"}
    assert recorder.hosts() == [GEMINI_HOST, GEMINI_HOST, GROQ_HOST]  # repair, then one rung up
    assert read.call.result.escalated
    sent = json.loads(recorder.requests[0].content)["messages"]
    assert sent[0]["role"] == "system" and REQUEST in sent[-1]["content"]


def test_a_null_answer_leaves_the_question_for_the_person(registry, store):
    spec = registry.get("fs.write_text")
    recorder = Recorder({GEMINI_HOST: ok(json.dumps({"content": None})), GROQ_HOST: ok("{}")})
    read = extract_with_model(spec, "make a new text file called empty.txt on my desktop",
                              ["content"], runtime(recorder, store))  # fmt: skip
    assert read.found == {}


# ------------------------------------------------------------------ on the request path
@pytest.fixture
def world(tmp_path):
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        (tmp_path / "docs").mkdir()
        yield SimpleNamespace(writer=writer, store=store, tmp=tmp_path)


def request(world, registry, text, recorder, *, dry_run=False, confirm=None):
    from vesper.safety.undo import UndoJournal

    vault = vault_with_keys()
    with UndoJournal(world.tmp / "undo") as journal:
        outcome = run_request(
            text, registry=registry, embedder=RealisticEmbedder(),
            executor=Executor(runs_root=world.tmp / "runs"), writer=world.writer,
            store=world.store, gate=EgressGate(vault.redactor()), cwd=world.tmp,
            dry_run=dry_run, journal=journal, confirm=confirm or (lambda gate: False),
            answerer=ModelAnswerer(ladder(), vault, recorder.client(), lambda piece: None),
        )  # fmt: skip
    world.writer.flush()
    return outcome


def pinned(monkeypatch, registry, capability):
    from vesper.core import resolver as resolver_module
    from vesper.core.enums import ResolutionPath

    target = registry.get(capability)
    monkeypatch.setattr(
        resolver_module.Resolver, "resolve",
        lambda self, text, vector, **kw: resolver_module.Resolution(
            resolver_module.Verdict.DISPATCH, ResolutionPath.TRIGGER, "pinned", capability=target
        ),
    )  # fmt: skip


def test_the_model_fills_the_text_and_the_gate_shows_it_before_anything_is_written(
    world, registry, monkeypatch
):
    pinned(monkeypatch, registry, "fs.write_text")
    target = world.tmp / "docs" / "notes.txt"
    text = f"create {target} and put the line remember to call the bank in it"
    recorder = Recorder({GEMINI_HOST: ok(json.dumps({"content": "remember to call the bank"})),
                         GROQ_HOST: ok("{}")})  # fmt: skip
    outcome = request(world, registry, text, recorder)  # the person says no at the gate
    assert outcome.extraction.params["content"] == "remember to call the bank"
    assert any("read by a model" in note for note in outcome.extraction.notes)
    assert outcome.status == "declined" and not (world.tmp / "docs" / "notes.txt").exists()
    rows = world.store.children(outcome.trace_id)
    summary = next(r for r in rows if r["executed"].startswith("extractor@"))
    assert summary["params_json"]["found"] == ["content"] and summary["route"] == "model"
    calls = world.store.children(summary["id"])
    assert [c["executed"] for c in calls] == ["gemini/gemini-3.5-flash-lite"]
    assert calls[0]["params_json"]["check"] == "pass"  # why the value was kept, on the call
    parent = world.store.get(outcome.trace_id)
    assert "8_extraction" in parent["latency_by_stage"]


def test_a_dry_run_never_sends_the_words_to_a_model(world, registry, monkeypatch):
    pinned(monkeypatch, registry, "fs.write_text")
    recorder = Recorder({GEMINI_HOST: ok("{}"), GROQ_HOST: ok("{}")})
    request(world, registry, f"create {world.tmp / 'docs' / 'a.txt'} and put hi in it", recorder,
            dry_run=True)  # fmt: skip
    assert recorder.requests == []


def test_personal_words_are_never_sent_to_read_a_parameter(world, registry, monkeypatch):
    pinned(monkeypatch, registry, "fs.write_text")
    recorder = Recorder({GEMINI_HOST: ok("{}"), GROQ_HOST: ok("{}")})
    outcome = request(
        world, registry,
        f"create {world.tmp / 'docs' / 'b.txt'} and put my diagnosis of depression in it", recorder,
    )  # fmt: skip
    assert recorder.requests == [] and outcome.status == "needs_input"


def test_the_rules_score_on_the_slice_needs_no_model(registry):
    from vesper.eval.extraction import score_extraction

    report = score_extraction(registry)
    assert report.model_correct is None and report.wrong_values == []
    assert report.rules_correct == 3 and report.total == 10
