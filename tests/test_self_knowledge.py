"""What vesper says about itself (3.3c, 2026-10-11, the owner's request;
documents/capability-expansion.md): "what can you do" answered by its rule wherever it is asked,
from the registry and vesper's own stores, never a model and never a request's words.

Found first: the rule sat inside stage 7, so a typed "what are your capabilities" that no
capability came near (< 0.70) went to a model's free-text answer, and offline or with no model
the rule never ran at all. Providers are mocked (fakes.Recorder): nothing reaches the internet.
"""

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
from test_interpreter import nothing
from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.core.executor import Executor
from vesper.core.model_registry import ladder
from vesper.core.orchestrator import ModelAnswerer, run_request
from vesper.core.resolver import Resolver
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.sensitivity import EgressGate

GUESS = "I am a large language model and can help with many things."


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def unplaced(monkeypatch):
    """Nothing comes near the words (top None), as with bge-small for these phrasings."""
    monkeypatch.setattr(Resolver, "resolve", lambda self, text, vector, **kw: nothing())


def ask(tmp_path, registry, text, recorder, *, answerer=True, **kwargs):
    from vesper.safety.undo import UndoJournal

    vault = vault_with_keys()
    with (
        TraceWriter(tmp_path / "t.sqlite") as writer,
        TraceStore(writer.db_path) as store,
        UndoJournal(tmp_path / "undo") as journal,
    ):
        outcome = run_request(
            text, registry=registry, embedder=RealisticEmbedder(),
            executor=Executor(runs_root=tmp_path / "runs"), writer=writer, store=store,
            gate=EgressGate(vault.redactor()), cwd=tmp_path, journal=journal,
            confirm=lambda gate: False,
            answerer=(ModelAnswerer(ladder(), vault, recorder.client(), lambda piece: None)
                      if answerer else None),
            understand=True, app_reader=lambda: "", screen_reader=lambda: None,
            **kwargs,
        )  # fmt: skip
        writer.flush()
        row = store.get(outcome.trace_id)
    return outcome, row


def guessing():
    return Recorder({GEMINI_HOST: ok(GUESS), GROQ_HOST: ok(GUESS)})


@pytest.mark.parametrize(
    "text", ["what are your capabilities", "tell me what you can do", "what are you capable of"]
)
def test_typed_far_from_every_capability_it_is_still_the_rule_never_a_model(
    tmp_path, registry, unplaced, text
):
    recorder = guessing()
    outcome, row = ask(tmp_path, registry, text, recorder)
    assert recorder.requests == []  # no model was asked
    assert outcome.status == "answered" and GUESS not in (outcome.reply or "")
    assert "vesper capabilities list" in outcome.reply
    assert row["outcome"] == "answered" and row["executed"] is None
    assert row["decision_detail"]["interpreter"]["notes"] == ["rule: what_can_you_do"]
    assert "a rule" in row["decision_detail"]["route_reason"]


def test_offline_it_is_still_answered(tmp_path, registry, unplaced):
    recorder = guessing()
    outcome, _ = ask(tmp_path, registry, "what can you do", recorder, offline=True)
    assert recorder.requests == [] and outcome.status == "answered"
    assert "vesper capabilities list" in outcome.reply


def test_with_no_model_at_all_it_is_still_answered(tmp_path, registry, unplaced):
    outcome, _ = ask(tmp_path, registry, "what can you do", guessing(), answerer=False)
    assert outcome.status == "answered" and "vesper capabilities list" in outcome.reply


def test_a_dry_run_answers_nothing(tmp_path, registry, unplaced):
    recorder = guessing()
    outcome, _ = ask(tmp_path, registry, "what can you do", recorder, dry_run=True)
    assert recorder.requests == [] and outcome.status != "answered"


# ------------------------------------------------------------------ what it says (3.3c)
def test_every_kind_of_capability_is_named_now(registry):
    from vesper.core import interpreter

    summary = interpreter.capability_summary(registry)
    for words in ("your Google Calendar", "your Gmail", "reminders", "the laptop's battery",
                  "your triggers"):  # fmt: skip
        assert words in summary
    offerable = sum(1 for spec in registry.specs if spec.resolvable and not spec.intent.step_only)
    assert f"({offerable} things in all)" in summary


