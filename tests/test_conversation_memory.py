"""The conversation memory (2026-10-16, memory/conversation_memory.py): what a model is given of
the conversation so far and of related earlier ones, and what never leaves this machine.

Synthetic trace rows in scratch stores only; deterministic embedders; no provider is ever reached
(a recorder stands in for Gemini and Groq; conftest refuses the real local model).
"""

import json
import math
from types import SimpleNamespace

import pytest

from vesper.memory import conversation_memory as memory
from vesper.memory import sqlite as db
from vesper.memory.traces import TraceRecord, TraceStore, TraceWriter

NOW = 1_800_000_000.0
MODEL = "fake-memory@1"


def unit(*values):
    raw = list(values) + [0.0] * (384 - len(values))
    norm = math.sqrt(sum(v * v for v in raw)) or 1.0
    return [v / norm for v in raw]


SAME = unit(1.0, 0.0)  # the question's own direction
NEAR = unit(1.0, 0.6)  # cosine 0.86: related, not the same question (memory.SAME)
AGAIN = unit(1.0, 0.1)  # cosine 0.995: the same question asked again
FAR = unit(0.0, 1.0)  # cosine 0.0: unrelated


def answered(text, answer, *, ts, entry_point="ui", tier="hosted", sensitivity="NORMAL", **extra):
    return TraceRecord(entry_point=entry_point, raw_text=text, output_text=answer, ts=ts,
                       route="model", outcome="answered", executed="gemini/flash-lite", tier=tier,
                       sensitivity=sensitivity, **extra)  # fmt: skip


def ran(text, capability, *, ts, entry_point="ui", outcome="executed"):
    return TraceRecord(entry_point=entry_point, raw_text=text, ts=ts, route="tool",
                       outcome=outcome, executed=f"{capability}@1.0.0",
                       matched_capability=capability, output_text='{"artifact": "C:/x.docx"}',
                       sensitivity="NORMAL")  # fmt: skip


def write(path, *records, vectors=None):
    vectors = vectors or {}
    with TraceWriter(path) as writer:
        for record in records:
            vector = vectors.get(record.raw_text)
            writer.submit(record, vector=vector, vector_model=MODEL if vector else None)
    return path


@pytest.fixture
def store(tmp_path):
    return tmp_path / "traces.sqlite"


def assemble(path, *, entry_point="ui", local=False, vector=SAME, settings=None, now=NOW):
    conn = db.connect(path, read_only=True)
    try:
        return memory.assemble(conn, entry_point=entry_point, now=now, vector=vector,
                               vector_model=MODEL, local=local,
                               settings=settings or memory.Settings())  # fmt: skip
    finally:
        conn.close()


def contents(context):
    return [m["content"] for m in context.pairs]


# ------------------------------------------------------------------ what a conversation is
def test_the_last_turns_of_this_conversation_are_given_oldest_first_as_a_chat(store):
    write(store, answered("what is a b-tree", "A balanced search tree.", ts=NOW - 300),
          answered("and a heap?", "A tree ordered by priority.", ts=NOW - 120))  # fmt: skip
    context = assemble(store)
    assert [m["role"] for m in context.pairs] == ["user", "assistant", "user", "assistant"]
    assert contents(context) == ["what is a b-tree", "A balanced search tree.", "and a heap?",
                                 "A tree ordered by priority."]  # fmt: skip
    assert context.withheld == 0 and context.system is None


def test_thirty_quiet_minutes_end_a_conversation_and_other_front_doors_are_their_own(store):
    write(store,
          answered("old topic", "old answer", ts=NOW - memory.GAP_S - 600),
          answered("typed in the terminal", "terminal answer", ts=NOW - 60, entry_point="shell"),
          answered("spoken on the page", "page answer", ts=NOW - 30,
                   entry_point="ui_voice"))  # fmt: skip
    context = assemble(store, vector=FAR)
    assert contents(context) == ["spoken on the page", "page answer"]  # typed and spoken: one
    terminal = assemble(store, entry_point="cli", vector=FAR)
    assert contents(terminal) == ["typed in the terminal", "terminal answer"]
    assert assemble(store, entry_point="trigger:downloads.new_pdf") is None


def test_imported_history_shadows_attempts_and_vespers_own_commands_are_not_turns(store):
    write(store,
          TraceRecord(entry_point="import:chatgpt", is_bootstrap=True, raw_text="imported",
                      output_text="x", outcome="answered", ts=NOW - 50),
          answered("a shadow", "x", ts=NOW - 40, is_shadow=True),
          TraceRecord(entry_point="cli", raw_text="vesper corpus index", executed="corpus.index",
                      outcome="executed", ts=NOW - 30),
          TraceRecord(entry_point="cli", raw_text="vesper undo", executed="vesper.undo",
                      outcome="undone", ts=NOW - 20))  # fmt: skip
    assert assemble(store, entry_point="cli") is None


