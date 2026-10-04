"""Capability health (plan section 25): smoke tests that really run, DEGRADED that persists and
is applied by the registry, three environment failures in a row, and what `--fix` may do.

Every state file, store and run folder here is scratch; real capabilities are run only where
their whole effect is a scratch run folder (a diff, a folder made in a temporary directory).
"""

from dataclasses import replace
from pathlib import Path

import pytest

from capability_fixtures import tool
from vesper.capabilities import checkup, health, smoke
from vesper.capabilities.registry import Registry
from vesper.capabilities.spec import CapabilitySpec, Handler, SpecError, Status
from vesper.core.enums import ResolutionPath
from vesper.core.executor import Executor
from vesper.memory.traces import TraceRecord, TraceStore, TraceWriter
from vesper.safety.redaction import Redactor

REPO = Path(__file__).resolve().parents[1]


def spec(id="demo.facts", *, smoke_test=None, preconditions=(), version="1.0.0", **overrides):
    data = tool(
        id=id,
        version=version,
        input_schema={
            "type": "object",
            "required": ["query"],
            "properties": {"query": {"type": "string"}},
        },  # fmt: skip
        output_schema={"type": "object", "properties": {"answer": {"type": "string"}}},
        preconditions=list(preconditions),
        side_effects="FILESYSTEM_READ",
        verifier=["output_matches_schema"],
        **overrides,
    )
    if smoke_test is not None:
        data["smoke_test"] = smoke_test
    built = CapabilitySpec.from_mapping(data, source=f"{id}.yaml")
    return replace(built, handler=Handler(entrypoint="executor_tools:facts", sandbox=False))


# ------------------------------------------------------------------ the spec field
def test_a_smoke_test_states_its_call_or_why_it_cannot_run():
    ran = spec(smoke_test={"params": {"query": "x"}, "expect": {"answer": "facts about x"}})
    assert ran.smoke_test.params == {"query": "x"} and not ran.smoke_test.skip
    skipped = spec(smoke_test={"skip": "reads the owner's own store"})
    assert skipped.smoke_test.skip == "reads the owner's own store"
    with pytest.raises(SpecError, match="skip"):
        spec(smoke_test={"skip": "why", "params": {"query": "x"}, "expect": {"a": 1}})
    with pytest.raises(SpecError, match="not in the input schema"):
        spec(smoke_test={"params": {"nope": "x"}, "expect": {"a": 1}})
    with pytest.raises(SpecError, match="plan_only"):
        spec(smoke_test={"params": {"query": "x"}, "expect": {"a": 1}, "plan_only": True})
    with pytest.raises(SpecError, match="http"):
        spec(smoke_test={"params": {"query": "x"}, "expect": {"a": 1}, "http": "f.json"})


def action(side_effects="FILESYSTEM_WRITE", smoke_test=None, network=False):
    data = tool(
        id="demo.write",
        **{"class": "ACTION"},
        input_schema={
            "type": "object",
            "required": ["path"],
            "properties": {"path": {"type": "string", "format": "file-path"}},
        },  # fmt: skip
        output_schema={"type": "object", "properties": {"created": {"type": "integer"}}},
        preconditions=[],
        side_effects=side_effects,
        confirmation="CONFIRM",
        reversible=side_effects != "IRREVERSIBLE",
        requires_network=network,
        egress="vesper.capabilities.tools.web:fetch_egress" if network else None,
        verifier=["output_matches_schema"],
        handler={"type": "python", "entrypoint": "vesper.capabilities.actions.create:WRITE_TEXT"},
    )
    if side_effects == "IRREVERSIBLE":
        data["confirmation"] = "ALWAYS_CONFIRM"
    data["smoke_test"] = smoke_test
    return CapabilitySpec.from_mapping(data, source="write.yaml")


def test_an_applying_action_smoke_test_touches_scratch_only():
    ok = action(smoke_test={"params": {"path": "{scratch_dir}/a.txt"}, "expect": {"created": 1}})
    assert not ok.smoke_test.plan_only
    with pytest.raises(SpecError, match="scratch"):
        action(smoke_test={"fixture": "tests/fixtures/notes.md", "params": {"path": "{fixture}"},
                           "expect": {"created": 1}})  # fmt: skip
    with pytest.raises(SpecError, match="plan_only"):
        action("APP_STATE", {"params": {"path": "{scratch_dir}/a"}, "expect": {"created": 1}})
    with pytest.raises(SpecError, match="plan_only"):
        action(network=True, smoke_test={"params": {"path": "{scratch_dir}/a"},
                                         "expect": {"created": 1}})  # fmt: skip
    planned = action("APP_STATE", {"params": {"path": "{fixture}"}, "plan_only": True,
                                   "fixture": "tests/fixtures/notes.md",
                                   "expect": {"planned": 1}})  # fmt: skip
    assert planned.smoke_test.plan_only


