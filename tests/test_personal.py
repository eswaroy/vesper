"""Personal-matters rules: synthetic examples only.

Every sentence here is invented. The real measurements (counts only) are in
documents/sensitivity-gate.md; the labelled history they came from never leaves data/.
"""

import time

import pytest

from vesper.safety.personal import RULES_VERSION, find


def categories(text: str) -> set[str]:
    return {match.category for match in find(text)}


@pytest.mark.parametrize(
    ("text", "category"),
    [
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
    ],
)
def test_a_personal_matter_is_found(text, category):
    assert category in categories(text)


@pytest.mark.parametrize(
    "text",
    [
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
    ],
)
def test_a_topic_that_is_not_the_persons_matter_is_not(text):
    assert categories(text) == set()


def test_findings_hold_positions_not_text():
    (match,) = find("my landlord is difficult")
    assert (match.category, match.start) == ("legal", 0)
    assert not hasattr(match, "text")


def test_the_rules_have_a_version():
    assert len(RULES_VERSION) == 12


def test_a_long_paste_stays_inside_the_always_run_ceiling():
    # 40,000 characters, longer than any question in the history. The cost is linear in
    # length (~25 ms here, 2 ms at p95 of real questions); best of five, so a loaded
    # machine measures the code and not the load.
    paste = ('{"accuracy": "0.9561", "f1": "0.9560", "time_s": "0.0010"},\n' * 700)[:40_000]
    find(paste)  # compile and warm
    runs = []
    for _ in range(5):
        started = time.perf_counter()
        find(paste)
        runs.append((time.perf_counter() - started) * 1000)
    assert min(runs) < 50
