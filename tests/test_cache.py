"""The answer cache: exact then semantic, never stale, never a tool's work, forgettable."""

import math
import random
import statistics

import pytest

from vesper.memory.cache import AnswerCache, salient, semantic_allowed, stats, volatile
from vesper.memory.traces import TraceRecord, TraceStore, TraceWriter, request_hash
from vesper.safety.redaction import Redactor

NOW = 1_800_000_000.0
DIM = 384


def unit(seed, noise=0.0, base=None):
    rng = random.Random(seed)  # noqa: S311 - test vectors
    raw = list(base) if base is not None else [rng.gauss(0, 1) for _ in range(DIM)]
    if noise:
        raw = [value + rng.gauss(0, noise) for value in raw]
    norm = math.sqrt(sum(v * v for v in raw))
    return [v / norm for v in raw]


def cosine(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


def answered(writer, text, vector, *, ts=NOW - 3600, **fields):
    record = TraceRecord(
        entry_point=fields.pop("entry_point", "cli"), ts=ts, raw_text=text,
        text_hash=request_hash(text, Redactor()),
        route=fields.pop("route", "model"), outcome=fields.pop("outcome", "answered"),
        sensitivity=fields.pop("sensitivity", "NORMAL"), output_text=f"answer to {text}",
        executed=fields.pop("executed", "gemini/gemini-3.5-flash-lite"), **fields,
    )  # fmt: skip
    writer.submit(record, vector=vector, vector_model="test")
    return record


@pytest.fixture
def db(db_path):
    with TraceWriter(db_path) as writer, TraceStore(db_path) as store:
        yield writer, store


def cache(store):
    return AnswerCache(store, clock=lambda: NOW)


def look(store, text, vector, **kwargs):
    return cache(store).lookup(text, request_hash(text, Redactor()), vector, **kwargs)


# ------------------------------------------------------------------ staleness rules
VOLATILE = [
    "what is the latest version of python",
    "what's the weather in chennai",
    "bitcoin price right now",
    "who is the ceo of openai",
    "what happened in the news today",
    "who won the match yesterday",
    "what are the upcoming releases this month",
    "is the api still free",
    "best laptops of 2026",
    "current exchange rate of usd to inr",
]
STABLE = [
    "what is the time complexity of binary search",
    "explain the difference between a process and a thread",
    "what is a b-tree",
    "translate good morning into spanish",
    "write a haiku about autumn",
]


@pytest.mark.parametrize("text", VOLATILE)
def test_time_sensitive_questions_are_never_cached(text):
    assert volatile(text) is not None


@pytest.mark.parametrize("text", STABLE)
def test_timeless_questions_may_be_cached(text):
    assert volatile(text) is None


def test_salient_tokens_tell_apart_questions_an_embedding_blurs():
    assert salient("what is 17 * 23") != salient("what is 17 * 24")
    assert salient('rename "a.txt"') != salient('rename "b.txt"')
    assert salient("explain os.path.join") != salient("explain os.path.split")
    assert salient("explain b-trees") == salient("explain b trees please")


def test_pasted_material_and_long_requests_skip_the_semantic_tier():
    assert semantic_allowed("what is a heap") is None
    assert semantic_allowed("why does this fail\n```\nx = 1\n```") is not None
    assert semantic_allowed("Traceback (most recent call last):\n  File x") is not None
    assert semantic_allowed("x" * 400) is not None


# ------------------------------------------------------------------ the two tiers
def test_exact_hit(db):
    writer, store = db
    answered(writer, "what is a b-tree", unit(1))
    writer.flush()
    result = look(store, "What is a  B-tree", unit(99))  # normalised words, different vector
    assert result.hit.tier == "exact" and result.hit.text == "answer to what is a b-tree"
    assert result.hit.age_s == pytest.approx(3600)


def test_semantic_hit_needs_similarity_and_the_same_salient_tokens(db):
    writer, store = db
    base = unit(7)
    answered(writer, "explain what a b-tree is", base)
    writer.flush()
    close = unit(8, noise=0.002, base=base)
    assert cosine(base, close) > 0.95
    result = look(store, "what is a b-tree, explained", close)
    assert result.hit.tier == "semantic" and result.hit.similarity > 0.95
    far = unit(9, noise=1.0, base=base)
    assert look(store, "what is a b-tree, explained", far).hit is None


def test_semantic_never_serves_a_question_with_different_numbers(db):
    writer, store = db
    base = unit(3)
    answered(writer, "what is 17 * 23", base)
    writer.flush()
    result = look(store, "what is 17 * 24", unit(4, noise=0.01, base=base))
    assert result.hit is None and "differ in numbers" in result.reason


@pytest.mark.parametrize(
    "fields",
    [
        {"explicit_feedback": -1},
        {"implicit_signals": {"re_asked": True}},
        {"implicit_signals": {"cancelled": True}},
        {"sensitivity": "HIGH"},
        {"is_bootstrap": True, "entry_point": "import:claude"},
        {"is_shadow": True},
        {"route": "cache"},
        {"outcome": "failed"},
        {"ts": NOW - 40 * 24 * 3600},  # older than 30 days
        # Phase 5 review: an answer built from the owner's own material, in a later session.
        {"plan_json": {"corpus": {"sources": ["c1"]}}},  # from their files
        {"plan_json": {"past": {"turns": ["t1"]}}},  # from their past conversations
        {"decision_detail": {"facts": {"surfaced": [3], "withheld": 0}}},  # a remembered fact
        # 3.3c: a reply a rule wrote ("what can you do" with today's counts), not a model's.
        {"executed": None},
    ],
)
def test_only_trusted_recent_live_model_answers_are_served(db, fields):
    writer, store = db
    if "entry_point" in fields:
        record = TraceRecord(
            entry_point=fields["entry_point"], ts=NOW - 60, raw_text="what is a heap",
            text_hash=request_hash("what is a heap", Redactor()), route="model",
            outcome="answered", sensitivity="NORMAL", output_text="x", is_bootstrap=True,
        )  # fmt: skip
        writer.submit(record)
    else:
        answered(writer, "what is a heap", unit(5), **fields)
    writer.flush()
    assert look(store, "what is a heap", unit(5)).hit is None


def test_a_false_hit_retires_its_source(db):
    writer, store = db
    source = answered(writer, "what is a trie", unit(6))
    hit = TraceRecord(entry_point="cli", ts=NOW - 10, route="cache", outcome="answered",
                      plan_json={"cache": {"source": source.id}}, explicit_feedback=-1)  # fmt: skip
    writer.submit(hit)
    writer.flush()
    assert look(store, "what is a trie", unit(6)).hit is None


def test_volatile_words_and_a_bypass_never_reach_the_store(db):
    writer, store = db
    answered(writer, "what is the latest python", unit(2))
    writer.flush()
    assert "never cached" in look(store, "what is the latest python", unit(2)).reason
    answered(writer, "what is a graph", unit(12))
    writer.flush()
    assert look(store, "what is a graph", unit(12), bypass="fresh").hit is None


def test_lookup_fits_the_stage_2_budget(db):
    writer, store = db
    for n in range(5000):  # about the size of the real store, imported history included
        answered(writer, f"question number {n}", unit(n), is_bootstrap=n % 2 == 0,
                 entry_point="cli" if n % 2 else "import:claude")  # fmt: skip
    writer.flush()
    answers = cache(store)
    first = answers.lookup("warm up", "0" * 64, unit(9_999))  # builds the index once
    timings = []
    for n in range(40):
        text = f"a question never asked {n}"
        found = answers.lookup(text, request_hash(text, Redactor()), unit(10_000 + n))
        assert found.hit is None
        timings.append(found.duration_ms)
    assert statistics.median(timings) < 5.0, statistics.median(timings)
    assert answers.load_ms is not None and first.duration_ms >= answers.load_ms


def test_stats_report_false_hits_beside_hits(db):
    writer, store = db
    source = answered(writer, "q1", unit(1), ts=NOW)
    for feedback in (None, -1):
        plan = {"cache": {"tier": "exact", "source": source.id}}
        hit = TraceRecord(entry_point="cli", ts=NOW, route="cache", outcome="answered",
                          explicit_feedback=feedback, plan_json=plan)  # fmt: skip
        writer.submit(hit)
    writer.flush()
    data = stats(store)
    assert data["hits"] == 2 and data["false_hits"] == 1 and data["false_hit_rate"] == 0.5
    assert data["model_requests"] == 3


# ------------------------------------------------------------------ on the request path
def test_the_second_ask_is_served_from_the_cache_and_holds_no_copy(tmp_path):
    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.core.executor import Executor
    from vesper.core.model_registry import ladder
    from vesper.core.orchestrator import ModelAnswerer, run_request
    from vesper.safety.sensitivity import EgressGate

    registry = Registry.load(embedder=RealisticEmbedder())
    recorder = Recorder({GEMINI_HOST: ok("O(log n)."), GROQ_HOST: ok("x")})
    clock = [NOW]
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:

        def run(text, **kwargs):
            shown = []
            outcome = run_request(
                text, registry=registry, embedder=RealisticEmbedder(),
                executor=Executor(runs_root=tmp_path / "runs"), writer=writer, store=store,
                gate=EgressGate(Redactor()), cwd=tmp_path, clock=lambda: clock[0],
                answerer=ModelAnswerer(
                    ladder(), vault_with_keys(), recorder.client(), shown.append
                ),
                cache=AnswerCache(store, clock=lambda: clock[0]), **kwargs,
            )  # fmt: skip
            writer.flush()
            return outcome, "".join(shown), store.get(outcome.trace_id)

        question = "what is the time complexity of binary search"
        first, _, first_row = run(question)
        assert first_row["route"] == "model" and len(recorder.requests) == 1

        clock[0] += 3600  # an hour later: not a re-ask
        second, shown, row = run(question)
        assert shown == "O(log n)." and len(recorder.requests) == 1  # nothing sent
        assert row["route"] == "cache" and row["outcome"] == "answered"
        assert row["plan_json"]["cache"]["source"] == first.trace_id
        assert row["output_text"] is None and row["output_preview"] is None  # no copy
        assert "2_cache" in row["latency_by_stage"]

        clock[0] += 5  # the same words again at once: the person turned the answer down
        _, _, reasked = run(question)
        assert reasked["route"] == "model" and len(recorder.requests) == 2
        assert "re-asked" in reasked["plan_json"]["cache"]["reason"]

        clock[0] += 3600
        _, _, fresh = run(question, fresh=True)
        assert fresh["route"] == "model" and len(recorder.requests) == 3

        # Forgetting the source leaves its words nowhere: the hit row never had them.
        store.forget(first.trace_id)
        assert store.get(first.trace_id) is None
        assert store.get(second.trace_id)["output_text"] is None


def test_the_synthetic_cache_rules_measure_has_no_wrong_decision():
    from vesper.eval.cache import score_cache_rules

    report = score_cache_rules()
    assert report.regressions == []
    assert report.as_dict()["time_sensitive_refused"] == 20


def test_an_answer_given_under_another_abilities_line_is_never_served(db):
    # 2026-12-06: an answer from before the abilities line could deny what vesper does; one
    # from another line could claim a family that has gone. Served only under the same line.
    writer, store = db
    v = unit(41)
    answered(writer, "can you email people", v, decision_detail={"abilities": "aaaa"})
    answered(writer, "how do heaps work", v, ts=NOW - 7200)  # before the line: no digest
    writer.flush()
    assert look(store, "can you email people", v, abilities="aaaa").hit is not None
    assert look(store, "can you email people", v, abilities="bbbb").hit is None
    assert look(store, "how do heaps work", None, abilities="aaaa").hit is None
    assert look(store, "how do heaps work", None).hit is not None
