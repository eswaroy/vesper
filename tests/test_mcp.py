"""MCP in both directions (2026-10-17, feature 6 of the engineer features): vesper as a server for
the owner's other agents (``vesper mcp serve``, api/mcpserver.py), and ``mcp.call`` with the
servers the owner registered (core/mcp.py, capabilities/actions/mcpcall.py).

The servers vesper calls here are a small stand-in (tests/fixtures/mcp/fake_server.py, run by
this Python, written out in full); the registry of servers is scratch (conftest)."""

import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from vesper.capabilities.actions import mcpcall
from vesper.capabilities.actions.filesystem import PlanError
from vesper.core import mcp, mcpwords

FAKE = Path(__file__).parent / "fixtures" / "mcp" / "fake_server.py"


@pytest.fixture
def fake():
    """The stand-in, registered as "notes" with its tools as it lists them."""
    with mcp.StdioClient(sys.executable, [str(FAKE)]) as client:
        tools = client.tools()
    mcp.add_server("notes", sys.executable, [str(FAKE)], tools)
    return tools


# ------------------------------------------------------------------ the words
@pytest.mark.parametrize(("words", "found"), [
    ("call the search tool on my notes mcp server: product roadmap",
     ("notes", "search", "product roadmap")),
    ("use my notes mcp server's search tool for open bugs", ("notes", "search", "open bugs")),
    ("run search on the Notes mcp with active users", ("notes", "search", "active users")),
    ("call mom on whatsapp: running late", None), ("what is an mcp server", None),
    ("set up an mcp server for my app", None), ("add the notion mcp server", None),
])  # fmt: skip
def test_a_call_names_the_server_the_tool_and_mcp(words, found):
    call = mcpwords.call(words)
    assert (None if call is None else (call.server, call.tool, call.text)) == found


# ------------------------------------------------------------------ the client
def test_the_client_lists_calls_and_refuses_what_a_server_asks(fake):
    assert [t["name"] for t in fake] == ["search", "add", "fail"]
    with mcp.StdioClient(sys.executable, [str(FAKE)]) as client:
        answer = client.call("search", {"query": "roadmap"})  # the server asks for sampling first
        added = client.call("add", {"a": 2, "b": 3})
    assert mcp.text_of(answer) == "found 2 notes for 'roadmap'" and mcp.text_of(added) == "5"


def test_a_server_that_cannot_start_is_said(tmp_path):
    with pytest.raises(mcp.McpError, match="stopped: fake server: cannot start"):
        mcp.StdioClient(sys.executable, [str(FAKE), "--crash"]).start()
    with pytest.raises(mcp.McpError, match="written out in full"):
        mcp.StdioClient("python", []).start()  # never looked up on PATH


# ------------------------------------------------------------------ mcp.call
def test_the_plan_fits_the_words_and_starts_nothing(fake, monkeypatch):
    started = []
    monkeypatch.setattr(mcp.StdioClient, "start", lambda self: started.append(1))
    plan = mcpcall.plan_call(server="notes", tool="search", text="product roadmap")
    assert plan.arguments == {"query": "product roadmap"} and started == []
    assert plan.changes[0].describe() == ('call the notes MCP server\'s search tool with '
                                          '{"query": "product roadmap"}')  # fmt: skip
    assert plan.as_trace_detail() == {"mcp": {"server": "notes", "tool": "search",
                                              "arguments": ["query"]}}  # fmt: skip


@pytest.mark.parametrize(("params", "problem"), [
    ({"server": "nope", "tool": "search", "text": "x"}, "no MCP server named"),
    ({"server": "notes", "tool": "nope", "text": "x"}, "listed no tool"),
    ({"server": "notes", "tool": "add", "text": "2 and 3"}, "takes several arguments"),
    ({"server": "notes", "tool": "search", "text": "ana@example.com"}, "does not send them"),
    ({"server": "notes", "tool": "search", "arguments": "[1]"}, "JSON object"),
])  # fmt: skip
def test_what_is_never_sent(fake, params, problem):
    with pytest.raises(PlanError, match=problem):
        mcpcall.plan_call(**params)


def test_the_call_runs_once_and_answers(fake):
    plan = mcpcall.plan_call(server="notes", tool="search", text="roadmap")
    found = mcpcall.call.apply(plan, journal=None, trace_id="m1")
    assert found["answer"] == "found 2 notes for 'roadmap'" and found["skipped"] == []
    added = mcpcall.call.apply(mcpcall.plan_call(server="notes", tool="add",
                                                 arguments='{"a": 1, "b": 2}'),
                               journal=None, trace_id="m2")  # fmt: skip
    assert added["answer"] == "3"
    failed = mcpcall.call.apply(mcpcall.plan_call(server="notes", tool="fail", text="x"),
                                journal=None, trace_id="m3")  # fmt: skip
    assert failed["worked"] == [] and failed["skipped"][0]["reason"] == "it failed on purpose"


def test_the_gate_always_asks_and_never_by_voice(fake):
    from vesper.capabilities.registry import Registry
    from vesper.safety.confirm import decide, settle
    from vesper.safety.side_effects import classify, combine

    spec = Registry.load().get("mcp.call")
    plan = mcpcall.plan_call(server="notes", tool="search", text="roadmap")
    decision = decide(spec, combine(classify("call search on my notes mcp: roadmap"),
                                    spec.side_effects), {}, changes=plan.changes)  # fmt: skip
    assert decision.required and decision.always
    assert settle(decision, pre_approved=True, ask=lambda d: None)[0] is False  # never --yes


