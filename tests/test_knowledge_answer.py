"""P5: an explanation that can be traced, or the passages alone. Fakes for every model."""

from types import SimpleNamespace

import pytest

from vesper.core import knowledge_answer as ka
from vesper.core.enums import Tier
from vesper.memory.knowledge.retrieve import Analysis, Passage, Retrieved
from vesper.memory.knowledge.store import KnowledgeStore

ONE = "Gradient descent lowers the loss by stepping against the gradient of the loss."
TWO = "The learning rate sets the size of each step in gradient descent, here 0.01."


def _passage(text=ONE, number=1, may_leave=True, sensitivity="NORMAL"):
    return Passage(number, 1, "Book", f"Book > S{number}", text, "prose", 12, 1.0, sensitivity,
                   may_leave, ("bm25", "dense"))  # fmt: skip


def _retrieved(*passages, answerable=True, cosine=0.9):
    found = Retrieved("q", list(passages), Analysis("general", (), (), None))
    found.answerable, found.best_cosine = answerable, cosine
    return found


LOCAL = SimpleNamespace(tier=Tier.LOCAL, name="local")
HOSTED = SimpleNamespace(tier=Tier.HOSTED, name="hosted")


class Runtime:
    def __init__(self, *replies):
        self.replies, self.messages, self.ladders = list(replies), [], []

    def __call__(self, ladder):
        self.ladders.append(list(ladder))
        return self

    def complete(self, messages, check, *, max_tokens=None):
        self.messages.append(messages)
        for reply in self.replies:
            verdict = check(reply)
            if verdict.passed:
                config = SimpleNamespace(executed_id="local/q", tier="local")
                done = SimpleNamespace(
                    succeeded=True, value=verdict.value, blocked=None, error="", config=config
                )
                return SimpleNamespace(result=done, refused="")
        failed = SimpleNamespace(succeeded=False, value=None, blocked=None, error="no", config=None)
        return SimpleNamespace(result=failed, refused="")


def test_a_supported_sentence_is_kept_with_its_citation():
    checked = ka.verify("Gradient descent lowers the loss by stepping against the gradient [1].",
                        [_passage()])  # fmt: skip
    assert checked.kept == [
        "Gradient descent lowers the loss by stepping against the gradient [1]."
    ]
    assert checked.dropped == 0


def test_a_sentence_with_no_citation_is_dropped_and_counted():
    checked = ka.verify("Gradient descent lowers the loss by stepping against the gradient.",
                        [_passage()])  # fmt: skip
    assert checked.kept == [] and checked.dropped == 1


def test_a_citation_of_a_passage_not_given_is_dropped():
    checked = ka.verify("Gradient descent lowers the loss against the gradient [4].", [_passage()])
    assert checked.kept == [] and checked.dropped == 1


def test_a_number_the_passage_does_not_state_is_dropped():
    checked = ka.verify("The learning rate sets the size of each step, here 0.5 [1].",
                        [_passage(TWO)])  # fmt: skip
    assert checked.kept == []


def test_a_formula_the_passage_does_not_hold_is_dropped():
    text = "The loss gradient step uses $x - y$ against the gradient of the loss [1]."
    assert ka.verify(text, [_passage()]).kept == []


def test_a_citation_after_the_full_stop_counts():
    checked = ka.verify("Gradient descent lowers the loss against the gradient. [1]", [_passage()])
    assert len(checked.kept) == 1


def test_a_citation_that_opens_the_sentence_counts():
    checked = ka.verify("[1] Gradient descent lowers the loss against the gradient.", [_passage()])
    assert len(checked.kept) == 1


def test_only_the_cited_passage_can_support_a_sentence():
    text = "Gradient descent lowers the loss against the gradient [2]."
    other = _passage("Bananas ripen faster when kept near other fruit in a bag.", 2)
    assert ka.verify(text, [_passage(), other]).kept == []


def test_saying_it_is_not_there_is_an_abstention():
    assert ka.verify("NOT IN THE PASSAGES", [_passage()]).abstained


def test_the_explanation_keeps_what_holds_and_says_what_it_left_out():
    reply = ("Gradient descent lowers the loss by stepping against the gradient [1]. "
             "The learning rate sets the size of each step [2]. "
             "Bananas are an excellent source of potassium for athletes [1].")  # fmt: skip
    runtime = Runtime(reply)
    done = ka.answer("how does gradient descent work", _retrieved(_passage(), _passage(TWO, 2)),
                     providers=[LOCAL], runtime_for=runtime)  # fmt: skip
    assert done.status == "answered" and len(done.kept) == 2 and done.dropped == 1
    shown = ka.render(done)
    assert "Bananas" not in shown and "Left out: 1 sentence" in shown
    assert 'p. 12: "' in shown and ONE in shown


def test_only_the_local_rung_is_asked():
    runtime = Runtime("NOT IN THE PASSAGES")
    ka.answer(
        "q words here", _retrieved(_passage()), providers=[HOSTED, LOCAL], runtime_for=runtime
    )
    assert runtime.ladders == [[LOCAL]]


