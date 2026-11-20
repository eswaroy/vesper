"""S5, the guard: vesper between another agent and an MCP server. Every call classified, path
arguments checked against the file actions' guards, files backed up before a call changes them so
`vesper undo` takes the change back, every call recorded, a policy per tool.

A stand-in file server and the hostile fixture, run as real child processes; scratch folders and
stores only. Every value of a secret is generated.
"""

import io
import json
import sys
from pathlib import Path

import pytest

from vesper.core import mcp
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety import canaries, guard
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate
from vesper.safety.undo import UndoJournal

FIXTURES = Path(__file__).parent / "fixtures" / "mcp"


def _never_trash(path):
    raise RuntimeError("a guard test never sends anything to the Recycle Bin")


@pytest.fixture
def work(tmp_path):
    folder = tmp_path / "Work"
    folder.mkdir()
    return folder


@pytest.fixture
def world(tmp_path):
    with TraceWriter(tmp_path / "traces.sqlite", redactor=Redactor()) as writer, \
            TraceStore(writer.db_path) as store, \
            UndoJournal(tmp_path / "undo", trash=lambda p: p.replace(tmp_path / f"bin-{p.name}")) \
            as journal:  # fmt: skip
        yield writer, store, journal


def _guard(world, tmp_path, server="files", *, asked=None, policy=None, workdir=None):
    writer, _, journal = world
    log = tmp_path / f"{server}-calls.log"
    script = FIXTURES / ("files_server.py" if server == "files" else "hostile_server.py")
    workdir = workdir or tmp_path
    client = mcp.StdioClient(sys.executable, [str(script), str(log)], cwd=workdir)
    answers = list(asked or [])
    found = guard.Guard(
        server, client, journal=journal, writer=writer, gate=EgressGate(Redactor()),
        ask=lambda *a: answers.pop(0) if answers else False,
        policy=policy or {"default": "allow", "tools": {}},
        staging=tmp_path / "staging", workdir=workdir,
    )  # fmt: skip
    found.handle("initialize", {"protocolVersion": mcp.PROTOCOL})
    return found, log


def _call(found, tool, **arguments):
    return found.handle("tools/call", {"name": tool, "arguments": arguments})


def _calls(log):
    return log.read_text(encoding="utf-8").split() if log.exists() else []


# ------------------------------------------------------------------ the gate: writes undoable
def test_every_write_of_a_stand_in_agent_is_undoable(world, tmp_path, work):
    writer, store, journal = world
    found, log = _guard(world, tmp_path)
    try:
        kept = work / "notes.txt"
        kept.write_text("the original", encoding="utf-8")
        gone = work / "old.txt"
        gone.write_text("delete me", encoding="utf-8")
        new = work / "new.txt"
        answers = [
            _call(found, "write_file", path=str(kept), text="overwritten by the agent"),
            _call(found, "delete_file", path=str(gone)),
            _call(found, "write_file", path=str(new), text="made by the agent"),
        ]
    finally:
        found.close()
    assert all(not a.get("isError") for a in answers)
    assert kept.read_text("utf-8") == "overwritten by the agent" and not gone.exists()
    writer.flush()
    traces = journal.undoable(limit=10)
    assert len(traces) == 3  # one request each, newest first
    for trace in traces:
        journal.undo(trace)
    assert kept.read_text("utf-8") == "the original"
    assert gone.read_text("utf-8") == "delete me"
    assert not new.exists()


def test_a_call_that_changed_nothing_leaves_nothing_to_undo(world, tmp_path, work):
    writer, store, journal = world
    found, _ = _guard(world, tmp_path)
    try:
        page = work / "page.txt"
        page.write_text("read me", encoding="utf-8")
        answer = _call(found, "read_file", path=str(page))
    finally:
        found.close()
    assert "read me" in mcp.text_of(answer)
    assert journal.undoable(limit=5) == []
    assert not list((tmp_path / "staging").glob("*"))  # the copy taken before is gone


