"""The Model Context Protocol, as vesper speaks it (2026-10-17, feature 6 of the engineer
features; documents/engineer-features.md section 6): JSON-RPC 2.0 over stdio, one JSON message
per line, both ways.

**As a server** (``vesper mcp serve``, ``api/mcpserver.py``): ``serve`` reads requests from
stdin and writes answers to stdout, and nothing else is ever written there.

**As a client** (``mcp.call``, ``vesper mcp``): ``StdioClient`` starts a server the owner
registered (an absolute program, never one found on PATH), initializes, lists or calls one tool,
and stops it (a Windows job object ends it with vesper). Whatever the server asks of vesper in
return (a model's answer, the owner's input, the folders it may see) is refused: an MCP server
never makes vesper call a model or ask the owner anything.

**The servers the owner registered** are kept in ``data/mcp/servers.json``: the program, its
arguments, and the tools it listed when it was added (so planning a call starts nothing). Only
``vesper mcp add`` and ``remove``, typed by the owner, change it.

The official ``mcp`` package is not used: its own async and HTTP stack, for what is here a few
dozen lines of line-delimited JSON (as Kaggle's and Hugging Face's clients are not used).
"""

import json
import subprocess
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, BinaryIO

PROTOCOL = "2025-06-18"
SUPPORTED = ("2025-06-18", "2025-03-26", "2024-11-05")
MAX_LINE_BYTES = 4 * 1_048_576
CALL_TIMEOUT_S = 60.0
START_TIMEOUT_S = 20.0
_CREATE_NO_WINDOW = 0x08000000


class McpError(RuntimeError):
    """The server could not be started, did not answer, or answered with an error."""


# ------------------------------------------------------------------ the wire
def encode(message: dict[str, Any]) -> bytes:
    """One message as one line (JSON never holds a raw newline)."""
    return json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"


