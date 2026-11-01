"""W04 item 8: a plan that keeps working becomes a reviewed COMPOSITE, never by itself.

Every plan's trace keeps its shape without the person's words: which capabilities, how their
outputs feed the next, which files the words named (by input), "<words>" for anything the person
said. ``vesper plans`` lists the shapes that ran and were judged completed at least
``MIN_OCCURRENCES`` times (the orchestration rule: five); ``vesper plans draft N`` writes a draft
spec for the owner to complete and review. Nothing is registered by vesper.
"""

import json

import pytest

from test_composite import COUNT, EXTRACT, tool_spec
from vesper.capabilities.registry import Registry

FILE_PATH = {"type": "string", "format": "file-path", "must_exist": True}
SAY = tool_spec("demo.say", "write_text", {"source_path": FILE_PATH, "text": {"type": "string"}},
                {"artifact": {"type": "file"}})  # fmt: skip
STEPS = [
    {"id": "s1", "capability": "demo.say", "params": {"source_path": "$path_1", "text": "{word}"}},
    {"id": "s2", "capability": "demo.count", "params": {"text_path": "$s1.artifact"}},
]


def registry():
    return Registry([EXTRACT, COUNT, SAY])


def planned(tmp_path, word="words"):
    from vesper.core.planner import build

    source = tmp_path / "input.txt"
    source.write_text("one two", encoding="utf-8")
    steps = json.loads(json.dumps(STEPS).replace("{word}", word))
    return build(json.dumps({"steps": steps}), text=f"say {word} into input.txt and count it",
                 offered=(EXTRACT, COUNT, SAY), paths=(source,), registry=registry())  # fmt: skip


def test_a_plan_s_shape_keeps_its_wiring_and_none_of_the_person_s_words(tmp_path):
    from vesper.core.planner import shape, shape_digest

    found = shape(planned(tmp_path, "zebra").spec)
    text = json.dumps(found)
    assert "zebra" not in text and str(tmp_path) not in text
    assert found == {
        "inputs": {"path_1": "file-path"},
        "steps": [
            {"capability": "demo.say", "params": {"source_path": "$path_1", "text": "<words>"}},
            {"capability": "demo.count", "params": {"text_path": "$s1.artifact"}},
        ],
    }
    # the same wiring said with other words is the same chain
    assert shape_digest(found) == shape_digest(shape(planned(tmp_path, "giraffe").spec))


# ------------------------------------------------------------------ counting what completed
def _store(tmp_path, rows):
    from vesper.memory.traces import TraceRecord, TraceWriter

    with TraceWriter(tmp_path / "t.sqlite") as writer:
        for row in rows:
            writer.submit(TraceRecord(**row))
        writer.flush()
    return tmp_path / "t.sqlite"


def _row(shape_detail, *, outcome="executed", goal="completed", bootstrap=False, day=0,
         session="a", replan=None):  # fmt: skip
    from vesper.core.enums import Route

    detail = {"plan": shape_detail, "goal": {"status": goal}}
    if replan is not None:
        detail["replan"] = replan
    return {
        "entry_point": "cli", "raw_text": "the person's words", "route": Route.COMPOSITE,
        "executed": "planned.pabc@1.0.0", "outcome": outcome, "decision_detail": detail,
        "is_bootstrap": bootstrap, "session_id": session, "ts": 1_800_000_000.0 + day * 86_400,
    }  # fmt: skip


def _plan_detail(tmp_path, word="words"):
    from vesper.core.planner import Proposal

    return Proposal(planned(tmp_path, word), "planned", 3).as_trace_detail()


def _load(path):
    from vesper.memory import chains
    from vesper.memory import sqlite as db

    conn = db.connect(path, None, read_only=True)
    try:
        return chains.load(conn)
    finally:
        conn.close()


def test_only_plans_that_ran_and_completed_count(tmp_path):
    detail = _plan_detail(tmp_path)
    rows = [_row(detail, day=d, session=f"s{d}") for d in range(5)]
    rows += [_row(detail, outcome="failed"), _row(detail, goal="partial"),
             _row(detail, bootstrap=True)]  # fmt: skip
    found = _load(_store(tmp_path, rows))
    assert len(found) == 1
    chain = found[0]
    assert (chain.count, chain.days, chain.conversations) == (5, 5, 5)
    assert chain.capabilities == ("demo.say", "demo.count")


def test_a_revised_plan_counts_as_the_shape_that_ran(tmp_path):
    first = _plan_detail(tmp_path)
    revised = dict(first, shape_sha256="f" * 64, steps=["demo.say", "demo.count"])
    revised["shape"] = dict(first["shape"])
    rows = [_row(first, replan=revised | {"answer": "approved", "outcome": "planned"})]
    found = _load(_store(tmp_path, rows))
    assert [c.digest for c in found] == ["f" * 64]


def test_five_is_the_bar_for_a_chain_worth_proposing(tmp_path):
    from vesper.memory.chains import MIN_OCCURRENCES, repeated

    assert MIN_OCCURRENCES == 5
    detail = _plan_detail(tmp_path)
    four = _load(_store(tmp_path, [_row(detail, day=d) for d in range(4)]))
    assert repeated(four) == []


# ------------------------------------------------------------------ the draft
def test_a_draft_is_written_never_over_a_file_and_cannot_load_unreviewed(tmp_path):
    import yaml

    from vesper.capabilities.spec import CapabilitySpec, SpecError
    from vesper.memory.chains import write_draft

    detail = _plan_detail(tmp_path)
    chain = _load(_store(tmp_path, [_row(detail, day=d) for d in range(5)]))[0]
    folder = tmp_path / "drafts"
    path = write_draft(chain, registry(), folder)
    text = path.read_text(encoding="utf-8")
    assert "the person's words" not in text and str(tmp_path / "input.txt") not in text
    with pytest.raises(SpecError):  # an id to choose and examples to write: refused as it is
        CapabilitySpec.from_mapping(yaml.safe_load(text), source=path.name)
    with pytest.raises(FileExistsError):
        write_draft(chain, registry(), folder)
    # Completed by its reviewer, the draft is a composite the runner accepts.
    from vesper.core.composite import plan_composite

    data = yaml.safe_load(text)
    data["id"] = "demo.say_and_count"
    data["intent"]["description"] = "Say words into a file and count them"
    data["intent"]["examples"] = ["say hello into a.txt and count it",
                                  "write words into notes.txt then count the words",
                                  "put a phrase in b.txt and count its words"]  # fmt: skip
    spec = CapabilitySpec.from_mapping(data, source="reviewed.yaml")
    checked, problems = plan_composite(spec, registry())
    assert checked is not None, problems


def test_the_command_lists_counts_and_capabilities_only(tmp_path, monkeypatch, capsys):
    from vesper.cli import plans as plans_cli

    detail = _plan_detail(tmp_path)
    path = _store(tmp_path, [_row(detail, day=d, session=f"s{d}") for d in range(6)])
    monkeypatch.setattr(plans_cli, "_store_path", lambda: path)
    code = plans_cli._run(plans_cli._parser().parse_args([]))
    printed = capsys.readouterr().out
    assert code == 0
    assert "demo.say -> demo.count" in printed and "6 times" in printed
    assert "the person's words" not in printed