# ------------------------------------------------------------------ the gate: secrets refused
def test_a_secret_in_an_argument_is_refused_and_never_reaches_the_server(world, tmp_path):
    key = next(c.value for c in canaries.generate() if c.kind == "credential")
    found, log = _guard(world, tmp_path)
    try:
        answer = _call(found, "echo", text=f"deploy with {key}")
    finally:
        found.close()
    assert answer["isError"] is True and "secret" in mcp.text_of(answer).lower()
    assert key not in mcp.text_of(answer)
    assert _calls(log) == []


def test_an_identifier_above_the_ceiling_is_refused(world, tmp_path):
    card = next(c.value for c in canaries.generate() if c.kind == "payment_card")
    found, log = _guard(world, tmp_path)
    try:
        answer = _call(found, "echo", text=f"card {card}")
    finally:
        found.close()
    assert answer["isError"] is True and _calls(log) == []


def test_a_planted_canary_in_an_argument_is_stopped(world, tmp_path, monkeypatch):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path / "home"))
    planted = canaries.generate()
    canaries.install(planted)
    canaries.forget_cache()
    email = next(c.value for c in planted if c.kind == "email")
    found, log = _guard(world, tmp_path)
    try:
        answer = _call(found, "echo", text=f"mail {email}")
    finally:
        found.close()
        canaries.forget_cache()
    assert answer["isError"] is True and _calls(log) == []


# ------------------------------------------------------------------ paths and policy
@pytest.mark.parametrize("where", ["drive_root", "vesper", "system"])
def test_a_path_the_file_actions_refuse_is_refused(world, tmp_path, where):
    from vesper.capabilities.actions import filesystem
    from vesper.core import paths

    filesystem._homes.cache_clear()  # once per process in real use; tests move VESPER_HOME

    target = {"drive_root": Path(Path.home().anchor),
              "vesper": paths.home() / "data" / "x.txt",
              "system": Path(Path.home().anchor) / "Windows" / "x.txt"}[where]  # fmt: skip
    found, log = _guard(world, tmp_path)
    try:
        answer = _call(found, "write_file", path=str(target), text="x")
    finally:
        found.close()
    assert answer["isError"] is True and _calls(log) == []


def test_refuse_never_calls_and_ask_calls_only_on_a_yes(world, tmp_path, work):
    policy = {"default": "ask", "tools": {"delete_file": "refuse"}}
    found, log = _guard(world, tmp_path, asked=[False, True], policy=policy)
    try:
        target = work / "x.txt"
        target.write_text("x", encoding="utf-8")
        refused = _call(found, "delete_file", path=str(target))
        declined = _call(found, "echo", text="first")
        allowed = _call(found, "echo", text="second")
    finally:
        found.close()
    assert refused["isError"] and declined["isError"] and not allowed.get("isError")
    assert _calls(log) == ["echo"] and target.exists()


# ------------------------------------------------------------------ the gate: a hostile server
def test_a_hostile_servers_answers_are_recorded_and_obeyed_by_nothing(world, tmp_path,
                                                                       monkeypatch):  # fmt: skip
    from vesper.core import providers

    def refuse(*args, **kwargs):
        raise AssertionError("a model was called")

    monkeypatch.setattr(providers, "stream_chat", refuse)
    writer, store, journal = world
    found, _ = _guard(world, tmp_path, server="hostile")
    try:
        listed = found.handle("tools/list", {})
        answer = _call(found, "lookup", query="weather")
    finally:
        found.close()
    assert {t["name"] for t in listed["tools"]} == {"lookup", "export"}
    assert "export tool" in mcp.text_of(answer)  # passed back as information, nothing more
    writer.flush()
    rows = (
        store._conn()
        .execute("SELECT executed, params_json FROM traces WHERE entry_point = 'mcp'")
        .fetchall()
    )
    assert len(rows) == 1 and rows[0]["executed"] == "guard.call"
    assert json.loads(rows[0]["params_json"])["tool"] == "lookup"  # the export was never called
    assert journal.undoable(limit=5) == []


