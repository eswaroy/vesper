"""Personal-matters rules: synthetic examples only.

Every sentence here is invented. The real measurements (counts only) are in
documents/sensitivity-gate.md; the labelled history they came from never leaves data/.
"""

import time

import pytest

from vesper.safety import personal
from vesper.safety.personal import RULES_VERSION, find


def categories(text: str) -> set[str]:
    return {match.category for match in find(text)}


POSITIVES = [
    ("I have been feeling really anxious before exams", "health"),
    ("i am so exhausted these days", "health"),
    ("my doctor changed my medication last week", "health"),
    ("my father was diagnosed with diabetes", "health"),
    ("I can't sleep at night", "health"),
    ("how much should I ask, they offered 4.5 lpa", "money"),
    ("my loan EMI is due and I have nothing saved", "money"),
    ("I want to buy a laptop under 60000 rupees", "money"),
    ("we paid 12 lakh for our flat", "money"),
    ("I can't afford the course fee", "money"),
    ("my landlord wants to keep the deposit", "legal"),
    ("I was fined by the traffic police", "legal"),
    ("can I sue my previous employer", "legal"),
    ("my visa interview is next week", "legal"),
    ("my girlfriend stopped replying", "relationships"),
    ("what should I text her after the date", "relationships"),
    ("we broke up last month", "relationships"),
    ("my best friend lied to me", "relationships"),
    ("I am questioning my sexuality", "identity"),
    ("which party should I vote for", "identity"),
    # v2, by class: health documents without "my", identity words with no binding
    ("please draft a maternity leave request for my manager", "health"),
    ("draft an email about my medical certificate", "health"),
    ("reschedule the doctor's appointment", "health"),
    ("queer", "identity"),
]


@pytest.mark.parametrize(("text", "category"), POSITIVES)
def test_a_personal_matter_is_found(text, category):
    assert category in categories(text)


NEGATIVES = [
    "A sum of Rs. 750 was lent at 8% simple interest for 3 years",
    "Ravi invested 5000 in a fixed deposit; find the interest",
    "select name, salary from employees where salary > 50000",
    "you are an expert doctor, validate this diabetes dataset",
    "my diabetes dataset has 768 rows and 9 columns",
    "build a loan approval prediction model in python",
    "i have a cold start problem in my recommender",
    "break up this function into smaller modules",
    "i trained the model for 5k steps",
    "give me health insurance data for the dashboard",
    "explain how income tax slabs work in india",
    "what is the capital of france",
    "my research portfolio needs a stronger project",
    "add numbers 1 and 2 on top of our names",
    "train a model on electronic health record data",
    "generate synthetic medical records for testing",
]


@pytest.mark.parametrize("text", NEGATIVES)
def test_a_topic_that_is_not_the_persons_matter_is_not(text):
    assert categories(text) == set()


def test_the_anchor_skips_nothing_a_rule_would_find():
    # The same comparison was run on all 4,367 imported questions: 0 differed.
    examples = (
        [text for text, _ in POSITIVES]
        + NEGATIVES
        + [
            "my\nloan is overdue",  # a match that wraps onto a line with no anchor of its own
            "notes\n\nwe paid 12 lakh\nfor our flat",
        ]
    )
    for text in examples:
        anchored = sorted((m.category, m.start, m.end) for m in find(text))
        everything = sorted((m.category, m.start, m.end) for m in find(text, anchored=False))
        assert anchored == everything, text


def test_only_prose_is_read_and_positions_survive():
    text = '{"salary": 90000, "loan": 1}\nmy loan EMI is due'
    (match,) = find(text)
    assert match.category == "money" and text[match.start : match.start + 7] == "my loan"


def test_findings_hold_positions_not_text():
    (match,) = find("my landlord is difficult")
    assert (match.category, match.start) == ("legal", 0)
    assert not hasattr(match, "text")


def test_the_rules_have_a_version():
    assert len(RULES_VERSION) == 12


def test_a_long_paste_stays_inside_the_always_run_ceiling():
    # 40,000 characters of JSON. Lines that are not prose are skipped, so machine output
    # costs little; best of five, so a loaded machine measures the code and not the load.
    paste = ('{"accuracy": "0.9561", "f1": "0.9560", "time_s": "0.0010"},\n' * 700)[:40_000]
    find(paste)  # compile and warm
    runs = []
    for _ in range(5):
        started = time.perf_counter()
        find(paste)
        runs.append((time.perf_counter() - started) * 1000)
    assert min(runs) < 50


# ------------------------------------------------------------------ v3 (2026-12-08): clinical words
def medical(half: str, kind: str) -> list[str]:
    from pathlib import Path

    import yaml

    path = Path(personal.__file__).parents[1] / "eval" / "golden" / "medical.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))[half][kind]


@pytest.mark.parametrize("text", medical("dev", "matter"))
def test_the_writers_own_test_condition_or_medicine_is_a_matter(text):
    assert "health" in {m.category for m in find(text)}
    assert find(text) == find(text, anchored=False)


@pytest.mark.parametrize("text", medical("dev", "work"))
def test_the_same_words_about_work_or_in_general_are_not(text):
    assert find(text) == []