def test_every_real_capability_declares_a_smoke_test_or_why_not():
    registry = Registry.load(project_home=REPO)
    missing = [s.id for s in registry.specs if s.smoke_test is None]
    assert missing == []
    for s in registry.specs:
        if str(s.capability_class) in {"MODEL", "COMPOSITE"}:
            assert s.smoke_test.skip, s.id  # a model's answer, or a composite's steps


# ------------------------------------------------------------------ running one
def test_expectations_are_equality_or_a_floor():
    value = {"count": 3, "results": [1, 2], "mode": "diff"}
    assert smoke.check_expectations({"count_at_least": 2, "results_at_least": 2, "mode": "diff"},
                                    value) == []  # fmt: skip
    problems = smoke.check_expectations({"count_at_least": 5, "mode": "merge", "x": 1}, value)
    assert len(problems) == 3 and "at least 5" in problems[0]


def test_a_tool_runs_through_the_executor_and_its_verifier(tmp_path):
    good = spec(smoke_test={"params": {"query": "x"}, "expect": {"answer": "facts about x"}})
    result = smoke.run_one(good, home=REPO)
    assert result.status == smoke.PASSED and result.mode == "tool"
    wrong = spec(smoke_test={"params": {"query": "x"}, "expect": {"answer": "something else"}})
    failed = smoke.run_one(wrong, home=REPO)
    assert failed.status == smoke.FAILED and "answer should be" in failed.reason


def test_skips_missing_secrets_and_missing_tests_are_reported_never_failed():
    assert smoke.run_one(spec(smoke_test={"skip": "why"}), home=REPO).status == smoke.SKIPPED
    assert smoke.run_one(spec(), home=REPO).status == smoke.NO_SMOKE_TEST
    keyed = spec(smoke_test={"params": {"query": "x"}, "expect": {"answer": "a"}},
                 requires_secrets=["bluesky_handle"])  # fmt: skip
    assert smoke.run_one(keyed, home=REPO, secrets_present=[]).status == smoke.NOT_CONFIGURED


def test_a_real_tool_smoke_test_passes_in_a_scratch_run_folder():
    registry = Registry.load(project_home=REPO)
    result = smoke.run_one(registry.get("text.diff_and_merge"), home=REPO)
    assert result.status == smoke.PASSED, result.reason


def test_a_real_file_action_is_applied_to_scratch_and_undone():
    registry = Registry.load(project_home=REPO)
    result = smoke.run_one(registry.get("fs.make_folder"), home=REPO)
    assert result.status == smoke.PASSED and result.mode == "plan+apply", result.reason


def test_recorded_http_answers_every_request_with_the_fixture(tmp_path):
    fixture = tmp_path / "answer.json"
    fixture.write_text('{"hello": "world"}', encoding="utf-8")
    seen = smoke.with_recorded_http(
        "test_capability_health:fetches_one", str(fixture), url="https://example.org/x"
    )
    assert seen == {
        "body": '{"hello": "world"}',
        "type": "application/json",
        "addr": ["93.184.216.34"],
    }


def fetches_one(url, client, resolve):
    """A stand-in networked handler: what it got back, and what the host resolved to."""
    response = client.get(url)
    return {"body": response.text, "type": response.headers["content-type"],
            "addr": resolve("example.org", 443)}  # fmt: skip


# ------------------------------------------------------------------ marks
def test_a_mark_persists_applies_to_its_version_and_survives_a_reload(tmp_path):
    state = health.HealthState.open(tmp_path / "status.json")
    first = spec(version="1.0.0")
    state.set_aside(first, source=health.SMOKE, reason="its fixture is missing")
    again = health.HealthState.open(tmp_path / "status.json")
    assert set(again.degraded([first])) == {"demo.facts"}
    assert again.degraded([spec(version="1.1.0")]) == {}  # a new version is checked afresh
    assert (
        again.clear("demo.facts") and health.HealthState.open(tmp_path / "status.json").marks == {}
    )