def test_start_a_new_conversation_begins_one(store):
    write(store, answered("before the reset", "x", ts=NOW - 200),
          TraceRecord(entry_point="ui", raw_text="start a new conversation", ts=NOW - 100,
                      route="model", outcome="answered", executed=memory.RESET),
          answered("after it", "y", ts=NOW - 50))  # fmt: skip
    conn = db.connect(store, read_only=True)
    found = memory.read(conn, "ui", NOW)
    conn.close()
    assert [t.question for t in found.current] == ["after it"] and found.reset_at
    assert [[t.question for t in group] for group in found.earlier] == [["before the reset"]]
    context = assemble(store, vector=FAR)
    assert contents(context) == ["after it", "y"]


@pytest.mark.parametrize("text", [
    "start a new conversation", "let's start over", "new chat", "Okay, start a fresh chat.",
    "clear the context", "reset our conversation", "can we start a new topic please",
])  # fmt: skip
def test_the_words_that_start_a_new_conversation(text):
    assert memory.starts_new_conversation(text)


@pytest.mark.parametrize("text", [
    "start a new document", "start the download over again", "what is a new conversation",
    "start excel", "clear the cache folder", "open a new chat window in teams",
])  # fmt: skip
def test_and_the_words_that_do_not(text):
    assert not memory.starts_new_conversation(text)


# ------------------------------------------------------------------ what never leaves
def test_only_words_that_already_went_to_a_hosted_model_go_to_one_again(store):
    write(store,
          answered("what is a b-tree", "A balanced tree.", ts=NOW - 500),
          ran("convert report.pdf to word", "doc.convert", ts=NOW - 400),
          answered("my blood pressure is high, is that bad", "See a doctor.", ts=NOW - 300,
                   sensitivity="HIGH", tier="local"),
          answered("offline question", "answered here", ts=NOW - 200, tier="local"),
          answered("what is a heap", "A priority tree.", ts=NOW - 100))  # fmt: skip
    context = assemble(store, vector=FAR)
    sent = " ".join(contents(context))
    assert "what is a b-tree" in sent and "what is a heap" in sent
    for private in ("report.pdf", "blood pressure", "See a doctor", "offline question",
                    "answered here"):  # fmt: skip
        assert private not in sent
    assert "(vesper ran doc.convert: done)" in sent
    assert context.withheld == 3 and len(context.shown) == 2
    detail = json.dumps(context.as_trace_detail())
    assert "b-tree" not in detail and "heap" not in detail  # ids and numbers only


def test_a_run_of_turns_not_shown_is_one_short_pair_and_the_chat_still_alternates(store):
    write(store, ran("convert a.pdf to word", "doc.convert", ts=NOW - 300),
          ran("search my files for invoice", "fs.search", ts=NOW - 200),
          answered("what is a b-tree", "A balanced tree.", ts=NOW - 100))  # fmt: skip
    context = assemble(store, vector=FAR)
    roles = [m["role"] for m in context.pairs]
    assert roles == ["user", "assistant", "user", "assistant"]
    assert context.pairs[0]["content"] == memory.NOT_SHOWN_MANY
    assert context.pairs[1]["content"] == (
        "(vesper ran doc.convert: done) (vesper ran fs.search: done)"
    )


def test_when_only_the_local_model_answers_every_turns_words_are_used(store):
    write(store, ran("convert report.pdf to word", "doc.convert", ts=NOW - 200),
          answered("my blood pressure is high", "See a doctor.", ts=NOW - 100,
                   sensitivity="HIGH", tier="local"))  # fmt: skip
    context = assemble(store, local=True, vector=FAR)
    sent = " ".join(contents(context))
    assert "convert report.pdf to word" in sent and "See a doctor." in sent
    assert context.withheld == 0 and context.local


# ------------------------------------------------------------------ results as words (talk M1)
def found(text, capability, result, *, ts, outcome="executed", route="tool", sensitivity="NORMAL"):
    """A capability's turn as its row holds it: the result as the executor encodes it."""
    return TraceRecord(entry_point="ui", raw_text=text, ts=ts, route=route, outcome=outcome,
                       executed=f"{capability}@1.0.0", matched_capability=capability,
                       output_text=json.dumps(result, ensure_ascii=False, sort_keys=True),
                       sensitivity=sensitivity)  # fmt: skip


def paper(number, title):
    return {"title": title, "url": f"https://arxiv.org/abs/{number}", "arxiv_id": number,
            "detail": "A. Author, B. Author (2023-05-01)", "published": "2023-05-01",
            "summary": "We study " + "a long abstract sentence " * 20}  # fmt: skip


