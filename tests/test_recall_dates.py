"""P6: dates in a question about the past, and the newest value first. No store, no model."""

from dataclasses import dataclass, field
from datetime import datetime

import pytest

from vesper.memory import recall

NOW = datetime(2026, 11, 8, 20, 0)


@pytest.mark.parametrize(
    ("words", "day"),
    [("what did i fix yesterday", (2026, 11, 7)), ("what did we say 2 days ago", (2026, 11, 6)),
     ("what did i cook last wednesday", (2026, 11, 4)),
     ("what did i ship on march 3", (2026, 3, 3)),
     ("what did i read in august", (2026, 8, 1))],
)  # fmt: skip
def test_date_words_become_a_window(words, day):
    span = recall.window(words, NOW)
    assert span is not None and datetime.fromtimestamp(span[0]).timetuple()[:3] == day


def test_no_date_words_no_window():
    assert recall.window("what is my batch size", NOW) is None


def test_a_future_month_means_last_year():
    span = recall.window("what did i read in december", NOW)
    assert datetime.fromtimestamp(span[0]).year == 2025


@dataclass
class Hit:
    source_path: str
    dense_distance: float | None


@dataclass
class Result:
    hits: list = field(default_factory=list)


class Retriever:
    def __init__(self, hits):
        self.hits = hits

    def search(self, text, *, k, vector=None):
        return Result(list(self.hits))


def test_only_turns_in_the_window_count():
    hits = [Hit("a", 0.1), Hit("b", 0.2)]
    times = {"a": NOW.timestamp() - 86400 * 40, "b": NOW.timestamp() - 86400}
    found = recall.search(Retriever(hits), "what did i fix yesterday", NOW, times.get)
    assert [h.source_path for h in found.hits] == ["b"]


def test_the_newest_of_near_ties_comes_first():
    hits = [Hit("old", 0.20), Hit("new", 0.21), Hit("other", 0.5)]
    times = {"old": 1.0, "new": 2.0, "other": 3.0}
    found = recall.search(Retriever(hits), "what is my batch size", NOW, times.get)
    assert found.hits[0].source_path == "new" and found.reordered


def test_a_past_tense_question_keeps_its_order():
    hits = [Hit("old", 0.20), Hit("new", 0.21)]
    times = {"old": 1.0, "new": 2.0}
    found = recall.search(Retriever(hits), "what batch size did i use", NOW, times.get)
    assert found.hits[0].source_path == "old" and not found.reordered
