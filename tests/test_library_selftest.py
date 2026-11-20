"""S9: the library's measured self-knowledge. Questions made by rule from the text itself, run
through the library's own find-and-show path, marked by rule; no model writes or marks one.
A synthetic book in a scratch store; never the owner's library."""

import re

import pytest

from vesper.core import knowledge_answer as ka
from vesper.memory.knowledge import ingest, selftest
from vesper.memory.knowledge.store import KnowledgeStore
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate

BOOK = """# Linear Things

## Chapter 1 Vectors

A vector is defined as an ordered list of numbers that obeys addition and scaling.
The magnitude of a vector measures how long the arrow is from its tail to its head.
Two vectors are called orthogonal when their inner product equals zero.
Theorem 1.1 states that every finite dimensional space has a basis of independent vectors.
Projection onto a subspace finds the closest point that lies inside that subspace.
Normalisation divides a vector by its magnitude so that the result has length one.
A basis is called orthonormal when its vectors are orthogonal and each has length one.
The span of a collection contains every linear combination of those vectors together.
Gram and Schmidt gave a procedure that turns independent vectors into orthonormal ones.

## Chapter 2 Matrices

A matrix is defined as a rectangular array of numbers arranged in rows and columns.
Multiplication of matrices composes the linear maps that the matrices represent.
A square matrix whose inverse exists is known as an invertible matrix.
Theorem 2.1 states that a square matrix is invertible exactly when its determinant is nonzero.
The transpose of a matrix exchanges its rows with its columns without changing entries.
Eigenvalues describe how a transformation stretches particular directions in the space.
A symmetric matrix equals its own transpose and has real eigenvalues throughout.
Diagonalisation rewrites a matrix through a basis made entirely of eigenvectors.
The trace of a square matrix is the sum of the entries along its main diagonal.

## Chapter 3 Probability

A random variable is defined as a function from outcomes to real numbers.
The expectation of a random variable weighs each value by its probability.
Two events are called independent when the probability of both is the product of each.
Theorem 3.1 states that the variance of a sum of independent variables is the sum of variances.
Conditional probability measures the chance of one event given that another occurred.
The likelihood function treats observed data as fixed and the parameters as variable.
Bayesian inference updates a prior distribution into a posterior after seeing evidence.
The cumulative distribution gives the probability that a variable is at most a value.
Sampling draws values at random so that averages approximate expectations closely.
"""


def damaged(text: str) -> str:
    """What a bad parse leaves: ligatures lost, words run together, equations as junk."""
    text = text.replace("fi", " ").replace("ff", " ").replace("ti", " ")
    text = re.sub(r"(\w) (\w)", r"\1\2", text, count=40)
    return text


@pytest.fixture
def gate():
    return EgressGate(Redactor())


@pytest.fixture
def store(tmp_path):
    with KnowledgeStore(tmp_path / "kb.sqlite") as kb:
        yield kb


