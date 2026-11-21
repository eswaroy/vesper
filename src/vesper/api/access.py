"""Who may use the page: this machine, the page vesper opened, nobody else (2026-10-04).

Three locks, each checked on every call (documents/ui-frontend-decision.md, decision 5):

1. **The socket** is bound to 127.0.0.1 (``server.py``): nothing on the network can connect.
2. **The address**: the ``Host`` header must be exactly ``127.0.0.1:<port>``, and an ``Origin``
   (or ``Sec-Fetch-Site``), when the browser sends one, the page's own. A page elsewhere that
   points a name at 127.0.0.1 (DNS rebinding) arrives with its own name in ``Host``: refused.
3. **The token**: ``vesper ui`` makes a per-run token and one-time launch codes. The address it
   opens carries a code in its fragment (never sent to any server, never in a ``Referer``); the
   page trades it once for the token, keeps the token in the tab's own storage and sends it as
   a header on every call. **No cookie**: cookies on 127.0.0.1 are shared by every port, so
   another local server the browser visited would be sent it. A custom header is also one a
   page on another site cannot send without a preflight, which this server never answers.

The page's own files (HTML, script, style) need no token: they hold nothing secret, and a page
on another site cannot read them anyway. Nothing here is logged; the token and the codes live
only in this process's memory and die with it.
"""

import hmac
import secrets
import threading
from collections.abc import Mapping

HOST = "127.0.0.1"
TOKEN_HEADER = "x-vesper-token"  # noqa: S105 - a header's name, not a secret; lower-cased
LAUNCH_PATH = "/api/launch"
SAME_SITE = frozenset({"same-origin", "none"})  # "none": typed into the address bar
# The one page another origin may load: the side panel's, in a frame of vesper's own extension
# (its CSP names that extension alone as a parent; server.PANEL_HEADERS). It holds no secret: its
# token comes only from a one-time launch code the extension got from vesper over the bridge.
PANEL_PATH = "/panel"


def _same(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


class Keys:
    """The run's token and its launch codes. Thread-safe; never written anywhere."""

    def __init__(self) -> None:
        self.token = secrets.token_urlsafe(32)
        self._codes: list[str] = []
        self._lock = threading.Lock()

    def new_code(self) -> str:
        """A launch code for one more page (each works once)."""
        code = secrets.token_urlsafe(32)
        with self._lock:
            self._codes.append(code)
        return code

    def redeem(self, code: str) -> str | None:
        """The token, for a launch code not used before; None for anything else."""
        if not code:
            return None
        with self._lock:
            for known in self._codes:
                if _same(known, code):
                    self._codes.remove(known)
                    return self.token
        return None

    def valid(self, sent: str) -> bool:
        return bool(sent) and _same(sent, self.token)


def refusal(path: str, headers: Mapping[str, str], keys: Keys, port: int) -> tuple[int, str] | None:
    """Why a call is refused, as (status, words); None when it may go ahead. ``headers`` are
    lower-cased names. Pure, so the tests drive it without a socket."""
    if headers.get("host", "") != f"{HOST}:{port}":
        return 403, "this page is served to 127.0.0.1 only"
    origin = headers.get("origin")
    if origin is not None and origin != f"http://{HOST}:{port}":
        return 403, "a request from another site is refused"
    site = headers.get("sec-fetch-site")
    framed_panel = (path == PANEL_PATH and origin is None and site == "cross-site"
                    and headers.get("sec-fetch-dest") == "iframe")  # fmt: skip
    if site is not None and site not in SAME_SITE and not framed_panel:
        return 403, "a request from another site is refused"
    if not path.startswith("/api/") or path == LAUNCH_PATH:
        return None
    if not keys.valid(headers.get(TOKEN_HEADER, "")):
        return 401, "open the page from the address `vesper ui` opened or printed"
    return None