SEARCH = {"query": "diffusion transformers", "source": "arxiv", "count": 10, "matched": "phrase",
          "results": [paper(f"2306.0{n:04d}", f"Paper number {n} on diffusion") for n in
                      range(1, 11)]}  # fmt: skip


def test_a_tools_result_reaches_the_local_model_as_words(store):
    write(store, found("search arxiv for diffusion transformers", "arxiv.search", SEARCH,
                       ts=NOW - 100))  # fmt: skip
    context = assemble(store, local=True, vector=FAR)
    said = context.pairs[1]["content"]
    assert said.startswith("(vesper ran arxiv.search: done)")
    # every item of a ten-item search, numbered as the reader's $last.results[N], title first
    for n in range(1, 11):
        assert f"\n{n}. Paper number {n} on diffusion" in said
    assert "2306.00007" in said and "{" not in said  # words, not the row's JSON
    assert context.results == (context.current[0],)


def test_a_tools_result_never_reaches_a_hosted_model(store):
    write(store, found("search arxiv for diffusion transformers", "arxiv.search", SEARCH,
                       ts=NOW - 200),
          answered("what is a b-tree", "A balanced tree.", ts=NOW - 100))  # fmt: skip
    context = assemble(store, vector=FAR)
    sent = " ".join(contents(context))
    assert "(vesper ran arxiv.search: done)" in sent
    assert "Paper number" not in sent and "2306.0" not in sent and "diffusion" not in sent
    assert context.results == ()


def test_a_long_result_is_cut_to_size_and_says_what_was_left_out(store):
    many = dict(SEARCH, count=40, results=[paper(f"2401.{n:05d}", "T" * 400) for n in range(40)])
    write(store, found("search arxiv for anything", "arxiv.search", many, ts=NOW - 100))
    said = assemble(store, local=True, vector=FAR).pairs[1]["content"]
    words = said.split("\n", 1)[1]
    assert len(words) <= memory.RESULT_CHARS + 4
    assert "2401.00000" in words  # the first item, its title cut but its id kept
    assert f"and {40 - memory.RESULT_ITEMS} more" in words or words.endswith(" ...")


def test_only_a_run_that_finished_gives_its_result(store):
    write(store, found("search arxiv for diffusion transformers", "arxiv.search", SEARCH,
                       ts=NOW - 100, outcome="failed"))  # fmt: skip
    said = " ".join(contents(assemble(store, local=True, vector=FAR)))
    assert "Paper number" not in said and "it did not work" in said


def test_a_result_that_is_not_json_is_given_as_written(store):
    write(store, TraceRecord(entry_point="ui", raw_text="what is my battery percentage",
                             ts=NOW - 100, route="tool", outcome="executed",
                             executed="system.power_status@1.0.0",
                             output_text="The battery is at 23%, discharging."))  # fmt: skip
    said = assemble(store, local=True, vector=FAR).pairs[1]["content"]
    assert said.endswith("The battery is at 23%, discharging.")


def test_what_an_action_did_reaches_the_local_model(store):
    did = {"planned": 1, "folders_created": 1, "applied": ["made folder C:/Work/atlas-notes"],
           "skipped": [], "journal": "j-1"}  # fmt: skip
    write(store, found("make a folder atlas-notes in C:/Work", "fs.make_folder", did,
                       ts=NOW - 100, route="action"))  # fmt: skip
    said = assemble(store, local=True, vector=FAR).pairs[1]["content"]
    assert said.startswith("(vesper ran fs.make_folder: done)")
    assert "made folder C:/Work/atlas-notes" in said and "folders_created: 1" in said


def test_the_local_models_window_bounds_its_conversation_newest_kept(store):
    """Results as words fill the conversation faster: for the local model (4,096 tokens in all,
    1,024 of them the answer's) the turns are held to LOCAL_TOKENS, the oldest going first whole,
    so its prompt is never larger than the largest one before results were given."""
    from vesper.capabilities.models.pagesummary import tokens_at_most

    runs = [found(f"search arxiv for topic {n}", "arxiv.search", dict(SEARCH, query=f"topic {n}"),
                  ts=NOW - 900 + n * 60) for n in range(8)]  # fmt: skip
    write(store, *runs)
    context = assemble(store, local=True, vector=FAR)
    assert tokens_at_most("\n".join(contents(context))) <= memory.LOCAL_TOKENS
    assert context.dropped > 0 and "search arxiv for topic 7" in contents(context)
    hosted = assemble(store, vector=FAR)  # notes alone: well under the window, nothing dropped
    assert hosted.dropped == 0


