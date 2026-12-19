"""The reader with a context frame (talk plan U2, first half; prompt interpret-4).

Offered: everything interpret-3 offers, plus what was held back only for a missing value (marked
with what it needs); not the nearest few (measured live: interpreter.framed_offer). Values the
reader points at in the frame
are resolved here by the parameter's own rule; a capability held back for a missing value runs only
when the reading supplies it, else vesper says what it needs. Without a frame the reader is asked
exactly as before (interpret-3: the trained local reader's prompt)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.core import context as frames
from vesper.core import interpreter
from vesper.core.enums import ResolutionPath, Tier
from vesper.core.resolver import Resolution, Verdict
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate

GATE = EgressGate(Redactor())
PAPERS = frames.Results("arxiv.search", (
    {"title": "Mixtral of Experts", "arxiv_id": "2401.04088"},
    {"title": "Switch Transformers", "arxiv_id": "2101.03961"},
))  # fmt: skip


@pytest.fixture(scope="module")
def embedder():
    return RealisticEmbedder()


@pytest.fixture(scope="module")
def registry(embedder):
    return Registry.load(embedder=embedder)


class Scripted:
    """A model that gives one answer, read by the reader's own check."""

    def __init__(self, answer: str, tier: Tier = Tier.HOSTED) -> None:
        self.answer, self.tier = answer, tier
        self.messages: list[dict[str, str]] | None = None

    def complete(self, messages, check, **kwargs):
        self.messages = messages
        verdict = check(self.answer)
        result = SimpleNamespace(
            succeeded=verdict.passed,
            value=verdict.value,
            error=verdict.reason,
            config=SimpleNamespace(tier=self.tier),
        )
        return SimpleNamespace(result=result, refused=None)


def reading(capability: str, **arguments) -> str:
    return json.dumps({"kind": "capability", "capability": capability, "arguments": arguments})


def nothing(**held) -> Resolution:
    return Resolution(Verdict.NO_CAPABILITY, ResolutionPath.NONE, "nothing scored enough", **held)


def frame(text: str = "", **kwargs) -> frames.Frame:
    kwargs.setdefault("installed", {})
    return frames.build(text, gate=GATE, **kwargs)


def listed(runtime: Scripted) -> list[str]:
    body = runtime.messages[-1]["content"]
    block = body.split("Capabilities:\n", 1)[1].split("\n\n", 1)[0]
    return [line[2:].split(":", 1)[0] for line in block.splitlines() if line.startswith("- ")]


# ------------------------------------------------------------------ without a frame: as before
def test_without_a_frame_the_reader_is_asked_exactly_as_before(registry) -> None:
    runtime = Scripted('{"kind": "answer"}')
    found = interpreter.interpret("what is a transformer", nothing(), registry, runtime)
    specs = interpreter.offered(registry, nothing())
    assert runtime.messages == interpreter.messages_for("what is a transformer", specs)
    assert found.as_trace_detail()["prompt"] == interpreter.FRAMELESS_VERSION == "interpret-3"


# ------------------------------------------------------------ what a framed reading is offered
def test_a_framed_reading_sees_the_frame_and_what_interpret_3_offers(registry) -> None:
    """The whole list, in the same order: the 30 nearest turned a follow-up into the screen route
    with interpret-4's words (measured live, interpreter.framed_offer)."""
    text = "save the second one to my downloads"
    runtime = Scripted('{"kind": "answer"}')
    seen = frame(results=PAPERS, last_capability="arxiv.search")
    found = interpreter.interpret(text, nothing(), registry, runtime, frame=seen)
    assert seen.text() in runtime.messages[-1]["content"]
    assert listed(runtime) == [spec.id for spec in interpreter.offered(registry, nothing())]
    assert found.as_trace_detail()["prompt"] == interpreter.PROMPT_VERSION == "interpret-4"


def test_a_capability_held_back_for_a_missing_value_is_offered_with_its_need(registry) -> None:
    text = "save the second one to my downloads"
    runtime = Scripted('{"kind": "answer"}')
    held = nothing(held_back_by_needs=("paper.download",))
    interpreter.interpret(text, held, registry, runtime, frame=frame(results=PAPERS))  # fmt: skip
    line = next(ln for ln in runtime.messages[-1]["content"].splitlines()
                if ln.startswith("- paper.download:"))  # fmt: skip
    assert "needs" in line and "arXiv number" in line


def test_held_back_by_mood_or_a_rule_is_never_offered(registry) -> None:
    text = "save the second one to my downloads"
    runtime = Scripted('{"kind": "answer"}')
    held = nothing(
        held_back_by_needs=("paper.download", "gh.clone"),
        held_back_by_mood=("paper.download",),
        held_back_by_rule=("gh.clone",),
    )
    interpreter.interpret(text, held, registry, runtime, frame=frame(results=PAPERS))  # fmt: skip
    assert not {"paper.download", "gh.clone"} & set(listed(runtime))


