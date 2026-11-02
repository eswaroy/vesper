"""Past conversations, searchable (the owner's decision of 2026-10-04): the index
(memory/corpus/conversations.py), the recall rule and answer (core/past.py), retention, the
answer cache and the request path.

Synthetic trace rows in scratch stores only; a deterministic fake embedder; the local model is
a fake (conftest refuses the real one); no provider is ever reached.
"""

import hashlib
import json
from types import SimpleNamespace

import pytest

from vesper.core import past
from vesper.core.enums import Tier
from vesper.memory import sqlite as db
from vesper.memory.corpus import conversations
from vesper.memory.corpus.context import assemble
from vesper.memory.corpus.retrieve import Hit, Retrieval
from vesper.memory.corpus.store import CorpusStore
from vesper.memory.traces import TraceRecord, TraceWriter
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate

CARD = "4111 1111 1111 1111"  # Luhn-valid test number: CRITICAL by the gate's rules


class FakeEmbedder:
    model_name, dim = "fake-past@1", 8

    def __init__(self) -> None:
        self.texts = 0

    def embed(self, texts):
        self.texts += len(texts)
        return [[b / 255 for b in hashlib.sha256(t.encode()).digest()[:8]] for t in texts]


@pytest.fixture
def gate():
    return EgressGate(Redactor())


@pytest.fixture
def history(tmp_path):
    """A trace store holding past turns of every kind the index must tell apart."""
    path = tmp_path / "traces.sqlite"
    rows = {
        "chatgpt": TraceRecord(entry_point="import:chatgpt", is_bootstrap=True, outcome="answered",
                               raw_text="why is my sqlite database locked",
                               output_text="Turn on WAL mode.", ts=1_740_000_000),
        "claude": TraceRecord(entry_point="import:claude", is_bootstrap=True, outcome="answered",
                              raw_text=f"is my card {CARD} safe to share",
                              output_text="Never share it.", ts=1_745_000_000),
        "voice": TraceRecord(entry_point="voice", raw_text="what is a b-tree",
                             outcome="answered", output_text="A balanced tree.",
                             ts=1_790_000_000),
        "tool": TraceRecord(entry_point="cli", raw_text="convert report.pdf to word",
                            outcome="executed", output_text=json.dumps({"artifact": "x.docx"}),
                            ts=1_790_000_100),
        "trigger": TraceRecord(entry_point="trigger:downloads.new_pdf", raw_text="index it",
                               outcome="executed", ts=1_790_000_200),
        "shadow": TraceRecord(entry_point="cli", raw_text="what is a heap", is_shadow=True,
                              outcome="answered", output_text="x", ts=1_790_000_300),
        "maintenance": TraceRecord(entry_point="cli", raw_text="vesper corpus index",
                                   executed="corpus.index", outcome="executed",
                                   ts=1_790_000_400),
    }  # fmt: skip
    with TraceWriter(path) as writer:
        for record in rows.values():
            writer.submit(record)
        writer.submit(TraceRecord(entry_point="cli", parent_id=rows["voice"].id,
                                  raw_text="an attempt row", ts=1_790_000_001))  # fmt: skip
    return path, rows


def connect(path):
    return db.connect(path, read_only=True)


# ------------------------------------------------------------------ what a past turn is
def test_turns_are_the_owners_questions_and_the_answers_given(history):
    path, rows = history
    conn = connect(path)
    try:
        found = {turn.trace_id: turn for turn in conversations.turns(conn)}
    finally:
        conn.close()
    assert set(found) == {rows[k].id for k in ("chatgpt", "claude", "voice", "tool")}
    assert found[rows["chatgpt"].id].source == "ChatGPT"
    assert found[rows["voice"].id].answer == "A balanced tree."
    assert found[rows["tool"].id].answer == ""  # a tool's result is data, not a reply


