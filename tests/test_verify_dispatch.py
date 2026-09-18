"""The verification engine: what passes, what fails, and what is honestly unknown.

The asymmetry that shapes every assertion here: a false PASS poisons the
distillation set, mislabels the success predictor and ships a broken result. A
false FAIL costs one escalation.
"""

import pytest

from capability_fixtures import tool
from vesper.capabilities.spec import CapabilitySpec
from vesper.verify import contract, dispatch
from vesper.verify.contract import CheckContext, CheckOutcome, CheckResult, check


@pytest.fixture(autouse=True)
def _isolated_registry(monkeypatch):
    """Each test gets the real check library plus whatever it registers itself."""
    monkeypatch.setattr(contract, "_REGISTRY", dict(contract._REGISTRY))


def spec(**overrides) -> CapabilitySpec:
    return CapabilitySpec.from_mapping(tool(**overrides), source="test.yaml")


def register(name, function):
    check(name)(function)
    return name


def always(passed: bool, reason="because", **kwargs):
    def run(result, params, context):
        return CheckResult.ok(reason) if passed else CheckResult.failed(reason, **kwargs)

    return run


# ------------------------------------------------------------------ the happy path
def test_all_checks_pass():
    register("a", always(True, "a is fine"))
    register("b", always(True, "b is fine"))
    verification = dispatch.verify(spec(verifier=["a", "b"]), {}, {})

    assert verification.passed
    assert verification.outcome is CheckOutcome.PASSED
    assert verification.score == 1.0
    assert [run.name for run in verification.runs] == ["a", "b"]
    assert verification.reasons() == ()


def test_the_bundle_short_circuits_on_the_first_failure():
    ran = []
    register("first", always(True, "ok"))
    register("second", always(False, "wrong page count"))
    register("third", lambda result, params, context: ran.append("third") or CheckResult.ok("ok"))

    verification = dispatch.verify(spec(verifier=["first", "second", "third"]), {}, {})
    assert ran == []
    assert [run.outcome for run in verification.runs] == [
        CheckOutcome.PASSED,
        CheckOutcome.FAILED,
        CheckOutcome.SKIPPED,
    ]
    assert verification.reasons() == ("second: wrong page count",)


def test_checks_run_in_the_order_the_spec_lists_them():
    order = []

    def record(name):
        def run(result, params, context):
            order.append(name)
            return CheckResult.ok("ok")

        return run

    for name in ("one", "two", "three"):
        register(name, record(name))
    dispatch.verify(spec(verifier=["three", "one", "two"]), {}, {})
    assert order == ["three", "one", "two"]


# ------------------------------------------------------------------ broken checks
def test_a_check_that_raises_is_broken_not_failed():
    # "The output is wrong" and "the checker is broken" are different problems,
    # and conflating them sends you debugging the wrong component.
    def explode(result, params, context):
        raise ZeroDivisionError("bad arithmetic in the check")

    register("explodes", explode)
    verification = dispatch.verify(spec(verifier=["explodes"]), {}, {})

    assert verification.outcome is CheckOutcome.BROKEN
    assert not verification.passed
    assert verification.failures == ()
    assert "ZeroDivisionError" in verification.broken[0].reason


def test_a_broken_check_does_not_stop_the_rest_of_the_bundle():
    def explode(result, params, context):
        raise RuntimeError("boom")

    register("explodes", explode)
    register("fine", always(True, "ok"))
    verification = dispatch.verify(spec(verifier=["explodes", "fine"]), {}, {})
    assert [run.outcome for run in verification.runs] == [CheckOutcome.BROKEN, CheckOutcome.PASSED]
    assert verification.outcome is CheckOutcome.BROKEN


def test_a_genuine_failure_outranks_a_broken_check():
    def explode(result, params, context):
        raise RuntimeError("boom")

    register("explodes", explode)
    register("fails", always(False, "empty output"))
    verification = dispatch.verify(spec(verifier=["explodes", "fails"]), {}, {})
    assert verification.outcome is CheckOutcome.FAILED  # says what to do next


def test_a_check_returning_the_wrong_type_is_broken():
    register("confused", lambda result, params, context: True)
    verification = dispatch.verify(spec(verifier=["confused"]), {}, {})
    assert verification.outcome is CheckOutcome.BROKEN
    assert "expected CheckResult" in verification.broken[0].reason


