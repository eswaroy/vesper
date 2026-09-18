"""code.context_bundle: a pasteable project bundle that cannot carry a credential."""

import shutil
import tempfile
from pathlib import Path

import pytest

from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools.code import context_bundle
from vesper.core.executor import ExecutionStatus, Executor
from vesper.verify.checks.code import (
    bundle_contains_no_secrets,
    bundle_lists_every_file_it_contains,
)
from vesper.verify.contract import CheckContext

SAMPLE = Path(__file__).parent / "fixtures" / "sample_project"


@pytest.fixture(scope="module")
def spec():
    return Registry.load().get("code.context_bundle")


@pytest.fixture
def bundled(tmp_path, monkeypatch):
    """The committed fixture plus the files git will not store.

    ``debug.log`` and ``build/`` are ignored by the fixture's own .gitignore, so they
    cannot be committed — and a test that depends on files missing from a fresh clone
    passes only on the machine that wrote them. They are made here instead.
    """
    project = tmp_path / "sample_project"
    shutil.copytree(SAMPLE, project)
    (project / "debug.log").write_text("noise\n", encoding="utf-8")
    (project / "build").mkdir(exist_ok=True)  # present in a working copy, absent in a clone
    (project / "build" / "out.txt").write_text("compiled\n", encoding="utf-8")

    monkeypatch.chdir(tmp_path)
    result = context_bundle(str(project))
    return result, (tmp_path / result["artifact"]).read_text(encoding="utf-8")


def test_the_bundle_holds_the_source_and_names_every_file(bundled):
    result, text = bundled
    assert result["files_included"] == 4
    assert "## src/main.py" in text and 'return "hello"' in text
    for listed in (".gitignore", "README.md", "src/config.py", "src/main.py"):
        assert f"- {listed}\n" in text


def test_gitignored_and_excluded_paths_stay_out(bundled):
    result, text = bundled
    assert "debug.log" not in text  # *.log, from .gitignore
    assert "build/out.txt" not in text  # an excluded directory
    assert result["skipped_reasons"]["ignored by .gitignore"] == 1


def test_a_credentials_file_is_never_read_at_all(bundled):
    result, text = bundled
    assert "hunter2" not in text and ".env" not in text.replace(".environ", "")
    assert result["skipped_reasons"]["looks like a credentials file"] == 1


def test_a_key_inside_a_source_file_is_masked(bundled):
    result, text = bundled
    assert "sk-not-a-real-key-000111222333" not in text
    assert "[REDACTED:" in text and result["redactions"] >= 1


def test_source_code_named_secrets_is_ordinary_code(tmp_path, monkeypatch):
    project = tmp_path / "project"
    (project / "safety").mkdir(parents=True)
    (project / "safety" / "secrets.py").write_text("def require(): ...\n", encoding="utf-8")
    (project / "secrets.json").write_text('{"token": "abc"}\n', encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    result = context_bundle(str(project))
    text = (tmp_path / result["artifact"]).read_text(encoding="utf-8")
    assert "safety/secrets.py" in text  # code
    assert "secrets.json" not in text  # a credential store


def test_a_file_containing_a_fence_does_not_close_its_own_block(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    (project / "README.md").write_text("```python\nx = 1\n```\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    result = context_bundle(str(project))
    text = (tmp_path / result["artifact"]).read_text(encoding="utf-8")
    assert "````md\n```python" in text  # a longer fence wraps the inner one


def test_a_nested_gitignore_applies_to_its_own_directory(tmp_path, monkeypatch):
    project = tmp_path / "project"
    (project / "app").mkdir(parents=True)
    (project / "keep.txt").write_text("root\n", encoding="utf-8")
    (project / "app" / "skip.txt").write_text("nested\n", encoding="utf-8")
    (project / "app" / "keep.py").write_text("x = 1\n", encoding="utf-8")
    (project / "app" / ".gitignore").write_text("skip.txt\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    text = (tmp_path / context_bundle(str(project))["artifact"]).read_text(encoding="utf-8")
    assert "app/keep.py" in text and "keep.txt" in text and "app/skip.txt" not in text


def test_an_empty_project_is_refused_rather_than_bundling_nothing(tmp_path, monkeypatch):
    project = tmp_path / "empty"
    (project / "build").mkdir(parents=True)
    (project / "build" / "out.txt").write_text("x\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(PreconditionError, match="no text files to bundle"):
        context_bundle(str(project))


@pytest.mark.parametrize("name", ["bundle.txt", "sub/bundle.md", "../bundle.md"])
def test_an_output_name_that_is_not_a_plain_md_name_is_refused(name):
    with pytest.raises(PreconditionError):
        context_bundle(str(SAMPLE), name)


def test_the_whole_run_passes_verification(spec):
    executor = Executor(runs_root=Path(tempfile.mkdtemp()) / "runs")
    run = executor.execute(spec, {"root_path": str(SAMPLE.resolve())})
    assert run.status is ExecutionStatus.SUCCEEDED, run.reason


# ------------------------------------------------------------------ the checks
def test_a_bundle_carrying_a_live_credential_fails(spec, tmp_path):
    path = tmp_path / "bundle.md"
    path.write_text(
        "# Context bundle: x\n1 file(s).\n- app.py\n\n## app.py\n\n```py\n"
        "DATABASE_URL = postgres://user:s3cret@localhost:5432/app\n```\n",
        encoding="utf-8",
    )
    result = bundle_contains_no_secrets({"artifact": str(path)}, {}, CheckContext(spec=spec))
    assert not result.passed and "connection_password" in result.reason
    assert not result.repairable


def test_an_already_redacted_bundle_is_not_flagged_as_leaking(spec, tmp_path):
    """The redactor's own markers must not read as secrets: find() was not idempotent."""
    path = tmp_path / "bundle.md"
    path.write_text(
        "- app.py\n\n## app.py\n\n```py\n"
        "DATABASE_URL = postgres://user:[REDACTED:connection_password]@localhost:5432/app\n```\n",
        encoding="utf-8",
    )
    assert bundle_contains_no_secrets({"artifact": str(path)}, {}, CheckContext(spec=spec)).passed


def test_a_bundle_that_undercounts_its_files_fails(spec, tmp_path):
    path = tmp_path / "bundle.md"
    text = "# Context bundle: x\n2 file(s).\n- a.py\n- b.py\n\n## a.py\n\n```py\nx\n```\n"
    path.write_text(text, encoding="utf-8")
    good = {"artifact": str(path), "files_included": 2, "characters": len(text)}
    assert bundle_lists_every_file_it_contains(good, {}, CheckContext(spec=spec)).passed
    bad = good | {"files_included": 5}
    result = bundle_lists_every_file_it_contains(bad, {}, CheckContext(spec=spec))
    assert not result.passed and "reports 5 file(s), the bundle lists 2" in result.reason