def _ingest(store, gate, tmp_path, text, name="linear.md"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    card = ingest.ingest_file(store, path, gate=gate, licence_class="open", own_file=True)
    assert card.status == "ready", card.reason
    return card.source_id


def _library(store):
    return ka.Library(store, None)  # words only: no embedder, nothing loaded


# ------------------------------------------------------------------ making questions by rule
def test_a_definition_becomes_a_question_whose_answer_is_its_sentence():
    made = selftest.questions_from(
        "A matrix is defined as a rectangular array of numbers arranged in rows and columns."
    )
    definitions = [q for q in made if q.kind == "definition"]
    assert [q.text for q in definitions] == ["What is a matrix?"]
    assert definitions[0].answer.startswith("A matrix is defined as")


def test_called_and_known_as_name_the_term_after_them():
    made = selftest.questions_from(
        "Two vectors are called orthogonal when their inner product equals zero. "
        "A square matrix whose inverse exists is known as an invertible matrix."
    )
    asked = {q.text for q in made if q.kind == "definition"}
    assert asked == {"What does orthogonal mean?", "What is an invertible matrix?"}


def test_a_numbered_result_is_asked_by_its_number():
    made = selftest.questions_from(
        "Theorem 2.1 states that a square matrix is invertible exactly when its determinant "
        "is nonzero."
    )
    results = [q for q in made if q.kind == "result"]
    assert [q.text for q in results] == ["What does Theorem 2.1 say?"]
    assert "determinant" in results[0].answer


def test_a_blank_hides_one_rare_word_and_keeps_the_sentence_as_the_answer():
    sentence = "Diagonalisation rewrites a matrix through a basis made entirely of eigenvectors."
    blanks = [q for q in selftest.questions_from(sentence) if q.kind == "blank"]
    assert len(blanks) == 1
    hidden = blanks[0]
    assert hidden.text.startswith("Fill in the blank: ") and "_____" in hidden.text
    assert hidden.blank and hidden.blank not in hidden.text and hidden.answer == sentence


def test_pronouns_and_short_sentences_make_no_question():
    made = selftest.questions_from(
        "It is defined as the ordered list of numbers in a plane. "
        "Those arrows are known as they appear in that figure. Short one here."
    )
    assert [q for q in made if q.kind == "definition"] == []


def test_making_is_deterministic_and_capped_per_chapter(store, gate, tmp_path):
    source = _ingest(store, gate, tmp_path, BOOK)

    def asked():
        query = "SELECT chunk_no, question, answer FROM kb_tests WHERE source_id = ? ORDER BY id"
        return [tuple(r) for r in store.conn.execute(query, (source,)).fetchall()]

    first = asked()
    assert selftest.make(store, source, remake=True) == len(first) > 0
    assert asked() == first
    rows = store.conn.execute(
        "SELECT chapter, COUNT(*) AS n FROM kb_tests WHERE source_id = ? GROUP BY chapter",
        (source,),
    ).fetchall()
    assert {r["chapter"] for r in rows} == {
        "Chapter 1 Vectors",
        "Chapter 2 Matrices",
        "Chapter 3 Probability",
    }
    assert all(r["n"] <= selftest.PER_CHAPTER for r in rows)


def test_ingest_makes_the_questions_as_it_adds_a_book(store, gate, tmp_path):
    source = _ingest(store, gate, tmp_path, BOOK)
    count = store.conn.execute(
        "SELECT COUNT(*) FROM kb_tests WHERE source_id = ?", (source,)
    ).fetchone()[0]
    assert count > 0


# ------------------------------------------------------------------ running and marking
def test_a_clean_book_scores_well_and_no_chapter_is_flagged(store, gate, tmp_path):
    source = _ingest(store, gate, tmp_path, BOOK)
    done = selftest.run(_library(store))
    assert done["chapters"] == 3 and done["made"] >= 15
    scores = selftest.scores(store)
    assert all(s.answered / s.made >= 0.8 for s in scores), [selftest.said(s) for s in scores]
    assert not [s for s in scores if s.flags], [selftest.said(s) for s in scores]
    assert {s.source_id for s in scores} == {source}


def test_a_chapter_whose_index_broke_scores_low_and_is_flagged(store, gate, tmp_path):
    source = _ingest(store, gate, tmp_path, BOOK)
    # the words index loses chapter 2 (as a crash mid-write would): nothing finds it any more
    for row in store.chunks_of(source):
        if "Chapter 2" in row["header"]:
            store.conn.execute(
                "INSERT INTO kb_fts(kb_fts, rowid, header, text) VALUES ('delete', ?, ?, ?)",
                (row["chunk_no"], row["header"], row["text"]),
            )
    store.conn.commit()
    selftest.run(_library(store))
    by_chapter = {s.chapter: s for s in selftest.scores(store)}
    broken = by_chapter["Chapter 2 Matrices"]
    assert broken.answered == 0 and any("answered" in f for f in broken.flags)
    assert (
        not by_chapter["Chapter 1 Vectors"].flags and not by_chapter["Chapter 3 Probability"].flags
    )


def test_a_deliberately_damaged_chapter_is_flagged_and_says_why(store, gate, tmp_path):
    head, rest = BOOK.split("## Chapter 3 Probability")
    text = head + "## Chapter 3 Probability" + damaged(rest)
    _ingest(store, gate, tmp_path, text)
    selftest.run(_library(store))
    by_chapter = {s.chapter: s for s in selftest.scores(store)}
    assert any("damaged" in f for f in by_chapter["Chapter 3 Probability"].flags)
    assert not by_chapter["Chapter 1 Vectors"].flags and not by_chapter["Chapter 2 Matrices"].flags


def test_equations_that_did_not_parse_are_said():
    clean = selftest.health(["The loss is $L = x^2 + y^2$ and its gradient $\\nabla L = 2x$."] * 3)
    junk = selftest.health(["The loss is $��$ and its gradient $ $ here."] * 3)
    assert clean["equations"] == 6 and clean["unparsed"] == 0
    assert junk["equations"] == 6 and junk["unparsed"] == 6


def test_said_reads_like_the_plan(store):
    score = selftest.Score(1, "Linear Things", "Chapter 7", made=20, answered=4,
                           flags=["only 4 of 20 test questions answered",
                                  "its equations did not parse (5 of 6)"])  # fmt: skip
    assert selftest.said(score) == (
        "Linear Things > Chapter 7: 4 of 20 test questions answered; "
        "its equations did not parse (5 of 6)."
    )


def test_no_model_is_called_to_make_or_mark(store, gate, tmp_path, monkeypatch):
    from vesper.core import providers

    def refuse(*args, **kwargs):
        raise AssertionError("a model was called")

    monkeypatch.setattr(providers, "stream_chat", refuse)
    _ingest(store, gate, tmp_path, BOOK)
    assert selftest.run(_library(store))["made"] > 0


def test_a_run_can_stop_between_chapters_and_carry_on(store, gate, tmp_path):
    _ingest(store, gate, tmp_path, BOOK)
    stopped = selftest.run(_library(store), stop=lambda: "you touched the machine")
    assert stopped["stopped"] == "you touched the machine" and stopped["chapters"] == 0
    assert selftest.run(_library(store))["chapters"] == 3


def test_the_test_path_is_the_answer_path(store, gate, tmp_path, monkeypatch):
    """The shown passages come from the same function the answer uses."""
    _ingest(store, gate, tmp_path, BOOK)
    seen = []
    real = ka.shown_passages

    def spy(text, found):
        seen.append(text)
        return real(text, found)

    monkeypatch.setattr(ka, "shown_passages", spy)
    done = selftest.run(_library(store))
    assert len(seen) == done["made"]


# ------------------------------------------------------------------ what it touches
def test_removing_a_source_removes_its_tests_and_scores(store, gate, tmp_path):
    source = _ingest(store, gate, tmp_path, BOOK)
    selftest.run(_library(store))
    store.remove_source(source)
    for table in ("kb_tests", "kb_test_scores"):
        assert store.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0  # noqa: S608


def test_an_answer_from_a_flagged_chapter_carries_its_score(store, gate, tmp_path):
    head, rest = BOOK.split("## Chapter 3 Probability")
    _ingest(store, gate, tmp_path, head + "## Chapter 3 Probability" + damaged(rest))
    library = _library(store)
    selftest.run(library)
    found = library.find("what is the expectation of a random variable")
    notes = library.caveats(found.passages)
    assert notes and "Chapter 3 Probability" in notes[0] and "vesper's own tests" in notes[0]
    clean = library.find("what is the transpose of a matrix")
    assert library.caveats([p for p in clean.passages if "Chapter 2" in p.header]) == []


def test_the_night_shift_declares_it_and_its_check_admits_it():
    from vesper.jobs import nightshift

    task = next(t for t in nightshift.TASKS if t.name == "knowledge.selftest")
    assert task.effect == "own_store"
    nightshift.check(task)


def test_a_chapter_with_no_questions_says_so_rather_than_zero_of_zero():
    score = selftest.Score(1, "Notes", "Intro", made=0, answered=0)
    assert selftest.said(score) == "Notes > Intro: no test questions could be made from it."
