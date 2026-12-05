"""The reader's teacher (top-tier C3): Groq's gpt-oss-120b reads what no rule labels.

The owner's answer (2026-12-04): Groq alone, never Gemini; NORMAL words only; paced for the free
tier; the readings kept by the words' hash so a stopped pass resumes. Fakes only: no network.
"""

import json
from types import SimpleNamespace

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.core import interpreter
from vesper.core.provider_config import PROVIDERS
from vesper.training import reader, teacher


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


class Runtime:
    """Answers in turn, as Groq would; records what it was asked."""

    def __init__(self, *answers, ladder=None):
        self.answers = list(answers)
        self.ladder = ladder if ladder is not None else [PROVIDERS["groq"]]
        self.asked = []

    def complete(self, messages, check, **kwargs):
        self.asked.append(messages)
        answer = self.answers.pop(0)
        if answer is None:
            result = SimpleNamespace(value=None, config=None, succeeded=False,
                                     error="429 too many requests")  # fmt: skip
        else:
            verdict = check(answer)
            result = SimpleNamespace(value=verdict.value if verdict.passed else None,
                                     config=PROVIDERS["groq"], succeeded=verdict.passed,
                                     error=None if verdict.passed else verdict.reason)  # fmt: skip
        return SimpleNamespace(result=result, refused=None)


def short_specs(registry):
    return lambda text: [registry.get("arxiv.search"), registry.get("web.search")]


def teach(registry, texts, runtime, path, **kwargs):
    return teacher.teach(texts, short=short_specs(registry), runtime=runtime, path=path,
                         sleep=lambda s: None, **kwargs)  # fmt: skip


def test_each_reading_is_kept_by_the_words_hash_never_the_words(registry, tmp_path):
    path = tmp_path / "teacher.jsonl"
    done = teach(registry, ["order me a pizza"], Runtime('{"kind": "wish", "reply": "No."}'), path)
    assert done.read == 1
    line = json.loads(path.read_text(encoding="utf-8").strip())
    assert line["key"] == reader.key("order me a pizza") and "pizza" not in json.dumps(line)
    assert teacher.load(path) == {reader.key("order me a pizza"): {"kind": "wish", "reply": "No."}}


def test_the_teacher_is_asked_exactly_what_the_interpreter_asks(registry, tmp_path):
    runtime = Runtime('{"kind": "answer"}')
    teach(registry, ["what is arxiv"], runtime, tmp_path / "t.jsonl")
    specs = short_specs(registry)("what is arxiv")
    assert runtime.asked == [interpreter.messages_for("what is arxiv", specs)]


def test_a_stopped_pass_resumes_where_it_was(registry, tmp_path):
    path = tmp_path / "t.jsonl"
    teach(registry, ["first one"], Runtime('{"kind": "answer"}'), path)
    runtime = Runtime('{"kind": "answer"}')
    done = teach(registry, ["first one", "second one"], runtime, path)
    assert done.read == 1 and done.already == 1 and len(runtime.asked) == 1


def test_only_groq_may_teach(registry, tmp_path):
    with pytest.raises(teacher.NotTheTeacher):
        teach(registry, ["x"], Runtime(ladder=[PROVIDERS["gemini"]]), tmp_path / "t.jsonl")
    with pytest.raises(teacher.NotTheTeacher):
        teach(registry, ["x"], Runtime(ladder=[PROVIDERS["groq"], PROVIDERS["local"]]),
              tmp_path / "t.jsonl")  # fmt: skip


def test_words_above_normal_are_never_sent(registry, tmp_path):
    runtime = Runtime()
    done = teach(registry, ["charge my card 4111 1111 1111 1111"], runtime, tmp_path / "t.jsonl")
    assert runtime.asked == [] and done.skipped == 1


def test_the_pass_stops_when_the_teacher_keeps_refusing(registry, tmp_path):
    runtime = Runtime(None, None, None, '{"kind": "answer"}')
    done = teach(registry, ["a", "b", "c", "d"], runtime, tmp_path / "t.jsonl")
    assert done.stopped and done.read == 0 and len(runtime.asked) == teacher.GIVE_UP_AFTER


def test_an_unusable_reading_is_counted_and_not_kept(registry, tmp_path):
    path = tmp_path / "t.jsonl"
    done = teach(registry, ["a", "b"], Runtime("not json", '{"kind": "answer"}'), path)
    assert done.read == 1 and done.unusable == 1 and len(teacher.load(path)) == 1


def test_the_pace_is_kept_between_calls(registry, tmp_path):
    slept = []
    teacher.teach(["a", "b", "c"], short=short_specs(registry), path=tmp_path / "t.jsonl",
                  runtime=Runtime(*['{"kind": "answer"}'] * 3), sleep=slept.append)  # fmt: skip
    assert slept == [teacher.PACE_S, teacher.PACE_S]


def test_a_limit_bounds_one_pass(registry, tmp_path):
    runtime = Runtime(*['{"kind": "answer"}'] * 3)
    done = teach(registry, ["a", "b", "c"], runtime, tmp_path / "t.jsonl", limit=2)
    assert done.read == 2 and len(runtime.asked) == 2


def test_every_call_is_handed_on_to_be_traced(registry, tmp_path):
    seen = []
    teach(registry, ["a", "b"], Runtime(None, '{"kind": "answer"}'), tmp_path / "t.jsonl",
          on_call=lambda call, ms: seen.append(call.result.succeeded))  # fmt: skip
    assert seen == [False, True]
