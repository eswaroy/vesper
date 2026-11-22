"""A stand-in for signal-cli's ``jsonRpc`` mode (tests/test_signal_channel.py): every ``*.json``
file that appears in the inbox folder is sent as a ``receive`` notice; every call read on stdin
is appended to the sent file and answered. An ``OLD`` file in the inbox makes it refuse
``notifySelf``, as signal-cli before 0.13.5 does. Never a network, never a real account."""

import json
import pathlib
import sys
import threading
import time

ACCOUNT = "+15550000001"
inbox, sent = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
sys.stdout.reconfigure(encoding="utf-8")
sys.stdin.reconfigure(encoding="utf-8")
lock = threading.Lock()


def say(message):
    with lock:
        sys.stdout.write(json.dumps(message) + "\n")
        sys.stdout.flush()


def feed():
    seen = set()
    while True:
        for path in sorted(inbox.glob("*.json")):
            if path.name not in seen:
                seen.add(path.name)
                envelope = json.loads(path.read_text(encoding="utf-8"))
                say(
                    {
                        "jsonrpc": "2.0",
                        "method": "receive",
                        "params": {"envelope": envelope, "account": ACCOUNT},
                    }
                )
        time.sleep(0.02)


threading.Thread(target=feed, daemon=True).start()
for line in sys.stdin:
    call = json.loads(line)
    with sent.open("a", encoding="utf-8") as kept:
        kept.write(json.dumps(call) + "\n")
    if "notifySelf" in call.get("params", {}) and (inbox / "OLD").exists():
        say(
            {
                "jsonrpc": "2.0",
                "id": call["id"],
                "error": {"code": -32602, "message": 'Unrecognized field "notifySelf"'},
            }
        )
        continue
    say({"jsonrpc": "2.0", "id": call["id"], "result": {"timestamp": 1}})
