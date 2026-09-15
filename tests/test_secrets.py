"""Secrets vault: values stay in the credential store and never leak by accident."""

import json
import logging
import pickle
import sys

import pytest

from fakes import FailingBackend, InMemoryBackend
from vesper.memory.traces import TraceRecord, TraceWriter
from vesper.safety import secrets
from vesper.safety.secrets import (
    InsecureBackendError,
    MissingSecretsError,
    SecretNotFoundError,
    SecretsVault,
    SecretValue,
    VaultError,
)

# A value no redaction pattern recognizes: only the vault's exact matching can catch it.
CUSTOM = "custom-token-7f3k9q2m8x"


@pytest.fixture
def backend():
    return InMemoryBackend()


@pytest.fixture
def vault(backend):
    return SecretsVault(backend)


# ------------------------------------------------------------ store and read
def test_set_then_require_returns_masked_value(vault):
    vault.set("gemini_api_key", CUSTOM)
    values = vault.require(["gemini_api_key"])
    assert isinstance(values["gemini_api_key"], SecretValue)
    assert values["gemini_api_key"].reveal() == CUSTOM


def test_pasted_whitespace_is_stripped(vault):
    vault.set("groq_api_key", f"  {CUSTOM}\r\n")
    assert vault.require(["groq_api_key"])["groq_api_key"].reveal() == CUSTOM


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("", "empty"),
        ("   \n", "empty"),
        ("line1\nline2", "multiple lines"),
        ("x" * (secrets.MAX_SECRET_CHARS + 1), "at most"),
    ],
)
def test_bad_values_are_rejected_and_nothing_is_stored(vault, backend, value, message):
    with pytest.raises(VaultError, match=message):
        vault.set("gemini_api_key", value)
    assert backend.entries == {}


@pytest.mark.parametrize(
    "name", ["", "a", "Gemini_key", "has-dash", "1abc", "__vesper_index__", "x" * 65, "a b"]
)
def test_invalid_names_are_rejected(vault, name):
    with pytest.raises(VaultError, match="invalid secret name"):
        vault.set(name, CUSTOM)


def test_values_are_filed_under_the_vesper_service(vault, backend):
    vault.set("groq_api_key", CUSTOM)
    assert backend.entries[("vesper", "groq_api_key")] == CUSTOM


# ------------------------------------------------------------------ listing
def test_names_lists_sorted_names_and_times_never_values(vault):
    vault.set("groq_api_key", CUSTOM + "b")
    vault.set("gemini_api_key", CUSTOM + "a")
    infos = vault.names()
    assert [info.name for info in infos] == ["gemini_api_key", "groq_api_key"]
    assert all(info.present and info.updated_at.endswith("+00:00") for info in infos)
    assert CUSTOM not in repr(infos)


def test_replacing_a_secret_does_not_duplicate_it(vault):
    vault.set("gemini_api_key", CUSTOM)
    vault.set("gemini_api_key", CUSTOM + "rotated")
    assert [info.name for info in vault.names()] == ["gemini_api_key"]
    assert vault.require(["gemini_api_key"])["gemini_api_key"].reveal() == CUSTOM + "rotated"


def test_secret_deleted_outside_vesper_is_flagged(vault, backend):
    vault.set("gemini_api_key", CUSTOM)
    del backend.entries[("vesper", "gemini_api_key")]  # e.g. removed in Credential Manager
    (info,) = vault.names()
    assert info.present is False


def test_unreadable_index_is_recovered(vault, backend, caplog):
    backend.entries[("vesper", "__vesper_index__")] = "not json"
    with caplog.at_level(logging.WARNING):
        assert vault.names() == []
    assert "unreadable" in caplog.text
    vault.set("groq_api_key", CUSTOM)
    assert [info.name for info in vault.names()] == ["groq_api_key"]


# ------------------------------------------------------------------ removal
def test_remove_deletes_value_and_name(vault, backend):
    vault.set("groq_api_key", CUSTOM)
    vault.remove("groq_api_key")
    assert not vault.has("groq_api_key")
    assert vault.names() == []
    assert CUSTOM not in json.dumps({"|".join(k): v for k, v in backend.entries.items()})


def test_remove_unknown_secret_raises(vault):
    with pytest.raises(SecretNotFoundError):
        vault.remove("groq_api_key")


