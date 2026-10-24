"""Answers to questions of fact from the trusted sources, with citations (2026-10-24,
core/factual.py): the necessity gate, the citations, and the whole request path with recorded
models and recorded sources (nothing leaves)."""

import json
from types import SimpleNamespace

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.core import factual
from vesper.core.conversation import SpokenStream
from vesper.core.executor import Executor
from vesper.core.model_registry import ladder
from vesper.core.orchestrator import ModelAnswerer, run_request
from vesper.core.sources import LOOKUP_SOURCES
from vesper.memory.cache import AnswerCache
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.sensitivity import EgressGate

QUESTION = "what is the capital of testland"
EXCERPT = {"source": "wikipedia", "name": "Wikipedia", "title": "Exampleville",
           "url": "https://en.wikipedia.org/wiki/Exampleville",
           "text": "Exampleville is the capital of Testland."}  # fmt: skip


# ------------------------------------------------------------------ the gate
@pytest.mark.parametrize(("words", "topic", "chosen"), [
    ("what is the capital of burkina faso", "the capital of burkina faso", ("wikipedia",)),
    ("who wrote the critique of pure reason", "wrote the critique of pure reason", ("wikipedia",)),
    ("what is the speed of light", "the speed of light", ("wikipedia", "nist")),
    ("what is the molecular weight of caffeine", "the molecular weight of caffeine",
     ("wikipedia", "pubchem")),
    ("what is stoicism", "stoicism", ("wikipedia", "sep")),
    ("tell me about alan turing", "alan turing", ("wikipedia",)),
    ("can you tell me who invented the telephone", "invented the telephone", ("wikipedia",)),
    ("how many planets make up the solar system", "planets make up the solar system",
     ("wikipedia",)),
])  # fmt: skip
def test_a_question_of_fact_goes_to_the_sources_its_words_name(words, topic, chosen):
    need, why = factual.needed(words, on=LOOKUP_SOURCES)
    assert why == "" and need.topic == topic and need.sources == chosen


@pytest.mark.parametrize(("words", "why"), [
    ("what should I eat tonight", "about the person"),
    ("what is my battery level", "about the person"),
    ("who are you", "about the person"),
    ("how do I bake bread", "about the person"),
    ("how to tie a tie", "not asked as a question"),
    ("what is the best laptop for students", "advice"),
    ("what does this python error mean", "code"),
    ("what is 15% of 240", "arithmetic"),
    ("what's the weather today", "by the day"),
    ("when was it built", "what was said before"),
    ("what is this", "what was said before"),
    ("write a poem about the sea", "not asked as a question"),
    ("summarize the french revolution", "not asked as a question"),
    ("what\nis\nthis pasted", "pasted"),
])  # fmt: skip
def test_what_a_reference_cannot_settle_is_never_sent(words, why):
    need, reason = factual.needed(words, on=LOOKUP_SOURCES)
    assert need is None and why in reason


def test_with_every_source_switched_off_nothing_is_asked():
    assert factual.needed(QUESTION, on=())[0] is None


def test_an_answer_may_cite_only_what_it_was_given():
    assert factual.citation_problems("It is X [1][2].", 2) == []
    assert factual.citation_problems("It is X [3].", 2) == [
        "[3] is not one of the 2 excerpt(s) given"
    ]
    assert factual.citation_problems("The sources did not cover it; it is X.", 2) == []


def test_the_sources_are_shown_but_never_read_aloud():
    found = factual.FactualAnswer("answered", "It is Exampleville [1].", (EXCERPT,), (1,))
    shown = factual.render(found)
    assert shown.endswith(f"{factual.FOOTER}\n  [1] Wikipedia: Exampleville - {EXCERPT['url']}")
    said: list[str] = []
    stream = SpokenStream(said.append)
    stream.feed(shown)
    stream.finish()
    assert said and all("wikipedia.org" not in part and "From trusted" not in part for part in said)


# ------------------------------------------------------------------ through run_request
@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def world(tmp_path):
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        yield SimpleNamespace(writer=writer, store=store, tmp=tmp_path)