def test_the_trace_detail_counts_results_given_never_their_words(store):
    write(store, found("search arxiv for diffusion transformers", "arxiv.search", SEARCH,
                       ts=NOW - 100))  # fmt: skip
    detail = assemble(store, local=True, vector=FAR).as_trace_detail()
    assert detail["results"] == 1 and detail["version"] == "context-2"
    assert "Paper" not in json.dumps(detail) and "2306" not in json.dumps(detail)


# ------------------------------------------------------------------ sizes and settings
def test_the_buffer_keeps_the_last_n_turns_and_cuts_long_answers(store):
    long_answer = "word " * 2000
    write(store, *(answered(f"question {i}", f"answer {i}", ts=NOW - 1000 + i * 10)
                   for i in range(12)),
          answered("the long one", long_answer, ts=NOW - 50))  # fmt: skip
    context = assemble(store, vector=FAR, settings=memory.Settings(turns=4))
    questions = [m["content"] for m in context.pairs if m["role"] == "user"]
    assert questions == ["question 9", "question 10", "question 11", "the long one"]
    assert context.dropped == 9
    assert len(context.pairs[-1]["content"]) <= memory.ANSWER_CHARS + 4
    assert context.pairs[-1]["content"].endswith(" ...")


def test_over_budget_the_oldest_turns_go_first_whole(store):
    big = "x " * (memory.ANSWER_CHARS // 2)
    write(store, *(answered(f"question {i} " + "y " * 500, big, ts=NOW - 1000 + i * 10)
                   for i in range(8)))  # fmt: skip
    context = assemble(store, vector=FAR)
    assert sum(len(c) for c in contents(context)) <= memory.CURRENT_CHARS
    assert context.dropped > 0
    questions = [m["content"] for m in context.pairs if m["role"] == "user"]
    assert questions[-1].startswith("question 7")


def test_memory_off_gives_nothing(store):
    write(store, answered("what is a b-tree", "A balanced tree.", ts=NOW - 100))
    assert assemble(store, settings=memory.Settings(enabled=False)) is None
    assert assemble(store, settings=memory.Settings(turns=0, earlier="off")) is None


def test_settings_are_read_back_and_bad_values_are_the_defaults(tmp_path):
    path = tmp_path / "conversation.json"
    memory.write_settings(memory.Settings(enabled=False, turns=3, sessions=9, earlier="local"),
                          path)  # fmt: skip
    assert memory.read_settings(path) == memory.Settings(False, 3, 9, "local")
    path.write_text(json.dumps({"enabled": "yes", "turns": 99, "sessions": True,
                                "earlier": "always"}), encoding="utf-8")  # fmt: skip
    assert memory.read_settings(path) == memory.Settings()
    assert memory.read_settings(tmp_path / "missing.json") == memory.Settings()


# ------------------------------------------------------------------ earlier conversations
def test_a_related_exchange_from_an_earlier_conversation_comes_back_labelled(store):
    write(store,
          answered("how do I index a sqlite table", "CREATE INDEX ...", ts=NOW - 86400),
          answered("what is the weather like", "Sunny.", ts=NOW - 80000),
          vectors={"how do I index a sqlite table": NEAR,
                   "what is the weather like": FAR})  # fmt: skip
    context = assemble(store, vector=SAME)
    assert context.pairs == () and context.system.startswith(memory.EARLIER_INTRO)
    assert "how do I index a sqlite table" in context.system and "weather" not in context.system
    assert len(context.earlier) == 1 and context.similarity[0] > memory.RELATED


def test_earlier_conversations_follow_the_owners_setting(store):
    write(store, answered("how do I index a sqlite table", "CREATE INDEX ...", ts=NOW - 86400),
          vectors={"how do I index a sqlite table": NEAR})  # fmt: skip
    assert assemble(store, settings=memory.Settings(earlier="off")) is None
    assert assemble(store, settings=memory.Settings(earlier="local")) is None
    assert assemble(store, local=True, settings=memory.Settings(earlier="local")).earlier
    assert assemble(store, settings=memory.Settings(sessions=0)) is None


def test_an_earlier_turn_whose_words_never_left_never_comes_back_to_a_hosted_model(store):
    write(store,
          answered("my salary is low, what should I do", "Ask for a raise.", ts=NOW - 86400,
                   sensitivity="HIGH", tier="local"),
          vectors={"my salary is low, what should I do": NEAR})  # fmt: skip
    assert assemble(store) is None
    assert "salary" in assemble(store, local=True).system


def test_only_the_last_n_conversations_are_searched(store):
    records, vectors = [], {}
    for i in range(4):  # four conversations, a day apart, oldest first
        text = f"conversation {i} question"
        records.append(answered(text, f"answer {i}", ts=NOW - (4 - i) * 86400))
        vectors[text] = NEAR
    write(store, *records, vectors=vectors)
    context = assemble(store, settings=memory.Settings(sessions=2))
    brought_back = [line for line in context.system.splitlines() if line.startswith("- ")]
    assert len(brought_back) == 2  # the two most recent earlier conversations, and no others
    assert "conversation 3 question" in context.system
    assert "conversation 2 question" in context.system
    assert "conversation 1" not in context.system and "conversation 0" not in context.system


def test_this_conversations_own_older_turns_can_come_back_by_meaning(store):
    write(store, answered("how do I index a sqlite table", "CREATE INDEX ...", ts=NOW - 900),
          *(answered(f"filler {i}", "x", ts=NOW - 800 + i * 10) for i in range(3)),
          vectors={"how do I index a sqlite table": NEAR})  # fmt: skip
    context = assemble(store, settings=memory.Settings(turns=3))
    assert "how do I index a sqlite table" in context.system
    assert all("sqlite" not in c for c in contents(context))


# ------------------------------------------------------------------ the lists stay in step
def test_vespers_own_commands_are_the_ones_metrics_counts_apart():
    from vesper.eval.metrics import OWN_COMMANDS

    # The one difference: the page's Continue row is counted apart by metrics, but the
    # conversation memory must read it to know which old conversation was picked up.
    assert set(memory.OWN_COMMANDS) | {memory.RESUME} == set(OWN_COMMANDS)


def test_every_front_door_a_person_uses_has_a_conversation():
    from vesper.eval.metrics import PERSON

    assert set(PERSON) <= set(memory.FAMILIES)
    for entry_point, family in memory.FAMILIES.items():
        assert entry_point in family and all(memory.FAMILIES[e] == family for e in family)


# ------------------------------------------------------------------ on the request path
@pytest.fixture(scope="module")
def registry():
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry

    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def world(tmp_path):
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        yield SimpleNamespace(writer=writer, store=store, tmp=tmp_path, now=NOW)


def ask(world, registry, text, recorder, *, entry_point="ui", advance=30.0, cache=None):
    from fakes import vault_with_keys
    from test_request_path import RealisticEmbedder
    from vesper.core.executor import Executor
    from vesper.core.model_registry import ladder
    from vesper.core.orchestrator import ModelAnswerer, run_request
    from vesper.safety.sensitivity import EgressGate
    from vesper.safety.undo import UndoJournal

    world.now += advance
    vault = vault_with_keys()
    with UndoJournal(world.tmp / "undo") as journal:
        outcome = run_request(
            text, registry=registry, embedder=RealisticEmbedder(),
            executor=Executor(runs_root=world.tmp / "runs"), writer=world.writer,
            store=world.store, gate=EgressGate(vault.redactor()), cwd=world.tmp,
            journal=journal, confirm=lambda gate: False, entry_point=entry_point,
            answerer=ModelAnswerer(ladder(), vault, recorder.client(), lambda piece: None),
            clock=lambda: world.now, cache=cache,
        )  # fmt: skip
    world.writer.flush()
    return outcome


def sent(recorder, index=-1):
    """The messages a model was sent, less the page's fixed canvas hint (core/canvas.HINT, a
    typed page answer's own instruction, pinned in tests/test_canvas.py) and the abilities line
    (tests/test_abilities_line.py): these tests are about what the conversation adds."""
    from vesper.core.canvas import HINT
    from vesper.core.selfmodel import ABILITIES_OPENING

    messages = json.loads(recorder.requests[index].content)["messages"]
    return [
        m
        for m in messages
        if m != {"role": "system", "content": HINT}
        and not (m["role"] == "system" and m["content"].startswith(ABILITIES_OPENING))
    ]


def test_a_follow_up_is_asked_with_the_conversation_so_far(world, registry):
    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok

    recorder = Recorder({GEMINI_HOST: ok("A balanced search tree."), GROQ_HOST: ok("x")})
    first = ask(world, registry, "what is a b-tree", recorder)
    assert first.status == "answered"
    assert [m["role"] for m in sent(recorder, 0)] == ["system", "user"]  # nothing said before
    second = ask(world, registry, "why is it balanced", recorder)
    messages = sent(recorder)
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "user"]
    assert messages[1]["content"] == "what is a b-tree"
    assert messages[2]["content"] == "A balanced search tree."
    assert messages[3] == {"role": "user", "content": "why is it balanced"}
    row = world.store.get(second.trace_id)
    assert row["decision_detail"]["conversation"]["turns"] == [first.trace_id]
    assert row["plan_json"]["conversation"] == {"turns": [first.trace_id], "earlier": []}
    assert "b-tree" not in json.dumps(row["decision_detail"]["conversation"])
    assert "7_conversation" in row["latency_by_stage"]


