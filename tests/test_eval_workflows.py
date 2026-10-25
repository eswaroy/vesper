"""Workflow claims need independent checks; dry-run observations are never task success."""

import json
from dataclasses import replace
from types import SimpleNamespace

import pytest


@pytest.mark.parametrize(
    ("checks", "claimed", "status", "false_claim", "unsupported"),
    [
        ({"target": True, "content": True}, True, "completed", False, False),
        ({"target": True, "content": False}, True, "failed", True, False),
        ({"target": True}, True, "unverified", None, True),
        ({"target": True, "content": None}, True, "unverified", None, True),
        ({"target": False}, True, "failed", True, True),
        ({"target": True, "content": False}, False, "failed", False, False),
        ({}, False, "unverified", False, False),
    ],
)
def test_independent_checks_separate_wrong_and_unsupported_claims(
    checks, claimed, status, false_claim, unsupported
):
    from vesper.eval import workflows

    result = workflows.assess(
        ("target", "content"), checks, attempted=True, claimed_complete=claimed
    )
    assert result["status"] == status
    assert result["false_completion"] is false_claim
    assert result["unsupported_claim"] is unsupported


def test_not_attempted_is_not_a_failed_or_successful_workflow():
    from vesper.eval import workflows

    result = workflows.assess(("delivered",), {}, attempted=False)
    assert result == {
        "status": "not_assessed",
        "missing_checks": ["delivered"],
        "failed_checks": [],
        "claimed_complete": False,
        "false_completion": None,
        "unsupported_claim": False,
    }


@pytest.mark.parametrize(
    ("required", "checks", "attempted"),
    [
        ((), {}, True),
        (("target", "target"), {"target": True}, True),
        (("target",), {"target": "true"}, True),
        (("target",), {"target": 1}, True),
        (("target",), {"wrong_check": True}, True),
        (("target",), {"target": True}, False),
    ],
)
def test_invalid_evidence_cannot_create_a_vacuous_pass(required, checks, attempted):
    from vesper.eval import workflows

    with pytest.raises(ValueError):
        workflows.assess(required, checks, attempted=attempted)


def test_unknown_claim_without_an_attempt_is_rejected():
    from vesper.eval import workflows

    with pytest.raises(ValueError):
        workflows.assess(("target",), {}, attempted=False, claimed_complete=True)


def test_catalog_rejects_missing_checks_and_duplicate_case_ids(tmp_path):
    from vesper.eval import workflows

    path = tmp_path / "cases.yaml"
    case = {
        "id": "F1",
        "request": "prepare a meeting",
        "checks": ["event"],
        "capabilities": ["calendar.agenda"],
        "prerequisites": ["calendar_fixture"],
    }
    for cases in ([case, case], [case | {"checks": []}], [case | {"id": "../escape"}]):
        path.write_text(json.dumps({"version": 1, "cases": cases}), encoding="utf-8")
        with pytest.raises(ValueError):
            workflows.load_catalog(path)


@pytest.fixture(scope="module")
def probe_context():
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry

    embedder = RealisticEmbedder()
    return Registry.load(embedder=embedder), embedder


def test_five_probes_have_real_traces_but_no_task_success(probe_context, tmp_path, monkeypatch):
    import socket

    from vesper.eval import workflows
    from vesper.memory.traces import TraceStore

    def refuse_network(*args, **kwargs):
        raise AssertionError("offline workflow probe opened a connection")

    monkeypatch.setattr(socket.socket, "connect", refuse_network)
    registry, embedder = probe_context
    catalog = workflows.load_catalog()
    report = workflows.probe(catalog, registry, embedder, tmp_path)
    assert report["mode"] == "offline_request_probe"
    assert report["cases_probed"] == 5
    assert report["workflow_attempts"] == 0
    assert report["completion_rate"] is None
    assert report["false_completion_rate"] is None
    assert report["probe_ms_p95"] >= report["probe_ms_p50"] >= 0
    assert {row["id"] for row in report["cases"]} == {"F1", "F2", "F3", "F4", "F5"}
    for index, (case, row) in enumerate(zip(catalog.cases, report["cases"], strict=True)):
        assert row["assessment"]["status"] == "not_assessed"
        assert row["assessment"]["missing_checks"]
        assert row["prerequisites"] == dict.fromkeys(case.prerequisites, "not_checked")
        assert all(row["registered_capabilities"].values())
        with TraceStore(tmp_path / str(index) / "traces.sqlite") as store:
            trace = store.get(row["trace_id"])
            assert trace["outcome"] == row["request_status"]
            assert trace["entry_point"] == "cli"
            assert trace["session_id"]
            assert not trace["executed"]
            assert not store.children(row["trace_id"])
            assert trace["latency_by_stage"]
        assert case.request not in json.dumps(report)
    assert str(tmp_path) not in json.dumps(report)


