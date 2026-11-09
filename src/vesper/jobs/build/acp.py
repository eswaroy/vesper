"""An Agent Client Protocol client (P10): JSON-RPC over stdio, with vesper answering permissions.

An agent asks before it acts (``session/request_permission``), and vesper answers **by rule**:
``allow_once`` for an edit inside the unit's allowed paths, ``reject_once`` for anything else, and
never ``allow_always``. vesper offers no file or terminal methods of its own, so everything else an
agent asks for is refused.
"""

import fnmatch
import json
import queue
import subprocess
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Protocol

PROTOCOL_VERSION = 1
EDIT_KINDS = frozenset({"edit"})
MAX_MESSAGES = 20_000
SILENCE_S = 30 * 60.0  # an agent that says nothing for this long is treated as finished
_CREATE_NO_WINDOW = 0x08000000


class Transport(Protocol):
    def send(self, message: dict[str, Any]) -> None: ...

    def receive(self) -> dict[str, Any] | None: ...


class AcpError(RuntimeError):
    """The agent spoke out of turn or failed."""


class StdioTransport:
    """One registered agent, one message a line, ended (with what it started) when closed."""

    def __init__(self, program: str, args: Sequence[str], cwd: Path) -> None:
        from vesper.core.processes import contain

        if not Path(program).is_absolute() or not Path(program).is_file():
            raise AcpError(f"{program} is not a program written out in full")
        self.process = subprocess.Popen(  # noqa: S603 - the owner's registered program, no shell
            [program, *args], cwd=str(cwd), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, creationflags=_CREATE_NO_WINDOW,
        )  # fmt: skip
        self.job = contain(self.process.pid)
        self.lines: queue.Queue[bytes | None] = queue.Queue()
        threading.Thread(target=self._read, name="vesper-acp", daemon=True).start()

    def _read(self) -> None:
        stream = self.process.stdout
        if stream is not None:
            for line in stream:
                self.lines.put(line)
        self.lines.put(None)

    def send(self, message: dict[str, Any]) -> None:
        stream = self.process.stdin
        if stream is None:
            raise AcpError("the agent's input is closed")
        stream.write(json.dumps(message).encode("utf-8") + b"\n")
        stream.flush()

    def receive(self) -> dict[str, Any] | None:
        while True:
            try:
                line = self.lines.get(timeout=SILENCE_S)
            except queue.Empty:
                return None
            if line is None:
                return None
            try:
                found = json.loads(line)
            except ValueError:
                continue  # an agent's stray log line is not a message
            if isinstance(found, dict):
                return found

    def close(self) -> None:
        from vesper.core.processes import kill_tree, release

        if self.process.poll() is None:
            kill_tree(self.process)
        release(self.job)


def agents_path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "builds" / "agents.json"


def agents() -> dict[str, dict[str, Any]]:
    """The agents the owner registered at the terminal: nothing else can be started."""
    path = agents_path()
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def register(name: str, program: str, args: Sequence[str]) -> None:
    if not Path(program).is_absolute() or not Path(program).is_file():
        raise AcpError(f"{program} is not a program written out in full")
    found = {**agents(), name: {"program": program, "args": list(args)}}
    path = agents_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found, indent=1), encoding="utf-8")


def _inside(path: str, root: str, allowed: Sequence[str]) -> bool:
    candidate = PurePosixPath(str(path).replace("\\", "/"))
    base = PurePosixPath(str(root).replace("\\", "/"))
    try:
        relative = candidate.relative_to(base).as_posix()
    except ValueError:
        return False
    if ".." in PurePosixPath(relative).parts:
        return False
    return any(fnmatch.fnmatch(relative, pattern) for pattern in allowed)


def permission_answer(params: dict[str, Any], root: str, allowed: Sequence[str]) -> dict[str, Any]:
    """The rule: an edit within the allowed paths, once. Anything else is rejected once."""
    call = params.get("toolCall") or {}
    locations = [str(item.get("path", "")) for item in call.get("locations") or ()]
    fits = (
        call.get("kind") in EDIT_KINDS
        and bool(locations)
        and all(_inside(path, root, allowed) for path in locations)
    )
    wanted = "allow_once" if fits else "reject_once"
    for option in params.get("options") or ():
        if option.get("kind") == wanted:
            return {"outcome": {"outcome": "selected", "optionId": option["optionId"]}}
    return {"outcome": {"outcome": "cancelled"}}


@dataclass(slots=True)
class Session:
    """One prompt to one agent: counts of what it asked for, and how it ended."""

    allowed_edits: int = 0
    refused: int = 0
    stop_reason: str = ""
    usage_usd: float = 0.0
    notes: list[str] = field(default_factory=list)


def run_prompt(transport: Transport, root: str, allowed: Sequence[str], prompt: str,
               should_stop: Callable[[], bool] = lambda: False) -> Session:  # fmt: skip
    """Initialise, open a session in ``root``, send the prompt, answer until it ends."""
    session = Session()
    transport.send({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {"protocolVersion": PROTOCOL_VERSION,
                               "clientCapabilities": {"fs": {"readTextFile": False,
                                                             "writeTextFile": False},
                                                      "terminal": False}}})  # fmt: skip
    session_id = None
    prompt_sent = False
    for _ in range(MAX_MESSAGES):
        if should_stop():
            session.stop_reason = "stopped"
            return session
        message = transport.receive()
        if message is None:
            if not session.stop_reason:
                session.stop_reason = "ended"
            return session
        if "method" in message and "id" in message:  # the agent is asking vesper something
            if message["method"] == "session/request_permission":
                answer = permission_answer(message.get("params") or {}, root, allowed)
                chosen = answer["outcome"].get("optionId")
                options = (message.get("params") or {}).get("options") or ()
                kinds = {o["optionId"]: o.get("kind") for o in options}
                if kinds.get(chosen) == "allow_once":
                    session.allowed_edits += 1
                else:
                    session.refused += 1
                transport.send({"jsonrpc": "2.0", "id": message["id"], "result": answer})
            else:
                session.refused += 1
                transport.send({"jsonrpc": "2.0", "id": message["id"],
                                "error": {"code": -32601, "message": "not offered"}})  # fmt: skip
            continue
        if message.get("id") == 1:
            if "error" in message:
                raise AcpError(f"initialize refused: {json.dumps(message['error'])[:200]}")
            transport.send({"jsonrpc": "2.0", "id": 2, "method": "session/new",
                            "params": {"cwd": root, "mcpServers": []}})  # fmt: skip
        elif message.get("id") == 2:
            if "error" in message:
                raise AcpError(f"session refused: {json.dumps(message['error'])[:200]}")
            session_id = message["result"]["sessionId"]
            transport.send({"jsonrpc": "2.0", "id": 3, "method": "session/prompt",
                            "params": {"sessionId": session_id,
                                       "prompt": [{"type": "text", "text": prompt}]}})  # fmt: skip
            prompt_sent = True
        elif message.get("id") == 3 and prompt_sent:
            if "error" in message:
                raise AcpError(f"prompt failed: {json.dumps(message['error'])[:200]}")
            session.stop_reason = str(message["result"].get("stopReason", "end_turn"))
            return session
    raise AcpError("the agent never finished")