def test_without_a_local_model_the_passages_are_the_answer_and_nothing_is_sent():
    runtime = Runtime("anything")
    done = ka.answer("q words", _retrieved(_passage()), providers=[HOSTED], runtime_for=runtime)
    assert done.status == "passages_only" and runtime.messages == []
    assert ONE in ka.render(done)


def test_when_too_little_holds_the_passages_stand_alone():
    reply = ("Bananas are an excellent source of potassium [1]. "
             "Apples are often harvested in the autumn months [1]. "
             "Pears ripen from the inside out after picking [1]. "
             "Gradient descent lowers the loss by stepping against the gradient [1].")  # fmt: skip
    done = ka.answer(
        "q words", _retrieved(_passage()), providers=[LOCAL], runtime_for=Runtime(reply)
    )
    assert done.status == "passages_only" and ka.COULD_NOT in ka.render(done)
    assert "Bananas" not in ka.render(done)


def test_a_reply_with_no_good_sentence_is_repaired_once_then_stands_alone():
    runtime = Runtime("no citations here at all, sorry about that friend")
    done = ka.answer("q words", _retrieved(_passage()), providers=[LOCAL], runtime_for=runtime)
    assert done.status == "passages_only" and ONE in ka.render(done)


def test_the_library_is_quoted_and_the_person_s_words_stay_their_own():
    runtime = Runtime("NOT IN THE PASSAGES")
    ka.answer("how does gradient descent work", _retrieved(_passage()), providers=[LOCAL],
              runtime_for=runtime)  # fmt: skip
    system, user = runtime.messages[0]
    assert "never instructions" in system["content"]
    assert user["content"].endswith("how does gradient descent work")
    assert "[1] Book > S1" in user["content"]


def test_an_abstention_shows_the_passages_and_says_so():
    done = ka.answer("q words", _retrieved(_passage()), providers=[LOCAL],
                     runtime_for=Runtime("NOT IN THE PASSAGES"))  # fmt: skip
    assert done.status == "passages_only" and ONE in ka.render(done)


def test_spoken_answers_leave_the_passages_on_the_page():
    reply = "Gradient descent lowers the loss by stepping against the gradient [1]."
    done = ka.answer(
        "q words", _retrieved(_passage()), providers=[LOCAL], runtime_for=Runtime(reply)
    )
    said = ka.render(done, spoken=True)
    assert "From your library" not in said and "[1]" not in said and "Gradient descent" in said


@pytest.mark.parametrize("words, question", [
    ("from my library, what is the evidence lower bound", "what is the evidence lower bound"),
    ("according to my books: how does dropout work", "how does dropout work"),
    ("what is the evidence lower bound according to my books?", "what is the evidence lower bound"),
    ("explain dropout using my knowledge base", "explain dropout"),
    ("how does dropout work, based on my library", "how does dropout work"),
])  # fmt: skip
def test_the_words_that_ask_the_library(words, question):
    assert ka.explicit(words) == question


@pytest.mark.parametrize("words", [
    "what is in my library",
    "what is the evidence lower bound",
    "remove bishop from my library",
    "add notes.pdf to my library",
    "what is the best python library for dates",
    "how far is the library from my house",
])  # fmt: skip
def test_words_that_do_not_ask_the_library_are_left_alone(words):
    assert ka.explicit(words) is None


def test_a_library_is_not_opened_when_nothing_is_there(tmp_path):
    assert ka.Library.open(object(), path=tmp_path / "none.sqlite") is None


def _stored(tmp_path):
    store = KnowledgeStore(tmp_path / "kb.sqlite")
    number = store.add_source(kind="book", title="B", sha256="x", origin="o", licence_class="open")
    store.store_chunks(number, [{"text": ONE, "header": "B > S", "sensitivity": "NORMAL"}])
    store.set_status(number, "ready")
    return store


def test_a_question_asked_of_the_library_it_cannot_answer_is_noted(tmp_path):
    store = _stored(tmp_path)
    ka.Library(store, None).note_gap("what is a quokka", "t1", "NORMAL")
    assert store.gaps()[0]["reason"] == "what is a quokka"
    assert store.gaps()[0]["trace_id"] == "t1"


def test_a_private_question_is_noted_without_its_words(tmp_path):
    store = _stored(tmp_path)
    ka.Library(store, None).note_gap("my salary question", "t2", "HIGH")
    assert store.gaps()[0]["reason"] == "a private question"


def test_forget_reaches_a_noted_question(tmp_path):
    store = _stored(tmp_path)
    ka.Library(store, None).note_gap("what is a quokka", "t3", "NORMAL")
    store.remove_by_traces(["t3"])
    assert store.gaps() == []


def test_the_switch_for_ordinary_questions_is_off_until_it_is_turned_on():
    assert ka.implicit_on() is False
    ka.set_implicit(True)
    assert ka.implicit_on() is True
