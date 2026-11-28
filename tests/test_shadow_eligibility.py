"""C1 of the top-tier plan: every model answer's row says whether it was drawn for a shadow.

Found 2026-11-27 (content-free counts on the owner's store, 2026-10-19 on): 119 model answers,
28 with a draw on their row, 2 sampled, 2 written. The shadow's thread lost nothing; most answers
never reached the draw (replies the interpreter wrote itself, a picked model, local-only recall,
grounded answers), so "about 8 due" counted answers that were never eligible. Now an answer that
is not drawn says why (``decision_detail.shadow = {"eligible": False, "why": ...}``), and
``vesper metrics`` counts them by reason. Each test names the change that would make it fail.
"""

from types import SimpleNamespace

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
from test_router import QUESTION, registry, request, world  # noqa: F401  (fixtures)
from vesper.core import orchestrator
from vesper.core.enums import Outcome, Route
from vesper.core.model_registry import ladder
from vesper.core.orchestrator import ModelAnswerer
from vesper.eval import metrics
from vesper.memory.traces import TraceRecord


def _answered(**kw) -> TraceRecord:
    record = TraceRecord(entry_point="ui", raw_text="q", route=Route.MODEL, **kw)
    record.outcome = Outcome.ANSWERED
    return record


# ------------------------------------------------------------------ the reasons, by rule
def test_an_interpreter_reply_is_not_drawn_and_says_so() -> None:
    """Fails if a reply the interpreter wrote is left without a reason (the 85 of 119)."""
    record = _answered(executed="gemini/gemini-3.5-flash-lite")
    understood = SimpleNamespace(reply="Hi! What can I do for you?")
    assert orchestrator.not_drawn(record, understood=understood) == "interpreter_reply"


def test_a_reply_a_rule_wrote_is_its_own_reason() -> None:
    record = _answered(executed=None)
    assert orchestrator.not_drawn(record, understood=SimpleNamespace(reply="x")) == "rule_reply"


def test_a_picked_model_is_never_shadowed_by_design() -> None:
    record = _answered(executed="groq/openai/gpt-oss-120b")
    record.decision_detail = {"model_choice": {"picked": "groq"}}
    assert orchestrator.not_drawn(record) == "picked_model"


def test_an_answer_above_normal_is_never_shadowed() -> None:
    from vesper.core.enums import Sensitivity

    record = _answered(executed="local/qwen3.5-2b", sensitivity=Sensitivity.HIGH)
    assert orchestrator.not_drawn(record) == "not_normal"


def test_grounded_reference_and_recall_answers_name_their_path() -> None:
    for key, why in (("corpus", "grounded"), ("reference", "trusted_sources"),
                     ("past", "past_conversations")):  # fmt: skip
        record = _answered(executed="gemini/gemini-3.5-flash-lite")
        record.plan_json = {key: {}}
        assert orchestrator.not_drawn(record) == why


def test_a_drawn_answer_or_one_that_is_not_an_answer_gets_no_reason() -> None:
    """Fails if a reason is written over a real draw, or onto a tool's or a blocked row."""
    drawn = _answered(executed="gemini/gemini-3.5-flash-lite")
    drawn.decision_detail = {"shadow": {"rate": 0.05, "rung_above": "groq/x", "sampled": False}}
    assert orchestrator.not_drawn(drawn) is None
    blocked = _answered(executed=None)
    blocked.outcome = Outcome.BLOCKED
    assert orchestrator.not_drawn(blocked) is None
    tool = _answered(executed="doc.convert@1.1.0")
    tool.route = Route.TOOL
    assert orchestrator.not_drawn(tool) is None


# ------------------------------------------------------------------ on the request path
def test_an_answer_with_no_shadow_runner_says_so_on_its_row(world, registry) -> None:  # noqa: F811
    """Fails if `_submit_answer` writes an answer the draw skipped without a reason."""
    recorder = Recorder({GEMINI_HOST: ok("O(log n)."), GROQ_HOST: ok("x")})
    answering = ModelAnswerer(ladder(), vault_with_keys(), recorder.client(), [].append)
    outcome, row = request(world, registry, QUESTION, answering)
    assert outcome.status == "answered"
    assert row["decision_detail"]["shadow"] == {"eligible": False, "why": "no_shadow_runner"}


def test_a_reply_written_by_a_rule_is_marked_on_the_request_path(world, registry) -> None:  # noqa: F811
    """ "what can you do" is answered by a rule (no model): its row says why it was not drawn."""
    from test_request_path import RealisticEmbedder
    from vesper.core.executor import Executor
    from vesper.core.orchestrator import run_request
    from vesper.safety.sensitivity import EgressGate

    recorder = Recorder({GEMINI_HOST: ok("never"), GROQ_HOST: ok("never")})
    answering = ModelAnswerer(ladder(), vault_with_keys(), recorder.client(), [].append)
    outcome = run_request(
        "what can you do", registry=registry, embedder=RealisticEmbedder(),
        executor=Executor(runs_root=world.tmp / "runs"), writer=world.writer, store=world.store,
        gate=EgressGate(vault_with_keys().redactor()), cwd=world.tmp, answerer=answering,
        understand=True,
    )  # fmt: skip
    world.writer.flush()
    row = world.store.get(outcome.trace_id)
    assert outcome.status == "answered" and recorder.requests == []
    assert row["decision_detail"]["shadow"] == {"eligible": False, "why": "rule_reply"}


# ------------------------------------------------------------------ counted
def test_metrics_count_answers_not_drawn_by_reason() -> None:
    """Fails if `vesper metrics` cannot tell an answer never eligible from a lost shadow."""
    rows = [
        {"id": "a", "shadow_sampled": 1, "shadows": 1},
        {"id": "b", "shadow_sampled": 0, "shadows": 0},
        {"id": "c", "shadow_sampled": None, "shadow_why": "interpreter_reply", "shadows": 0},
        {"id": "d", "shadow_sampled": None, "shadow_why": "interpreter_reply", "shadows": 0},
        {"id": "e", "shadow_sampled": None, "shadow_why": None, "shadows": 0},
    ]
    found = metrics.feedback(rows, {r["id"]: "model" for r in rows}, {})["shadows"]
    assert found["written"] == 1 and found["drawn"] == 2 and found["sampled"] == 1
    assert found["not_drawn"] == {"interpreter_reply": 2, "unrecorded": 1}


def test_the_explorer_says_why_an_answer_was_not_drawn(world, registry) -> None:  # noqa: F811
    """Fails if `vesper trace --explain` reads a reason as "no rung above (rate 0%)"."""
    from test_feedback import said
    from vesper.memory.explorer import explain

    recorder = Recorder({GEMINI_HOST: ok("O(log n)."), GROQ_HOST: ok("x")})
    answering = ModelAnswerer(ladder(), vault_with_keys(), recorder.client(), [].append)
    _, row = request(world, registry, QUESTION, answering)
    assert said(explain({**row, "children": []}), "shadow") == "not drawn: no_shadow_runner"
