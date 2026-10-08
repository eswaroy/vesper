"""`vesper eval --local-models`'s scoring and planning (eval/local_bench.py). No model runs here:
the real local models are asked only by the command, on the owner's machine."""

from types import SimpleNamespace

from vesper.core.provider_config import LOCAL, LOCAL_GEMMA3, LOCAL_OLMO2
from vesper.eval import local_bench
from vesper.eval.local_bench import (
    bullet_count,
    code_check,
    facts_kept,
    final_number,
    load_slice,
    plan,
    run,
    summarise,
)


def test_the_slice_holds_every_kind_and_unique_ids():
    items = load_slice()
    counts = {kind: sum(1 for i in items if i.kind == kind) for kind in local_bench.KINDS}
    assert counts == {"math": 30, "summarizing": 8, "coding": 8, "teaching": 8}
    assert all(i.answer is not None and i.answer == int(i.answer) for i in items
               if i.kind == "math")  # fmt: skip
    assert all("Answer: <number>" in i.request for i in items if i.kind == "math")
    assert all(i.facts and i.bullets for i in items if i.kind == "summarizing")


def test_the_final_number_prefers_the_marked_answer():
    assert final_number("3 x 4 = 12, plus 3 = 15\nAnswer: 15") == 15
    assert final_number("Working: 168 - 150.\n**Answer: 18**") == 18
    assert final_number("The change is $5.00.") == 5
    assert final_number("Answer = 1,024") == 1024
    assert final_number("It rose by 30%.") == 30
    assert final_number("I am not sure.") is None


def test_facts_and_bullets_are_counted():
    text = "- The library closes for $2.4 million of work\n- A children's wing\n* Weekend hours"
    assert facts_kept(text, [["2.4 million"], ["children"], ["solar"], ["weekend"]]) == 3
    assert bullet_count(text) == 3
    assert bullet_count("1. one\n2) two\nplain line\n• three") == 3


def test_code_is_parsed_and_never_run(tmp_path):
    marker = tmp_path / "ran"
    harmful = f"```python\ndef flatten(x):\n    return x\nopen(r'{marker}', 'w').write('x')\n```"
    assert code_check(harmful, "flatten") == (True, True)
    assert not marker.exists()  # parsed, not executed
    assert code_check("```python\ndef f(:\n```", "f") == (False, False)
    assert code_check("```\ndef g():\n    pass\n```", "flatten") == (True, False)


def test_the_incumbent_answers_everything_and_each_specialist_its_own():
    items = load_slice()
    pairs = plan([LOCAL, LOCAL_GEMMA3, LOCAL_OLMO2], items)
    by = {}
    for config, item in pairs:
        by.setdefault(config.name, set()).add(item.kind)
    assert by == {"local": set(local_bench.KINDS),
                  "local-gemma3-1b": {"coding", "summarizing", "teaching"},
                  "local-olmo2-1b": {"math"}}  # fmt: skip
    names = [config.name for config, _ in pairs]
    assert names == sorted(names, key=names.index)  # grouped: one swap per model


def test_a_sampled_model_repeats_math_and_a_greedy_one_answers_once():
    items = [i for i in load_slice() if i.id in {"m01", "s01"}]
    asked = []

    def ask(config, messages):
        asked.append(config.name)
        text = "Answer: 18" if "muffins" in messages[-1]["content"] else "- a\n- b\n- c"
        completion = SimpleNamespace(text=text)
        attempt = SimpleNamespace(served_by="test")
        return SimpleNamespace(completion=completion, attempts=(attempt,), error=None)

    rows = run(plan([LOCAL, LOCAL_OLMO2], items), ask, repeats=3)
    assert asked.count("local") == 3 + 1 and asked.count("local-olmo2-1b") == 1
    assert messages_have_the_persona(items[0])
    table = summarise(rows)
    assert table["local"]["math"]["correct"] == 3
    assert table["local-olmo2-1b"]["math"]["correct"] == 1
    assert table["local"]["summarizing"]["bullets_ok"] == 1
    report = local_bench.format_results(table, "header")
    assert "correct 3/3 (100%)" in report and "facts kept" in report


def messages_have_the_persona(item):
    from vesper.core.persona import PERSONA

    messages = local_bench.messages_for(item)
    return messages[0] == {"role": "system", "content": PERSONA} and messages[1]["role"] == "user"
