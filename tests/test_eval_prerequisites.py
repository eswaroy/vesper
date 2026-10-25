"""W00 prerequisite inventory: what each workflow needs on this machine, by name, never a value."""

import json

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


def machine(**overrides):
    from vesper.eval.prerequisites import Machine

    base = {
        "secret_names": frozenset(),
        "google_scopes": None,
        "calendar_files": 0,
        "models": (),
        "programs": frozenset(),
    }
    return Machine(**(base | overrides))


def test_a_capability_that_needs_nothing_is_ready_and_one_that_needs_a_secret_is_not(registry):
    from vesper.eval.prerequisites import capability_state

    assert capability_state(registry.by_id["xlsx.set_cell"], machine())["ready"] is True
    quota = capability_state(registry.by_id["kaggle.quota"], machine())
    assert quota["ready"] is False
    assert quota["secrets_missing"] == ["kaggle_key", "kaggle_username"]
    stored = machine(secret_names=frozenset({"kaggle_key", "kaggle_username"}))
    assert capability_state(registry.by_id["kaggle.quota"], stored)["ready"] is True


def test_a_program_a_capability_names_must_resolve(registry):
    from vesper.eval.prerequisites import capability_state

    assert capability_state(registry.by_id["fs.search"], machine())["programs_missing"] == ["rg"]
    found = capability_state(registry.by_id["fs.search"], machine(programs=frozenset({"rg"})))
    assert found["ready"] is True


def test_each_workflow_says_what_is_missing_and_never_a_value(registry):
    from vesper.eval import workflows
    from vesper.eval.prerequisites import inventory

    report = inventory(workflows.load_catalog(), registry, machine(models=("gemini",)))
    f5 = report["workflows"]["F5"]
    assert f5["ready"] is True and f5["missing"] == []
    f1 = report["workflows"]["F1"]
    assert f1["ready"] is False
    assert "calendar_files" in f1["missing"] and "google_scopes" not in f1["missing"]
    f4 = report["workflows"]["F4"]
    assert "google_sign_in" in f4["missing"]
    assert "gmail.read: google_refresh_token" in f4["missing"]


def test_scopes_count_only_when_every_needed_one_was_granted(registry):
    from vesper.capabilities.tools import google
    from vesper.eval import workflows
    from vesper.eval.prerequisites import inventory

    catalog = workflows.load_catalog()
    partial = machine(google_scopes=google.SCOPES[:1])
    assert "google_scopes" in inventory(catalog, registry, partial)["workflows"]["F4"]["missing"]
    granted = machine(google_scopes=google.SCOPES)
    missing = inventory(catalog, registry, granted)["workflows"]["F4"]["missing"]
    assert "google_scopes" not in missing and "google_sign_in" not in missing


def test_a_composing_step_needs_some_model(registry):
    from vesper.eval import workflows
    from vesper.eval.prerequisites import inventory

    catalog = workflows.load_catalog()
    assert (
        "a_model_to_compose"
        in inventory(catalog, registry, machine())["workflows"]["F2"]["missing"]
    )
    with_model = inventory(catalog, registry, machine(models=("local",)))
    assert "a_model_to_compose" not in with_model["workflows"]["F2"]["missing"]


def test_the_command_prints_names_only(monkeypatch, capsys):
    from vesper.cli import capabilities
    from vesper.cli.main import main
    from vesper.eval import prerequisites

    monkeypatch.setattr(capabilities, "embedder_factory", RealisticEmbedder)
    monkeypatch.setattr(
        prerequisites,
        "read_machine",
        lambda registry: machine(secret_names=frozenset({"gemini_api_key"}), models=("gemini",)),
    )
    assert main(["eval", "--workflow-prerequisites", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["mode"] == "prerequisite_inventory"
    assert report["machine"]["secrets_present"] == ["gemini_api_key"]
    assert set(report["workflows"]) == {"F1", "F2", "F3", "F4", "F5"}


def test_the_command_refuses_other_modes(capsys):
    from vesper.cli.main import main

    assert main(["eval", "--workflow-prerequisites", "--record"]) == 1
    assert "--workflow-prerequisites" in capsys.readouterr().err
