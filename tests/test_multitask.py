"""Several tasks in one sentence (2026-10-03): split by rules, ordered by rules, a model only
for ordering the rules cannot settle, and only in the person's own words.

The model is a mock transport (``fakes.Recorder``): nothing reaches the internet.
"""

import json
from types import SimpleNamespace

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
from vesper.cli.voice import _record_split
from vesper.core import multitask
from vesper.core.cascade import TraceBreaker
from vesper.core.enums import Sensitivity
from vesper.core.governor import Governor
from vesper.core.model_registry import ladder
from vesper.core.model_runtime import ModelRuntime
from vesper.core.multitask import grounded_steps, split, split_rules
from vesper.memory.traces import TraceRecord
from vesper.safety.sensitivity import EgressGate


# ------------------------------------------------------------------ rules
@pytest.mark.parametrize(
    ("text", "steps"),
    [
        ("open excel and select a blank workbook", ["open excel", "select a blank workbook"]),
        ("open word, type hello world and then click save",
         ["open word", "type hello world", "click save"]),
        ("open notepad; then type buy milk", ["open notepad", "type buy milk"]),
        ("search arxiv for diffusion. Then download the first one",
         ["search arxiv for diffusion", "download the first one"]),
        ("open excel, after that select a blank workbook",
         ["open excel", "select a blank workbook"]),
        ("please open excel and also open word", ["please open excel", "open word"]),
    ],
)  # fmt: skip
def test_connectors_before_an_action_verb_split(text, steps):
    assert split(text).steps == tuple(steps)
    assert split(text).method == "rules"


@pytest.mark.parametrize(
    "text",
    [
        "convert a.pdf and b.pdf to word",  # "and" joins two files, not two tasks
        "what is the difference between tcp and udp",
        "explain black holes and neutron stars",  # one request about two things
        "make a folder called notes and ideas on my desktop",
        "open excel",
    ],
)
def test_one_task_stays_one(text):
    result = split(text)
    assert result.steps == (text,) and result.method == "single"


@pytest.mark.parametrize(
    ("text", "steps"),
    [
        ("before you open excel, download the report",
         ["download the report", "open excel"]),
        ("after you open word, type hello", ["open word", "type hello"]),
        ("open notepad after creating a folder called notes on my desktop",
         ["create a folder called notes on my desktop", "open notepad"]),
        ("download the report before opening excel", ["download the report", "open excel"]),
        ("organise my downloads but first make a folder called old on my desktop",
         ["make a folder called old on my desktop", "organise my downloads"]),
        ("open excel and first close word", ["close word", "open excel"]),
    ],
)  # fmt: skip
def test_ordering_words_are_rules_too(text, steps):
    result = split(text)
    assert result.steps == tuple(steps) and result.method == "rules" and not result.note


def test_ordering_the_rules_cannot_settle_is_kept_as_said_and_noted():
    result = split("open excel once the download finishes and then type hello")
    assert result.steps == ("open excel once the download finishes", "type hello")
    assert result.note == "ordering words were kept in the order said"


def test_never_more_than_eight_steps():
    text = " and ".join(f"open app{n}" for n in range(12))
    assert len(split(text).steps) == multitask.MAX_STEPS


def test_empty_words_are_no_steps():
    assert split("   ").steps == () and split_rules("") == []


# ------------------------------------------------------------------ the model, grounded
REQUEST = "open excel once the download finishes, and start notepad"


def test_a_model_is_asked_only_when_the_rules_cannot_settle_the_order():
    asked: list[str] = []
    split("open excel and select a blank workbook", lambda text: asked.append(text) or None)
    assert asked == []
    result = split(REQUEST, lambda text: asked.append(text) or ["start notepad", "open excel"])
    assert asked == [REQUEST] and result.method == "model"
    assert result.steps == ("start notepad", "open excel")


def test_without_a_grounded_answer_the_rules_stand():
    result = split(REQUEST, lambda text: None)
    assert result.method == "rules" and result.steps[0].startswith("open excel")


@pytest.mark.parametrize(
    ("answer", "steps"),
    [
        ('["start notepad", "open excel"]', ["start notepad", "open excel"]),
        ('```json\n["open excel", "start notepad"]\n```', ["open excel", "start notepad"]),
        ('["after the download finishes, open excel"]',
         ["after the download finishes, open excel"]),
        ('["open excel", "email the report to my boss"]', None),  # a task the person never said
        ('["open excel", "starting notepad"]', ["open excel", "starting notepad"]),  # -ing form
        ('["open excel", "launch notepad"]', None),  # a word the person did not say
        ('{"steps": ["open excel"]}', None),
        ("open excel, then notepad", None),
        ("[]", None),
        ('["open excel", ""]', None),
    ],
)  # fmt: skip
def test_a_model_may_reorder_and_cut_the_words_never_add(answer, steps):
    assert grounded_steps(answer, REQUEST) == steps


def runtime(recorder, store):
    vault = vault_with_keys()
    return ModelRuntime(
        ladder(), vault, EgressGate(vault.redactor()), recorder.client(),
        Governor(store.spend_since), TraceBreaker(store.recent_provider_attempts),
    )  # fmt: skip


def test_the_model_splitter_repairs_once_then_goes_one_rung_up(store):
    invented = json.dumps(["open excel", "email my boss"])
    good = json.dumps(["start notepad", "open excel"])
    recorder = Recorder({GEMINI_HOST: ok(invented), GROQ_HOST: ok(good)})
    calls: list = []
    ask = multitask.model_splitter(runtime(recorder, store), on_call=lambda c, ms: calls.append(c))
    assert ask(REQUEST) == ["start notepad", "open excel"]
    assert recorder.hosts() == [GEMINI_HOST, GEMINI_HOST, GROQ_HOST]
    assert len(calls) == 1 and calls[0].result.escalated


def test_a_model_that_cannot_be_reached_leaves_the_rules(store):
    class Broken:
        def complete(self, *args, **kwargs):
            raise RuntimeError("no network")

    assert multitask.model_splitter(Broken())(REQUEST) is None


def test_the_splitters_call_is_traced_beneath_the_first_step(store, writer):
    recorder = Recorder({GEMINI_HOST: ok(json.dumps(["start notepad", "open excel"])),
                         GROQ_HOST: ok("[]")})  # fmt: skip
    pending = SimpleNamespace(call=None)
    ask = multitask.model_splitter(
        runtime(recorder, store),
        on_call=lambda c, ms: setattr(pending, "call", (c, ms, Sensitivity.NORMAL)),
    )  # fmt: skip
    assert ask(REQUEST)
    parent = TraceRecord(entry_point="voice", raw_text="start notepad")
    writer.submit(parent)
    _record_split(SimpleNamespace(writer=writer), pending, SimpleNamespace(trace_id=parent.id))
    writer.flush()
    assert pending.call is None  # recorded once
    rows = store.children(parent.id)
    assert [r["executed"] for r in rows] == [f"splitter@{multitask.PROMPT_VERSION}"]
    assert rows[0]["route"] == "model" and rows[0]["params_json"]["steps"] == 2
    calls = store.children(rows[0]["id"])
    assert [c["executed"] for c in calls] == ["gemini/gemini-3.5-flash-lite"]


def test_nothing_to_record_without_a_call_or_a_row():
    rows: list = []
    session = SimpleNamespace(writer=SimpleNamespace(submit=rows.append))
    _record_split(session, SimpleNamespace(call=None), SimpleNamespace(trace_id="t"))
    _record_split(session, SimpleNamespace(call=("c", 1.0, Sensitivity.NORMAL)), None)
    assert rows == []
