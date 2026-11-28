"""B5's bench (eval/prefix_bench.py): its pure parts. The live run is `vesper eval --prefix-reuse`,
on this machine's local model only, never from a test (conftest refuses the real local model)."""

from types import SimpleNamespace

from vesper.core.persona import PERSONA
from vesper.eval import prefix_bench


def test_the_scenario_alternates_a_reading_and_an_answer_as_a_spoken_request_does() -> None:
    """Fails if the bench stops measuring the traffic that evicts a prefix: two prompt kinds
    in turn, each with its own stable system part first."""
    prompts = prefix_bench.scenario()
    kinds = [p.kind for p in prompts]
    assert kinds[:4] == ["reading", "answer", "reading", "answer"]
    assert len(prompts) == 2 * len(prefix_bench.QUESTIONS)
    readings = [p for p in prompts if p.kind == "reading"]
    answers = [p for p in prompts if p.kind == "answer"]
    assert len({p.messages[0]["content"] for p in readings}) == 1  # one stable instruction
    assert {p.messages[0]["content"] for p in answers} == {PERSONA}
    for prompt in prompts:  # the question differs, last, in the person's words
        assert prompt.messages[-1]["content"].endswith(prompt.question)


def test_the_summary_is_per_kind_with_p50_and_p95() -> None:
    rows = [
        prefix_bench.Row("answer", "q", 100.0, "a", 0),
        prefix_bench.Row("answer", "q", 300.0, "a", 50),
        prefix_bench.Row("reading", "q", 2000.0, "r", 0),
    ]
    found = prefix_bench.summarise(rows)
    assert found["answer"]["n"] == 2 and found["answer"]["first_word_ms_p50"] == 200.0
    assert found["answer"]["first_word_ms_p95"] == 300.0
    assert found["answer"]["cached_tokens_p50"] == 25.0
    assert found["reading"]["n"] == 1


def test_identity_compares_each_question_cold_and_cached_byte_for_byte() -> None:
    """Fails if 'identical' were judged loosely (stripped, case-folded): the gate is bytes."""
    cold = [prefix_bench.Row("answer", "q1", 1.0, "Yes.", 0),
            prefix_bench.Row("answer", "q2", 1.0, "No.", 0)]  # fmt: skip
    warm = [prefix_bench.Row("answer", "q1", 1.0, "Yes.", 9),
            prefix_bench.Row("answer", "q2", 1.0, "No. ", 9)]  # fmt: skip
    same = prefix_bench.identical(cold, warm)
    assert same == {"compared": 2, "identical": 1, "differ": ["answer:q2"],
                    "same_decision": 0, "agree_chars": [3]}  # fmt: skip


def test_run_sends_temperature_zero_a_fixed_seed_and_the_cache_switch() -> None:
    """Fails if a run could be nondeterministic by its own settings, or ignored the switch."""
    sent = []

    def ask(messages, extra):
        sent.append(extra)
        return SimpleNamespace(text="x", ttft_ms=5.0, cached_tokens_in=None)

    rows = prefix_bench.run(prefix_bench.scenario()[:2], ask, cache=False)
    assert [r.first_word_ms for r in rows] == [5.0, 5.0]
    assert all(e["temperature"] == 0 and e["seed"] == prefix_bench.SEED for e in sent)
    assert all(e["cache_prompt"] is False for e in sent)


def test_a_differing_reading_says_whether_its_decision_differs_and_where_bytes_part() -> None:
    """Fails if a byte difference could hide a different decision (a reading's JSON `kind`)."""
    chat = '{"kind": "chat", "reply": "Hi"}'
    cold = [prefix_bench.Row("reading", "q1", 1.0, '{"kind": "answer", "why": "a"}', 0),
            prefix_bench.Row("reading", "q2", 1.0, chat, 0)]  # fmt: skip
    warm = [prefix_bench.Row("reading", "q1", 1.0, '{"kind": "answer", "why": "b"}', 9),
            prefix_bench.Row("reading", "q2", 1.0, '{"kind": "answer"}', 9)]  # fmt: skip
    found = prefix_bench.identical(cold, warm)
    assert found["identical"] == 0
    assert found["same_decision"] == 1  # q1: the same kind, other words
    assert found["agree_chars"] == [27, 10]  # characters alike before the first difference


def test_the_question_set_is_large_enough_to_count() -> None:
    assert len(prefix_bench.QUESTIONS) >= 16 and len(set(prefix_bench.QUESTIONS)) == len(
        prefix_bench.QUESTIONS
    )
