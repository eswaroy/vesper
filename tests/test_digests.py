"""P6: what a conversation came to and what is still open. No model, no real store."""

from types import SimpleNamespace

import pytest

from vesper.core import past
from vesper.memory import conversation_memory as cm
from vesper.memory import digests


def turn(q, a="Okay.", outcome="answered", sensitivity="NORMAL", ts=1000.0, trace="t"):
    return cm.Turn(trace, ts, "ui", q, a, sensitivity, "model", outcome, None)


def test_a_decision_is_kept_with_the_turn_it_came_from():
    found = digests.digest([turn("we decided to use sqlite for the cache", trace="t7")])
    assert [line.trace_id for line in found.decisions] == ["t7"]
    assert "sqlite" in found.decisions[0].text


@pytest.mark.parametrize("words", [
    "did i decide on a database yet",
    "should we use postgres or mysql",
    "how do people decide what to buy",
])  # fmt: skip
def test_a_question_about_deciding_is_not_a_decision(words):
    assert digests.digest([turn(words)]).decisions == []


def test_a_file_named_in_the_words_is_listed():
    found = digests.digest([turn("open report.pdf in the docs folder")])
    assert [line.text for line in found.files] == ["report.pdf"]


def test_the_digest_opens_with_the_first_question():
    found = digests.digest([turn("how do i fix the loader"), turn("and the tests?")])
    assert found.opening == "how do i fix the loader" and found.count == 2


def test_a_private_turn_never_gives_its_words():
    found = digests.digest([turn("my salary is still pending", sensitivity="HIGH")])
    assert found.opening == "a private matter" and found.private == 1
    assert not found.decisions and not found.files


def test_something_said_to_be_unfinished_is_open():
    loops = digests.open_loops([[turn("i still need to rerun the baseline")]])
    assert "rerun the baseline" in loops[0].text


def test_something_finished_later_is_closed():
    later = [turn("the baseline rerun is done", ts=9000.0)]
    assert digests.open_loops([later, [turn("i still need to rerun the baseline")]]) == []


def test_a_request_done_on_the_spot_is_not_open():
    assert (
        digests.open_loops([[turn("i need to convert report.pdf to word", outcome="executed")]])
        == []
    )


def test_a_question_vesper_asked_and_nobody_answered_is_open():
    loops = digests.open_loops([[turn("convert the budget file", a="", outcome="needs_input")]])
    assert "convert the budget file" in loops[0].text


def test_a_question_answered_in_the_next_turn_is_not_open():
    turns = [turn("convert the file", a="", outcome="needs_input"),
             turn("budget.xlsx on my desktop", outcome="executed", ts=1100.0)]  # fmt: skip
    assert digests.open_loops([turns]) == []


def test_a_private_loop_is_counted_without_its_words():
    loops = digests.open_loops([[turn("my divorce papers still need signing", sensitivity="HIGH")]])
    assert loops == []


def test_where_were_we_is_said_with_nothing_left_open():
    said = digests.where_were_we(cm.Conversations((), ((turn("what is wal mode"),),)))
    assert "what is wal mode" in said and "Nothing is left open" in said


def test_where_were_we_names_what_is_open():
    conversation = (turn("we chose adam"), turn("we still need to tune the rate"))
    said = digests.where_were_we(cm.Conversations((), (conversation,)))
    assert "Decided: we chose adam" in said and "tune the rate" in said


def test_where_were_we_with_no_history():
    assert "first conversation" in digests.where_were_we(cm.Conversations((), ()))


@pytest.mark.parametrize("words", [
    "where were we", "where did we leave off?", "what was i working on", "what's still open",
    "what did we leave unfinished", "vesper, where were we",
])  # fmt: skip
def test_the_words_that_ask_where_we_were(words):
    assert digests.asks_where_we_were(words) and past.recall_request(words)


@pytest.mark.parametrize(
    "words", ["where were we born", "where is my phone", "what is open source"]
)
def test_look_alikes_are_not_asked(words):
    assert not digests.asks_where_we_were(words)


def _hit():
    title = "conversation > 2026-05-01 (ui) > wal"
    text = "You asked: what is wal mode The answer: A journaling mode."
    return SimpleNamespace(
        title=title, text=text, source_path="conversation:t1", dense_distance=0.1,
        citation=lambda: title,
    )  # fmt: skip


def test_the_real_message_is_shown_word_for_word_with_no_model():
    shown = past.listing([_hit()])
    assert "2026-05-01 (ui)" in shown and "You asked: what is wal mode" in shown


class _Index:
    def search(self, text, vector=None, k=5):
        return SimpleNamespace(hits=[_hit()], as_trace_detail=dict)


def test_recall_with_no_local_model_lists_the_messages_and_the_digest_line():
    line = "Around then, that conversation started with x."
    found = past.recall(
        "did i ask about wal", None, _Index(), providers=[], runtime_for=None,
        digest_of=lambda hit: line,
    )  # fmt: skip
    assert found.status == "listed" and "You asked: what is wal mode" in found.text
    assert found.text.endswith(line)


def test_a_digest_line_needs_more_than_one_turn():
    assert digests.second_layer([turn("what is wal mode")]) == ""
    both = [turn("what is wal mode"), turn("we decided to use wal")]
    assert 'started with "what is wal mode"' in digests.second_layer(both)


def test_the_briefing_counts_what_is_open_and_quotes_none_of_it(monkeypatch):
    from vesper.cli import briefing

    conversation = (turn("we still need to tune the rate"),)
    monkeypatch.setattr(cm, "read", lambda *a, **k: cm.Conversations(conversation, ()))
    assert briefing._open_loops(object()) == 3  # the page, the terminal and voice, one each