def error(id_: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": message}}


def result(id_: Any, value: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": id_, "result": value}


# ------------------------------------------------------------------ as a server
def serve(handle: Callable[[str, dict[str, Any]], Any], reader: BinaryIO, writer: BinaryIO) -> int:
    """Answer requests until the reader ends: ``handle(method, params)`` gives a result, or
    raises ``LookupError`` (no such method: -32601) or ``ValueError`` (bad params: -32602).
    Notifications (no id) are not answered; a line that is not JSON is -32700. Returns the
    number of requests answered."""
    answered = 0
    for raw in reader:
        line = raw.strip()
        if not line:
            continue
        if len(line) > MAX_LINE_BYTES:
            _write(writer, error(None, -32600, "message too large"))
            continue
        try:
            message = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            _write(writer, error(None, -32700, "not JSON"))
            continue
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            _write(writer, error(None, -32600, "not a JSON-RPC 2.0 message"))
            continue
        method = message.get("method")
        if not isinstance(method, str):
            continue  # an answer to a request vesper never sent
        if "id" not in message:
            continue  # a notification: initialized, cancelled
        id_ = message["id"]
        params = message.get("params") if isinstance(message.get("params"), dict) else {}
        try:
            _write(writer, result(id_, handle(method, params)))
        except LookupError:
            _write(writer, error(id_, -32601, f"no method {method}"))
        except ValueError as problem:
            _write(writer, error(id_, -32602, str(problem)[:300]))
        except Exception as problem:  # noqa: BLE001 - a fault is answered, the server goes on
            _write(writer, error(id_, -32603, type(problem).__name__))
        answered += 1
    return answered


def _write(writer: BinaryIO, message: dict[str, Any]) -> None:
    writer.write(encode(message))
    writer.flush()


def negotiated(asked: Any) -> str:
    """The protocol version answered: the client's when vesper speaks it, else vesper's own."""
    return asked if isinstance(asked, str) and asked in SUPPORTED else PROTOCOL


# ------------------------------------------------------------------ as a client
class StdioClient:
    """One MCP server, started for one task and stopped after it."""

    def __init__(self, command: str, args: Iterable[str] = (), *,
                 timeout_s: float = CALL_TIMEOUT_S, cwd: Path | None = None) -> None:  # fmt: skip
        self.command, self.args, self.timeout_s = command, list(args), timeout_s
        self.cwd = cwd  # where the server runs: its relative paths are read from here
        self.process: subprocess.Popen | None = None
        self._lines: list[bytes] = []
        self._ready = threading.Condition()
        self._reader: threading.Thread | None = None
        self._drainer: threading.Thread | None = None
        self._next_id = 0
        self._job: Any = None
        self.errors: list[str] = []

    def __enter__(self) -> "StdioClient":
        self.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def start(self) -> dict[str, Any]:
        program = Path(self.command)
        if not program.is_absolute() or not program.is_file():
            raise McpError(f"{self.command} is not a program written out in full")
        try:
            self.process = subprocess.Popen(  # noqa: S603 - the owner's registered program, no shell
                [str(program), *self.args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, creationflags=_CREATE_NO_WINDOW, cwd=self.cwd,
            )  # fmt: skip
        except OSError as problem:
            raise McpError(f"{program.name} could not start: {type(problem).__name__}") from None
        from vesper.core.processes import contain

        self._job = contain(self.process.pid)
        self._reader = threading.Thread(target=self._read, name="vesper-mcp-reader",
                                        daemon=True)  # fmt: skip
        self._reader.start()
        self._drainer = threading.Thread(target=self._drain, name="vesper-mcp-stderr",
                                         daemon=True)  # fmt: skip
        self._drainer.start()
        answer = self.request("initialize", {
            "protocolVersion": PROTOCOL, "capabilities": {},
            "clientInfo": {"name": "vesper", "version": "1"},
        }, timeout_s=START_TIMEOUT_S)  # fmt: skip
        self.notify("notifications/initialized")
        return answer

    def _read(self) -> None:
        if self.process is None or self.process.stdout is None:
            return
        for raw in self.process.stdout:
            with self._ready:
                self._lines.append(raw)
                self._ready.notify_all()
        with self._ready:
            self._ready.notify_all()

    def _drain(self) -> None:
        """The server's own messages (stderr), the last few kept in memory for an error."""
        if self.process is None or self.process.stderr is None:
            return
        for raw in self.process.stderr:
            self.errors = [*self.errors[-4:], raw.decode("utf-8", "replace").strip()[:200]]

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        self._send({"jsonrpc": "2.0", "method": method, **({"params": params} if params else {})})

    def request(self, method: str, params: dict[str, Any] | None = None, *,
                timeout_s: float | None = None) -> Any:  # fmt: skip
        self._next_id += 1
        my_id = self._next_id
        self._send({"jsonrpc": "2.0", "id": my_id, "method": method, "params": params or {}})
        deadline = time.monotonic() + (timeout_s or self.timeout_s)
        while True:
            message = self._next_message(deadline)
            if "method" in message and "id" in message:  # the server asks vesper something
                self._send(error(message["id"], -32601, "vesper answers no requests"))
                continue
            if message.get("id") != my_id:
                continue  # a notification, or an answer to something else
            if "error" in message:
                problem = message["error"] if isinstance(message["error"], dict) else {}
                raise McpError(f"the server refused: {str(problem.get('message') or '')[:200]}")
            return message.get("result")

    def _next_message(self, deadline: float) -> dict[str, Any]:
        with self._ready:
            while not self._lines:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise McpError("the server did not answer in time")
                if self.process is not None and self.process.poll() is not None:
                    raise self._stopped()
                self._ready.wait(min(left, 0.25))
            raw = self._lines.pop(0)
        if len(raw) > MAX_LINE_BYTES:
            raise McpError("the server's answer is too large")
        try:
            message = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return {}
        return message if isinstance(message, dict) else {}

    def _send(self, message: dict[str, Any]) -> None:
        if self.process is None or self.process.stdin is None:
            raise McpError("the server is not running")
        try:
            self.process.stdin.write(encode(message))
            self.process.stdin.flush()
        except OSError:
            raise self._stopped() from None

    def _stopped(self) -> McpError:
        """The server ended: said with its last words on stderr, once they are read."""
        if self._drainer is not None:
            self._drainer.join(1.0)
        said = "; ".join(e for e in self.errors[-2:] if e)
        return McpError(f"the server stopped{': ' + said if said else ''}")

    def tools(self) -> list[dict[str, Any]]:
        found = self.request("tools/list")
        listed = found.get("tools") if isinstance(found, dict) else None
        return [t for t in listed if isinstance(t, dict)] if isinstance(listed, list) else []

    def call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        found = self.request("tools/call", {"name": tool, "arguments": arguments})
        return found if isinstance(found, dict) else {}

    def close(self) -> None:
        if self.process is None:
            return
        try:
            if self.process.stdin is not None:
                self.process.stdin.close()
            self.process.wait(2)
        except (OSError, subprocess.TimeoutExpired):
            from vesper.core.processes import kill_tree

            kill_tree(self.process)
        finally:
            from vesper.core.processes import release

            release(self._job)
            self.process = None


def text_of(answer: dict[str, Any], limit: int = 20_000) -> str:
    """A tool's answer as text: its text parts, joined; other kinds named."""
    parts = []
    for item in answer.get("content") or []:
        if not isinstance(item, dict):
            continue
        if item.get("type") == "text":
            parts.append(str(item.get("text") or ""))
        else:
            parts.append(f"({item.get('type') or 'something'} not shown)")
    if not parts and isinstance(answer.get("structuredContent"), dict):
        parts.append(json.dumps(answer["structuredContent"], ensure_ascii=False))
    joined = "\n".join(parts).strip()
    return joined if len(joined) <= limit else joined[:limit] + "\n(cut here)"


# ------------------------------------------------------------------ the servers registered
def default_dir() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "mcp"


def servers_path() -> Path:
    return default_dir() / "servers.json"


def servers() -> dict[str, dict[str, Any]]:
    try:
        found = json.loads(servers_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return (
        {k: v for k, v in found.items() if isinstance(v, dict)} if isinstance(found, dict) else {}
    )


def _save(found: dict[str, dict[str, Any]]) -> None:
    target = servers_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_suffix(".tmp")
    staged.write_text(json.dumps(found, indent=1, ensure_ascii=False), encoding="utf-8")
    staged.replace(target)


def add_server(name: str, command: str, args: list[str], tools: list[dict[str, Any]]) -> None:
    found = servers()
    found[name] = {"command": command, "args": args, "added_at": time.time(),
                   "tools": [_tool_record(t) for t in tools]}  # fmt: skip
    _save(found)


def remove_server(name: str) -> bool:
    found = servers()
    if name not in found:
        return False
    del found[name]
    _save(found)
    return True


def _tool_record(tool: dict[str, Any]) -> dict[str, Any]:
    """What is kept of a listed tool: its name, its description (cut), its input schema."""
    schema = tool.get("inputSchema") if isinstance(tool.get("inputSchema"), dict) else {}
    return {"name": str(tool.get("name") or "")[:128],
            "description": " ".join(str(tool.get("description") or "").split())[:500],
            "inputSchema": schema,
            "annotations": tool.get("annotations") if isinstance(tool.get("annotations"), dict)
            else {}}  # fmt: skip
