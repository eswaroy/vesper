"""Every refusal is recorded, as counts (step 1 of
documents/understanding-permission-memory-plan.md, package P0, 2026-12-18): which rung refused
the content, at what level, and the kinds the gate found in it, never a word of it.

Before this, a refusal kept its kinds only in an error sentence, and only when every rung refused;
when the local model answered after Gemini and Groq refused, nothing said why they had. The screen
route's 8 "looks personal" refusals of the last 60 days could therefore not say what was found.
"""

import dataclasses
from types import SimpleNamespace

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
from vesper.core.cascade import Check, VerifiedResult, run_verified
from vesper.core.provider_config import GEMINI, GROQ, LOCAL
from vesper.safety.canaries import CanarySighted
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressBlockedError, EgressGate, Sensitivity

GATE = EgressGate(Redactor())
TWO_ADDRESSES = "write to ana.k@example.com and bo.l@example.com about the trip"
PERSONAL = [{"role": "user", "content": TWO_ADDRESSES}]


def accept(text):
    return Check(True, value=text)


def blocked(text=TWO_ADDRESSES, destination=GEMINI.executed_id):
    return EgressBlockedError(GATE.classify(text), destination, Sensitivity.NORMAL)


# ------------------------------------------------------------------ the refusal itself
def test_a_refusal_says_where_at_what_level_and_which_kinds_in_counts():
    detail = blocked().as_trace_detail()
    assert detail == {"to": GEMINI.executed_id, "level": "HIGH", "ceiling": "NORMAL",
                      "kinds": {"email": 2}}  # fmt: skip
    assert "ana" not in str(detail) and "example" not in str(detail)


def test_a_canary_refusal_names_its_kind_never_its_value():
    detail = CanarySighted(["card"], GROQ.executed_id).as_trace_detail()
    assert detail == {"to": GROQ.executed_id, "level": "CRITICAL", "ceiling": "NORMAL",
                      "kinds": {"canary:card": 1}}  # fmt: skip


# ------------------------------------------------------------------ the cascade keeps them
def test_every_rung_that_refused_is_kept_when_none_answers():
    recorder = Recorder({GEMINI_HOST: ok("unused"), GROQ_HOST: ok("unused")})
    with recorder.client() as client:
        result = run_verified((GEMINI, GROQ), PERSONAL, accept, vault=vault_with_keys(),
                              gate=GATE, client=client)  # fmt: skip
    assert recorder.requests == []  # nothing was sent
    assert result.blocked is not None and not result.succeeded
    assert [r.as_trace_detail()["to"] for r in result.refusals] == [
        GEMINI.executed_id, GROQ.executed_id]  # fmt: skip


def test_a_refusal_is_kept_when_a_later_rung_answers():
    """The case the old result lost: a rung that may read it (here a stand-in with a HIGH
    ceiling, as the local model is) answers after the first refused."""
    trusted = dataclasses.replace(GROQ, max_sensitivity=Sensitivity.HIGH)
    recorder = Recorder({GEMINI_HOST: ok("unused"), GROQ_HOST: ok("done")})
    with recorder.client() as client:
        result = run_verified((GEMINI, trusted), PERSONAL, accept, vault=vault_with_keys(),
                              gate=GATE, client=client)  # fmt: skip
    assert result.succeeded and result.value == "done" and result.blocked is None
    assert [r.as_trace_detail()["to"] for r in result.refusals] == [GEMINI.executed_id]


def test_nothing_refused_keeps_nothing():
    recorder = Recorder({GEMINI_HOST: ok("fine"), GROQ_HOST: ok("unused")})
    with recorder.client() as client:
        result = run_verified((GEMINI, GROQ), [{"role": "user", "content": "what is a heap"}],
                              accept, vault=vault_with_keys(), gate=GATE,
                              client=client)  # fmt: skip
    assert result.succeeded and result.refusals == ()


# ------------------------------------------------------------------ on a helper call's row
def _call(result):
    cost = SimpleNamespace(estimates_usd={}, as_trace_detail=lambda: {})
    return SimpleNamespace(result=result, cost=cost, refused=None, messages=())


def _result(refusals, *, value=None, config=None, completion=None, refused_all=False):
    return VerifiedResult(value, completion, config, (), False, None, False,
                          refusals[-1] if refused_all else None,
                          "refused" if refused_all else None, refusals=tuple(refusals))  # fmt: skip