def test_installed_apps_are_shown_only_beside_a_capability_that_takes_one(registry) -> None:
    """With every app-taking capability held back, the names can only pull a reading toward the
    screen route (measured live on nat-127: with the line, screen three in three; without, chat)."""
    text = "give me a blank excel workbook"
    takers = tuple(s.id for s in registry.specs if frames.takes_an_app(s))
    assert {"app.open", "office.new_document"} <= set(takers)
    seen = frame(text, installed={"excel": "Excel"})
    runtime = Scripted('{"kind": "answer"}')
    interpreter.interpret(text, nothing(held_back_by_mood=takers), registry, runtime, frame=seen)
    assert "Installed applications" not in runtime.messages[-1]["content"]
    runtime = Scripted('{"kind": "answer"}')
    interpreter.interpret(text, nothing(), registry, runtime, frame=seen)
    assert (
        "Installed applications whose names are in the words: Excel."
        in (runtime.messages[-1]["content"])
    )


# ------------------------------------------------------------ what a framed reading may give
def test_a_reference_becomes_the_value_its_parameter_reads(registry) -> None:
    text = "make notes from the second paper"
    runtime = Scripted(reading("notes.compose", paper="$last.results[2]"))
    found = interpreter.interpret(text, nothing(held_back_by_needs=("notes.compose",)), registry,
                                  runtime, frame=frame(results=PAPERS))  # fmt: skip
    assert found.kind == "capability" and found.capability == "notes.compose"
    assert dict(found.arguments) == {"paper": "arXiv:2101.03961"}
    assert dict(found.sources) == {"paper": "results[2]"}
    assert found.as_trace_detail()["sources"] == {"paper": "results[2]"}


def test_a_held_back_capability_without_its_value_says_what_it_needs(registry) -> None:
    text = "make notes from the fifth paper"
    runtime = Scripted(reading("notes.compose", paper="$last.results[5]"))
    found = interpreter.interpret(text, nothing(held_back_by_needs=("notes.compose",)), registry,
                                  runtime, frame=frame(results=PAPERS))  # fmt: skip
    assert found.kind == "chat" and found.capability is None
    assert "arXiv number" in found.reply
    assert any("missing notes.compose" in note for note in found.notes)


def test_a_listed_app_is_taken_and_an_unlisted_one_is_not(registry) -> None:
    text = "open note pad"
    runtime = Scripted(reading("app.open", application="Notepad"))
    found = interpreter.interpret(text, nothing(), registry, runtime,
                                  frame=frame(text, installed={"notepad": "Notepad"}))  # fmt: skip
    assert dict(found.arguments) == {"application": "notepad"}
    assert dict(found.sources) == {"application": "app"}
    unlisted = interpreter.interpret(text, nothing(), registry, Scripted(
        reading("app.open", application="Notepad")), frame=frame(text))  # fmt: skip
    assert "application" not in unlisted.arguments  # not said, not listed: never taken


def test_a_local_reading_still_never_dispatches_with_a_frame(registry) -> None:
    text = "make notes from the second paper"
    runtime = Scripted(reading("notes.compose", paper="$last.results[2]"), tier=Tier.LOCAL)
    found = interpreter.interpret(text, nothing(held_back_by_needs=("notes.compose",)), registry,
                                  runtime, frame=frame(results=PAPERS))  # fmt: skip
    assert found.kind == "none" and found.withheld == "notes.compose"


def test_a_framed_reading_is_not_cut_short_by_the_download_template(registry) -> None:
    """'get notepad up for me' had the paper-or-repository template; the frame's reader reads it."""
    text = "get notepad up for me"
    assert interpreter.download_reply(text) is not None  # frameless: the template, as before
    runtime = Scripted(reading("app.open", application="Notepad"))
    found = interpreter.interpret(text, nothing(), registry, runtime,
                                  frame=frame(text, installed={"notepad": "Notepad"}))  # fmt: skip
    assert found.kind == "capability" and dict(found.arguments) == {"application": "notepad"}