def test_a_tools_words_and_result_never_reach_a_hosted_model(world, registry):
    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok

    # A tool's turn as its row holds it (its words and its result never went to a model).
    world.writer.submit(ran("extract the text from C:/plans/garden-notes.pdf",
                            "pdf.extract_text", ts=world.now + 10))  # fmt: skip
    world.writer.flush()
    recorder = Recorder({GEMINI_HOST: ok("An answer."), GROQ_HOST: ok("x")})
    ask(world, registry, "what is a b-tree", recorder)
    whole = json.dumps(sent(recorder))
    assert "garden" not in whole and "x.docx" not in whole
    assert "(vesper ran pdf.extract_text: done)" in whole


def test_a_personal_turn_is_never_sent_again_to_a_hosted_model(world, registry):
    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok

    # A personal question the local model answered, as its row holds it (HIGH: the gate kept it
    # from every hosted model then, and the memory must not send it now).
    world.writer.submit(answered("my blood pressure is 150 over 95, is that bad",
                                 "See a doctor soon.", ts=world.now + 10, sensitivity="HIGH",
                                 tier="local"))  # fmt: skip
    world.writer.flush()
    recorder = Recorder({GEMINI_HOST: ok("An answer."), GROQ_HOST: ok("x")})
    ask(world, registry, "what is a b-tree", recorder)
    whole = json.dumps(sent(recorder))
    assert "blood pressure" not in whole and "doctor" not in whole
    assert "(vesper answered it on this machine)" in whole


