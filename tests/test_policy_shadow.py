"""Propensity is written at decision time; shadows run one rung up and never get in the way."""

import random

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, status, vault_with_keys
from vesper.core.cascade import TraceBreaker
from vesper.core.governor import Governor, HardStop
from vesper.core.model_registry import next_rung
from vesper.core.orchestrator import ask
from vesper.core.policy import DETERMINISTIC, ModelPolicy
from vesper.core.provider_config import GEMINI, GROQ
from vesper.core.shadow import ShadowRunner
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.sensitivity import EgressGate


class FixedRandom(random.Random):
    def __init__(self, value):
        super().__init__(0)
        self.value = value

    def random(self):
        return self.value


# ------------------------------------------------------------------ the policy
def test_a_deterministic_policy_records_propensity_one():
    choice = DETERMINISTIC.choose((GEMINI, GROQ))
    assert choice.order == (GEMINI, GROQ) and choice.propensity == 1.0 and not choice.explored


def test_greedy_choice_has_propensity_one_minus_epsilon():
    choice = ModelPolicy(0.05, rng=FixedRandom(0.5)).choose((GEMINI, GROQ))
    assert choice.order == (GEMINI, GROQ)
    assert choice.propensity == pytest.approx(0.95) and not choice.explored


def test_exploring_puts_another_rung_first_with_its_own_propensity():
    choice = ModelPolicy(0.05, rng=FixedRandom(0.01)).choose((GEMINI, GROQ))
    assert choice.order == (GROQ, GEMINI)  # the other rung still falls back to the first
    assert choice.propensity == pytest.approx(0.05) and choice.explored


def test_one_provider_leaves_nothing_to_explore():
    assert ModelPolicy(0.5).choose((GROQ,)).propensity == 1.0


def test_exploration_rate_is_what_it_says():
    policy = ModelPolicy(0.05, rng=random.Random(20260926))  # noqa: S311 - test sampling
    explored = sum(policy.choose((GEMINI, GROQ)).explored for _ in range(20_000))
    assert 800 <= explored <= 1200  # 5% of 20,000 = 1,000


def test_epsilon_must_leave_room_for_the_greedy_choice():
    with pytest.raises(ValueError):
        ModelPolicy(1.0)


# ------------------------------------------------------------------ ask records it
class Setup:
    def __init__(self, db_path, routes):
        self.vault = vault_with_keys()
        self.gate = EgressGate(self.vault.redactor())
        self.recorder = Recorder(routes)
        self.writer = TraceWriter(db_path, redactor=self.gate.redactor)
        self.store = TraceStore(db_path)
        self.client = self.recorder.client()

    def runner(self, rate=1.0, background=False, spent=0.0, **budget):
        from vesper.core.governor import Budget

        return ShadowRunner(
            vault=self.vault, gate=self.gate, client=self.client, writer=self.writer,
            governor=Governor(lambda since: spent, Budget(**budget)),
            breaker=TraceBreaker(self.store.recent_provider_attempts),
            rate=rate, background=background,
        )  # fmt: skip

    def ask(self, text="what is a b-tree", **options):
        outcome = ask(
            text, providers=[GEMINI, GROQ], writer=self.writer, store=self.store,
            vault=self.vault, gate=self.gate, client=self.client, on_text=lambda p: None,
            **options,
        )  # fmt: skip
        self.writer.flush()
        return outcome

    def close(self):
        self.client.close()
        self.writer.close()
        self.store.close()


@pytest.fixture
def setup(db_path):
    s = Setup(db_path, {GEMINI_HOST: ok("the answer"), GROQ_HOST: ok("the shadow answer")})
    yield s
    s.close()


def test_an_explored_answer_records_its_propensity_and_order(setup):
    outcome = setup.ask(policy=ModelPolicy(0.05, rng=FixedRandom(0.0)))
    row = setup.store.get(outcome.trace_id)
    assert row["executed"] == "groq/openai/gpt-oss-120b"
    assert row["propensity"] == pytest.approx(0.05)
    assert row["plan_json"] == {
        "order": ["groq/openai/gpt-oss-120b", "gemini/gemini-3.5-flash-lite"],
        "explored": True, "epsilon": 0.05,
    }  # fmt: skip