def test_an_unreadable_state_file_sets_nothing_aside(tmp_path):
    path = tmp_path / "status.json"
    path.write_text("{ not json", encoding="utf-8")
    assert health.HealthState.open(path).marks == {}


def test_the_registry_hands_out_a_degraded_copy_and_its_composites_follow(tmp_path):
    state = health.HealthState.open(tmp_path / "status.json")
    registry = Registry.load(project_home=REPO, health=state)
    assert registry.get("docx.create_from_markdown").status is Status.ACTIVE
    state.set_aside(registry.get("docx.create_from_markdown"), source=health.SMOKE, reason="x")
    assert registry.refresh_health()
    assert registry.get("docx.create_from_markdown").status is Status.DEGRADED
    assert registry.get("doc.compose").status is Status.DEGRADED  # a step is set aside
    assert "docx.create_from_markdown" not in {s.id for s in registry.available()}
    assert registry.declared_status("docx.create_from_markdown") is Status.ACTIVE  # the YAML
    assert not registry.refresh_health()  # nothing changed since


def test_the_resolver_says_a_set_aside_capability_cannot_run(tmp_path):
    from test_request_path import RealisticEmbedder
    from vesper.core.resolver import Resolver, Verdict

    state = health.HealthState.open(tmp_path / "status.json")
    embedder = RealisticEmbedder()
    registry = Registry.load(project_home=REPO, health=state, embedder=embedder)
    state.set_aside(registry.get("pdf.extract_text"), source=health.SMOKE, reason="pdf broke")
    registry.refresh_health()
    text = "extract the text from this pdf report.pdf"
    found = Resolver(registry).resolve(text, embedder.embed([text])[0])
    assert found.verdict is Verdict.UNAVAILABLE and found.path is ResolutionPath.UNAVAILABLE
    assert "set aside" in found.reason and "vesper health" in found.reason


# ------------------------------------------------------------------ three in a row
def test_environment_conditions_are_the_machine_never_the_input():
    assert health.environment_condition("binary_available", "soffice")
    assert health.environment_condition("service_available", "office")
    assert health.environment_condition("dir_exists", "C:/fixed/place")
    assert not health.environment_condition("file_exists", "{source_path}")
    assert not health.environment_condition("disk_free_mb", 100)
    assert not health.environment_condition("secret_available", "groq_api_key")


def test_the_executor_records_which_environment_condition_was_unmet(tmp_path):
    broken = spec(preconditions=[{"binary_available": "no_such_program"}])
    execution = Executor(runs_root=tmp_path).execute(broken, {"query": "x"})
    assert str(execution.status) == "precondition_failed"
    assert execution.environment == ("binary_available:no_such_program",)
    by_input = spec(preconditions=[{"file_exists": "{query}"}])
    assert Executor(runs_root=tmp_path).execute(by_input, {"query": "nope"}).environment == ()


def failure(writer, capability, environment):
    record = TraceRecord(entry_point="cli", raw_text="x", outcome="failed",
                         executed=f"{capability}@1.0.0", matched_capability=capability,
                         plan_json={"preconditions": {"environment": environment}})  # fmt: skip
    writer.submit(record)
    return record.id


def test_three_environment_failures_in_a_row_set_it_aside(tmp_path):
    path = tmp_path / "traces.sqlite"
    state = health.HealthState.open(tmp_path / "status.json")
    target = spec()
    with TraceWriter(path, redactor=Redactor()) as writer, TraceStore(path) as store:
        first = failure(writer, "demo.facts", ["binary_available:soffice"])
        writer.flush()
        assert (
            health.note_environment_failure(
                state, store, target, trace_id=first, unmet=["binary_available:soffice"], reason="r"
            )
            is None
        )
        second = failure(writer, "demo.facts", ["binary_available:soffice"])
        writer.flush()
        assert (
            health.note_environment_failure(
                state,
                store,
                target,
                trace_id=second,
                unmet=["binary_available:soffice"],
                reason="r",
            )
            is None
        )
        third = failure(writer, "demo.facts", ["binary_available:soffice"])
        writer.flush()
        mark = health.note_environment_failure(
            state, store, target, trace_id=third, unmet=["binary_available:soffice"], reason="r"
        )
    assert mark is not None and mark.source == health.PRECONDITIONS and mark.traces == (third,)