def test_a_turn_is_titled_by_its_date_where_and_question_and_long_answers_are_capped():
    turn = conversations.Turn("t1", 1_740_000_000, "ChatGPT", "how do I use pandas merge",
                              "x " * (conversations.MAX_ANSWER_CHARS + 500))  # fmt: skip
    pieces = conversations.pieces(turn)
    assert pieces[0].where == (f"{turn.day} (ChatGPT)", "how do I use pandas merge")
    assert pieces[0].text.startswith("You asked: how do I use pandas merge")
    assert "(the answer continues)" in pieces[-1].text


# ------------------------------------------------------------------ the index
def test_sync_indexes_every_turn_local_only_and_masked_then_reads_only_new_ones(
    history, tmp_path, gate
):
    path, rows = history
    embedder = FakeEmbedder()
    conn = connect(path)
    try:
        with CorpusStore(tmp_path / "past.sqlite") as store:
            first = conversations.sync(store, conn, embedder, gate)
            assert (first.turns, first.added) == (4, 4)
            chunks = store.conn.execute("SELECT text, local_only FROM corpus_chunks").fetchall()
            assert chunks and all(local_only == 1 for _, local_only in chunks)
            assert all(CARD not in text for text, _ in chunks)  # CRITICAL masked before storing
            embedded = embedder.texts
            again = conversations.sync(store, conn, embedder, gate)
            assert (again.added, again.unchanged) == (0, 4) and embedder.texts == embedded
            assert store.integrity()["chunks_without_vector"] == 0
    finally:
        conn.close()


def test_a_turn_whose_trace_has_gone_leaves_the_index(history, tmp_path, gate):
    path, rows = history
    index = tmp_path / "past.sqlite"
    conn = connect(path)
    try:
        with CorpusStore(index) as store:
            conversations.sync(store, conn, FakeEmbedder(), gate)
    finally:
        conn.close()
    writable = db.connect(path)
    try:
        writable.execute("DELETE FROM traces WHERE id = ?", (rows["chatgpt"].id,))
    finally:
        writable.close()
    conn = connect(path)
    try:
        with CorpusStore(index) as store:
            report = conversations.sync(store, conn, FakeEmbedder(), gate)
            assert report.removed == 1
            assert store.file(conversations.path_of(rows["chatgpt"].id)) is None
    finally:
        conn.close()


def test_forget_and_purge_reach_the_index(history, tmp_path, gate):
    from vesper.safety.retention import forget

    path, rows = history
    index = tmp_path / "past.sqlite"
    conn = connect(path)
    try:
        with CorpusStore(index) as store:
            conversations.sync(store, conn, FakeEmbedder(), gate)
    finally:
        conn.close()
    report = forget(path, rows["voice"].id, tmp_path / "backups", tmp_path / "runs", [],
                    trash=lambda p: None, conversations_path=index)  # fmt: skip
    assert report.conversation_chunks >= 1
    with CorpusStore(index) as store:
        assert store.file(conversations.path_of(rows["voice"].id)) is None
        assert store.file(conversations.path_of(rows["chatgpt"].id)) is not None


# ------------------------------------------------------------------ when the past is asked
@pytest.mark.parametrize(
    "text",
    [
        "what did I ask you about sqlite",
        "did I ever mention docker volumes",
        "you told me something about decorators",
        "what did you say about react state",
        "remind me what you said about my resume",
        "in our last conversation what did you recommend",
        "do you remember what I asked you yesterday",
    ],
)
def test_the_words_ask_about_the_past(text):
    assert past.asks_about_the_past(text)


@pytest.mark.parametrize(
    "text",
    [
        "what did I decide about the resolver floor",  # the owner's files, not the past
        "what is a b-tree",
        "convert report.pdf to word",
        "did the build pass",
        "tell me about attention",
        "what did the paper say about dropout",
    ],
)
def test_other_words_do_not(text):
    assert not past.asks_about_the_past(text)