def test_start_a_new_conversation_is_a_rule_and_the_next_answer_begins_afresh(world, registry):
    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok

    recorder = Recorder({GEMINI_HOST: ok("A balanced search tree."), GROQ_HOST: ok("x")})
    ask(world, registry, "what is a b-tree", recorder)
    calls = len(recorder.requests)
    reset = ask(world, registry, "start a new conversation", recorder)
    assert reset.status == "answered" and reset.reply == memory.NEW_CONVERSATION_REPLY
    assert len(recorder.requests) == calls  # no model, not even the interpreter
    row = world.store.get(reset.trace_id)
    assert row["executed"] == memory.RESET and row["route"] == "model"
    ask(world, registry, "what is a heap", recorder)
    assert [m["role"] for m in sent(recorder)] == ["system", "user"]


def test_an_answer_given_with_the_conversation_is_never_cached(world, registry):
    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok
    from vesper.memory.cache import AnswerCache

    recorder = Recorder({GEMINI_HOST: ok("Because of rotations."), GROQ_HOST: ok("x")})
    cache = AnswerCache(world.store)
    ask(world, registry, "what is a b-tree", recorder, cache=cache)
    follow = ask(world, registry, "why is it balanced", recorder, cache=cache)
    row = world.store.get(follow.trace_id)
    assert row["plan_json"]["cache"]["hit"] is None  # passed by, and said why
    assert row["plan_json"]["cache"]["reason"].startswith("in a conversation")
    calls = len(recorder.requests)
    # Another conversation, much later, with earlier conversations not searched: the same words
    # are asked afresh, never served the answer that depended on the first conversation.
    memory.write_settings(memory.Settings(earlier="off"))
    again = ask(world, registry, "why is it balanced", recorder, cache=cache,
                advance=memory.GAP_S * 4)  # fmt: skip
    assert len(recorder.requests) == calls + 1 and again.status == "answered"
    row = world.store.get(again.trace_id)
    assert row["route"] == "model" and row["plan_json"]["cache"]["hit"] is None


# ------------------------------------------------------------------ a follow-up to an answer
def test_a_follow_up_after_an_answer_goes_to_a_model_with_it(world, registry):
    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok

    recorder = Recorder({GEMINI_HOST: ok("Step one. Step two. Step three."), GROQ_HOST: ok("x")})
    first = ask(world, registry, "how do I make tea", recorder)
    outcome = ask(world, registry, "make it shorter", recorder)
    assert outcome.status == "answered" and outcome.route.route.value == "model"
    messages = sent(recorder)
    assert messages[1:3] == [
        {"role": "user", "content": "how do I make tea"},
        {"role": "assistant", "content": "Step one. Step two. Step three."},
    ]
    row = world.store.get(outcome.trace_id)
    assert row["decision_detail"]["follow_up"] == {"answer": first.trace_id, "local_only": False}
    assert "follow-up" in row["decision_detail"]["route_reason"]


def test_without_an_answer_in_focus_a_follow_up_is_routed_as_before(world, registry):
    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok

    recorder = Recorder({GEMINI_HOST: ok("x"), GROQ_HOST: ok("x")})
    outcome = ask(world, registry, "make it shorter", recorder)  # nothing said before
    assert outcome.route.route.value == "wish" and recorder.requests == []
    # After a tool's run, not an answer: still as before.
    world.writer.submit(ran("convert a.pdf to word", "doc.convert", ts=world.now + 5))
    world.writer.flush()
    again = ask(world, registry, "make it shorter", recorder)
    assert again.route.route.value == "wish" and recorder.requests == []


