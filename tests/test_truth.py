"""S8, truth maintenance: when a passage an answer stood on changes, vesper says so.

A scratch corpus and library, a fake embedder and a scratch trace store; never the owner's files.
"""

import hashlib
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from vesper.core import truth
from vesper.memory.corpus import sources
from vesper.memory.corpus.indexer import Indexer
from vesper.memory.corpus.store import CorpusStore
from vesper.memory.knowledge.store import KnowledgeStore
from vesper.memory.traces import TraceRecord, TraceStore, TraceWriter
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate

DAY = 86_400


class FakeEmbedder:
    model_name = "fake-embedder@1"
    dim = 8

    def embed(self, texts):
        return [[b / 255 for b in hashlib.sha256(t.encode()).digest()[:8]] for t in texts]


@pytest.fixture(autouse=True)
def no_appdata_rule_for_tmp_path(monkeypatch):
    monkeypatch.setattr(sources, "program_folders", lambda: [])


@pytest.fixture
def gate():
    return EgressGate(Redactor())


@pytest.fixture
def notes(tmp_path):
    root = tmp_path / "notes"
    root.mkdir()
    (root / "plan.md").write_text(
        "# Plan\n\n## Deadline\n\nThe report is due on the 14th of March.\n\n"
        "## Budget\n\nThe budget is four thousand pounds.\n",
        encoding="utf-8",
    )
    (root / "team.md").write_text(
        "# Team\n\n## Lead\n\nPriya leads the storage work.\n\n## Review\n\nOmar reviews it.\n",
        encoding="utf-8",
    )
    (root / "old.md").write_text("# Old\n\n## Venue\n\nWe meet in room four.\n", "utf-8")
    return root.resolve()


@pytest.fixture
def corpus(tmp_path, notes, gate):
    with CorpusStore(tmp_path / "corpus.sqlite") as store:
        store.add_source(notes)
        Indexer(store, FakeEmbedder(), gate).run()
        yield store


@pytest.fixture
def traces(tmp_path):
    with TraceWriter(tmp_path / "traces.sqlite", redactor=Redactor()) as writer, \
            TraceStore(writer.db_path) as store:  # fmt: skip
        yield writer, store


def _hit(store, path, words):
    """The corpus chunk of ``path`` holding ``words``, as retrieval hands it to an answer."""
    chunk = next(c for c in store.chunks_of(str(path)) if words in c["text"])
    return SimpleNamespace(chunk_id=chunk["id"], source_path=chunk["source_path"],
                           title=chunk["title"], text=chunk["text"])  # fmt: skip


def _answer(writer, hits, *, cites=None, ts=None, feedback=None, question="when is it due"):
    """A grounded answer's trace row, recorded as the orchestrator records it."""
    cites = cites or list(range(1, len(hits) + 1))
    found = SimpleNamespace(text=" ".join(f"Something [{n}]." for n in cites), sources=hits)
    record = TraceRecord(entry_point="cli", raw_text=question, executed="grounded",
                         plan_json={"corpus": {"sources": [h.chunk_id for h in hits],
                                               "cited": truth.cite_corpus(found)}})  # fmt: skip
    record.ts = ts if ts is not None else time.time() - DAY
    writer.submit(record)
    writer.flush()
    if feedback is not None:
        writer.record_feedback(record.id, explicit_feedback=feedback)
        writer.flush()
    return record.id


def _reindex(store, gate):
    Indexer(store, FakeEmbedder(), gate).run()


def _check(trace_store, corpus=None, library=None, **kwargs):
    return truth.check(trace_store._conn(), corpus=corpus, library=library, **kwargs)