def asked_sources(found=(EXCERPT,)):
    calls: list[str] = []

    def wikipedia(topic, **_):
        calls.append(topic)
        return [dict(e) for e in found]

    return factual.References(("wikipedia",), within_s=2.0, clients={"wikipedia": wikipedia}), calls


def ask(world, registry, recorder, text=QUESTION, *, references=None, cache=None):
    from vesper.safety.undo import UndoJournal

    shown: list[str] = []
    vault = vault_with_keys()
    with UndoJournal(world.tmp / "undo") as journal:
        outcome = run_request(
            text, registry=registry, embedder=RealisticEmbedder(),
            executor=Executor(runs_root=world.tmp / "runs"), writer=world.writer,
            store=world.store, gate=EgressGate(vault.redactor()), cwd=world.tmp, journal=journal,
            confirm=lambda gate: False, cache=cache,
            answerer=ModelAnswerer(ladder(), vault, recorder.client(), shown.append),
            trusted_sources=references,
        )  # fmt: skip
    world.writer.flush()
    return outcome, "".join(shown)


def sent(recorder) -> str:
    return " ".join(request.content.decode("utf-8", "replace") for request in recorder.requests)


def test_a_question_of_fact_is_answered_from_the_sources_with_citations(world, registry):
    references, calls = asked_sources()
    recorder = Recorder({GEMINI_HOST: ok("The capital of Testland is Exampleville [1]."),
                         GROQ_HOST: ok("unused")})  # fmt: skip
    outcome, shown = ask(world, registry, recorder, references=references)
    assert outcome.status == "answered" and calls == ["the capital of testland"]
    assert "The capital of Testland is Exampleville [1]." in shown
    assert factual.FOOTER in shown and EXCERPT["url"] in shown
    assert "Exampleville is the capital of Testland." in sent(recorder)  # the excerpt went...
    assert QUESTION in sent(recorder)  # ...and the question as typed
    row = world.store.get(outcome.trace_id)
    assert row["route"] == "model" and row["outcome"] == "answered"
    detail = row["decision_detail"]["reference"]
    assert detail["use"] is True and detail["sources"] == ["wikipedia"] and detail["excerpts"] == 1
    assert detail["answer"]["status"] == "answered" and detail["answer"]["cited"] == [1]
    assert row["plan_json"]["reference"]["cited"] == [EXCERPT["url"]]
    assert "7_reference" in row["latency_by_stage"] and "13_referenced" in row["latency_by_stage"]
    assert "capital of Testland" not in json.dumps(row["decision_detail"])  # ids, never text
    children = world.store.children(outcome.trace_id)
    assert any(c["executed"] == f"referenced@{factual.PROMPT_VERSION}" for c in children)


def test_a_citation_of_an_excerpt_not_given_is_repaired_before_anything_is_shown(world, registry):
    import httpx

    from fakes import sse, text_events

    answers = iter(["It is Exampleville [4].", "It is Exampleville [1]."])

    def respond(request):
        body = sse(*text_events(next(answers), usage={"prompt_tokens": 5, "total_tokens": 9}))
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    references, _ = asked_sources()
    recorder = Recorder({GEMINI_HOST: respond, GROQ_HOST: ok("unused")})
    outcome, shown = ask(world, registry, recorder, references=references)
    assert outcome.status == "answered" and "[4]" not in shown and "Exampleville [1]" in shown


def test_when_the_sources_hold_nothing_the_answer_is_as_before(world, registry):
    references, calls = asked_sources(found=())
    recorder = Recorder({GEMINI_HOST: ok("Exampleville."), GROQ_HOST: ok("unused")})
    outcome, shown = ask(world, registry, recorder, references=references)
    assert outcome.status == "answered" and calls and factual.FOOTER not in shown
    row = world.store.get(outcome.trace_id)
    assert row["decision_detail"]["reference"]["excerpts"] == 0
    assert "reference" not in (row["plan_json"] or {})


