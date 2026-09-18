"""`vesper "convert report.pdf to word"` — resolution, parameters, execution, trace.

This is Phase 1's exit criterion, so what it records matters as much as what it does:
one trace row carrying the decision *and* its outcome, a child row per attempt, and no
model call anywhere on the path.
"""

import shutil
from pathlib import Path

import pytest

from vesper.capabilities.registry import Registry
from vesper.core.executor import Executor
from vesper.core.orchestrator import run_request
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate

FIXTURES = Path(__file__).parent / "fixtures"


class RealisticEmbedder:
    """Scores by how much a request overlaps a capability's own words.

    The real bge-small is exercised by `vesper eval`; here the point is the lifecycle,
    and a deterministic embedder keeps the suite fast and the assertions exact.
    """

    model_name = "request-path-fake-v1"
    dim = 64

    def embed(self, texts):
        import hashlib
        import math

        vectors = []
        for text in texts:
            words = {word.strip(".,'\"").lower() for word in text.split()}
            raw = [0.0] * self.dim
            for word in words:
                index = int(hashlib.sha256(word.encode()).hexdigest(), 16) % self.dim
                raw[index] += 1.0
            norm = math.sqrt(sum(value * value for value in raw)) or 1.0
            vectors.append([value / norm for value in raw])
        return vectors


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def work(tmp_path):
    shutil.copy(FIXTURES / "three_page.pdf", tmp_path / "report.pdf")
    return tmp_path


@pytest.fixture
def traces(tmp_path):
    with (
        TraceWriter(tmp_path / "traces.sqlite", redactor=Redactor()) as writer,
        TraceStore(writer.db_path) as store,
    ):
        yield writer, store


def ask(text, *, registry, traces, work, tmp_path, dry_run=False):
    writer, store = traces
    return run_request(
        text,
        registry=registry,
        embedder=RealisticEmbedder(),
        executor=Executor(runs_root=tmp_path / "runs"),
        writer=writer,
        store=store,
        gate=EgressGate(Redactor()),
        cwd=work,
        dry_run=dry_run,
    )


def parent_row(traces, outcome):
    writer, store = traces
    writer.flush()
    return store.get(outcome.trace_id)


def child_rows(traces, outcome):
    writer, store = traces
    writer.flush()
    return store.children(outcome.trace_id)


# ------------------------------------------------------------------ the exit criterion
def test_a_pasted_error_is_diagnosed_end_to_end(registry, traces, work, tmp_path):
    """env.diagnose_error reaches execution by trigger, with the request as its input."""
    outcome = ask(
        "ModuleNotFoundError: No module named 'definitely_not_installed_xyz'",
        registry=registry,
        traces=traces,
        work=work,
        tmp_path=tmp_path,
    )
    assert outcome.status == "executed", outcome.resolution.reason
    assert outcome.resolution.capability.id == "env.diagnose_error"
    assert outcome.execution.succeeded
    assert outcome.execution.result["signature"] == "module_not_found"


def test_the_whole_decision_and_its_outcome_land_in_one_trace_row(registry, traces, work, tmp_path):
    outcome = ask(
        "ModuleNotFoundError: No module named 'pandas'",
        registry=registry,
        traces=traces,
        work=work,
        tmp_path=tmp_path,
    )
    parent = parent_row(traces, outcome)

    assert parent["matched_capability"] == "env.diagnose_error"
    assert parent["resolution_path"] == "trigger"
    assert parent["propensity"] == 1.0
    assert parent["executed"].startswith("env.diagnose_error@")
    assert parent["verifier_score"] == 1.0
    assert parent["side_effect_level"] == "FILESYSTEM_READ"
    assert parent["latency_ms_total"] > 0
    assert "6_resolution" in parent["latency_by_stage"]
    assert "9_parameters" in parent["latency_by_stage"]
    assert parent["tokens_in"] is None and parent["cost_usd"] in (None, 0)  # no model ran

    assert len(child_rows(traces, outcome)) == len(outcome.execution.attempts) == 1


def test_a_credential_in_a_pasted_error_never_reaches_the_trace_store(
    registry, traces, work, tmp_path
):
    """Tracebacks carry environment dumps; the store must hold the mask, not the secret."""
    secret = "hunter2-not-a-real-password"  # noqa: S105  a fake, to prove it is masked
    outcome = ask(
        f"ModuleNotFoundError: No module named 'x' (ADMIN_PASSWORD={secret})",
        registry=registry,
        traces=traces,
        work=work,
        tmp_path=tmp_path,
    )
    stored = str(parent_row(traces, outcome)["raw_text"])
    assert secret not in stored
    assert "REDACTED" in stored


# ------------------------------------------------------------------ what it refuses to do
def test_a_missing_parameter_stops_before_execution(registry, traces, work, tmp_path):
    outcome = ask(
        "convert nowhere.pdf to word",
        registry=registry,
        traces=traces,
        work=work,
        tmp_path=tmp_path,
    )
    assert outcome.resolution.capability.id == "doc.convert"  # by trigger, not embedding
    assert outcome.status == "needs_input"
    assert outcome.execution is None
    assert outcome.extraction.missing == ("source_path",)
    parent = parent_row(traces, outcome)
    assert parent["executed"] is None  # nothing ran, and the trace says so
    assert "missing parameter" in parent["error"]


def test_a_dry_run_decides_and_stops(registry, traces, work, tmp_path):
    outcome = ask(
        "ModuleNotFoundError: No module named 'pandas'",
        registry=registry,
        traces=traces,
        work=work,
        tmp_path=tmp_path,
        dry_run=True,
    )
    assert outcome.status == "needs_input" and outcome.execution is None
    assert outcome.extraction.complete  # it knew what to do; it just did not do it
    parent = parent_row(traces, outcome)
    assert parent["executed"] is None and parent["error"] == "dry run: not executed"


def test_a_request_nothing_handles_is_refused(registry, traces, work, tmp_path):
    outcome = ask(
        "what is the capital of France",
        registry=registry,
        traces=traces,
        work=work,
        tmp_path=tmp_path,
    )
    assert outcome.status == "no_capability"
    assert outcome.execution is None and outcome.extraction is None
    parent = parent_row(traces, outcome)
    assert parent["executed"] is None and parent["error"]


# ------------------------------------------------------------------ the CLI around it
def test_the_bare_form_is_not_mistaken_for_a_command():
    from vesper.cli.main import _is_bare_request, build_parser

    parser = build_parser()
    assert _is_bare_request(parser, ["convert report.pdf to word"])
    assert _is_bare_request(parser, ["--dry-run", "convert report.pdf to word"])
    assert not _is_bare_request(parser, ["eval"])
    assert not _is_bare_request(parser, ["capabilities", "check"])
    assert not _is_bare_request(parser, ["--help"])
    assert not _is_bare_request(parser, [])


def test_an_empty_request_explains_itself(capsys):
    from vesper.cli.request import build_request_parser, cmd_request

    code = cmd_request(build_request_parser().parse_args([]))
    assert code == 2
    assert "nothing to do" in capsys.readouterr().err
