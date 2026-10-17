"""Speak while it thinks (core/conversation.SpokenStream, 2026-10-16, feature 2): a model's answer
is said sentence by sentence while it streams, never twice, and only what is shown."""

import contextlib

from vesper.core.conversation import SpeechQueue, SpokenStream, Task, TaskRunner


def stream_of(*pieces, limit=400):
    said = []
    stream = SpokenStream(said.append, limit=limit)
    timeline = []
    for piece in pieces:
        stream.feed(piece)
        timeline.append(list(said))
    stream.finish()
    return said, timeline


def test_each_sentence_is_said_once_the_next_has_begun():
    said, timeline = stream_of("Heat pumps move heat", " rather than make it. They", " work in",
                               " reverse in summer.")  # fmt: skip
    assert timeline[0] == []
    assert timeline[1] == ["Heat pumps move heat rather than make it."]  # "They" has begun
    assert said == ["Heat pumps move heat rather than make it.", "They work in reverse in summer."]


def test_a_sentence_end_waits_for_the_next_word_before_it_counts():
    said, timeline = stream_of("It is done.", " ", "Next one.")
    assert timeline[0] == [] and timeline[1] == []  # a full stop with nothing after it yet
    assert said == ["It is done.", "Next one."]


def test_abbreviations_initials_and_decimals_do_not_end_a_sentence():
    said, _ = stream_of("Dr. Smith and J. Doe paid 2.5 times more, e.g. on fuel. That is all.")
    assert said == ["Dr. Smith and J. Doe paid 2.5 times more, e.g. on fuel.", "That is all."]


def test_paragraphs_and_list_items_are_said_as_parts():
    said, _ = stream_of("Three steps:\n- open it\n2. read it\n\nThen close it")
    assert said == ["Three steps:", "open it", "read it", "Then close it"]


def test_nothing_inside_a_code_block_ends_a_sentence():
    said, _ = stream_of("Run this. ```\nx = 1. y = 2.\n``` It prints. Done.")
    assert said == ["Run this.", "```\nx = 1. y = 2.\n``` It prints.".replace("\n", " "),
                    "Done."]  # fmt: skip


def test_citation_marks_are_not_said_and_the_source_list_never_is():
    answer = ("You chose SQLite [1]. It keeps every trace [2].\n\nFrom your files:\n"
              "  [1] documents/plan.md > Storage\n  [2] documents/plan.md > Traces")  # fmt: skip
    said, _ = stream_of(answer)
    assert said == ["You chose SQLite.", "It keeps every trace."]


def test_past_the_limit_whole_sentences_stop_and_the_rest_is_on_screen():
    said, _ = stream_of("One two three. Four five six. Seven eight nine.", limit=30)
    assert said == ["One two three.", "Four five six.", SpokenStream.REST]


def test_a_first_sentence_longer_than_the_limit_is_still_said():
    said, _ = stream_of("A very long first sentence indeed. Short.", limit=10)
    assert said == ["A very long first sentence indeed.", SpokenStream.REST]


def test_an_answer_with_nothing_to_say_says_nothing():
    said, _ = stream_of("```\ncode only\n```")
    assert said == ["```\ncode only\n```".replace("\n", " ")]
    said, _ = stream_of("  ", "\n")
    assert said == []
    assert not SpokenStream(lambda line: None).said


def test_the_queue_shows_a_line_unless_asked_to_only_speak_it():
    class PageLike:
        def __init__(self):
            self.shown, self.spoken = [], []

        def say(self, text):
            self.shown.append(text)
            self.spoken.append(text)

        def speak(self, text):
            self.spoken.append(text)

    speaker = PageLike()
    queue = SpeechQueue(speaker, background=False, echo_tail_s=0.0)
    queue.say("On it.")
    queue.say("The answer streamed.", show=False)
    assert speaker.shown == ["On it."]
    assert speaker.spoken == ["On it.", "The answer streamed."]

    class Plain:
        def __init__(self):
            self.said = []

        def say(self, text):
            self.said.append(text)

    plain = Plain()
    SpeechQueue(plain, background=False, echo_tail_s=0.0).say("Only spoken.", show=False)
    assert plain.said == ["Only spoken."]  # a speaker with no `speak` says it


class Outcome:
    def __init__(self, status, text=""):
        self.status = status
        self.reply = None
        self.execution = None
        self.question = None
        self.reason = None
        self.answer = type("A", (), {"cascade": type("C", (), {
            "completion": type("D", (), {"text": text})()})()})()  # fmt: skip


def run_task(outcome, *, streamed):
    said = []

    def run_step(session, step, task):
        task.streamed = streamed
        return outcome

    runner = TaskRunner(lambda: contextlib.nullcontext(None), run_step, say=said.append,
                        split=lambda session, words: [words], workers=1).start()  # fmt: skip
    runner.submit("what is a heat pump")
    assert runner.wait_idle(5)
    runner.stop(timeout=1)
    return said


def test_an_answer_said_as_it_streamed_is_not_said_again():
    assert run_task(Outcome("answered", "A heat pump moves heat."), streamed=True) == []
    assert run_task(Outcome("answered", "A heat pump moves heat."), streamed=False) == [
        "A heat pump moves heat."]  # fmt: skip


def test_a_failure_after_a_streamed_start_is_still_said():
    said = run_task(Outcome("failed"), streamed=True)
    assert said == ["'what is a heat pump' did not work; the reason is on screen."]


def test_each_step_starts_unstreamed():
    task = Task(1, "x")
    assert task.streamed is False