def test_every_offerable_capability_is_in_a_category_or_a_view(registry):
    """2026-10-17: the browser, Kaggle, the radar, MCP and the emails vesper writes had been named
    nowhere in "what can you do"; a new family must take a row (or be one of the views)."""
    from vesper.core import interpreter

    views = {view for view, _, _ in interpreter._VIEWS}  # noqa: SLF001 - the table itself
    prefixes = [p for group, _ in interpreter._CATEGORIES for p in group]  # noqa: SLF001
    unnamed = [spec.id for spec in registry.specs
               if spec.resolvable and not spec.intent.step_only and spec.id not in views
               and not spec.id.startswith(tuple(prefixes))]  # fmt: skip
    assert unnamed == []


def test_the_views_named_are_only_those_registered(registry):
    from types import SimpleNamespace

    from vesper.core import interpreter

    state = interpreter.SelfState()  # no counts: only the views are named
    full = interpreter.capability_summary(registry, state)
    assert "your wish list" in full and "a briefing since you were last here" in full
    assert '"what\'s on my wish list"' in full
    fewer = SimpleNamespace(specs=[s for s in registry.specs if s.id != "gaps.list"])
    assert "your wish list" not in interpreter.capability_summary(fewer, state)


def test_the_counts_are_read_now_and_never_the_words(tmp_path, monkeypatch, registry):
    from vesper.core import interpreter
    from vesper.jobs.queue import JobStore
    from vesper.memory.traces import TraceRecord
    from vesper.safety.redaction import Redactor
    from vesper.triggers.listing import rows
    from vesper.triggers.spec import load_triggers
    from vesper.triggers.store import TriggerStore

    with TraceWriter(tmp_path / "t.sqlite", redactor=Redactor()) as writer:
        for text, level in (("compress my holiday videos", "NORMAL"),
                            ("book my hospital appointment", "HIGH")):  # fmt: skip
            writer.submit(TraceRecord(entry_point="cli", raw_text=text, outcome="no_capability",
                                      sensitivity=level))  # fmt: skip
        writer.flush()
    jobs = JobStore(tmp_path / "jobs")
    jobs.submit(capability="gh.clone", version="1.1.0", params={},
                record={"id": "0" * 32, "entry_point": "cli", "raw_text": "clone"})  # fmt: skip
    TriggerStore().pause()  # the conftest's scratch trigger store
    with TraceStore(tmp_path / "t.sqlite") as store:
        state = interpreter.state_now(store=store, jobs=jobs,
                                      secrets_present={"gemini_api_key"})  # fmt: skip
    specs, _ = load_triggers()
    listed = rows(specs, TriggerStore())
    assert state.wishes == 2 and state.jobs_active == 1
    assert state.triggers == len(listed) and state.triggers_paused
    assert state.triggers_enabled == sum(1 for row in listed if row["state"] == "enabled")
    assert state.models >= 2 and 1 <= state.models_available < state.models  # groq has no key
    said = interpreter.capability_summary(registry, state)
    assert "Right now: 2 requests on your wish list; 1 job running or waiting;" in said
    assert "all paused" in said and f"of {state.models} models available" in said
    assert "hospital" not in said and "holiday" not in said


def test_what_cannot_be_read_is_left_out_never_guessed():
    from vesper.core import interpreter

    state = interpreter.state_now(secrets_present=None)  # no store, no queue, keys unknown
    assert state.wishes is None and state.jobs_active is None and state.models is None
    assert all("wish list" not in c and "models" not in c for c in state.clauses())


def test_on_the_request_path_the_answer_carries_the_counts(tmp_path, registry, unplaced):
    outcome, row = ask(tmp_path, registry, "what can you do", guessing())
    assert "Right now: nothing on your wish list" in outcome.reply
    assert row["output_text"] == outcome.reply
