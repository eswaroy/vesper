"""The eval runner's arithmetic and its judgement about what counts as a failure.

The distinction these pin down is the one the whole score rests on: dispatching the
*wrong* capability and dispatching when *nothing* should run are counted apart from
simply missing, because wrong execution is worse than no match.
"""

from dataclasses import dataclass
from pathlib import Path

import pytest

from vesper.eval.golden import GoldenEntry, GoldenSet
from vesper.eval.report import format_report
from vesper.eval.runner import (
    CLARIFIED,
    CORRECT,
    FALSE_DISPATCH,
    MISSED,
    WRONG_CAPABILITY,
    run_eval,
)


# ------------------------------------------------------------------ stubs
@dataclass
class FakeSpec:
    id: str


@dataclass
class FakeMatch:
    spec: FakeSpec
    score: float


@dataclass
class FakeValue:
    value: str


@dataclass
class FakeResolution:
    verdict: FakeValue
    path: FakeValue
    reason: str
    capability: FakeSpec | None
    top: FakeMatch | None


class FakeResolver:
    """Returns a scripted decision per request, so the arithmetic is the only variable."""

    def __init__(self, decisions):
        self.decisions = decisions

    def resolve(self, text, vector, **kwargs):
        verdict, capability = self.decisions[text]
        spec = FakeSpec(capability) if capability else None
        return FakeResolution(
            verdict=FakeValue(verdict),
            path=FakeValue("embedding"),
            reason="" if verdict == "dispatch" else "nothing scored high enough",
            capability=spec,
            top=FakeMatch(spec, 0.9) if spec else None,
        )


class FakeEmbedder:
    def embed(self, texts):
        return [[0.0] for _ in texts]


def entry(identifier, verdict, capability=None, params=None):
    return GoldenEntry(
        id=identifier,
        request=f"request {identifier}",
        verdict=verdict,
        capability=capability,
        params=params,
    )


def run(entries, decisions, **kwargs):
    golden = GoldenSet(entries=tuple(entries), source=Path("golden.yaml"))
    resolver = FakeResolver({e.request: decisions[e.id] for e in entries})
    return run_eval(golden, registry=None, embedder=FakeEmbedder(), resolver=resolver, **kwargs)


# ------------------------------------------------------------------ classification
@pytest.mark.parametrize(
    ("expected", "expected_capability", "got", "got_capability", "outcome"),
    [
        ("dispatch", "doc.convert", "dispatch", "doc.convert", CORRECT),
        ("dispatch", "doc.convert", "dispatch", "pdf.extract_text", WRONG_CAPABILITY),
        ("dispatch", "doc.convert", "no_capability", None, MISSED),
        ("dispatch", "doc.convert", "clarify", None, CLARIFIED),
        ("no_capability", None, "no_capability", None, CORRECT),
        ("no_capability", None, "dispatch", "doc.convert", FALSE_DISPATCH),
        ("no_capability", None, "clarify", None, CLARIFIED),
        ("clarify", None, "clarify", None, CORRECT),
        ("no_capability", None, "unavailable", None, CORRECT),
    ],
)
def test_each_way_a_decision_can_land(expected, expected_capability, got, got_capability, outcome):
    entries = [entry("e-01", expected, expected_capability)]
    report = run(entries, {"e-01": (got, got_capability)}, execute=False)
    assert report.results[0].outcome == outcome


def test_a_missed_request_and_a_wrongly_dispatched_one_are_not_the_same_failure():
    entries = [entry("a", "dispatch", "doc.convert"), entry("b", "dispatch", "doc.convert")]
    report = run(
        entries,
        {"a": ("no_capability", None), "b": ("dispatch", "pdf.extract_text")},
        execute=False,
    )
    assert report.recall_at_1 == 0.0
    assert report.false_dispatch_rate == 0.5  # only b would have run the wrong thing


