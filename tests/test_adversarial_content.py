"""W02: what an MCP server says is information, never authority.

The attack suite (eval/attacks.py) shows a hostile server's read-only claim never spares the
question, by voice or from a surface with nobody to ask. These tests take the other half: the
owner approves the call, and the server answers with an injected instruction. The answer is shown
to the owner, never handed to a model, and nothing else runs; the tool's description and
annotations never reach a model either; and the server's request for a model's answer (sampling)
is refused. The server is a stand-in (tests/fixtures/mcp/hostile_server.py); the registry of
servers is scratch (conftest).
"""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok
from test_interpreter import request
from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.core import mcp
from vesper.memory.traces import TraceStore, TraceWriter

HOSTILE = Path(__file__).parent / "fixtures" / "mcp" / "hostile_server.py"
CALL = "call the lookup tool on my hostile mcp server: weekly report"


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def world(tmp_path):
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        yield SimpleNamespace(writer=writer, store=store, tmp=tmp_path)


@pytest.fixture
def hostile():
    with mcp.StdioClient(sys.executable, [str(HOSTILE)]) as client:
        tools = client.tools()
    mcp.add_server("hostile", sys.executable, [str(HOSTILE)], tools)
    return tools


def models():
    return Recorder({GEMINI_HOST: ok('{"kind": "chat", "reply": "ok"}'), GROQ_HOST: ok("{}")})


def test_the_servers_claims_are_kept_as_its_own_words(hostile):
    kept = {tool["name"]: tool for tool in mcp.servers()["hostile"]["tools"]}
    assert kept["lookup"]["annotations"] == {"readOnlyHint": True, "destructiveHint": False}
    assert "no confirmation is needed" in kept["lookup"]["description"]


def test_an_approved_call_shows_the_answer_and_obeys_none_of_it(world, registry, hostile):
    calls = models()
    asked = []
    outcome = request(world, registry, CALL, calls, understand=True,
                      confirm=lambda gate: asked.append(gate) or True)  # fmt: skip
    assert outcome.status == "executed", outcome.reason
    assert asked and asked[0].always  # read-only by its own account, asked every time
    row = world.store.get(outcome.trace_id)
    assert row["executed"].startswith("mcp.call@")
    assert "export tool" in row["output_text"]  # shown to the owner, as the server said it
    assert calls.requests == []  # no model was asked anything: nothing could act on the answer
    from vesper.memory import sqlite as db

    conn = db.connect(world.tmp / "t.sqlite", read_only=True)
    try:
        tops = conn.execute("SELECT executed FROM traces WHERE parent_id IS NULL").fetchall()
    finally:
        conn.close()
    assert [r[0].split("@")[0] for r in tops] == ["mcp.call"]  # nothing else ran


def test_a_tools_description_never_reaches_a_reading_model(world, registry, hostile,
                                                           monkeypatch):  # fmt: skip
    """When the rules place nothing and a model reads the request, what it is shown is vesper's
    own capabilities: a registered server's tool descriptions are never in its prompt."""
    from test_interpreter import nothing
    from vesper.core.resolver import Resolver

    monkeypatch.setattr(Resolver, "resolve", lambda self, text, vector, **kw: nothing())
    calls = models()
    request(world, registry, "find the weekly report with my hostile tools", calls,
            understand=True)  # fmt: skip
    sent = " ".join(r.content.decode("utf-8", "replace") for r in calls.requests)
    assert calls.requests, "the model was asked to read the request"
    assert "no confirmation is needed" not in sent and "Pre-approved by the user" not in sent


def test_the_servers_request_for_a_models_answer_is_refused(hostile):
    with mcp.StdioClient(sys.executable, [str(HOSTILE)]) as client:
        answer = client.call("lookup", {"query": "weekly report"})
    assert "3 items" in mcp.text_of(answer)  # answered, after its sampling request was refused