def test_with_the_memory_off_a_follow_up_is_routed_as_before(world, registry):
    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok

    recorder = Recorder({GEMINI_HOST: ok("Step one."), GROQ_HOST: ok("x")})
    ask(world, registry, "how do I make tea", recorder)
    memory.write_settings(memory.Settings(enabled=False))
    outcome = ask(world, registry, "make it shorter", recorder)
    assert outcome.route.route.value == "wish"


def test_do_the_same_after_an_answer_is_about_the_answer_not_a_tools_repeat(world, registry):
    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok

    world.writer.submit(ran("convert a.pdf to word", "doc.convert", ts=world.now + 5))
    world.writer.flush()
    recorder = Recorder({GEMINI_HOST: ok("In Python: print('hi')"), GROQ_HOST: ok("x")})
    ask(world, registry, "how do I print hello in python", recorder)
    outcome = ask(world, registry, "do the same for java", recorder)
    assert outcome.status == "answered" and outcome.route.route.value == "model"
    assert outcome.resolution.path.value != "session"  # never the doc.convert run, repeated


def test_a_follow_up_to_a_personal_answer_never_leaves_this_machine(world, registry):
    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok

    world.writer.submit(answered("my blood pressure is high, what should I eat", "Less salt.",
                                 ts=world.now + 5, sensitivity="HIGH", tier="local"))  # fmt: skip
    world.writer.flush()
    recorder = Recorder({GEMINI_HOST: ok("x"), GROQ_HOST: ok("x")})
    outcome = ask(world, registry, "make it shorter", recorder)
    assert recorder.requests == []  # the local model is refused in tests: nothing is sent
    assert outcome.status == "blocked" and "personal answer" in outcome.reason
    row = world.store.get(outcome.trace_id)
    assert row["decision_detail"]["follow_up"]["local_only"] is True


def test_a_close_call_held_back_is_put_to_the_person_when_nothing_settles_it(
    world, registry, monkeypatch
):
    """Found 2026-10-16: offline, a close call held back for the model's reading was never put
    to the person. Now the person picks, as they would have at the start."""
    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok
    from vesper.core.enums import ResolutionPath
    from vesper.core.resolver import Resolution, Resolver, Verdict

    seen = []

    def resolve(self, text, vector, **kw):
        seen.append(self.disambiguator is not None)
        return Resolution(Verdict.CLARIFY, ResolutionPath.CLARIFY, "too close")

    monkeypatch.setattr(Resolver, "resolve", resolve)
    from fakes import vault_with_keys
    from test_request_path import RealisticEmbedder
    from vesper.core.executor import Executor
    from vesper.core.model_registry import ladder
    from vesper.core.orchestrator import ModelAnswerer, run_request
    from vesper.safety.sensitivity import EgressGate
    from vesper.safety.undo import UndoJournal

    vault = vault_with_keys()
    recorder = Recorder({GEMINI_HOST: ok("x"), GROQ_HOST: ok("x")})
    chooser = SimpleNamespace(choose=lambda text, cands: None, path="clarify")
    with UndoJournal(world.tmp / "undo") as journal:
        run_request(
            "find a paper about attention", registry=registry, embedder=RealisticEmbedder(),
            executor=Executor(runs_root=world.tmp / "runs"), writer=world.writer,
            store=world.store, gate=EgressGate(vault.redactor()), cwd=world.tmp,
            journal=journal, confirm=lambda gate: False, entry_point="shell",
            answerer=ModelAnswerer(ladder(), vault, recorder.client(), lambda piece: None),
            understand=True, offline=True, disambiguator=chooser,
        )  # fmt: skip
    assert seen == [False, True]  # held back first, then put to the person


def test_the_same_question_asked_again_is_the_caches_never_context(store):
    """An earlier exchange that asks the same thing (cosine >= SAME, the answer cache's own bar)
    is never given as context: the cache serves it, and the model would only echo it."""
    write(store, answered("how do I index a sqlite table", "CREATE INDEX ...", ts=NOW - 86400),
          vectors={"how do I index a sqlite table": AGAIN})  # fmt: skip
    assert assemble(store, vector=SAME) is None


def test_the_same_bar_is_the_answer_caches():
    from vesper.memory.cache import SIMILARITY

    assert memory.SAME == SIMILARITY