# ------------------------------------------------------------------ what an answer records
def test_only_the_passages_an_answer_cites_are_recorded(corpus, notes):
    due = _hit(corpus, notes / "plan.md", "14th")
    budget = _hit(corpus, notes / "plan.md", "budget")
    found = SimpleNamespace(text="It is due on the 14th [1].", sources=[due, budget])
    cited = truth.cite_corpus(found)
    assert [c["chunk"] for c in cited] == [due.chunk_id]
    assert cited[0]["hash"] == hashlib.sha256(due.text.encode("utf-8")).hexdigest()
    assert set(cited[0]) == {"chunk", "path", "title", "hash"}


def test_a_citation_of_a_passage_not_given_is_ignored(corpus, notes):
    due = _hit(corpus, notes / "plan.md", "14th")
    assert truth.cite_corpus(SimpleNamespace(text="[1] [7]", sources=[due]))[0]["chunk"] == (
        due.chunk_id
    )
    assert len(truth.cite_corpus(SimpleNamespace(text="[1] [7]", sources=[due]))) == 1


# ------------------------------------------------------------------ the gate
def test_every_planted_change_flags_its_answers_and_no_others(corpus, notes, traces, gate):
    writer, trace_store = traces
    due = _hit(corpus, notes / "plan.md", "14th")
    budget = _hit(corpus, notes / "plan.md", "budget")
    lead = _hit(corpus, notes / "team.md", "Priya")
    review = _hit(corpus, notes / "team.md", "Omar")
    venue = _hit(corpus, notes / "old.md", "room four")
    on_due = _answer(writer, [due])
    on_budget = _answer(writer, [budget])  # same file, passage unchanged
    on_lead = _answer(writer, [lead])  # its file changes elsewhere, not here
    on_review = _answer(writer, [review])
    on_venue = _answer(writer, [venue])
    on_both = _answer(writer, [budget, due])
    assert _check(trace_store, corpus) == []  # nothing changed yet
    # the planted changes: one cited passage edited, a passage beside one edited, a file deleted
    plan = notes / "plan.md"
    plan.write_text(plan.read_text("utf-8").replace("14th", "21st"), "utf-8")
    team = notes / "team.md"
    team.write_text(team.read_text("utf-8").replace("Omar reviews", "Lena reviews"), "utf-8")
    (notes / "old.md").unlink()
    _reindex(corpus, gate)
    found = _check(trace_store, corpus)
    flagged = {f.trace_id for f in found}
    assert flagged == {on_due, on_review, on_venue, on_both}
    assert on_budget not in flagged and on_lead not in flagged
    states = {f.trace_id: f.state for f in found}
    assert states[on_due] == "changed" and states[on_venue] == "removed"
    now = next(f for f in found if f.trace_id == on_due)
    assert "21st" in now.now_text and now.title.endswith("Deadline")


def test_putting_the_passage_back_settles_it(corpus, notes, traces, gate):
    writer, trace_store = traces
    _answer(writer, [_hit(corpus, notes / "plan.md", "14th")])
    plan = notes / "plan.md"
    original = plan.read_text("utf-8")
    plan.write_text(original.replace("14th", "21st"), "utf-8")
    _reindex(corpus, gate)
    assert len(_check(trace_store, corpus)) == 1
    plan.write_text(original, "utf-8")
    _reindex(corpus, gate)
    assert _check(trace_store, corpus) == []


def test_a_file_taken_out_of_the_index_but_still_there_is_not_flagged(corpus, notes, traces):
    writer, trace_store = traces
    _answer(writer, [_hit(corpus, notes / "old.md", "room four")])
    corpus.conn.execute("DELETE FROM corpus_chunks WHERE source_path = ?", (str(notes / "old.md"),))
    assert _check(trace_store, corpus) == []  # the owner's choice, not a change in the file