def test_an_unregistered_check_is_broken_and_names_what_exists():
    verification = dispatch.verify(spec(verifier=["no_such_check"]), {}, {})
    assert verification.outcome is CheckOutcome.BROKEN
    assert "no check named 'no_such_check'" in verification.broken[0].reason


def test_an_empty_bundle_is_never_a_pass():
    empty = CapabilitySpec.from_mapping(tool(verifier=["a"]), source="t.yaml")
    object.__setattr__(empty, "verifier", ())
    verification = dispatch.verify(empty, {}, {})
    assert verification.outcome is CheckOutcome.BROKEN
    assert "nothing is verified" in verification.diagnosis()


# ------------------------------------------------------------------ scores and traces
def test_score_is_the_mean_over_checks_that_ran():
    register("half", lambda result, params, context: CheckResult.ok("partial", score=0.5))
    register("full", always(True, "ok"))
    assert dispatch.verify(spec(verifier=["half", "full"]), {}, {}).score == 0.75


def test_skipped_and_broken_checks_do_not_dilute_the_score():
    register("fails", always(False, "no"))
    register("later", always(True, "ok"))
    assert dispatch.verify(spec(verifier=["fails", "later"]), {}, {}).score == 0.0


def test_trace_fields_are_written_for_successes_too():
    # Without the pass distribution nothing downstream can be calibrated.
    register("a", always(True, "all good"))
    fields = dispatch.verify(spec(verifier=["a"]), {}, {}).as_trace_fields()

    assert fields["verifier_score"] == 1.0
    detail = fields["verifier_detail"]  # a structure: the store encodes JSON columns
    assert detail["outcome"] == "passed"
    assert detail["checks"][0]["check"] == "a"
    assert detail["checks"][0]["reason"] == "all good"
    assert detail["duration_ms"] >= 0


def test_the_diagnosis_says_what_happened_and_never_a_bare_error():
    register("pages", always(False, "produced a 0-page docx"))
    diagnosis = dispatch.verify(spec(verifier=["pages"]), {}, {}).diagnosis()
    assert "pdf.to_docx" in diagnosis and "produced a 0-page docx" in diagnosis


def test_a_broken_bundle_says_the_output_is_unchecked_not_that_it_is_wrong():
    def explode(result, params, context):
        raise RuntimeError("boom")

    register("explodes", explode)
    diagnosis = dispatch.verify(spec(verifier=["explodes"]), {}, {}).diagnosis()
    assert "could not be verified" in diagnosis and "unchecked" in diagnosis


def test_the_bundle_is_timed():
    register("a", always(True, "ok"))
    verification = dispatch.verify(spec(verifier=["a"]), {}, {})
    assert 0 <= verification.duration_ms < dispatch.BUNDLE_BUDGET_MS


# ------------------------------------------------------------------ registry
def test_unknown_checks_reports_what_a_spec_names_but_nothing_registers():
    assert dispatch.unknown_checks(spec(verifier=["file_exists"])) == []
    assert dispatch.unknown_checks(spec(verifier=["file_exists", "ghost"])) == ["ghost"]


def test_registering_the_same_name_twice_is_refused():
    register("taken", always(True))
    with pytest.raises(ValueError, match="already registered"):
        register("taken", always(False))


def test_a_check_result_must_carry_a_reason():
    with pytest.raises(ValueError, match="needs a reason"):
        CheckResult.ok("  ")


def test_a_passing_check_cannot_be_repairable():
    with pytest.raises(ValueError, match="cannot be repairable"):
        CheckResult(passed=True, reason="fine", repairable=True)


def test_a_score_outside_the_unit_interval_is_refused():
    with pytest.raises(ValueError, match=r"\[0, 1\]"):
        CheckResult.ok("fine", score=1.5)


# ------------------------------------------------------------------ context helpers
def test_the_context_finds_files_from_the_schemas_not_from_hardcoded_names():
    context = CheckContext(spec=spec())
    outputs = context.file_outputs({"artifact": "out.docx", "page_count": 3})
    assert [path.name for path in outputs] == ["out.docx"]

    inputs = context.input_paths({"source_path": "in.pdf", "output_path": "out.docx"})
    assert [path.name for path in inputs] == ["in.pdf"]  # only must_exist properties