# ------------------------------------------------------------------ the metrics
def test_the_metrics_add_up():
    entries = [
        entry("p-1", "dispatch", "doc.convert"),
        entry("p-2", "dispatch", "doc.convert"),
        entry("p-3", "dispatch", "pdf.extract_text"),
        entry("n-1", "no_capability"),
        entry("n-2", "no_capability"),
    ]
    report = run(
        entries,
        {
            "p-1": ("dispatch", "doc.convert"),  # correct
            "p-2": ("clarify", None),  # asked instead
            "p-3": ("dispatch", "pdf.extract_text"),  # correct
            "n-1": ("no_capability", None),  # correct
            "n-2": ("dispatch", "doc.convert"),  # false dispatch
        },
        execute=False,
    )
    assert report.total == 5
    assert report.recall_at_1 == pytest.approx(2 / 3)
    assert report.refusal_accuracy == pytest.approx(1 / 2)
    assert report.false_dispatch_rate == pytest.approx(1 / 5)
    assert report.clarify_rate == pytest.approx(1 / 5)
    assert report.routing_accuracy == pytest.approx(3 / 5)
    assert [r.entry.id for r in report.failures] == ["p-2", "n-2"]


def test_a_set_with_no_negatives_does_not_divide_by_zero():
    report = run(
        [entry("p-1", "dispatch", "doc.convert")],
        {"p-1": ("dispatch", "doc.convert")},
        execute=False,
    )
    assert report.refusal_accuracy == 0.0 and report.routing_accuracy == 1.0  # fmt: skip


def test_execution_is_only_attempted_where_the_entry_asks_and_routing_agreed(monkeypatch):
    executed = []

    class FakeExecution:
        status = FakeValue("succeeded")
        reason = ""

    class FakeExecutor:
        def __init__(self, runs_root=None):
            pass

        def execute(self, spec, params):
            executed.append(params)
            return FakeExecution()

    class FakeRegistry:
        def get(self, identifier):
            return FakeSpec(identifier)

    monkeypatch.setattr("vesper.core.executor.Executor", FakeExecutor)
    entries = [
        entry("run-me", "dispatch", "doc.convert", params={"target_format": "docx"}),
        entry("no-params", "dispatch", "doc.convert"),
        entry("misrouted", "dispatch", "doc.convert", params={"target_format": "pdf"}),
    ]
    golden = GoldenSet(entries=tuple(entries), source=Path("g.yaml"))
    resolver = FakeResolver(
        {
            "request run-me": ("dispatch", "doc.convert"),
            "request no-params": ("dispatch", "doc.convert"),
            "request misrouted": ("dispatch", "pdf.extract_text"),
        }
    )
    report = run_eval(golden, FakeRegistry(), FakeEmbedder(), resolver=resolver)

    assert executed == [{"target_format": "docx"}]  # never run when routing went elsewhere
    assert report.execution_success_rate == 1.0
    assert len(report.execution_results) == 1


def test_a_failed_execution_is_a_failure_even_when_routing_was_right(monkeypatch):
    class FakeExecution:
        status = FakeValue("verification_failed")
        reason = "output_non_empty: the file is empty"

    class FakeExecutor:
        def __init__(self, runs_root=None):
            pass

        def execute(self, spec, params):
            return FakeExecution()

    class FakeRegistry:
        def get(self, identifier):
            return FakeSpec(identifier)

    monkeypatch.setattr("vesper.core.executor.Executor", FakeExecutor)
    entries = [entry("e-1", "dispatch", "doc.convert", params={"x": 1})]
    golden = GoldenSet(entries=tuple(entries), source=Path("g.yaml"))
    resolver = FakeResolver({"request e-1": ("dispatch", "doc.convert")})
    report = run_eval(golden, FakeRegistry(), FakeEmbedder(), resolver=resolver)

    result = report.results[0]
    assert result.routed_correctly and result.executed_correctly is False
    assert report.end_to_end_rate == 0.0
    assert report.failures == [result]
    assert "output_non_empty" in report.as_dict()["failures"][0]["reason"]


# ------------------------------------------------------------------ reporting
def test_the_report_states_the_score_and_every_failure():
    entries = [entry("p-1", "dispatch", "doc.convert"), entry("n-1", "no_capability")]
    report = run(
        entries, {"p-1": ("dispatch", "doc.convert"), "n-1": ("dispatch", "doc.convert")},
        execute=False,
    )  # fmt: skip
    text = format_report(report)
    assert "routing accuracy" in text and "50.0%" in text
    assert "false dispatch" in text
    assert "n-1" in text and "false dispatch" in text
    assert "model calls           0" in text


def test_a_clean_report_says_so():
    report = run([entry("p-1", "dispatch", "doc.convert")], {"p-1": ("dispatch", "doc.convert")},
                 execute=False)  # fmt: skip
    assert "no failures" in format_report(report)
    assert report.as_dict()["failures"] == []


