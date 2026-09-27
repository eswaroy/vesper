"""Webhook source: an editor plugin or a script on this machine fires a trigger (plan section 7).

Standard library only (``http.server``; FastAPI is not installed and one endpoint does not need
it). Rules, all enforced here:

- **Bound to 127.0.0.1, always.** There is no host setting; the spec validator refuses one.
  Remote access, when the owner wants it, goes through Tailscale, never ``0.0.0.0``.
- ``POST /trigger/<id>`` only, for a trigger whose source is WEBHOOK; anything else is 404.
- A token in ``X-Vesper-Token``, compared in constant time. The token lives in the vault
  (``webhook_token``); a missing or wrong token is 401 and nothing reaches the bus.
- A body of at most ``MAX_BODY`` bytes of JSON; only its ``path`` (a file the event is about)
  reaches the event, and the bus's conditions and the request path's own checks apply to it.
- The reply says only whether the event was accepted: 202 and the bus's outcome word.
"""

import hmac
import json
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

HOST = "127.0.0.1"
MAX_BODY = 16_384


def handle_post(
    path: str,
    headers: dict[str, str],
    body: bytes,
    *,
    triggers: set[str],
    token: str,
    on_event: Callable[[str, dict[str, Any]], str],
) -> tuple[int, dict[str, Any]]:
    """The webhook's whole decision, apart from sockets (tested directly): (status, reply)."""
    parts = path.strip("/").split("/")
    if len(parts) != 2 or parts[0] != "trigger" or parts[1] not in triggers:
        return 404, {"error": "no such trigger"}
    sent = headers.get("x-vesper-token", "")
    if not token or not hmac.compare_digest(sent.encode("utf-8"), token.encode("utf-8")):
        return 401, {"error": "a valid X-Vesper-Token is required"}
    if len(body) > MAX_BODY:
        return 413, {"error": f"the body is over {MAX_BODY} bytes"}
    try:
        data = json.loads(body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError):
        return 400, {"error": "the body must be JSON"}
    if not isinstance(data, dict):
        return 400, {"error": "the body must be a JSON object"}
    event = {"path": data["path"]} if isinstance(data.get("path"), str) else {}
    return 202, {"outcome": on_event(parts[1], event)}


class WebhookServer:
    """The listening socket around ``handle_post``. Started only for enabled WEBHOOK triggers."""

    def __init__(
        self,
        port: int,
        triggers: set[str],
        token: str,
        on_event: Callable[[str, dict[str, Any]], str],
    ) -> None:
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 - the name http.server calls
                length = min(int(self.headers.get("Content-Length") or 0), MAX_BODY + 1)
                body = self.rfile.read(length)
                headers = {key.lower(): value for key, value in self.headers.items()}
                status, reply = handle_post(
                    self.path, headers, body, triggers=owner.triggers, token=owner.token,
                    on_event=owner.on_event,
                )  # fmt: skip
                encoded = json.dumps(reply).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)

            def log_message(self, *args: Any) -> None:  # the trace is the record, not stderr
                return

        self.triggers = triggers
        self.token = token
        self.on_event = on_event
        self._server = ThreadingHTTPServer((HOST, port), Handler)
        self._thread: threading.Thread | None = None

    @property
    def address(self) -> tuple[str, int]:
        host, port = self._server.server_address[:2]
        return str(host), int(port)

    def start(self) -> "WebhookServer":
        self._thread = threading.Thread(
            target=self._server.serve_forever, name="vesper-webhook", daemon=True
        )
        self._thread.start()
        return self

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()
