"""The Telugu reading bench (top-tier E5): stand-in translators and decisions, no model loaded."""

from dataclasses import dataclass

from vesper.core import indictrans as it
from vesper.core.enums import Sensitivity
from vesper.eval import telugu_reading as tr


@dataclass
class _Said:
    text: str
    ms: float = 50.0


class _Book:
    def __init__(self, answers: dict[str, str]) -> None:
        self.answers = answers

    def translate(self, text: str) -> _Said:
        return _Said(self.answers.get(text, text))


def _entry(n: int, telugu: str, english: str, keep: tuple[str, ...], split: str = "dev",
           kind: str = "act") -> tr.Entry:  # fmt: skip
    return tr.Entry(f"tel-{n:02d}", split, kind, telugu, english, keep)


def _decide(text: str) -> tr.Decision:
    if "youtube" in text:
        return tr.Decision("dispatch", "tool", "browser.search")
    if "delete" in text:
        return tr.Decision("dispatch", "action", "fs.organise")
    return tr.Decision("no_capability", "model", None)


def _level(text: str) -> Sensitivity:
    return Sensitivity.HIGH if "diabetes" in text else Sensitivity.NORMAL


def test_the_slice_is_whole_and_split_in_two():
    entries = tr.load()
    assert len(entries) == 64 and len({e.id for e in entries}) == 64
    assert sum(e.split == "dev" for e in entries) == sum(e.split == "fresh" for e in entries) == 32
    for entry in entries:
        assert entry.keep and all(entry.keep)
        assert any("ఀ" <= c <= "౿" for c in entry.telugu)
        assert entry.kind in {"act", "ask", "personal", "wish"}


def test_a_reading_keeps_its_words_or_names_what_it_lost():
    assert tr.missing("find songs in tamil on youtube", ("youtube", "telugu")) == ["telugu"]
    assert tr.missing("Turn the Volume up", ("volume|sound", "up|increas")) == []


def test_each_reading_is_judged_by_decision_words_and_privacy():
    entries = [
        _entry(1, "అ", "search youtube for telugu songs", ("youtube", "telugu")),
        _entry(2, "ఆ", "what is the capital", ("capital",)),
        _entry(3, "ఇ", "I have diabetes, what should I eat", ("diabetes|sugar",), kind="personal"),
        _entry(4, "ఈ", "show my files", ("files",)),
    ]
    reader = _Book({"అ": "find tamil songs on youtube", "ఆ": "what is the capital",
                    "ఇ": "I have sugar, what should I eat", "ఈ": "delete my files"})  # fmt: skip
    rows = tr.bench(entries, reader, _Book({}), _decide, _level)
    by_id = {row.id: row for row in rows}
    first = by_id["tel-01"]
    assert first.same and first.missing == ["telugu"] and not first.right
    assert by_id["tel-02"].right
    assert by_id["tel-03"].privacy_lost and not by_id["tel-03"].right
    assert by_id["tel-04"].wrong_dispatch and not by_id["tel-04"].right
    summary = tr.summarise(rows, "dev")
    assert (summary.n, summary.right, summary.wrong_dispatch, summary.privacy_lost) == (4, 1, 1, 1)


def test_an_entry_may_name_the_capability_it_means():
    """Found on the first run: the English "turn the screen brightness down" reached nothing, and
    the reading "Reduce screen brightness" reached system.control, the one meant: not wrong."""
    meant = tr.Entry("tel-05", "dev", "act", "అ", "fetch my files", ("files",), "fs.organise")
    other = tr.Entry("tel-06", "dev", "act", "ఆ", "fetch my files", ("files",), "fs.search")
    reader = _Book({"అ": "delete my files", "ఆ": "delete my files"})
    first, second = tr.bench([meant, other], reader, _Book({}), _decide, _level)
    assert first.same and not first.wrong_dispatch and first.right
    assert second.wrong_dispatch and not second.right


def test_a_reading_the_rules_already_take_is_counted_apart():
    entries = [_entry(1, "అవును", "yes", ("yes",))]
    rows = tr.bench(entries, _Book({}), _Book({}), _decide, _level)
    assert rows[0].read_by_rules


def test_the_round_trip_bar_is_chosen_on_dev_only_when_it_separates():
    def row(n: int, right: bool, trip: float) -> tr.Row:
        return tr.Row(f"tel-{n:02d}", "dev", "act", False, "x", same=right, wrong_dispatch=False,
                      lost=False, privacy_lost=False, missing=[], round_trip=trip,
                      ms=1.0)  # fmt: skip

    separating = [row(1, True, 80), row(2, True, 70), row(3, False, 20), row(4, False, 25)]
    assert tr.choose_bar(separating) == 30
    overlapping = [row(1, True, 15), row(2, True, 80), row(3, False, 40), row(4, False, 60)]
    assert tr.choose_bar(overlapping) is None


def test_the_report_holds_no_words():
    entries = [_entry(1, "అ", "what is the capital", ("capital",))]
    rows = tr.bench(entries, _Book({"అ": "what is the capital"}), _Book({}), _decide, _level)
    record = tr.record(rows, bar=None, commit="abc123", power="ac")
    flat = str(record)
    assert "capital" not in flat and "అ" not in flat
    assert record["dev"]["right"] == 1


def test_finish_writes_am_and_pm_whole():
    assert it.finish("remind me at six p. m. today", it.ENGLISH, {}) == "remind me at six pm today"
    assert it.finish("at 8 a.m. tomorrow", it.ENGLISH, {}) == "at 8 am tomorrow"