# ------------------------------------------------------------------ shadows
def test_a_sampled_answer_gets_a_shadow_row_one_rung_up(setup):
    outcome = setup.ask(shadow=setup.runner())
    parent = setup.store.get(outcome.trace_id)
    (shadow,) = [r for r in setup.store.children(outcome.trace_id) if r["is_shadow"]]
    assert parent["executed"] == "gemini/gemini-3.5-flash-lite"
    assert shadow["executed"] == "groq/openai/gpt-oss-120b"
    assert shadow["output_text"] == "the shadow answer"
    assert shadow["route"] == "model" and shadow["cost_usd"] == 0.0
    assert shadow["params_json"] == {
        "shadow_of": "gemini/gemini-3.5-flash-lite", "rung_above": "groq/openai/gpt-oss-120b",
        "sample_rate": 1.0,
    }  # fmt: skip
    assert shadow["raw_text"] is None  # the parent holds the words, once
    live = setup.store._conn().execute("SELECT id FROM traces_live").fetchall()  # noqa: SLF001
    assert shadow["id"] not in {row["id"] for row in live}  # never a success or latency row


def test_the_shadow_never_reaches_the_person(setup):
    shown = []
    ask(
        "what is a b-tree", providers=[GEMINI, GROQ], writer=setup.writer, store=setup.store,
        vault=setup.vault, gate=setup.gate, client=setup.client, on_text=shown.append,
        shadow=setup.runner(),
    )  # fmt: skip
    assert "".join(shown) == "the answer"


def test_unsampled_answers_have_no_shadow(setup):
    outcome = setup.ask(shadow=setup.runner(rate=0.0))
    assert not any(r["is_shadow"] for r in setup.store.children(outcome.trace_id))


def test_an_answer_from_the_top_rung_has_no_shadow(db_path):
    s = Setup(db_path, {GEMINI_HOST: status(503), GROQ_HOST: ok("from groq")})
    try:
        runner = s.runner()
        outcome = s.ask(shadow=runner)
        assert s.store.get(outcome.trace_id)["executed"] == "groq/openai/gpt-oss-120b"
        assert runner.submitted == 0
    finally:
        s.close()


def test_a_shadow_the_budget_refuses_is_recorded_not_run(setup):
    before = len(setup.recorder.requests)
    runner = setup.runner(spent=20.0, hard_stop_action=HardStop.REFUSE)
    outcome = setup.ask(shadow=runner)
    (shadow,) = [r for r in setup.store.children(outcome.trace_id) if r["is_shadow"]]
    assert shadow["error"].startswith("shadow not run")
    assert len(setup.recorder.requests) == before + 1  # only the answer itself was sent


def test_a_failing_shadow_is_a_row_with_an_error_not_an_error_for_the_person(db_path):
    s = Setup(db_path, {GEMINI_HOST: ok("fine"), GROQ_HOST: status(500)})
    try:
        outcome = s.ask(shadow=s.runner())
        assert outcome.status == "answered"
        (shadow,) = [r for r in s.store.children(outcome.trace_id) if r["is_shadow"]]
        assert shadow["error"] and shadow["output_text"] is None
    finally:
        s.close()


def test_a_background_shadow_never_touches_the_store_from_its_thread(setup):
    runner = setup.runner(background=True)
    outcome = setup.ask(shadow=runner)
    runner.drain()
    setup.writer.flush()
    (shadow,) = [r for r in setup.store.children(outcome.trace_id) if r["is_shadow"]]
    assert shadow["error"] is None and shadow["output_text"] == "the shadow answer"


def test_shadow_spend_counts_against_the_budget(setup):
    setup.ask(shadow=setup.runner())
    rows = (
        setup.store._conn()
        .execute(  # noqa: SLF001
            "SELECT count(*) FROM traces_costed WHERE is_shadow = 1 AND cost_usd IS NOT NULL"
        )
        .fetchone()
    )
    assert rows[0] == 1


def test_next_rung_is_what_the_shadow_asks():
    assert next_rung(GEMINI) == GROQ