def test_a_bad_input_between_them_breaks_the_run(tmp_path):
    path = tmp_path / "traces.sqlite"
    state = health.HealthState.open(tmp_path / "status.json")
    with TraceWriter(path, redactor=Redactor()) as writer, TraceStore(path) as store:
        failure(writer, "demo.facts", ["binary_available:soffice"])
        failure(writer, "demo.facts", [])  # failed for its input: not the machine
        third = failure(writer, "demo.facts", ["binary_available:soffice"])
        writer.flush()
        assert (
            health.note_environment_failure(
                state, store, spec(), trace_id=third, unmet=["binary_available:soffice"], reason="r"
            )
            is None
        )


# ------------------------------------------------------------------ a whole run
def test_a_check_sets_aside_what_fails_and_takes_back_what_passes(tmp_path):
    state = health.HealthState.open(tmp_path / "status.json")
    registry = Registry([spec("demo.a"), spec("demo.b")])
    state.set_aside(registry.get("demo.b"), source=health.SMOKE, reason="was broken")

    def smoke_result(s, **_):
        status = smoke.FAILED if s.id == "demo.a" else smoke.PASSED
        return smoke.SmokeResult(
            s.id, s.version, status, "fixture missing" if status == smoke.FAILED else ""
        )

    report = checkup.run(registry, state, check_environment=lambda s: (), run_smoke=smoke_result)
    assert report.set_aside == ["demo.a"] and report.taken_back == ["demo.b"]
    assert set(state.marks) == {"demo.a"}
    assert "demo.a" in report.line() and report.trace_detail()["failed"] == ["demo.a"]


def test_fix_offers_only_a_fresh_libreoffice_profile_and_prints_the_rest(tmp_path, monkeypatch):
    from vesper.core import paths

    monkeypatch.setattr(paths, "tools_dir", lambda: tmp_path)
    (tmp_path / "libreoffice-profile").mkdir()
    sent: list[str] = []
    plan = checkup.repairs(office_starts=lambda: False, missing_programs=lambda: ["rg"],
                           trash=sent.append)  # fmt: skip
    assert len(plan.steps) == 1 and "Recycle Bin" in plan.steps[0].describe()
    assert "rg is missing" in plan.manual[0]
    assert sent == []  # planning changes nothing
    plan.steps[0].apply()
    assert sent == [str(tmp_path / "libreoffice-profile")]
    healthy = checkup.repairs(office_starts=lambda: True, missing_programs=lambda: [])
    assert healthy.steps == [] and healthy.manual == []


def test_the_request_path_sets_a_capability_aside_on_the_third_failure_in_a_row(tmp_path):
    from test_request_path import RealisticEmbedder
    from vesper.core.orchestrator import run_request
    from vesper.safety.sensitivity import EgressGate

    broken = CapabilitySpec.from_mapping(
        tool(preconditions=[{"binary_available": "no_such_program"}]), source="broken.yaml"
    )
    (tmp_path / "report.pdf").write_bytes(b"%PDF-1.7")
    state = health.HealthState.open(tmp_path / "status.json")
    embedder = RealisticEmbedder()
    registry = Registry([broken], embedder=embedder, health=state)
    path = tmp_path / "traces.sqlite"
    replies = []
    with TraceWriter(path, redactor=Redactor()) as writer, TraceStore(path) as store:
        for _ in range(4):
            outcome = run_request(
                "convert report.pdf to word", registry=registry, embedder=embedder,
                executor=Executor(runs_root=tmp_path / "runs"), writer=writer, store=store,
                gate=EgressGate(Redactor()), cwd=tmp_path,
            )  # fmt: skip
            writer.flush()
            replies.append((outcome.status, outcome.reason or ""))
    assert [status for status, _ in replies[:3]] == ["failed", "failed", "failed"]
    assert "set aside" not in replies[1][1] and "set aside" in replies[2][1]
    assert set(state.marks) == {"pdf.to_docx"}
    assert replies[3][0] == "unavailable" and "set aside on this machine" in replies[3][1]


def test_the_weekly_trigger_runs_the_same_check_as_vesper_health(monkeypatch):
    from types import SimpleNamespace

    from vesper.triggers import maintenance

    seen = {}

    def run(registry, state, **kwargs):
        seen["specs"], seen["state"] = len(registry.declared), state
        return checkup.HealthReport()

    monkeypatch.setattr(checkup, "run", run)
    line, facts = maintenance.run("health", SimpleNamespace(embedder=None, vector_cache=None))
    assert seen["specs"] >= 50 and isinstance(seen["state"], health.HealthState)
    assert facts["healthy"] and "nothing set aside" in line