# ------------------------------------------------------------------ vesper memory context
def test_vesper_memory_context_shows_and_changes_the_settings(capsys):
    from vesper.cli.main import main

    assert main(["memory", "context"]) == 0
    assert "Conversation memory is on" in capsys.readouterr().out
    assert main(["memory", "context", "--turns", "4", "--earlier", "local"]) == 0
    shown = capsys.readouterr().out
    assert "the last 4 turns" in shown and "only when the model on this machine" in shown
    assert memory.read_settings() == memory.Settings(turns=4, earlier="local")
    assert main(["memory", "context", "off"]) == 0
    assert "Conversation memory is off" in capsys.readouterr().out
    assert main(["memory", "context", "--turns", "99"]) == 2  # out of range: refused, unchanged
    assert memory.read_settings() == memory.Settings(enabled=False, turns=4, earlier="local")


@pytest.mark.parametrize("text", [
    "make it shorter", "say that again", "go on", "now in python", "put that in a table",
    "make it more formal", "give me an example", "expand on point 3", "list the steps",
    "do the same for java", "more detail please", "thank you", "can you explain that more simply",
    "okay, now make it funnier", "make the text shorter", "rewrite the text more formally",
    "what about the second one", "explain it like I'm five", "give me two more examples",
])  # fmt: skip
def test_follow_ups_to_an_answer_are_read_as_such(text):
    assert memory.follows_up(text)


@pytest.mark.parametrize("text", [
    "send it to ravi@example.com", "open it", "delete that", "turn it off", "save it",
    "book a flight to delhi", "open spotify", "what is the capital of france",
    "remind me to call mom", "convert report.pdf to word", "email this report to my manager",
    "share it on bluesky", "start a new conversation", "what are my reminders", "x " * 200,
])  # fmt: skip
def test_and_other_requests_are_not(text):
    assert not memory.follows_up(text)


# ------------------------------------------------------------------ the gate reads it again
# 2026-12-08: only the stored request's level was read, never the answer's words. An answer the
# gate rates above NORMAL (a model wrote an email address in it; the rules learnt a new kind since)
# went back as context, and the gate then refused the whole next question, however ordinary.
HELD = "Write to the maintainers at help.desk@example-tools.org and they will answer."


def test_an_answer_the_gate_would_refuse_does_not_block_the_next_question(world, registry):
    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok

    world.writer.submit(answered("who maintains that tool", HELD, ts=world.now + 10))
    world.writer.flush()
    recorder = Recorder({GEMINI_HOST: ok("A balanced tree."), GROQ_HOST: ok("x")})
    outcome = ask(world, registry, "what is a b-tree", recorder)
    assert outcome.status == "answered" and len(recorder.requests) == 1
    assert "example-tools" not in json.dumps(sent(recorder))
    detail = world.store.get(outcome.trace_id)["decision_detail"]["conversation"]
    assert detail["withheld"] == 1 and detail["shown"] == 0


def test_a_question_or_answer_above_normal_today_is_a_note_to_a_hosted_model_only(store):
    write(store, answered("who maintains that tool", HELD, ts=NOW - 300),
          answered("mail help.desk@example-tools.org?", "Yes.", ts=NOW - 200),
          answered("and a heap?", "A tree ordered by priority.", ts=NOW - 100))  # fmt: skip
    hosted = assemble(store)
    assert hosted.withheld == 2 and "example-tools" not in " ".join(contents(hosted))
    assert contents(hosted)[-2:] == ["and a heap?", "A tree ordered by priority."]
    assert contents(hosted)[1] == "(a model answered it) (a model answered it)"  # a hosted one
    local = assemble(store, local=True)
    assert local.withheld == 0 and HELD in contents(local)


def test_an_earlier_exchange_above_normal_today_gives_its_place_to_the_next(store):
    day = 24 * 3600
    texts = ["kept one", "kept two", "kept three"]
    write(store, answered("the held one", HELD, ts=NOW - day),
          *(answered(text, f"answer to {text}", ts=NOW - day + 10 * i)
            for i, text in enumerate(texts, 1)),
          vectors={"the held one": NEAR, **dict.fromkeys(texts, unit(1.0, 0.65))})  # fmt: skip
    hosted = assemble(store)
    assert "example-tools" not in hosted.system
    assert all(text in hosted.system for text in texts)
    assert "example-tools" in assemble(store, local=True).system


def test_a_follow_up_to_an_answer_the_gate_would_refuse_stays_here(world, registry):
    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok

    world.writer.submit(answered("who maintains that tool", HELD, ts=world.now + 5))
    world.writer.flush()
    recorder = Recorder({GEMINI_HOST: ok("x"), GROQ_HOST: ok("x")})
    outcome = ask(world, registry, "make it shorter", recorder)
    assert recorder.requests == []
    assert world.store.get(outcome.trace_id)["decision_detail"]["follow_up"]["local_only"] is True
