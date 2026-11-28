"""G2 of the top-tier plan: the per-stage latency budgets (guardrails section 4), held by a number.

Each test names the production change that would make it fail."""

from vesper.eval import budgets


def test_the_budgets_are_the_guardrails_table() -> None:
    """Fails if a budget drifts from vesper-guardrails section 4 without the table changing."""
    assert budgets.BUDGETS_MS == {"2": 5.0, "3": 20.0, "4": 10.0, "5": 5.0, "6": 10.0,
                                  "10": 5.0, "11": 1.0}  # fmt: skip


def test_a_stage_is_the_sum_of_its_parts_and_a_one_off_load_is_left_out() -> None:
    stages = {"3_triage": 4.0, "3_side_effects": 2.5, "2_cache": 1.0, "2_cache_load": 300.0,
              "6_resolution": 9.0, "6_provenance": 0.5, "13_execution": 900.0,
              "3_embedding": 12.0, "10_plan": 20000.0}  # fmt: skip
    assert budgets.per_request(stages) == {"2": 1.0, "3": 18.5, "6": 9.5}


def test_stage_10_is_not_measured_and_says_why() -> None:
    """The guardrails' stage 10 is plan validation; the only stage-10 time recorded (10_plan) is an
    ACTION's read-only planning, off the always-run path, which reads the machine. Fails if it is
    counted against plan validation's 5 ms, or left out silently."""
    assert "10" not in budgets.MEASURED and "10" in budgets.BUDGETS_MS
    text = budgets.format_verdict({}, budgets.Verdict(), power="AC")
    assert "10 plan validation: not measured" in text


def test_measure_gives_n_p50_and_p95_per_stage() -> None:
    rows = [{"3_triage": float(ms)} for ms in range(1, 21)]
    found = budgets.measure(rows)
    assert found["3"] == {"n": 20, "p50": 10.5, "p95": 19.0}


def test_a_stage_newly_over_its_budget_fails() -> None:
    """Fails if a change that breaks a budget could pass (the plan's G2 gate)."""
    now = {"4": {"n": 10, "p50": 5.0, "p95": 12.0}}
    before = {"4": {"n": 10, "p50": 4.0, "p95": 8.0}}
    verdict = budgets.check(now, before, power="AC")
    assert verdict.failed and "4" in verdict.failures[0]


def test_a_stage_already_over_budget_fails_only_when_it_gets_worse() -> None:
    """The resolver was over its 10 ms before this gate existed: said, never hidden, and held."""
    before = {"6": {"n": 10, "p50": 14.0, "p95": 23.8}}
    held = budgets.check({"6": {"n": 10, "p50": 14.0, "p95": 25.0}}, before, power="AC")
    assert not held.failed and held.known and "6" in held.known[0]
    worse = budgets.check({"6": {"n": 10, "p50": 14.0, "p95": 30.0}}, before, power="AC")
    assert worse.failed


def test_a_battery_run_reports_and_never_fails() -> None:
    """On battery the CPU runs at about a third of its clock: every time is an upper bound."""
    verdict = budgets.check({"4": {"n": 10, "p50": 5.0, "p95": 40.0}}, None, power="battery")
    assert not verdict.failed and verdict.over


def test_a_first_run_with_no_baseline_fails_on_any_breach() -> None:
    verdict = budgets.check({"11": {"n": 3, "p50": 0.5, "p95": 1.4}}, None, power="AC")
    assert verdict.failed


def test_a_baseline_on_other_power_is_not_compared() -> None:
    """A battery record is not a baseline for an AC run (and the other way round)."""
    before_line = {"power": "battery", "stages": {"6": {"n": 9, "p50": 30.0, "p95": 60.0}}}
    assert budgets.baseline([before_line], power="AC") is None
    ac_line = {"power": "AC", "stages": {"6": {"n": 9, "p50": 14.0, "p95": 23.8}}}
    assert budgets.baseline([ac_line, before_line], power="AC") == ac_line["stages"]


def test_golden_requests_are_timed_as_dry_runs_on_the_real_request_path(
    tmp_path, monkeypatch
) -> None:
    """Fails if the collector stops going through run_request (the stages it times are its)
    or ever executes anything (a dry run changes nothing and calls no model)."""
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.core import executor as executor_module

    def never(*args, **kwargs):
        raise AssertionError("an ACTION was planned: that reads the machine")

    monkeypatch.setattr(executor_module.Executor, "plan_action", never)

    requests = ["convert report.pdf to word", "what is the capital of France",
                "organise my downloads folder"]  # fmt: skip
    rows = budgets.collect(requests, registry=Registry.load(embedder=RealisticEmbedder()),
                           embedder=RealisticEmbedder(), home=tmp_path)  # fmt: skip
    assert len(rows) == 3
    found = budgets.measure(rows)
    assert {"3", "4", "6"} <= set(found)
    assert not list((tmp_path / "runs").glob("*"))  # nothing ran
    assert all("3_embedding" in row for row in rows)  # the request's one bge pass is stage 3's


def test_each_request_keeps_its_fastest_run_of_each_stage() -> None:
    """Fails if a busy machine's slow run were counted: other work only ever adds time, so each
    stage's minimum over the repeats is what the code costs (G2, measured: another program's
    load doubled every stage of one run, the untouched gate's too)."""
    runs = [{"4_sensitivity": 0.4, "6_resolution": 20.0},
            {"4_sensitivity": 0.1, "6_resolution": 9.0},
            {"4_sensitivity": 0.2, "6_resolution": 30.0}]  # fmt: skip
    assert budgets.fastest(runs) == {"4_sensitivity": 0.1, "6_resolution": 9.0}


def test_the_sample_is_seeded_and_never_larger_than_asked() -> None:
    requests = [f"request {n}" for n in range(1000)]
    first = budgets.sample(requests, 400)
    assert len(first) == 400 and first == budgets.sample(requests, 400)
    assert budgets.sample(requests[:10], 400) == requests[:10]


def test_the_sample_is_run_once_untimed_before_it_is_timed(tmp_path, monkeypatch) -> None:
    """Fails if the first, cold pass counted (G2, measured on AC in one process: stage 6's p95
    29.6 ms on the first pass, 5.9 ms by the third; the CPU's clock and caches warm up)."""
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.core import orchestrator

    asked = []
    real = orchestrator.run_request
    monkeypatch.setattr(orchestrator, "run_request",
                        lambda text, **kw: asked.append(text) or real(text, **kw))  # fmt: skip
    rows = budgets.collect(["what is a heap", "convert a.pdf to word"],
                           registry=Registry.load(embedder=RealisticEmbedder()),
                           embedder=RealisticEmbedder(), home=tmp_path, repeats=2,
                           warm_up=True)  # fmt: skip
    assert len(rows) == 2
    assert len(asked) == 2 + 2 * 2  # the untimed pass, then two timed runs of each
