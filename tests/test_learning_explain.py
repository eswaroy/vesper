"""W16: the one model step (capabilities/models/explain.py). What it is given, what it keeps:
an explanation cites the owner's excerpts or says it is generated, and the owner's learning
history (answers, verdicts, progress) is never in its prompt."""

import pytest

from vesper.capabilities.models import explain
from vesper.capabilities.tools import learning as tools

EXCERPTS = [
    {"n": 1, "title": "notes.md > Attention",
     "text": "Self-attention relates every position of a sequence to every other position."},
    {"n": 2, "title": "notes.md > Scaling",
     "text": "Scores are divided by the square root of the key dimension so the softmax keeps "
             "useful gradients."},
]  # fmt: skip


def _params(mode="materials", excerpts=EXCERPTS):
    return {"question": "attention", "excerpts": excerpts, "mode": mode, "level": "beginner",
            "withheld": 0, "goal": "transformers"}  # fmt: skip


def test_the_prompt_holds_the_question_the_level_and_the_excerpts_only():
    messages = explain.explain_concept.messages(_params())
    text = " ".join(m["content"] for m in messages)
    assert "attention" in text and "beginner" in text and "[1]" in text and "[2]" in text
    assert explain.PROMPT_VERSION == "learn-1"


def test_learning_history_never_reaches_the_prompt():
    """The roadmap's acceptance: personal learning history does not leak into hosted context.
    Answers, verdicts and progress are in the store; the explanation's prompt holds none."""
    tools.goal(
        topic="transformers", level="beginner", minutes_week=60, checkpoint_weeks=2, _request_id="t"
    )
    tools.practice(topic="transformers", count=1, _request_id="t")
    tools.answer(given="SECRET-ANSWER-7731 about attention", item=0, attempt=0, _request_id="t")
    found = tools.excerpts(question="attention", topic="transformers")
    messages = explain.explain_concept.messages({**found, "question": "attention"})
    text = " ".join(m["content"] for m in messages)
    assert "SECRET-ANSWER-7731" not in text
    for word in ("incorrect", "attempt", "demonstrated", "struggling", "progress"):
        assert word not in text.lower()


def test_a_cited_sentence_its_excerpt_supports_is_kept():
    out = explain.explain_concept.parse(
        "Self-attention relates every position of a sequence to every other position [1].",
        _params(),
    )
    assert "[1]" in out["answer"] and out["dropped"] == 0
    assert out["sources"] == [{"n": 1, "title": "notes.md > Attention"}]


def test_a_cited_sentence_its_excerpt_does_not_support_is_dropped_and_counted():
    out = explain.explain_concept.parse(
        "Self-attention relates every position of a sequence to every other position [1]. "
        "Attention was invented in 1950 by a famous chemist [2].",
        _params(),
    )
    assert "chemist" not in out["answer"] and out["dropped"] == 1
    assert "1 sentence" in out["answer"]


def test_an_uncited_claim_from_materials_is_dropped():
    out = explain.explain_concept.parse(
        "Self-attention relates every position of a sequence to every other position [1]. "
        "It is the best idea in all of computing.",
        _params(),
    )
    assert "best idea" not in out["answer"] and out["dropped"] == 1


def test_a_citation_of_an_excerpt_not_given_is_refused_for_repair():
    with pytest.raises(ValueError, match="excerpt"):
        explain.explain_concept.parse("Attention is useful [7].", _params())


def test_nothing_supported_is_refused_for_repair():
    with pytest.raises(ValueError):
        explain.explain_concept.parse("The moon is made of cheese [1].", _params())


def test_a_generated_explanation_says_so_and_cites_nothing():
    out = explain.explain_concept.parse(
        "Attention lets each word look at the others.", _params(mode="generated", excerpts=[])
    )
    assert out["mode"] == "generated" and out["sources"] == []
    assert explain.GENERATED_NOTE in out["answer"]
    with pytest.raises(ValueError, match="cite"):
        explain.explain_concept.parse(
            "Attention [1] is useful.", _params(mode="generated", excerpts=[])
        )


def test_excerpts_that_may_not_leave_are_counted_never_given(tmp_path):
    made = tools.goal(
        topic="transformers", level="beginner", minutes_week=60, checkpoint_weeks=2, _request_id="t"
    )
    from vesper.memory import learning

    with learning.LearningStore(key=None) as store:
        store.add_material(
            made["goal_id"],
            "file",
            "x",
            "private.md",
            [
                ("Attention", "attention private notes about my health", "HIGH", True),
                ("Attention", "attention relates positions", "NORMAL", False),
            ],
        )
    found = tools.excerpts(question="attention", topic="transformers")
    assert found["withheld"] == 1 and len(found["excerpts"]) == 1
    assert "health" not in str(found["excerpts"])
    assert found["mode"] == "materials"


def test_with_no_materials_the_mode_is_generated():
    tools.goal(
        topic="transformers", level="beginner", minutes_week=60, checkpoint_weeks=2, _request_id="t"
    )
    assert tools.excerpts(question="attention", topic="transformers")["mode"] == "generated"