def test_a_helper_calls_row_holds_its_refusals_as_counts():
    from vesper.core.orchestrator import model_call_records
    from vesper.memory.traces import TraceRecord

    parent = TraceRecord(entry_point="ui", raw_text=TWO_ADDRESSES)
    refusals = [blocked(), blocked(destination=GROQ.executed_id)]
    call = _call(_result(refusals, refused_all=True))
    row, *_ = model_call_records(parent, executed="screen@screen-1", duration_ms=5.0,
                                 call=call, params={})  # fmt: skip
    assert row.params_json["refused"] == [r.as_trace_detail() for r in refusals]
    plain, *_ = model_call_records(parent, executed="screen@screen-1", duration_ms=5.0,
                                   call=_call(_result([])), params={})  # fmt: skip
    assert "refused" not in plain.params_json


# ------------------------------------------------------------------ the screen route
def _screen():
    from test_desktop_ui import EXCEL
    from vesper.capabilities.actions.desktop import Control
    from vesper.core import screen

    return screen.Screen(EXCEL, (Control("ana.k@example.com", "Button"),
                                 Control("Blank workbook", "ListItem")))  # fmt: skip


def _runtime(result):
    return SimpleNamespace(complete=lambda messages, check, max_tokens=None: _call(result))


def test_a_screen_not_sent_says_so_with_what_was_found():
    from vesper.core import screen

    refusals = [blocked("ana.k@example.com"), blocked("ana.k@example.com", GROQ.executed_id)]
    plan = screen.plan_screen("select a workspace", _screen(),
                              _runtime(_result(refusals, refused_all=True)))  # fmt: skip
    assert "looks personal" in plan.problem and plan.steps == ()
    assert plan.refused == "not_sent"
    assert screen.refusal_detail(plan) == {
        "why": "not_sent", "to": [GEMINI.executed_id, GROQ.executed_id], "level": "HIGH",
        "kinds": {"email": 1}}  # fmt: skip


def test_a_screen_only_the_local_model_planned_says_so_with_what_was_found():
    from vesper.core import screen

    steps = screen.ScreenPlan(({"op": "click", "target": "Blank workbook", "kind": "ListItem"},))
    result = _result([blocked("ana.k@example.com")], value=steps, config=LOCAL,
                     completion=SimpleNamespace(text="{}"))  # fmt: skip
    plan = screen.plan_screen("select a workspace", _screen(), _runtime(result))
    assert "not trusted to act" in plan.problem and plan.steps == ()
    assert plan.refused == "local_only"
    assert screen.refusal_detail(plan)["why"] == "local_only"
    assert screen.refusal_detail(plan)["kinds"] == {"email": 1}


def test_a_screen_planned_online_has_no_refusal():
    from vesper.core import screen

    steps = screen.ScreenPlan(({"op": "click", "target": "Blank workbook", "kind": "ListItem"},))
    result = _result([], value=steps, config=GEMINI, completion=SimpleNamespace(text="{}"))
    plan = screen.plan_screen("select a workspace", _screen(), _runtime(result))
    assert plan.steps and plan.refused == "" and screen.refusal_detail(plan) is None


def test_the_request_row_says_why_the_screen_was_not_planned(tmp_path, monkeypatch):
    """End to end on the request path: the row of a "looks personal" refusal holds why, where,
    and the kinds, and never a word of what the screen showed."""
    import test_interpreter as path
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.core.resolver import Resolver
    from vesper.memory.traces import TraceStore, TraceWriter

    monkeypatch.setattr(Resolver, "resolve", lambda self, text, vector, **kw: path.nothing())
    registry = Registry.load(embedder=RealisticEmbedder())
    recorder = Recorder({GEMINI_HOST: ok('{"kind": "screen"}'), GROQ_HOST: ok("{}")})
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        world = SimpleNamespace(writer=writer, store=store, tmp=tmp_path)
        outcome = path.request(world, registry, "select a workspace", recorder,
                               screen_reader=_screen)  # fmt: skip
        row = store.get(outcome.trace_id)
    refused = row["decision_detail"]["screen"]["refused"]
    assert refused["why"] == "not_sent" and refused["kinds"] == {"email": 1}
    assert GEMINI.executed_id in refused["to"]
    assert "ana" not in str(row["decision_detail"])