# ------------------------------------------------------------------ answering about the past
def hit(chunk, distance, *, day="2025-03-14"):
    return Hit(chunk_id=chunk, source_path=conversations.path_of(chunk),
               title=f"conversation > {day} (ChatGPT) > why is my sqlite database locked",
               text="You asked: why is my sqlite database locked\n\nThe answer: WAL mode.",
               locator={"date": day, "source": "ChatGPT"}, sensitivity="NORMAL",
               local_only=True, score=0.03, bm25_rank=1, dense_rank=1,
               dense_distance=distance)  # fmt: skip


class FakeConversations:
    def __init__(self, *hits):
        self.hits = list(hits)

    def search(self, text, vector=None, k=5):
        return Retrieval(text, self.hits)


LOCAL = SimpleNamespace(tier=Tier.LOCAL, name="local")
HOSTED = SimpleNamespace(tier=Tier.HOSTED, name="gemini")


def answering(text, seen):
    def runtime_for(rungs):
        seen.append([r.name for r in rungs])
        result = SimpleNamespace(
            succeeded=True,
            value=text,
            blocked=None,
            error=None,
            config=SimpleNamespace(executed_id="local/qwen", tier=Tier.LOCAL),
        )
        return SimpleNamespace(
            complete=lambda *a, **k: SimpleNamespace(result=result, refused=None)
        )

    return runtime_for  # fmt: skip


def test_not_indexed_and_not_found_are_said_never_guessed():
    asked: list = []
    none = past.recall("what did I ask about x", None, None, providers=[LOCAL],
                       runtime_for=answering("x", asked))  # fmt: skip
    assert none.status == "not_indexed" and "vesper conversations index" in none.text
    far = past.recall("what did I ask about x", None, FakeConversations(hit("c1", 0.6)),
                      providers=[LOCAL], runtime_for=answering("x", asked))  # fmt: skip
    assert far.status == "not_found" and far.text == past.NOT_FOUND and asked == []


def test_only_the_local_model_reads_the_past_and_its_citations_are_listed():
    asked: list = []
    found = past.recall(
        "what did I ask you about sqlite", None, FakeConversations(hit("c1", 0.12)),
        providers=[HOSTED, LOCAL], runtime_for=answering("You asked about WAL mode [1].", asked),
    )  # fmt: skip
    assert asked == [["local"]]  # the hosted rung is never offered a past turn
    assert found.status == "answered" and "[1]" in found.text
    assert "2025-03-14 (ChatGPT)" in found.text


def test_without_a_local_model_the_matching_turns_are_listed():
    found = past.recall("what did I ask you about sqlite", None,
                        FakeConversations(hit("c1", 0.12)), providers=[HOSTED],
                        runtime_for=answering("x", []))  # fmt: skip
    assert found.status == "listed" and found.text.startswith("From our past conversations:")


def test_a_past_turn_never_enters_a_prompt_for_a_hosted_model():
    built = assemble("what did I ask", [hit("c1", 0.1), hit("c2", 0.2)], off_machine=True)
    assert built.used == () and len(built.withheld) == 2


# ------------------------------------------------------------------ the answer cache
def test_an_answer_from_the_past_is_never_served_by_the_cache(tmp_path):
    from vesper.memory.cache import AnswerCache
    from vesper.memory.traces import TraceStore, request_hash

    path = tmp_path / "t.sqlite"
    text = "what did I ask you about sqlite"
    with TraceWriter(path) as writer:
        writer.submit(TraceRecord(entry_point="cli", raw_text=text, route="model",
                                  outcome="answered", sensitivity="NORMAL",
                                  text_hash=request_hash(text, Redactor()),
                                  output_text="You asked about WAL [1].",
                                  plan_json={"past": {"turns": ["c1"]}}))  # fmt: skip
    with TraceStore(path) as store:
        lookup = AnswerCache(store).lookup(text, request_hash(text, Redactor()), None)
    assert lookup.hit is None