# ------------------------------------------------------------------ vesper as a server
class Session(SimpleNamespace):
    pass


def server(run=None):
    from vesper.api.mcpserver import Server
    from vesper.capabilities.registry import Registry

    return Server(Session(registry=Registry.load()), run=run)


def talk(srv, *messages) -> list[dict]:
    reader = io.BytesIO(b"".join(mcp.encode(m) for m in messages) + b"not json\n")
    writer = io.BytesIO()
    mcp.serve(srv.handle, reader, writer)
    return [json.loads(line) for line in writer.getvalue().splitlines()]


def test_the_server_lists_only_reviewed_read_only_tools():
    from vesper.api.mcpserver import EXPOSED

    srv = server()
    answers = talk(srv,
                   {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {"protocolVersion": "2025-03-26"}},
                   {"jsonrpc": "2.0", "method": "notifications/initialized"},
                   {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                   {"jsonrpc": "2.0", "id": 3, "method": "resources/list"})  # fmt: skip
    assert answers[0]["result"]["protocolVersion"] == "2025-03-26"
    names = [t["name"] for t in answers[1]["result"]["tools"]]
    assert names == [c.replace(".", "_") for c in EXPOSED]
    ci = next(t for t in answers[1]["result"]["tools"] if t["name"] == "gh_ci_status")
    assert "asked" not in ci["inputSchema"]["properties"] and ci["annotations"]["readOnlyHint"]
    assert answers[2]["error"]["code"] == -32601 and answers[3]["error"]["code"] == -32700


def test_every_exposed_tool_asks_nothing_and_changes_nothing_of_the_owner_s():
    from vesper.api.mcpserver import EXPOSED
    from vesper.capabilities.registry import Registry

    registry = Registry.load()
    personal = ("gmail.", "gcal.", "mail.", "reminders.", "memory.", "corpus.", "calendar.",
                "research.", "code.", "kaggle.", "fs.", "triggers.", "gaps.", "jobs.")  # fmt: skip
    for capability in EXPOSED:
        spec = registry.get(capability)
        assert str(spec.capability_class).endswith("TOOL"), capability
        assert str(spec.confirmation).endswith("AUTO"), capability
        assert not capability.startswith(personal), capability


def test_a_call_runs_through_the_request_path_and_withholds_what_is_private():
    calls = []

    def run(spec, values):
        calls.append((spec.id, values))
        result = {"count": 1, "results": [{"title": "x", "url": "https://arxiv.org/abs/1"}]}
        if values.get("query") == "private":
            result["note"] = "write to ana@example.com"
        return SimpleNamespace(status="executed", execution=SimpleNamespace(result=result))

    srv = server(run)
    answers = talk(srv,
                   {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                    "params": {"name": "arxiv_search", "arguments": {"query": "lora"}}},
                   {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                    "params": {"name": "arxiv_search", "arguments": {"query": "private"}}},
                   {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                    "params": {"name": "gmail_search", "arguments": {}}},
                   {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                    "params": {"name": "arxiv_search", "arguments": {"rm": "-rf"}}})  # fmt: skip
    first = answers[0]["result"]
    assert not first["isError"] and json.loads(first["content"][0]["text"])["count"] == 1
    assert (
        answers[1]["result"]["isError"] and "withheld" in answers[1]["result"]["content"][0]["text"]
    )
    assert answers[2]["error"]["code"] == -32602  # not a tool vesper hands out
    assert answers[3]["error"]["code"] == -32602
    assert calls == [("arxiv.search", {"query": "lora"}), ("arxiv.search", {"query": "private"})]


def test_a_tool_that_would_ask_is_declined_not_run():
    def run(spec, values):
        return SimpleNamespace(status="declined", execution=None, reason="nobody here can say yes",
                               question=None)  # fmt: skip

    answers = talk(server(run), {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                 "params": {"name": "gh_ci_status",
                                            "arguments": {"repo": "a/b"}}})  # fmt: skip
    result = answers[0]["result"]
    assert result["isError"] and "nobody here can say yes" in result["content"][0]["text"]


def test_the_mcp_entry_point_asks_nobody():
    from vesper.core.enums import FIXED_ENTRY_POINTS
    from vesper.safety.confirm import surface_for

    assert "mcp" in FIXED_ENTRY_POINTS and not surface_for("mcp").can_ask


def test_the_command_registers_lists_and_forgets(capsys, tmp_path):
    from vesper.cli.main import main

    assert main(["mcp"]) == 0
    assert main(["mcp", "add", "notes", "python", str(FAKE)]) == 2  # never a PATH lookup
    assert main(["mcp", "add", "notes", sys.executable, str(FAKE)]) == 0
    assert main(["mcp", "tools", "notes"]) == 0
    assert main(["mcp", "remove", "notes"]) == 0
    out = capsys.readouterr().out
    assert "No MCP server is registered" in out and "Added notes with 3 tool(s)" in out
    assert "search(query): Search the notes." in out and "Forgot the MCP server notes." in out
    assert mcp.servers() == {}
