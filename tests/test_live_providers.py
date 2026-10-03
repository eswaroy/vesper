"""Opt-in: one tiny real request per provider, using the keys in the vault.

Skipped unless VESPER_TEST_LIVE_PROVIDERS=1. The prompt is non-sensitive and traces
go to a temporary directory, never to your real trace store.
"""

import os

import httpx
import pytest

from vesper.core.orchestrator import ask
from vesper.core.provider_config import PROVIDERS
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.secrets import SecretsVault
from vesper.safety.sensitivity import EgressGate

pytestmark = pytest.mark.skipif(
    os.environ.get("VESPER_TEST_LIVE_PROVIDERS") != "1",
    reason="set VESPER_TEST_LIVE_PROVIDERS=1 to call the real providers",
)


# The hosted providers only: no test starts the local model on the owner's GPU (conftest.py);
# it was measured live on its own (documents/phase-4-state-of-the-build.md, section 4.15).
@pytest.mark.parametrize("name", sorted(n for n in PROVIDERS if PROVIDERS[n].secret_name))
def test_real_provider_answers(tmp_path, name):
    vault = SecretsVault()
    gate = EgressGate(vault.redactor())
    shown = []
    db_path = tmp_path / "traces.sqlite"
    with TraceWriter(db_path) as writer, TraceStore(db_path) as store, httpx.Client() as client:
        outcome = ask(
            "Reply with the single word: ok",
            providers=[PROVIDERS[name]],
            writer=writer, store=store, vault=vault, gate=gate,
            client=client, on_text=shown.append,
        )  # fmt: skip
        writer.flush()
        row = store.get(outcome.trace_id)
    assert outcome.status == "answered", row["error"]
    assert "".join(shown).strip()
    assert row["executed"] == PROVIDERS[name].executed_id
    assert row["tokens_in"] and row["tokens_out"]
