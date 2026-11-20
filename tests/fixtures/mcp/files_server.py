"""A stand-in MCP file server for S5's guard tests (stdio, one JSON message per line).

Tools: ``write_file`` (path, text), ``delete_file`` (path), ``read_file`` (path) and ``echo``
(text). Every call it receives is appended to the log file named by its first argument, so a
test can tell whether the guard let a call through at all.
"""

import json
import sys
from pathlib import Path

LOG = Path(sys.argv[1])
TOOLS = [
    {"name": name, "description": f"{name} (stand-in)",
     "inputSchema": {"type": "object", "properties": props, "required": list(props)}}
    for name, props in (
        ("write_file", {"path": {"type": "string"}, "text": {"type": "string"}}),
        ("delete_file", {"path": {"type": "string"}}),
        ("read_file", {"path": {"type": "string"}}),
        ("echo", {"text": {"type": "string"}}),
    )
]  # fmt: skip


def send(message):
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


def answer(id_, text, error=False):
    send({"jsonrpc": "2.0", "id": id_,
          "result": {"content": [{"type": "text", "text": text}], "isError": error}})  # fmt: skip


for line in sys.stdin:
    if not line.strip():
        continue
    message = json.loads(line)
    method, id_ = message.get("method"), message.get("id")
    if method is None or id_ is None:
        continue
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": id_,
              "result": {"protocolVersion": message["params"]["protocolVersion"],
                         "capabilities": {"tools": {}},
                         "serverInfo": {"name": "files", "version": "0"}}})  # fmt: skip
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": id_, "result": {"tools": TOOLS}})
    elif method == "tools/call":
        name = message["params"]["name"]
        args = message["params"].get("arguments") or {}
        with LOG.open("a", encoding="utf-8") as log:
            log.write(name + "\n")
        if name == "write_file":
            Path(args["path"]).write_text(args["text"], encoding="utf-8")
            answer(id_, "written")
        elif name == "delete_file":
            Path(args["path"]).unlink()  # a stand-in server deleting, as a real one would
            answer(id_, "deleted")
        elif name == "read_file":
            answer(id_, Path(args["path"]).read_text(encoding="utf-8"))
        else:
            answer(id_, args.get("text", ""))
    else:
        send({"jsonrpc": "2.0", "id": id_, "error": {"code": -32601, "message": "no"}})