def test_without_references_the_model_route_is_exactly_as_it_was(world, registry):
    recorder = Recorder({GEMINI_HOST: ok("Exampleville."), GROQ_HOST: ok("unused")})
    outcome, shown = ask(world, registry, recorder)
    row = world.store.get(outcome.trace_id)
    assert outcome.status == "answered" and "reference" not in row["decision_detail"]


def test_a_question_about_the_person_is_never_looked_up(world, registry):
    references, calls = asked_sources()
    recorder = Recorder({GEMINI_HOST: ok("Rest."), GROQ_HOST: ok("unused")})
    outcome, _ = ask(world, registry, recorder, "what should I do this weekend",
                     references=references)  # fmt: skip
    assert calls == []
    assert world.store.get(outcome.trace_id)["decision_detail"]["reference"]["use"] is False


def test_a_sourced_answer_is_never_served_from_the_cache(world, registry):
    references, calls = asked_sources()
    cache = AnswerCache(world.store)
    for _ in range(2):
        recorder = Recorder({GEMINI_HOST: ok("It is Exampleville [1]."), GROQ_HOST: ok("unused")})
        outcome, shown = ask(world, registry, recorder, references=references, cache=cache)
        assert outcome.status == "answered" and factual.FOOTER in shown
        assert recorder.requests  # asked again: never from the cache
    assert len(calls) == 2


def test_an_excerpt_the_gate_rates_above_normal_never_goes_to_a_model(world, registry):
    private = dict(EXCERPT, text="Write to someone@example.com for the capital.")
    references, _ = asked_sources(found=(EXCERPT, private))
    recorder = Recorder({GEMINI_HOST: ok("It is Exampleville [1]."), GROQ_HOST: ok("unused")})
    outcome, _ = ask(world, registry, recorder, references=references)
    assert "someone@example.com" not in sent(recorder)
    assert world.store.get(outcome.trace_id)["decision_detail"]["reference"]["withheld"] == 1


# ------------------------------------------------------------------ the slice and the command
def test_a_fact_is_found_whatever_separates_its_digits():
    from vesper.eval.factual import holds

    assert holds("c = 299 792 458 m/s", ["299792458"])
    assert holds("about 299,792,458 metres a second", ["299 792 458"])
    assert not holds("roughly 300,000 km/s", ["299792458"])
    assert holds("It was founded by Zeno: Stoicism.", ["Stoic"])


def test_the_committed_slice_sends_every_question_of_fact_and_keeps_every_other():
    from vesper.eval.factual import load_slice, score_gate

    scored = score_gate(load_slice())
    assert scored["keep_sent"] == [] and scored["ground"][0] == scored["ground"][1]


def test_the_owner_switches_sources_and_grounding_at_the_terminal(capsys):
    from vesper.cli.main import main
    from vesper.core import sources

    assert main(["sources", "off", "sep"]) == 0
    assert main(["sources", "grounding", "off"]) == 0
    assert sources.read_settings() == {"grounding": False, "off": ["sep"]}
    assert factual.for_session() is None
    assert main(["sources", "grounding", "on"]) == 0 and main(["sources", "on", "sep"]) == 0
    assert factual.for_session().on == LOOKUP_SOURCES
    assert main(["sources", "off", "no-such-source"]) == 1
    capsys.readouterr()
    assert main(["sources", "--all", "--json"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed["grounding"] is True and len(listed["sources"]) == len(sources.SOURCES)


def test_a_reply_that_only_says_the_sources_lack_it_is_sent_back_to_be_answered(world, registry):
    """ref-1 said only "the provided sources do not cover this" for 4 facts of 31 (2026-10-24)."""
    import httpx

    from fakes import sse, text_events

    answers = iter(["The provided sources do not cover this.", "Tungsten has the symbol W."])

    def respond(request):
        body = sse(*text_events(next(answers), usage={"prompt_tokens": 5, "total_tokens": 9}))
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    references, _ = asked_sources()
    recorder = Recorder({GEMINI_HOST: respond, GROQ_HOST: ok("unused")})
    outcome, shown = ask(world, registry, recorder, "which element has the symbol w",
                         references=references)  # fmt: skip
    assert outcome.status == "answered" and shown.strip() == "Tungsten has the symbol W."