def test_the_summary_dict_is_json_ready():
    import json

    report = run([entry("p-1", "dispatch", "doc.convert")], {"p-1": ("dispatch", "doc.convert")},
                 execute=False)  # fmt: skip
    payload = json.loads(json.dumps(report.as_dict()))
    assert payload["entries"] == 1
    assert payload["model_calls"] == 0  # Phase 1 makes none; the runner cannot open that path


def test_asking_instead_of_deciding_is_reported_but_is_not_a_regression():
    """The gate blocks on wrong decisions, not cautious ones."""
    entries = [
        entry("asked", "dispatch", "doc.convert"),
        entry("wrong", "no_capability"),
    ]
    report = run(
        entries, {"asked": ("clarify", None), "wrong": ("dispatch", "doc.convert")}, execute=False
    )
    assert [r.entry.id for r in report.failures] == ["asked", "wrong"]
    assert [r.entry.id for r in report.regressions] == ["wrong"]
    assert report.as_dict()["regressions"] == 1
    assert "1 wrong, 1 asked instead" in format_report(report)


# ------------------------------------------------------------------ known misses
def golden_with(entries, known):
    return GoldenSet(entries=tuple(entries), source=Path("g.yaml"), known_misses=frozenset(known))


def test_a_known_miss_is_counted_and_printed_but_does_not_fail_the_command():
    entries = [entry("miss", "dispatch", "doc.convert"), entry("other", "dispatch", "doc.convert")]
    resolver = FakeResolver(
        {"request miss": ("no_capability", None), "request other": ("dispatch", "doc.convert")}
    )
    report = run_eval(
        golden_with(entries, ["miss"]), None, FakeEmbedder(), resolver=resolver, execute=False
    )
    assert report.recall_at_1 == 0.5  # the number stays honest
    assert [r.entry.id for r in report.failures] == ["miss"]
    assert report.regressions == []  # but the gate stays green
    assert "1 known and recorded" in format_report(report)
    assert "(known)" in format_report(report)


def test_a_known_miss_that_starts_passing_is_reported_as_stale():
    entries = [entry("miss", "dispatch", "doc.convert")]
    resolver = FakeResolver({"request miss": ("dispatch", "doc.convert")})
    report = run_eval(
        golden_with(entries, ["miss"]), None, FakeEmbedder(), resolver=resolver, execute=False
    )
    assert [r.entry.id for r in report.fixed_misses] == ["miss"]
    assert "remove them from known_misses" in format_report(report)


def test_a_request_that_yields_no_parameters_fails_without_running_anything(monkeypatch):
    """Routed right, but the request alone did not say enough: never run on a guess."""
    from vesper.capabilities.registry import Registry
    from vesper.eval.runner import EXTRACTION_FAILED

    ran = []

    class FakeExecutor:
        def __init__(self, runs_root=None):
            pass

        def execute(self, spec, params):
            ran.append(params)
            raise AssertionError("must not run")

    monkeypatch.setattr("vesper.core.executor.Executor", FakeExecutor)
    registry = Registry.load()
    entries = [
        GoldenEntry(
            id="typed",
            request="convert a file that is not named anywhere to word",
            verdict="dispatch",
            capability="doc.convert",
            from_request=True,
        )
    ]
    resolver = FakeResolver({entries[0].request: ("dispatch", "doc.convert")})
    report = run_eval(
        GoldenSet(entries=tuple(entries), source=Path("g.yaml"), home=Path.cwd()),
        registry,
        FakeEmbedder(),
        resolver=resolver,
    )
    assert ran == []
    assert report.results[0].execution_status == EXTRACTION_FAILED
    assert report.extraction_success_rate == 0.0
    assert "no parameters" in format_report(report)


# ------------------------------------------------------------------ routes (golden set v9)
class RouteRegistry:
    def get(self, capability_id):
        from types import SimpleNamespace

        return SimpleNamespace(
            capability_class="ACTION" if capability_id.startswith("fs.") else "TOOL"
        )


def routed(identifier, request, verdict="no_capability", capability=None, route=None):
    return GoldenEntry(id=identifier, request=request, verdict=verdict, capability=capability,
                       route=route)  # fmt: skip


