"""What the phone shows while vesper works (core/telegramlive.py): never an answer's words before
the request path allowed it, never half a sentence, nothing after a refusal, nothing after the
reply."""

import threading
import time
from types import SimpleNamespace

import pytest

from test_telegram_channel import wait_for
from vesper.capabilities.tools.telegram import SlowDown
from vesper.core.telegramlive import Live


class Phone:
    def __init__(self):
        self.drafts, self.typed, self.steps = [], 0, []
        self.refuse = lambda: None

    def draft(self, number, words):
        self.refuse()
        self.drafts.append(words)

    def typing(self):
        self.typed += 1

    def show(self, message, words, last):
        self.steps.append((message, words, last))
        return 7


@pytest.fixture
def phone():
    return Phone()


@pytest.fixture
def live(phone):
    made = Live(threading.Event(), draft=phone.draft, typing=phone.typing, steps=phone.show,
                limit=200, every_s=0.02).start()  # fmt: skip
    yield made
    made.end()


def test_typing_shows_at_once(live, phone):
    assert wait_for(lambda: phone.typed == 1, 2)


def test_an_answer_appears_in_whole_sentences(live, phone):
    live.begins(True)
    live.text("One is done. Two is at some.one@exam")
    assert wait_for(lambda: phone.drafts == ["One is done."], 2)
    live.text("ple.com. Three")
    assert wait_for(lambda: len(phone.drafts) == 2, 2) and phone.drafts[1].endswith("example.com.")


def test_nothing_is_shown_early_unless_it_may_be(live, phone):
    live.text("A rule's answer. ")
    live.begins(False)
    live.text("Your own fact. And more. ")
    time.sleep(0.15)
    assert phone.drafts == []


def test_a_refused_draft_ends_the_drafts(live, phone):
    def refuse():
        raise ValueError("not sent: it holds email")

    phone.refuse = refuse
    live.begins(True)
    live.text("Write to a@b.example. ")
    assert wait_for(lambda: not live._open, 2)
    phone.refuse = lambda: None
    live.text("And more. ")
    time.sleep(0.15)
    assert phone.drafts == []


def test_telegrams_wait_is_kept_and_the_drafts_go_on(live, phone):
    waits = [SlowDown(1)]

    def refuse():
        if waits:
            raise waits.pop()

    phone.refuse = refuse
    started = time.monotonic()
    live.begins(True)
    live.text("One. ")
    assert wait_for(lambda: phone.drafts == ["One."], 4) and time.monotonic() - started >= 0.95


def test_a_stop_ends_the_answer_and_keeps_what_was_written(live):
    live.begins(True)
    live.text("One. ")
    live.stop.set()
    with pytest.raises(KeyboardInterrupt):
        live.text("Two")
    assert live.partial() == "One. Two"


def test_a_stop_never_interrupts_what_is_not_streaming(live):
    live.stop.set()
    live.text("a rule's reply, said whole")


def test_steps_are_one_message_edited(live, phone):
    def step(number, state):
        live.step(SimpleNamespace(number=number, of=2, capability="paper.fetch", state=state))

    step(1, "running")
    assert wait_for(lambda: len(phone.steps) == 1, 2) and phone.steps[0][0] == 0
    step(1, "done")
    step(2, "running")
    assert wait_for(lambda: phone.steps[-1][1].count("\n") == 1, 2) and phone.steps[-1][0] == 7
    live.end()
    assert phone.steps[-1][2] is True


def test_nothing_comes_after_the_end_or_while_a_question_waits(live, phone):
    live.paused = True
    live.begins(True)
    live.text("One. ")
    time.sleep(0.1)
    assert phone.drafts == []
    live.paused = False
    live.end()
    count = len(phone.drafts)
    live.text("Two. ")
    time.sleep(0.1)
    assert len(phone.drafts) == count


def test_a_long_draft_shows_its_newest_part(live, phone):
    live.begins(True)
    live.text("\n".join(f"line {n}" for n in range(100)) + "\n")
    assert wait_for(lambda: phone.drafts, 2)
    assert len(phone.drafts[0]) <= 200 and "line 99" in phone.drafts[0]