# --------------------------------------------------------------- injection
def test_require_reports_every_missing_secret_with_the_fix(vault):
    vault.set("gemini_api_key", CUSTOM)
    with pytest.raises(MissingSecretsError) as exc:
        vault.require(["gemini_api_key", "groq_api_key", "openai_api_key"])
    assert exc.value.names == ("groq_api_key", "openai_api_key")
    assert "vesper secrets set groq_api_key" in str(exc.value)


# --------------------------------------------------------------- leak proofing
def test_secret_value_is_masked_everywhere_by_default(vault, caplog):
    vault.set("gemini_api_key", CUSTOM)
    secret = vault.require(["gemini_api_key"])["gemini_api_key"]
    with caplog.at_level(logging.INFO):
        logging.getLogger("test").info("using %s", secret)
    renderings = [
        str(secret),
        repr(secret),
        f"{secret}",
        f"{secret!r}",
        json.dumps({"key": secret}, default=str),
        str(ValueError(secret)),
        repr({"key": secret}),
        caplog.text,
    ]
    assert all(CUSTOM not in text for text in renderings)
    assert all("********" in text for text in renderings)


def test_secret_value_cannot_be_pickled_or_hashed():
    secret = SecretValue(CUSTOM)
    with pytest.raises(TypeError, match="pickled"):
        pickle.dumps(secret)
    with pytest.raises(TypeError):
        hash(secret)


def test_secret_value_equality_compares_contents():
    assert SecretValue(CUSTOM) == SecretValue(CUSTOM)
    assert SecretValue(CUSTOM) != SecretValue(CUSTOM + "x")


def test_backend_errors_never_echo_the_value():
    vault = SecretsVault(FailingBackend())
    with pytest.raises(VaultError) as exc:
        vault.set("groq_api_key", CUSTOM)
    assert CUSTOM not in str(exc.value)
    assert exc.value.__cause__ is None  # the backend's own message (which has it) is dropped
    assert "OSError" in str(exc.value)


def test_vault_repr_shows_no_values(vault):
    vault.set("groq_api_key", CUSTOM)
    assert CUSTOM not in repr(vault)


# ------------------------------------------------------ redaction integration
def test_redactor_removes_stored_values_patterns_would_miss(vault):
    vault.set("custom_token", CUSTOM)
    assert (
        vault.redactor().redact(f"calling with {CUSTOM}") == "calling with [REDACTED:custom_token]"
    )


def test_stored_secret_never_reaches_the_trace_database(vault, db_path):
    vault.set("custom_token", CUSTOM)
    with TraceWriter(db_path, redactor=vault.redactor()) as writer:
        writer.submit(
            TraceRecord(
                entry_point="cli",
                raw_text=f"use {CUSTOM}",
                error=f"HTTP 401 for token {CUSTOM}",
                params_json={"token": CUSTOM},
            )
        )
        writer.flush()
    files = [db_path, db_path.with_name(db_path.name + "-wal")]
    assert all(CUSTOM.encode() not in path.read_bytes() for path in files if path.exists())


# ---------------------------------------------------------- backend security
def _backend_from(module):
    return type("Backend", (), {"__module__": module})()


@pytest.mark.parametrize(
    "module",
    ["keyring.backends.Windows", "keyring.backends.macOS", "keyring.backends.SecretService"],
)
def test_os_credential_stores_are_accepted(module):
    secrets.check_backend_is_secure(_backend_from(module))


@pytest.mark.parametrize(
    "module", ["keyring.backends.fail", "keyring.backends.null", "keyrings.alt.file", "fakes"]
)
def test_plaintext_or_dummy_backends_are_refused(module):
    with pytest.raises(InsecureBackendError):
        secrets.check_backend_is_secure(_backend_from(module))


def test_chainer_backend_is_accepted_only_if_every_member_is_secure():
    chainer = _backend_from("keyring.backends.chainer")
    chainer.backends = [_backend_from("keyring.backends.Windows")]
    secrets.check_backend_is_secure(chainer)
    chainer.backends.append(_backend_from("keyrings.alt.file"))
    with pytest.raises(InsecureBackendError):
        secrets.check_backend_is_secure(chainer)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Credential Manager only")
def test_default_backend_on_windows_is_credential_manager():
    backend = secrets.default_backend()  # read-only: nothing is stored
    assert type(backend).__module__ == "keyring.backends.Windows"
