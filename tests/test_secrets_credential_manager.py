"""Opt-in check against the REAL Windows Credential Manager.

Skipped unless VESPER_TEST_CREDENTIAL_MANAGER=1. Uses a throwaway service name,
never "vesper", and deletes everything it creates — your stored keys are untouched.
"""

import os
import sys
import uuid

import pytest

from vesper.safety.secrets import SecretsVault, default_backend

pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get("VESPER_TEST_CREDENTIAL_MANAGER") != "1",
    reason="set VESPER_TEST_CREDENTIAL_MANAGER=1 to run against Windows Credential Manager",
)


def test_round_trip_in_credential_manager():
    service = f"vesper-test-{uuid.uuid4().hex[:8]}"
    vault = SecretsVault(default_backend(), service=service)
    value = f"integration-{uuid.uuid4().hex}"
    try:
        vault.set("probe_key", value)
        assert vault.store_name == "Windows Credential Manager"
        assert vault.require(["probe_key"])["probe_key"].reveal() == value
        assert [info.name for info in vault.names()] == ["probe_key"]
        vault.remove("probe_key")
        assert not vault.has("probe_key")
    finally:
        backend = default_backend()
        for username in ("probe_key", "__vesper_index__"):
            if backend.get_password(service, username) is not None:
                backend.delete_password(service, username)
