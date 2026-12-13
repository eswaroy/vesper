"""``vesper setup``: it shows the plan, asks once, and never fetches without a yes."""

import io
import sys

import pytest

from vesper.cli import setup as setup_cli
from vesper.cli.main import build_parser
from vesper.core import installer
from vesper.core.machine import Machine

LAPTOP = Machine(26_200, 16_000, 200_000, None, None, None)


@pytest.fixture(autouse=True)
def scratch_home(tmp_path, monkeypatch):
    """Setup reads a scratch home: never the real tools folder, never the real data folder."""
    monkeypatch.setattr(setup_cli, "_home", lambda: tmp_path)
    monkeypatch.setattr(setup_cli, "_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(setup_cli, "_grant", lambda: None)
    return tmp_path


def run(argv, monkeypatch, *, tty=False, answer="", machine=LAPTOP, vault=()):
    fetched: list[list[str]] = []
    monkeypatch.setattr(setup_cli, "_machine", lambda home: machine)
    monkeypatch.setattr(installer, "install",
                        lambda chosen, **kw: fetched.append([c.name for c in chosen]) or
                        [c.name for c in chosen])  # fmt: skip
    monkeypatch.setattr(setup_cli, "_vault_names", lambda: set(vault))
    stdin = io.StringIO(answer)
    stdin.isatty = lambda: tty  # type: ignore[method-assign]
    monkeypatch.setattr(sys, "stdin", stdin)
    args = build_parser().parse_args(["setup", *argv])
    return args.handler(args), fetched


def test_no_terminal_and_no_yes_fetches_nothing(tmp_path, monkeypatch, capsys):
    code, fetched = run([], monkeypatch)
    assert fetched == [] and code == setup_cli.EXIT_NEEDS_INPUT
    out = capsys.readouterr().out
    assert "--yes" in out and "llama.cpp-cpu" in out and "qwen-q4" in out


def test_the_plan_alone_fetches_nothing(monkeypatch, capsys):
    code, fetched = run(["--plan", "--yes"], monkeypatch)
    assert fetched == [] and code == 0
    assert "Nothing fetched" in capsys.readouterr().out


def test_a_yes_at_the_terminal_fetches_what_is_missing(monkeypatch, capsys):
    code, fetched = run([], monkeypatch, tty=True, answer="y\n")
    assert code == 0
    assert fetched == [["embedder", "git", "ripgrep", "llama.cpp-cpu", "qwen-q4"]]
    said = capsys.readouterr().out
    assert "What works now" in said
    assert "Try it:  vesper demo" in said


def test_a_no_at_the_terminal_fetches_nothing(monkeypatch):
    code, fetched = run([], monkeypatch, tty=True, answer="n\n")
    assert fetched == [] and code == 0


def test_yes_fetches_without_asking_and_minimal_has_no_model(monkeypatch):
    code, fetched = run(["--yes", "--profile", "minimal"], monkeypatch)
    assert code == 0 and fetched == [["embedder", "git", "ripgrep"]]


def test_local_model_is_the_standard_profile(monkeypatch):
    _, fetched = run(["--yes", "--local-model"], monkeypatch)
    assert "qwen-q4" in fetched[0]


def test_minimal_with_the_local_model_is_a_contradiction(monkeypatch, capsys):
    code, fetched = run(["--yes", "--local-model", "--profile", "minimal"], monkeypatch)
    assert code == setup_cli.EXIT_FAILED and fetched == []


def test_a_synced_folder_is_refused_before_anything(monkeypatch, capsys):
    synced = Machine(26_200, 16_000, 200_000, None, None, "OneDrive")
    code, fetched = run(["--yes"], monkeypatch, machine=synced)
    assert code == setup_cli.EXIT_FAILED and fetched == []
    assert "OneDrive" in capsys.readouterr().err


def test_a_failed_download_is_said_and_returns_failure(monkeypatch, capsys):
    monkeypatch.setattr(setup_cli, "_machine", lambda home: LAPTOP)
    monkeypatch.setattr(setup_cli, "_vault_names", lambda: set())

    def broken(chosen, **kw):
        raise installer.InstallError("git.zip does not match its pin")

    monkeypatch.setattr(installer, "install", broken)
    args = build_parser().parse_args(["setup", "--yes"])
    assert args.handler(args) == setup_cli.EXIT_FAILED
    assert "does not match its pin" in capsys.readouterr().err


def test_status_says_what_works_and_how_to_add_the_rest(monkeypatch, capsys):
    code, _ = run(["--status"], monkeypatch, vault=["gemini_api_key"])
    out = capsys.readouterr().out
    assert code == 0
    assert "Hosted models" in out and "ready" in out
    assert "vesper setup --local-model" in out
    assert "vesper google auth" in out


def test_status_without_a_key_names_the_free_key(monkeypatch, capsys):
    run(["--status"], monkeypatch)
    assert "vesper secrets set gemini_api_key" in capsys.readouterr().out


def test_outside_prints_names_and_commands_never_values(monkeypatch, capsys):
    from vesper.core import outside

    monkeypatch.setattr(outside, "read", lambda **kw: [
        outside.Found("secret groq_api_key", "Windows Credential Manager", "vesper secrets rm "
                      "groq_api_key")])  # fmt: skip
    args = build_parser().parse_args(["setup", "--outside"])
    assert args.handler(args) == 0
    out = capsys.readouterr().out
    assert "groq_api_key" in out and "vesper secrets rm groq_api_key" in out


def test_outside_with_nothing_says_so(monkeypatch, capsys):
    from vesper.core import outside

    monkeypatch.setattr(outside, "read", lambda **kw: [])
    args = build_parser().parse_args(["setup", "--outside"])
    assert args.handler(args) == 0
    assert "Nothing" in capsys.readouterr().out


def test_verify_fails_when_a_component_changed(monkeypatch, capsys):
    monkeypatch.setattr(installer, "verify", lambda chosen, home: {
        "git": "verified", "qwen-q4": "changed since it was installed"})  # fmt: skip
    args = build_parser().parse_args(["setup", "--verify"])
    assert args.handler(args) == setup_cli.EXIT_FAILED
    assert "changed since it was installed" in capsys.readouterr().out


def test_one_view_at_a_time():
    with pytest.raises(SystemExit):
        build_parser().parse_args(["setup", "--status", "--verify"])