# ------------------------------------------------------------------ this conversation, by rule
@pytest.mark.parametrize(
    ("text", "start"),
    [
        ("what was my first question", 'Your first question in this conversation was "what is'),
        ("what is my first question?", 'Your first question in this conversation was "what is'),
        ("what did I just ask", 'Your last question was "convert'),
        ("what was my last question in this conversation", 'Your last question was "convert'),
        ("what have I asked so far", "In this conversation you asked:"),
    ],
)
def test_this_conversations_own_questions_are_answered_by_rule(text, start):
    turns = [
        {"id": "a", "ts": 1_790_000_000, "raw_text": "what is a b-tree"},
        {"id": "b", "ts": 1_790_000_060, "raw_text": "convert report.pdf to word"},
    ]
    assert past.asks_about_this_session(text) and past.recall_request(text)
    assert past.session_answer(text, turns).startswith(start)


def test_the_first_question_of_a_conversation_says_so():
    reply = past.session_answer("what was my first question", [])
    assert reply == "This is the first thing you've asked me in this conversation."


@pytest.mark.parametrize(
    ("text", "asks"),
    [
        ("remind me what you said about my resume", True),
        ("did I ever ask you about docker", True),
        ("forget everything we talked about", False),  # an instruction nothing does: a wish
        ("what did I ask you about sqlite before this", True),
        ("what is a b-tree", False),
    ],
)
def test_a_recall_request_asks_for_the_past_rather_than_mentioning_it(text, asks):
    assert past.recall_request(text) is asks


# ------------------------------------------------------------------ on the request path
@pytest.fixture(scope="module")
def registry():
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry

    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def world(tmp_path):
    from vesper.memory.traces import TraceStore

    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        yield SimpleNamespace(writer=writer, store=store, tmp=tmp_path)


def ask(world, registry, text, recorder, *, conversations=None, understand=True):
    from fakes import vault_with_keys
    from test_request_path import RealisticEmbedder
    from vesper.core.executor import Executor
    from vesper.core.model_registry import ladder
    from vesper.core.orchestrator import ModelAnswerer, run_request
    from vesper.safety.undo import UndoJournal

    vault = vault_with_keys()
    with UndoJournal(world.tmp / "undo") as journal:
        outcome = run_request(
            text, registry=registry, embedder=RealisticEmbedder(),
            executor=Executor(runs_root=world.tmp / "runs"), writer=world.writer,
            store=world.store, gate=EgressGate(vault.redactor()), cwd=world.tmp,
            journal=journal, confirm=lambda gate: False, entry_point="shell",
            answerer=ModelAnswerer(ladder(), vault, recorder.client(), lambda piece: None),
            understand=understand, conversations=conversations,
        )  # fmt: skip
    world.writer.flush()
    return outcome


class CatchingUp(FakeConversations):
    def catch_up(self, trace_conn, gate):
        return 0


def test_my_first_question_is_read_from_this_conversation_never_a_model(world, registry):
    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok

    recorder = Recorder({GEMINI_HOST: ok("A balanced tree."), GROQ_HOST: ok("x")})
    ask(world, registry, "what is a b-tree", recorder, understand=False)
    ask(world, registry, "what is a heap", recorder, understand=False)
    calls = len(recorder.hosts())
    outcome = ask(world, registry, "what was my first question", recorder)
    assert outcome.status == "answered"
    assert outcome.reply.startswith(
        'Your first question in this conversation was "what is a b-tree"'
    )
    assert len(recorder.hosts()) == calls  # no model was asked, not even the interpreter
    row = world.store.get(outcome.trace_id)
    assert row["executed"] == "past.session" and row["plan_json"]["past"]["session_turns"] == 2