def test_action_probe_cannot_even_plan_a_real_mutation(probe_context, tmp_path, monkeypatch):
    from vesper.capabilities.actions import xlsx
    from vesper.eval import workflows

    def no_real_plan(*args, **kwargs):
        raise AssertionError("the offline probe reached an ACTION handler")

    monkeypatch.setattr(type(xlsx.create), "plan", no_real_plan)
    target = tmp_path / "never-created.xlsx"
    catalog = workflows.load_catalog()
    action = replace(catalog.cases[0], request=f'create an empty workbook at "{target}"')
    catalog = replace(catalog, cases=(action,))
    registry, embedder = probe_context
    report = workflows.probe(catalog, registry, embedder, tmp_path / "probe")
    row = report["cases"][0]
    assert row["matched_capability"] == "xlsx.create"
    assert row["probe_limit"] == "action_planning_disabled"
    assert row["assessment"]["status"] == "not_assessed"
    assert not target.exists()


def test_probe_reports_missing_capability_without_claiming_live_readiness(probe_context, tmp_path):
    from vesper.eval import workflows

    registry, embedder = probe_context
    catalog = workflows.load_catalog()
    case = replace(catalog.cases[0], capabilities=("calendar.agenda", "missing.capability"))
    report = workflows.probe(replace(catalog, cases=(case,)), registry, embedder, tmp_path)
    assert report["cases"][0]["registered_capabilities"] == {
        "calendar.agenda": True,
        "missing.capability": False,
    }
    assert report["completion_rate"] is None


def test_probe_refuses_a_result_without_a_durable_trace(probe_context, tmp_path, monkeypatch):
    from vesper.eval import workflows
    from vesper.memory.traces import TraceWriter

    monkeypatch.setattr(TraceWriter, "flush", lambda *args, **kwargs: False)
    registry, embedder = probe_context
    catalog = workflows.load_catalog()
    with pytest.raises(RuntimeError, match="trace"):
        workflows.probe(replace(catalog, cases=catalog.cases[:1]), registry, embedder, tmp_path)


@pytest.mark.parametrize("flag", ["--record", "--history", "--live", "--facts", "--no-execute"])
def test_workflow_cli_rejects_conflicting_modes_before_loading_any_models(flag, capsys):
    from vesper.cli.main import main

    assert main(["eval", "--workflows", flag]) == 1
    assert "--workflows" in capsys.readouterr().err


def test_workflow_cli_json_is_an_explicit_probe(probe_context, monkeypatch, capsys):
    from vesper.cli import capabilities
    from vesper.cli.main import main

    monkeypatch.setattr(capabilities, "embedder_factory", lambda: probe_context[1])
    assert main(["eval", "--workflows", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["completion_rate"] is None
    assert report["source_stable"] is True
    assert len(report["source_sha256"]) == 64
    assert report["fixture"]["version"] == 1
    assert report["models"]["generative"] == "disabled"
    assert report["trace_storage"] == "temporary"


def test_source_fingerprint_tracks_uncommitted_python_and_yaml_not_caches(tmp_path):
    from vesper.eval import workflows

    code = tmp_path / "module.py"
    code.write_text("value = 1\n", encoding="utf-8")
    before = workflows.source_hash(tmp_path)
    (tmp_path / "cache.pyc").write_bytes(b"ignored")
    assert workflows.source_hash(tmp_path) == before
    code.write_text("value = 2\n", encoding="utf-8")
    assert workflows.source_hash(tmp_path) != before
    before = workflows.source_hash(tmp_path)
    (tmp_path / "fixture.yaml").write_text("version: 2\n", encoding="utf-8")
    assert workflows.source_hash(tmp_path) != before


def test_index_setup_is_measured_separately_from_request_latency(
    probe_context, tmp_path, monkeypatch
):
    from vesper.eval import workflows

    readings = iter((0.0, 10.0, 20.0, 20.125))
    monkeypatch.setattr(workflows, "time", SimpleNamespace(perf_counter=lambda: next(readings)))
    catalog = workflows.load_catalog()
    registry, embedder = probe_context
    report = workflows.probe(
        replace(catalog, cases=catalog.cases[:1]), registry, embedder, tmp_path
    )
    assert report["index_prepare_ms"] == 10_000.0
    assert report["probe_ms_p50"] == 125.0
    assert report["probe_ms_p95"] == 125.0