# ------------------------------------------------------------------ which answers it watches
def test_only_answers_within_the_window_are_checked(corpus, notes, traces, gate):
    writer, trace_store = traces
    due = _hit(corpus, notes / "plan.md", "14th")
    recent = _answer(writer, [due], ts=time.time() - 5 * DAY)
    _answer(writer, [due], ts=time.time() - 40 * DAY)
    plan = notes / "plan.md"
    plan.write_text(plan.read_text("utf-8").replace("14th", "21st"), "utf-8")
    _reindex(corpus, gate)
    assert [f.trace_id for f in _check(trace_store, corpus, window_days=30)] == [recent]
    assert len(_check(trace_store, corpus, window_days=60)) == 2


def test_an_answer_rated_bad_is_not_watched(corpus, notes, traces, gate):
    writer, trace_store = traces
    due = _hit(corpus, notes / "plan.md", "14th")
    _answer(writer, [due], feedback=-1)
    kept = _answer(writer, [due], feedback=1)
    plan = notes / "plan.md"
    plan.write_text(plan.read_text("utf-8").replace("14th", "21st"), "utf-8")
    _reindex(corpus, gate)
    assert [f.trace_id for f in _check(trace_store, corpus)] == [kept]


def test_an_answer_from_before_s8_without_fingerprints_is_left_alone(corpus, notes, traces, gate):
    writer, trace_store = traces
    due = _hit(corpus, notes / "plan.md", "14th")
    record = TraceRecord(entry_point="cli", raw_text="when", executed="grounded",
                         plan_json={"corpus": {"sources": [due.chunk_id]}})  # fmt: skip
    writer.submit(record)
    writer.flush()
    plan = notes / "plan.md"
    plan.write_text(plan.read_text("utf-8").replace("14th", "21st"), "utf-8")
    _reindex(corpus, gate)
    assert _check(trace_store, corpus) == []


# ------------------------------------------------------------------ the library
def test_a_library_passage_that_changed_flags_its_answer(tmp_path, traces):
    writer, trace_store = traces
    with KnowledgeStore(tmp_path / "kb.sqlite") as kb:
        source = kb.add_source(kind="book", title="Book", sha256="b" * 64, origin="own",
                               licence_class="open")  # fmt: skip
        kb.store_chunks(source, [
            {"text": "A vector is an arrow.", "header": "Book > One", "sensitivity": "NORMAL"},
            {"text": "A matrix is a grid.", "header": "Book > Two", "sensitivity": "NORMAL"},
        ])  # fmt: skip
        rows = kb.chunks_of(source)
        passages = [SimpleNamespace(chunk_no=r["chunk_no"], source_id=source, header=r["header"],
                                    text=r["text"]) for r in rows]  # fmt: skip
        for passage in passages:
            cited = truth.cite_library([passage], [passage])
            plan = {"knowledge": {"sources": [passage.chunk_no], "cited": cited}}
            record = TraceRecord(
                entry_point="cli", raw_text="what is it", executed="knowledge", plan_json=plan
            )
            writer.submit(record)
        writer.flush()
        assert truth.check(trace_store._conn(), library=kb) == []
        kb.store_chunks(source, [  # a new parse of the book: the first passage now reads otherwise
            {"text": "A vector is an element of a vector space.", "header": "Book > One",
             "sensitivity": "NORMAL"},
            {"text": "A matrix is a grid.", "header": "Book > Two", "sensitivity": "NORMAL"},
        ])  # fmt: skip
        found = truth.check(trace_store._conn(), library=kb)
        assert (
            len(found) == 1 and found[0].state == "changed" and "vector space" in found[0].now_text
        )
        kb.remove_source(source)
        assert {f.state for f in truth.check(trace_store._conn(), library=kb)} == {"removed"}


# ------------------------------------------------------------------ saying it
def test_said_names_the_date_the_place_and_what_to_type(corpus, notes, traces, gate):
    writer, trace_store = traces
    _answer(writer, [_hit(corpus, notes / "plan.md", "14th")], ts=time.time() - 2 * DAY)
    plan = notes / "plan.md"
    plan.write_text(plan.read_text("utf-8").replace("14th", "21st"), "utf-8")
    _reindex(corpus, gate)
    finding = _check(trace_store, corpus)[0]
    line = truth.said(finding)
    assert "plan.md" in line and "Deadline" in line and "changed" in line
    assert "14th" not in line and "21st" not in line  # what it says now is shown, never said