def test_a_past_question_is_never_sent_to_a_hosted_model(world, registry):
    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok

    recorder = Recorder({GEMINI_HOST: ok("guess"), GROQ_HOST: ok("guess")})
    outcome = ask(world, registry, "remind me what you said about sqlite being locked", recorder,
                  conversations=CatchingUp(hit("c1", 0.12)))  # fmt: skip
    assert outcome.status == "answered" and recorder.hosts() == []
    # the local model is refused in tests: the matching turn is listed, without a model
    assert outcome.reply.startswith("From our past conversations:")
    row = world.store.get(outcome.trace_id)
    assert row["route"] == "model" and row["decision_detail"]["past"]["status"] == "listed"
    assert row["plan_json"] == {"past": {"turns": ["c1"], "sources": ["c1"]}}


def test_a_past_question_with_nothing_indexed_says_how_never_guesses(world, registry):
    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok

    recorder = Recorder({GEMINI_HOST: ok("guess"), GROQ_HOST: ok("guess")})
    outcome = ask(world, registry, "what did you tell me about decorators", recorder)
    assert "vesper conversations index" in outcome.reply and recorder.hosts() == []


# ------------------------------------------------------------------ 2026-10-09: the recall fix
# Diagnosed on the owner's own history, content-free (assistant-capabilities handover 4.6): of
# 11 live requests that looked like recall, 9 fired no cue and fell to a generic model answer,
# 7 of which claimed no memory; 5 of the 9 opened "do you remember". One case per shape added.
@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("do you remember my first question", "session"),  # the brief's own example
        ("what was the first thing I asked you", "session"),
        ("can you recall what I said earlier", "session"),
        ("can you recall what I just asked", "session"),
        ("do you remember what I asked you earlier", "session"),
        ("do you remember our conversation about the trip", "past"),
        ("remember when I asked about python decorators", "past"),
        ("you mentioned a book last week, which one was it", "past"),
        ("do you remember the recipe you gave me", "past"),
        ("do you remember my question I asked earlier about tea", "past"),
        ("can you remember our conversations?", "memory"),
        ("do you have the ability to remember our conversations", "memory"),
        ("are you able to remember past chats", "memory"),
        ("do you have memory?", "memory"),
    ],
)
def test_the_diagnosed_recall_phrasings_now_reach_their_rule(text, kind):
    assert past.recall_request(text)
    found = (
        "memory" if past.asks_about_memory(text)
        else "session" if past.asks_about_this_session(text) else "past"
    )  # fmt: skip
    assert found == kind


@pytest.mark.parametrize(
    "text",
    [
        "what do you remember",  # the facts' own list (memory/facts.py), exactly as before
        "do you remember my name",  # a remembered fact's question, with no conversation named
        "remember that I like tea",  # an instruction: memory.remember
        "how do I remember things better",
        "do what you said",
    ],
)
def test_the_broader_cues_take_nothing_that_was_not_recall(text):
    assert not past.recall_request(text)


def test_do_you_remember_my_first_question_reads_this_conversation():
    turns = [{"raw_text": "what is a heap", "ts": 0.0}, {"raw_text": "and a b-tree?", "ts": 60.0}]
    reply = past.session_answer("do you remember my first question", turns)
    assert reply.startswith('Your first question in this conversation was "what is a heap"')


def test_can_you_remember_is_answered_truthfully_by_a_rule_with_no_model(world, registry):
    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok

    recorder = Recorder({GEMINI_HOST: ok("I have no memory"), GROQ_HOST: ok("no memory")})
    outcome = ask(world, registry, "can you remember our conversations?", recorder,
                  conversations=CatchingUp(hit("c1", 0.12)))  # fmt: skip
    assert outcome.status == "answered" and recorder.hosts() == []
    # 2026-10-16: the conversation memory is on by default, and the answer says so first.
    assert outcome.reply.startswith("Yes. While we talk I keep the last 8 turns")
    assert "I also keep our past conversations" in outcome.reply
    assert "never sent to any service" in outcome.reply
    row = world.store.get(outcome.trace_id)
    assert row["executed"] == "past.memory" and row["decision_detail"]["past"]["indexed"]
    unindexed = ask(world, registry, "do you have memory?", recorder)  # nothing indexed here
    assert "vesper conversations index" in unindexed.reply and recorder.hosts() == []
