"""W16: the learning grammar (core/learnwords.py). One capability or nothing, read by rules.
The negatives are what a looser reader would wrongly take: machine learning, the learning rate,
a quiz show, an answer to an email, "practice makes perfect"."""

import pytest

from vesper.core import learnwords


@pytest.mark.parametrize(
    ("said", "capability", "values"),
    [
        ("I want to learn linear algebra", "learn.goal",
         {"topic": "linear algebra", "level": "beginner", "minutes_week": 120}),
        ("start learning python at intermediate level, 3 hours a week", "learn.goal",
         {"topic": "python", "level": "intermediate", "minutes_week": 180}),
        ("set a learning goal: telugu, advanced, 30 minutes a day", "learn.goal",
         {"topic": "telugu", "level": "advanced", "minutes_week": 210}),
        ("help me learn transformers as a beginner", "learn.goal",
         {"topic": "transformers", "level": "beginner"}),
        ("I want to learn linear algebra intermediate at intermediate level", "learn.goal",
         {"topic": "linear algebra intermediate", "level": "intermediate"}),
        ("I want to learn python, intermediate", "learn.goal",
         {"topic": "python", "level": "intermediate"}),
        ("I'd like to study probability, check in every 3 weeks", "learn.goal",
         {"topic": "probability", "checkpoint_weeks": 3}),
        ("quiz me on linear algebra", "learn.practice", {"topic": "linear algebra", "count": 1}),
        ("quiz me", "learn.practice", {"topic": "", "count": 1}),
        ("give me 3 python exercises", "learn.practice", {"topic": "python", "count": 3}),
        ("give me a practice question on probability", "learn.practice",
         {"topic": "probability", "count": 1}),
        ("next question", "learn.practice", {"topic": "", "count": 1}),
        ("practice telugu", "learn.practice", {"topic": "telugu", "count": 1}),
        ("test me on transformers", "learn.practice", {"topic": "transformers"}),
        ("answer: 3/4", "learn.answer", {"given": "3/4", "item": 0}),
        ("answer 12: [1, 2, 3]", "learn.answer", {"given": "[1, 2, 3]", "item": 12}),
        ("my answer is 0.75", "learn.answer", {"given": "0.75", "item": 0}),
        ("my answer to question 4 is నీళ్ళు", "learn.answer", {"given": "నీళ్ళు", "item": 4}),
        ("check attempt 7 again", "learn.answer", {"attempt": 7}),
        ("how am I doing in python", "learn.progress", {"topic": "python"}),
        ("show my learning progress", "learn.progress", {"topic": ""}),
        ("what's my progress in linear algebra", "learn.progress", {"topic": "linear algebra"}),
        ("show my learning history for telugu", "learn.history", {"topic": "telugu"}),
        ("list my practice attempts", "learn.history", {"topic": ""}),
        ("attempt 5 was right because 0.5 is 1/2", "learn.correct",
         {"attempt": 5, "verdict": "correct", "why": "0.5 is 1/2"}),
        ("mark attempt 9 as wrong", "learn.correct", {"attempt": 9, "verdict": "incorrect"}),
        ("attempt 3 was partly right", "learn.correct", {"attempt": 3, "verdict": "partial"}),
        ("accept learning change 2", "learn.adjust", {"change": 2, "accept": True}),
        ("decline learning change 4", "learn.adjust", {"change": 4, "accept": False}),
        ("make a study plan for python", "learn.plan", {"topic": "python"}),
        ("plan my linear algebra practice", "learn.plan", {"topic": "linear algebra"}),
        ("schedule my python practice every monday and thursday at 7pm", "learn.schedule",
         {"topic": "python", "rule": "every monday and thursday at 7pm"}),
        ("explain eigenvalues from my learning materials", "learn.explain",
         {"question": "eigenvalues", "topic": ""}),
        ("explain attention from my notes for transformers", "learn.explain",
         {"question": "attention", "topic": "transformers"}),
        ("teach me backpropagation for my machine learning study", "learn.explain",
         {"question": "backpropagation", "topic": "machine learning"}),
        ("add arXiv 1706.03762 to my transformers learning", "learn.add_paper",
         {"topic": "transformers"}),
        ("use C:\\notes\\algebra for my linear algebra learning", "learn.add_material",
         {"topic": "linear algebra"}),
        ("add D:\\papers\\notes.md to my python learning materials", "learn.add_material",
         {"topic": "python"}),
    ],
)  # fmt: skip
def test_a_learning_request_names_one_capability_and_its_values(said, capability, values):
    found = learnwords.parse(said)
    assert found is not None, said
    assert found[0] == capability, said
    for name, value in values.items():
        assert found[1].get(name) == value, (said, name, found[1])


@pytest.mark.parametrize(
    "said",
    [
        "what is machine learning",
        "what is a good learning rate for adam",
        "explain overfitting",
        "teach me how to cook rice",
        "practice makes perfect",
        "the answer is no",
        "my answer to the email is in the draft",
        "answer the email from priya",
        "how am I doing",
        "what did I learn yesterday",
        "show my progress on the report",
        "quiz show tonight on tv",
        "I want to learn more about this error",
        "schedule a meeting every monday",
        "make a plan for the trip",
        "learning rate schedule for fine-tuning",
        "accept the meeting invite",
        "use the python formatter",
        "what is 3/4 of 120",
    ],
)
def test_look_alikes_are_nobodys(said):
    assert learnwords.parse(said) is None, said
