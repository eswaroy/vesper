"""`vesper secrets`: values go in hidden, never come out, never ride on the command line."""

import io
import subprocess
import sys

import pytest

from fakes import InMemoryBackend
from vesper.cli import secrets as secrets_cli
from vesper.cli.main import main
from vesper.safety.secrets import InsecureBackendError, SecretsVault

VALUE = "custom-token-7f3k9q2m8x"


@pytest.fixture
def vault(monkeypatch):
    shared = SecretsVault(InMemoryBackend())
    monkeypatch.setattr(secrets_cli, "vault_factory", lambda: shared)
    return shared


@pytest.fixture
def hidden_input(monkeypatch):
    prompts = []

    def fake_getpass(prompt):
        prompts.append(prompt)
        return VALUE

    monkeypatch.setattr(secrets_cli.getpass, "getpass", fake_getpass)
    return prompts


def test_set_reads_the_value_with_hidden_input(vault, hidden_input, capsys):
    assert main(["secrets", "set", "gemini_api_key"]) == 0
    assert hidden_input == ["Value for gemini_api_key (input is hidden): "]
    assert vault.require(["gemini_api_key"])["gemini_api_key"].reveal() == VALUE
    out = capsys.readouterr()
    assert "Stored gemini_api_key" in out.out
    assert VALUE not in out.out + out.err


def test_set_from_stdin(vault, monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.StringIO(VALUE + "\n"))
    assert main(["secrets", "set", "groq_api_key", "--stdin"]) == 0
    assert vault.require(["groq_api_key"])["groq_api_key"].reveal() == VALUE
    assert VALUE not in capsys.readouterr().out


def test_value_on_the_command_line_is_refused(vault, capsys):
    with pytest.raises(SystemExit) as exc:
        main(["secrets", "set", "groq_api_key", VALUE])
    assert exc.value.code == 2
    assert vault.names() == []


def test_set_with_invalid_name_fails_cleanly(vault, hidden_input, capsys):
    assert main(["secrets", "set", "Bad-Name"]) == 1
    assert "invalid secret name" in capsys.readouterr().err


def test_ctrl_c_during_input_stores_nothing(vault, monkeypatch, capsys):
    def interrupted(prompt):
        raise KeyboardInterrupt

    monkeypatch.setattr(secrets_cli.getpass, "getpass", interrupted)
    assert main(["secrets", "set", "groq_api_key"]) == 130
    assert vault.names() == []


def test_list_shows_names_never_values(vault, capsys):
    vault.set("gemini_api_key", VALUE)
    vault.set("groq_api_key", VALUE + "2")
    assert main(["secrets", "list"]) == 0
    out = capsys.readouterr().out
    assert "gemini_api_key" in out and "groq_api_key" in out
    assert VALUE not in out


def test_list_when_empty_explains_how_to_add(vault, capsys):
    assert main(["secrets", "list"]) == 0
    assert "vesper secrets set <name>" in capsys.readouterr().out


@pytest.mark.parametrize("answer", ["n", "", "no", "maybe"])
def test_rm_does_nothing_unless_confirmed(vault, monkeypatch, answer):
    vault.set("groq_api_key", VALUE)
    monkeypatch.setattr("builtins.input", lambda prompt: answer)
    assert main(["secrets", "rm", "groq_api_key"]) == 1
    assert vault.has("groq_api_key")


def test_rm_with_confirmation_deletes(vault, monkeypatch, capsys):
    vault.set("groq_api_key", VALUE)
    monkeypatch.setattr("builtins.input", lambda prompt: "y")
    assert main(["secrets", "rm", "groq_api_key"]) == 0
    assert not vault.has("groq_api_key")


def test_rm_yes_skips_the_prompt(vault, monkeypatch):
    vault.set("groq_api_key", VALUE)

    def no_prompt(prompt):
        raise AssertionError("must not prompt")

    monkeypatch.setattr("builtins.input", no_prompt)
    assert main(["secrets", "rm", "groq_api_key", "--yes"]) == 0
    assert not vault.has("groq_api_key")


def test_rm_without_a_terminal_cancels(vault, monkeypatch):
    vault.set("groq_api_key", VALUE)

    def eof(prompt):
        raise EOFError

    monkeypatch.setattr("builtins.input", eof)
    assert main(["secrets", "rm", "groq_api_key"]) == 1
    assert vault.has("groq_api_key")


def test_rm_unknown_secret_fails_without_prompting(vault, capsys):
    assert main(["secrets", "rm", "groq_api_key"]) == 1
    assert "no secret named groq_api_key" in capsys.readouterr().err


def test_insecure_store_is_reported(monkeypatch, capsys):
    def refuse():
        raise InsecureBackendError("credential backend keyrings.alt.file is not an OS store")

    monkeypatch.setattr(secrets_cli, "vault_factory", refuse)
    assert main(["secrets", "list"]) == 1
    assert "not an OS store" in capsys.readouterr().err


def test_secrets_requires_an_action():
    with pytest.raises(SystemExit) as exc:
        main(["secrets"])
    assert exc.value.code == 2


def test_cli_startup_does_not_import_keyring_or_httpx():
    # keyring (~100 ms) and httpx are loaded only by the commands that use them.
    code = (
        "import sys; from vesper.cli.main import build_parser; "
        "build_parser(); print('keyring' in sys.modules or 'httpx' in sys.modules)"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert result.stdout.strip() == "False"