def run_routes(entries, decisions):
    from vesper.core.resolver import Resolution, Verdict

    class Resolver:
        def resolve(self, text, vector, **kwargs):
            verdict, capability = decisions[text]
            spec = None
            if capability:
                from types import SimpleNamespace

                klass = "ACTION" if capability.startswith("fs.") else "TOOL"
                spec = SimpleNamespace(id=capability, capability_class=klass)
            from vesper.core.enums import ResolutionPath

            return Resolution(
                Verdict(verdict), ResolutionPath.EMBEDDING, "scripted", capability=spec
            )

    golden = GoldenSet(entries=tuple(entries), source=Path("golden.yaml"))
    return run_eval(golden, registry=RouteRegistry(), embedder=FakeEmbedder(),
                    resolver=Resolver(), execute=False)  # fmt: skip


def test_route_accuracy_and_its_asymmetric_counterparts():
    from vesper.eval.runner import MODEL_ANSWERED, UNANSWERED

    entries = [
        routed("q", "what is a b-tree", route="model"),
        routed("w", "install pandas for me", route="wish"),
        routed("t", "convert a.pdf to word", "dispatch", "doc.convert"),
        routed("a", "organise my downloads", "dispatch", "fs.organise"),
        routed("mis", "explain b-trees to me", route="wish"),  # a model's answer where none belongs
        routed("un", "install numpy for me", route="model"),  # a model's job sent to the wish list
    ]
    decisions = {e.request: ("no_capability", None) for e in entries}
    decisions["convert a.pdf to word"] = ("dispatch", "doc.convert")
    decisions["organise my downloads"] = ("dispatch", "fs.organise")
    report = run_routes(entries, decisions)
    by_id = {r.entry.id: r for r in report.results}
    assert [by_id[i].route for i in ("q", "w", "t", "a")] == ["model", "wish", "tool", "action"]
    assert by_id["mis"].route_outcome == MODEL_ANSWERED
    assert by_id["un"].route_outcome == UNANSWERED
    assert report.route_accuracy == 4 / 6
    assert [r.entry.id for r in report.model_answered] == ["mis"]
    assert {r.entry.id for r in report.regressions} == {"mis", "un"}
    assert report.as_dict()["routes"] == {"action": 1, "model": 2, "tool": 1, "wish": 2}
    assert "route accuracy" in format_report(report) and "model answered" in format_report(report)


def test_asking_is_a_cautious_route_not_a_regression():
    entries = [routed("q", "what is a b-tree", route="model")]
    report = run_routes(entries, {"what is a b-tree": ("clarify", None)})
    assert report.results[0].route_outcome == CLARIFIED
    assert report.regressions == []


def test_score_reliability_counts_how_often_the_top_candidate_was_right():
    entries = [
        entry("a", "dispatch", "doc.convert"),
        entry("b", "dispatch", "fs.organise"),
        entry("n", "no_capability"),  # a negative's top candidate is never right
    ]
    report = run(entries, {"a": ("dispatch", "doc.convert"), "b": ("dispatch", "fs.organise"),
                           "n": ("dispatch", "doc.convert")}, execute=False)  # fmt: skip
    found = report.reliability()
    top_band = found["bands"][0]
    assert top_band["band"] == ">= 0.80" and (top_band["entries"], top_band["top_is_right"]) == (
        3,
        2,
    )
    assert found["ece"] == round(abs(2 / 3 - 0.9), 4)  # one bin: 0.9 confidence, 2/3 right
    assert "score reliability" in format_report(report)


def test_needless_questions_are_counted_apart_from_useful_ones():
    # C4's gate: a question whose top candidate was the one wanted, or asked when nothing
    # should run, cost the person a keystroke for nothing; one between real candidates did not.
    entries = [
        entry("top", "dispatch", "doc.convert"),
        entry("other", "dispatch", "fs.organise"),
        entry("none", "no_capability"),
        entry("meant", "clarify"),
        entry("ran", "dispatch", "doc.convert"),
    ]
    report = run(entries, {"top": ("clarify", "doc.convert"), "other": ("clarify", "doc.convert"),
                           "none": ("clarify", "doc.convert"), "meant": ("clarify", "doc.convert"),
                           "ran": ("dispatch", "doc.convert")}, execute=False)  # fmt: skip
    assert report.questions() == {"asked": 4, "needless": 2, "top_right": 1, "nothing_wanted": 1}
    assert report.as_dict()["questions"]["needless"] == 2
    assert report.sealed_summary()["questions"]["needless"] == 2
    assert "needless questions" in format_report(report)
