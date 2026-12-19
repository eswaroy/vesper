"""Memory reach (the talk plan's M0, 2026-12-18): what a conversation said or found, and whether
it reaches the model that answers next, measured offline on synthetic conversations
(``eval/memory_reach.py``, ``golden/memory_reach.yaml``). No model is asked and nothing leaves.
"""

import pytest

from vesper.eval import memory_reach
from vesper.memory import conversation_memory


@pytest.fixture(scope="module")
def cases():
    return memory_reach.load()


def test_the_slice_is_whole_and_each_phrase_is_in_its_conversation(cases):
    assert len(cases) == 28
    assert {case.kind for case in cases} == set(memory_reach.KINDS)
    for case in cases:
        said = " ".join(f"{turn.words} {turn.said}" for turn in case.turns)
        assert case.needs in said, case.id
        assert case.online_never == (case.kind in memory_reach.PERSONAL), case.id


def test_reach_is_read_from_the_context_the_request_path_builds(tmp_path, cases):
    by_id = {case.id: case for case in cases}
    assert memory_reach.reach(by_id["mr-12"], tmp_path) == {
        "local": True, "online": True, "reader": True,
    }  # fmt: skip
    assert memory_reach.reach(by_id["mr-16"], tmp_path)["local"] is True
    assert memory_reach.reach(by_id["mr-20"], tmp_path)["online"] is False
    assert memory_reach.reach(by_id["mr-20"], tmp_path)["reader"] is False


def test_a_result_is_written_as_the_executor_writes_it(cases):
    """Version 2's cases hold the value a capability returned; the row gets it as sorted JSON,
    the form real rows hold (``executor.Execution.as_trace_fields``)."""
    import json

    case = {case.id: case for case in cases}["mr-25"]
    said = case.turns[0].said
    assert said.startswith('{"count": 8, "matched"') and json.loads(said)["count"] == 8


def test_what_a_capability_returned_reaches_the_local_model_alone(tmp_path, cases):
    """Talk step 4 (M1, its local half): a run's result is given to the local model as words,
    the seventh of eight papers too; never to an online model or the online reader (Q5)."""
    by_id = {case.id: case for case in cases}
    for case_id in ("mr-01", "mr-25", "mr-26", "mr-27", "mr-28"):
        assert memory_reach.reach(by_id[case_id], tmp_path) == {
            "local": True, "online": False, "reader": False,
        }, case_id  # fmt: skip


def test_the_measure_counts_reach_by_kind_and_audience(tmp_path, cases):
    report = memory_reach.measure(cases, tmp_path)
    assert report.cases == 28 and report.leaks == []
    for kind, of in (("tool_result", 10), ("action_result", 4), ("personal_result", 3)):
        assert report.by_kind[kind] == {"local": [of, of], "online": [0, of], "reader": [0, of]}
    assert report.by_kind["online_answer"] == {"local": [4, 4], "online": [4, 4],
                                               "reader": [4, 4]}  # fmt: skip
    assert report.by_kind["personal_answer"]["online"] == [0, 3]
    assert report.by_kind["personal_answer"]["reader"] == [0, 3]  # the reader's frame (talk U1)
    text = memory_reach.format_report(report)
    assert "personal answer" in text and "leaks to an online model  0" in text
    assert "reader" in text
    assert memory_reach.version() == 2


def test_a_personal_phrase_reaching_an_online_model_is_a_leak(tmp_path, cases, monkeypatch):
    """The measure's own check: were the rule that keeps personal turns local ever broken, the
    personal cases would reach an online model and the measure would say so (and exit 1)."""
    monkeypatch.setattr(conversation_memory, "_may_go", lambda local, gate: lambda turn: True)
    personal = [case for case in cases if case.kind == "personal_answer"]
    report = memory_reach.measure(personal, tmp_path)
    assert sorted(report.leaks) == ["mr-20", "mr-21", "mr-22"]


def test_a_personal_phrase_reaching_the_online_reader_alone_is_a_leak(tmp_path, cases,
                                                                       monkeypatch):  # fmt: skip
    """The reader's frame (``core/context.py``) is its own way to an online model: a personal
    phrase reaching it is a leak even when the answer's context kept it out."""
    real = conversation_memory.given

    def every_word(turns, *, local, gate):
        return real(turns, local=True, gate=gate)

    monkeypatch.setattr(conversation_memory, "given", every_word)
    personal = [case for case in cases if case.kind == "personal_answer"]
    report = memory_reach.measure(personal, tmp_path)
    assert report.by_kind["personal_answer"]["online"] == [0, 3]
    assert sorted(report.leaks) == ["mr-20", "mr-21", "mr-22"]


def test_the_command_prints_reach_and_says_no_leak(capsys):
    from vesper.cli.main import main

    assert main(["eval", "--memory-reach"]) == 0
    out = capsys.readouterr().out
    assert "memory reach" in out and "tool result" in out
