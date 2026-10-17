"""A small MCP server for vesper's tests (stdio, one JSON message per line).

Tools: ``search`` (one required string, ``query``), ``add`` (two numbers), ``fail`` (answers an
error). Before answering ``tools/call`` it asks the client for a model's answer (sampling), which
vesper must refuse, and sends a notification, which vesper must skip. ``--crash`` exits at once.
"""

import json
import sys

if "--crash" in sys.argv:
    sys.stderr.write("fake server: cannot start\n")
    sys.exit(3)

TOOLS = [
    {
        "name": "search",
        "description": "Search the notes.",
        "inputSchema": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    },
    {
        "name": "add",
        "description": "Add two numbers.",
        "inputSchema": {
            "type": "object",
            "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
            "required": ["a", "b"],
        },
    },
    {
        "name": "fail",
        "description": "Always fails.",
        "inputSchema": {"type": "object", "properties": {"why": {"type": "string"}}},
    },
]


def send(message):
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


asked_sampling = False
for line in sys.stdin:
    if not line.strip():
        continue
    message = json.loads(line)
    method, id_ = message.get("method"), message.get("id")
    if method is None:  # the client's answer to our sampling request
        if message.get("id") == "s1":
            asked_sampling = "error" in message
        continue
    if id_ is None:
        continue
    if method == "initialize":
        send(
            {
                "jsonrpc": "2.0",
                "id": id_,
                "result": {
                    "protocolVersion": message["params"]["protocolVersion"],
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "fake", "version": "0"},
                },
            }
        )
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": id_, "result": {"tools": TOOLS}})
    elif method == "tools/call":
        send({"jsonrpc": "2.0", "id": "s1", "method": "sampling/createMessage", "params": {}})
        send({"jsonrpc": "2.0", "method": "notifications/message", "params": {"data": "hi"}})
        name, args = message["params"]["name"], message["params"].get("arguments") or {}
        if name == "search":
            text = f"found 2 notes for {args.get('query')!r}"
            send(
                {
                    "jsonrpc": "2.0",
                    "id": id_,
                    "result": {"content": [{"type": "text", "text": text}], "isError": False},
                }
            )
        elif name == "add":
            total = args.get("a", 0) + args.get("b", 0)
            send(
                {
                    "jsonrpc": "2.0",
                    "id": id_,
                    "result": {"content": [{"type": "text", "text": str(total)}], "isError": False},
                }
            )
        else:
            send(
                {
                    "jsonrpc": "2.0",
                    "id": id_,
                    "result": {
                        "content": [{"type": "text", "text": "it failed on purpose"}],
                        "isError": True,
                    },
                }
            )
    else:
        send({"jsonrpc": "2.0", "id": id_, "error": {"code": -32601, "message": "no"}})