# ------------------------------------------------------------------ on the request path
def test_the_request_path_reads_with_the_frame_and_names_the_result_it_used(
    registry, monkeypatch, tmp_path
) -> None:
    """After a search, "make notes from the second paper": the reader is given the frame (the
    results' count, never their words), points at $last.results[2], and vesper fills the paper's
    id by rule and records where it came from; the gate still asks (a model's choice)."""
    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok
    from test_interpreter import request
    from vesper.core.resolver import Resolver
    from vesper.memory.traces import TraceRecord, TraceStore, TraceWriter

    held = nothing(held_back_by_needs=("notes.compose",), held_back_fired=("notes.compose",))
    monkeypatch.setattr(Resolver, "resolve", lambda self, text, vector, **kw: held)
    results = {"results": [{"title": "Mixtral of Experts", "arxiv_id": "2401.04088"},
                           {"title": "Switch Transformers", "arxiv_id": "2101.03961"}]}  # fmt: skip
    asked = []
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        world = SimpleNamespace(writer=writer, store=store, tmp=tmp_path)
        earlier = TraceRecord(entry_point="cli", raw_text="search arxiv for mixture of experts",
                              matched_capability="arxiv.search", resolution_path="embedding",
                              outcome="executed", route="tool",
                              output_text=json.dumps(results))  # fmt: skip
        earlier.session_id = earlier.id
        writer.submit(earlier)
        writer.flush()
        recorder = Recorder({GEMINI_HOST: ok(reading("notes.compose", paper="$last.results[2]")),
                             GROQ_HOST: ok("{}")})  # fmt: skip
        outcome = request(world, registry, "make notes from the second paper", recorder,
                          confirm=lambda gate: asked.append(gate) or False)  # fmt: skip
        row = store.get(outcome.trace_id)
    sent = "".join(r.content.decode("utf-8") for r in recorder.requests)
    first = recorder.requests[0].content.decode("utf-8")  # never a repair turn's echo
    assert "2 items" in first and "$last.results[2]" in first  # the frame went with it ...
    assert "Switch Transformers" not in sent and "2101.03961" not in sent  # ... never a result
    assert outcome.resolution.capability.id == "notes.compose"
    assert outcome.extraction.params["paper"] == "arXiv:2101.03961"
    assert asked and outcome.status == "declined"  # a model's choice that sends: asked first
    bound = [b for b in outcome.references if b.kind == "result"]
    assert [(b.parameter, b.value, b.rung, b.from_trace) for b in bound] == [
        ("paper", "arXiv:2101.03961", "last.results[2]", earlier.id)
    ]
    detail = row["decision_detail"]
    assert detail["interpreter"]["prompt"] == "interpret-4"
    assert detail["interpreter"]["frame"]["results"] == 2
    assert detail["interpreter"]["sources"] == {"paper": "results[2]"}
    assert "7_frame" in row["latency_by_stage"]


def test_a_value_from_a_private_result_makes_the_request_as_private(
    registry, monkeypatch, tmp_path
) -> None:
    """Results kept from a private request (a HIGH search) show only their count, but the value
    the reader points at is that request's: the request takes its level (as a file's source
    floor does), so nothing that may only see NORMAL sends it (found reviewing talk step 3)."""
    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok
    from test_interpreter import request
    from vesper.core.resolver import Resolver
    from vesper.memory.traces import TraceRecord, TraceStore, TraceWriter

    held = nothing(held_back_by_needs=("notes.compose",), held_back_fired=("notes.compose",))
    monkeypatch.setattr(Resolver, "resolve", lambda self, text, vector, **kw: held)
    results = {"results": [{"title": "Mixtral of Experts", "arxiv_id": "2401.04088"},
                           {"title": "Switch Transformers", "arxiv_id": "2101.03961"}]}  # fmt: skip
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        world = SimpleNamespace(writer=writer, store=store, tmp=tmp_path)
        earlier = TraceRecord(entry_point="cli", raw_text="search arxiv for mixture of experts",
                              matched_capability="arxiv.search", resolution_path="embedding",
                              outcome="executed", route="tool", sensitivity="HIGH",
                              output_text=json.dumps(results))  # fmt: skip
        earlier.session_id = earlier.id
        writer.submit(earlier)
        writer.flush()
        recorder = Recorder({GEMINI_HOST: ok(reading("notes.compose", paper="$last.results[2]")),
                             GROQ_HOST: ok("{}")})  # fmt: skip
        outcome = request(world, registry, "make notes from the second paper", recorder,
                          confirm=lambda gate: True)  # fmt: skip
        row = store.get(outcome.trace_id)
    assert outcome.extraction.params["paper"] == "arXiv:2101.03961"
    assert row["sensitivity"] == "HIGH"
    assert row["sensitivity_detail"]["frame_source"] == "HIGH"
    # notes.compose's steps may see only NORMAL: refused before a step runs, and nothing left but
    # the reader's own call, made before any value was chosen (the frame held only a count).
    assert outcome.status == "failed" and "may not see HIGH content" in row["error"]
    assert {r.url.host for r in recorder.requests} == {GEMINI_HOST}