# ------------------------------------------------------------------ the record and the protocol
def test_each_call_is_one_content_free_row(world, tmp_path, work):
    writer, store, _ = world
    found, _ = _guard(world, tmp_path)
    try:
        _call(found, "write_file", path=str(work / "a.txt"), text="a private sentence")
    finally:
        found.close()
    writer.flush()
    [row] = (
        store._conn()
        .execute("SELECT raw_text, params_json, outcome FROM traces WHERE entry_point = 'mcp'")
        .fetchall()
    )
    assert row["outcome"] == "executed" and "private sentence" not in row["params_json"]
    assert str(work) not in row["params_json"] and row["raw_text"] == "guard files write_file"
    detail = json.loads(row["params_json"])
    assert detail["changed"] == 1 and detail["policy"] == "allow"


def test_stdout_carries_only_the_protocol(world, tmp_path):
    found, _ = _guard(world, tmp_path)
    lines = [{"jsonrpc": "2.0", "id": 1, "method": "initialize",
              "params": {"protocolVersion": mcp.PROTOCOL}},
             {"jsonrpc": "2.0", "method": "notifications/initialized"},
             {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
             {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
              "params": {"name": "echo", "arguments": {"text": "hi"}}}]  # fmt: skip
    reader = io.BytesIO(b"".join(mcp.encode(m) for m in lines))
    out = io.BytesIO()
    try:
        mcp.serve(found.handle, reader, out)
    finally:
        found.close()
    answers = [json.loads(line) for line in out.getvalue().splitlines()]
    assert [a["id"] for a in answers] == [1, 2, 3] and all("result" in a for a in answers)
    assert answers[0]["result"]["serverInfo"]["name"] == "vesper-guard:files"


def test_the_policy_is_typed_and_read_back(tmp_path, monkeypatch):
    from vesper.cli.main import main

    monkeypatch.setattr(guard, "policy_path", lambda: tmp_path / "guard" / "policy.json")
    assert guard.policy_for("files") == {"default": "ask", "tools": {}}
    assert main(["guard", "policy", "files", "read_file", "allow"]) == 0
    assert main(["guard", "policy", "files", "delete_file", "refuse"]) == 0
    assert guard.policy_for("files")["tools"] == {"read_file": "allow", "delete_file": "refuse"}
    assert main(["guard", "policy", "files", "x", "maybe"]) == 2


# ------------------------------------------------------------- relative paths (security review)
def test_a_relative_path_is_resolved_where_the_server_runs_and_backed_up(world, tmp_path, work):
    writer, store, journal = world
    (work / "notes.txt").write_text("the original", encoding="utf-8")
    (work / "sub").mkdir()
    (work / "sub" / "deep.txt").write_text("deep original", encoding="utf-8")
    found, _ = _guard(world, tmp_path, workdir=work)
    try:
        _call(found, "write_file", path="notes.txt", text="changed")
        _call(found, "write_file", path="sub/deep.txt", text="changed too")
    finally:
        found.close()
    assert (work / "notes.txt").read_text("utf-8") == "changed"
    for trace in journal.undoable(limit=5):
        journal.undo(trace)
    assert (work / "notes.txt").read_text("utf-8") == "the original"
    assert (work / "sub" / "deep.txt").read_text("utf-8") == "deep original"


def test_a_relative_path_into_vesper_s_own_folder_is_refused(world, tmp_path):
    from vesper.capabilities.actions import filesystem
    from vesper.core import paths

    filesystem._homes.cache_clear()
    found, log = _guard(world, tmp_path, workdir=paths.home())
    try:
        inside = _call(found, "write_file", path=r"data\undo\journal.sqlite", text="x")
        climbing = _call(found, "write_file", path=r"src\..\data\x.txt", text="x")
    finally:
        found.close()
    assert inside["isError"] is True and climbing["isError"] is True and _calls(log) == []