def test_the_notice_carries_no_words_of_the_file(corpus, notes, traces, gate):
    writer, trace_store = traces
    _answer(writer, [_hit(corpus, notes / "plan.md", "14th")])
    plan = notes / "plan.md"
    plan.write_text(plan.read_text("utf-8").replace("14th", "21st"), "utf-8")
    _reindex(corpus, gate)
    notice = truth.notice(_check(trace_store, corpus)[0], now=time.time())
    assert notice.kind == "answer.stale" and notice.facts == {}
    shown = " ".join(notice.display.values())
    for private in ("plan.md", "Deadline", "14th", "21st", "due"):
        assert private not in shown


def test_the_attention_policy_knows_the_kind_and_the_source():
    from vesper.core import attention, attention_sources
    from vesper.memory.attention import KINDS

    assert "answer.stale" in KINDS and "answer.stale" in attention.REASONS
    assert "truth" in attention_sources.SOURCES
    spec = (
        Path(__file__).parents[1] / "src" / "vesper" / "triggers" / "specs" / "attention_truth.yaml"
    )
    text = spec.read_text(encoding="utf-8")
    assert "enabled: false" in text and "autonomy: NOTIFY_ONLY" in text


def test_no_model_is_called(corpus, notes, traces, gate, monkeypatch):
    from vesper.core import providers

    def refuse(*args, **kwargs):
        raise AssertionError("a model was called")

    monkeypatch.setattr(providers, "stream_chat", refuse)
    writer, trace_store = traces
    _answer(writer, [_hit(corpus, notes / "plan.md", "14th")])
    plan = notes / "plan.md"
    plan.write_text(plan.read_text("utf-8").replace("14th", "21st"), "utf-8")
    _reindex(corpus, gate)
    assert len(_check(trace_store, corpus)) == 1


def test_the_night_shift_checks_it_and_its_check_admits_it():
    from vesper.jobs import nightshift

    task = next(t for t in nightshift.TASKS if t.name == "truth.check")
    assert task.effect == "reads"
    nightshift.check(task)


# ------------------------------------------------------------------ through the attention policy
def test_a_stale_answer_is_one_notice_and_settles_when_it_holds_again(tmp_path, monkeypatch):
    from datetime import UTC, datetime

    from test_attention import Writer
    from vesper.core import attention_sources
    from vesper.core.attention import Attention
    from vesper.memory.attention import AttentionStore

    now = [datetime(2026, 11, 4, 12, tzinfo=UTC).timestamp()]
    shown = []

    def factory():
        return AttentionStore(tmp_path / "attention.sqlite")

    hub = Attention(factory, Writer(), toast=lambda *args: shown.append(args),
                    clock=lambda: now[0], paused=lambda: False)  # fmt: skip
    finding = truth.Finding(
        "t-1", now[0] - 2 * DAY, "when is it due", "corpus", "plan.md > Deadline",
        "D:/notes/plan.md", "changed", "due the 21st",
    )  # fmt: skip
    stale = [finding]
    monkeypatch.setattr(truth, "check_now", lambda: list(stale))
    assert attention_sources.scan("truth", hub)["notices"] == 1
    now[0] += 301
    attention_sources.scan("truth", hub)  # the same finding again: still one notice
    hub.flush()
    assert len(shown) == 1 and "earlier answer" in str(shown).lower()
    for private in ("plan.md", "Deadline", "21st", "due"):
        assert private not in str(shown)
    with factory() as store:
        [row] = store.listing()
        assert row["kind"] == "answer.stale" and row["source_trace_id"] == "t-1"
        stale.clear()  # the passage was put back: the notice is no longer true
        assert attention_sources.still_relevant(dict(row), store) is False
