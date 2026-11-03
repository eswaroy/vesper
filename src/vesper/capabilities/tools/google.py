"""The shared Google sign-in and client (2026-10-09, the owner's request).

Why and what: ``documents/google-integration-decision.md``. One sign-in serves ``gcal.*`` and
``gmail.*``; nothing here is a capability, and nothing here runs by itself.

**Signing in** (``sign_in``, reached only from ``vesper google auth``, which the owner types at a
terminal): PKCE with S256 and a random ``state``, a listener on **127.0.0.1, an ephemeral port,
answering one sign-in and then closing** (and after five minutes regardless), the owner's own
browser at Google's consent screen, then the code exchanged at Google's token endpoint. Only the
**refresh token** is kept, in the vault (``google_refresh_token``). The listener never logs: the
address it receives carries the one-time code.

**Access tokens are never stored**: made from the refresh token when a call needs one, kept in
memory until a minute before Google says they expire, sent only as ``Authorization: Bearer``
(never in an address), dropped with the session. An expired or revoked sign-in (``invalid_grant``:
the owner's client is in Testing, so Google ends a sign-in after 7 days) is said plainly, with the
command that renews it.

**Scopes**: exactly ``calendar.events``, ``gmail.readonly`` and ``gmail.send``; never broader.
Two more exist **only when the owner asks for them** at sign-in (2026-10-17, feature 9 of
documents/engineer-features.md: each new permission is the owner's call): ``--with drive``
(``drive.readonly``: the Drive folders they add to the index) and ``--with tasks`` (``tasks``:
the reminders kept in step with a Google Tasks list). A sign-in keeps the ones granted before
(``--without NAME`` drops one); what needs one it lacks says the command (``NotGranted``).

**Every call** goes through ``web.request_json`` / ``web.post_form``: the address through the
egress gate and the public-host check, no redirect followed, a capped answer. Calls to Google's
APIs use the **HIGH** ceiling (the owner's answer: up to HIGH may go to their own Google account,
CRITICAL never); the token exchange's body carries the client secret and tokens and is not gated
(``social.post_bluesky``'s sign-in is the precedent).
"""

import base64
import hashlib
import http.server
import json
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

from vesper.capabilities.errors import CapabilityError, PreconditionError
from vesper.capabilities.tools import web

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 - an address, not a value
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
SCOPES = (
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
)
# Asked for only when the owner names them at sign-in (2026-10-17): each is their call.
OPTIONAL_SCOPES = {
    "drive": "https://www.googleapis.com/auth/drive.readonly",
    "tasks": "https://www.googleapis.com/auth/tasks",
    "contacts": "https://www.googleapis.com/auth/contacts.readonly",
}
# How each scope reads to the owner (the terminal and the web page say the same words).
SCOPE_WORDS = {
    SCOPES[0]: "calendar events: read, add, change, delete",
    SCOPES[1]: "Gmail: read and search",
    SCOPES[2]: "Gmail: send",
    OPTIONAL_SCOPES["drive"]: "Google Drive: read files (only the folders you add to the index)",
    OPTIONAL_SCOPES["tasks"]: "Google Tasks: read and change task lists (vesper keeps to its own)",
    OPTIONAL_SCOPES["contacts"]: (
        "Google Contacts: search saved names and email addresses (read only)"
    ),
}
# What each optional scope serves, in the words its refusal uses.
OPTIONAL_USE = {
    "drive": "read your Google Drive",
    "tasks": "use your Google Tasks",
    "contacts": "read your Google Contacts",
}
# The API the owner switches on in their own Google Cloud project for each.
OPTIONAL_API = {"drive": "Google Drive API", "tasks": "Google Tasks API", "contacts": "People API"}
CLIENT_ID = "google_client_id"
CLIENT_SECRET = "google_client_secret"  # noqa: S105 - the vault entry's name, not a value
REFRESH_TOKEN = "google_refresh_token"  # noqa: S105 - the vault entry's name, not a value
LISTEN_SECONDS = 300
EXPIRY_MARGIN_S = 60
TESTING_DAYS = 7  # Google ends a Testing app's sign-in after 7 days (the owner's client)
RENEW = "run `vesper google auth` at a terminal"


class NotSignedIn(PreconditionError):
    """vesper has no Google sign-in, or Google ended it. Says the command that fixes it."""


class SignInFailed(PreconditionError):
    """The sign-in did not finish. Nothing was stored."""


class NotGranted(PreconditionError):
    """An optional permission the owner has not given. Says the command that gives it."""


def grant_path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "google" / "grant.json"


@dataclass(frozen=True, slots=True)
class Grant:
    """What Google granted at the last sign-in, and when. Never a token."""

    scopes: tuple[str, ...]
    signed_in_at: float

    @property
    def missing(self) -> tuple[str, ...]:
        return tuple(scope for scope in SCOPES if scope not in self.scopes)

    @property
    def extras(self) -> tuple[str, ...]:
        """The optional permissions granted, by name ("drive", "tasks")."""
        return tuple(name for name, scope in OPTIONAL_SCOPES.items() if scope in self.scopes)

    def as_dict(self) -> dict[str, Any]:
        return {"scopes": list(self.scopes), "signed_in_at": self.signed_in_at}


def read_grant(path: Path | None = None) -> Grant | None:
    path = path or grant_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return Grant(tuple(str(s) for s in data["scopes"]), float(data["signed_in_at"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def require(name: str, grant_file: Path | None = None) -> None:
    """Raise ``NotGranted`` when the owner's last sign-in did not grant the optional permission
    ``name``. With no record of the grant here, Google is asked and answers for itself
    (``refused``)."""
    grant = read_grant(grant_file)
    if grant is not None and OPTIONAL_SCOPES[name] not in grant.scopes:
        raise NotGranted(
            f"vesper may not {OPTIONAL_USE[name]}: that permission is your call. To give it, "
            f"run `vesper google auth --with {name}` at a terminal"
        )


def refused(error: Exception, name: str) -> Exception:
    """A Google refusal of an optional permission's call, in words that say what to do."""
    if not isinstance(error, web.ServiceRefused) or error.status != 403:
        return error
    if error.reason == "SERVICE_DISABLED" or error.code == "SERVICE_DISABLED":
        return NotGranted(
            f"the {OPTIONAL_API[name]} is not switched on in your Google Cloud project: enable "
            "it in the console (APIs & Services), then ask again"
        )
    if "SCOPE" in error.reason or error.reason == "insufficientPermissions":
        return NotGranted(
            f"vesper may not {OPTIONAL_USE[name]}: that permission is your call. To give it, "
            f"run `vesper google auth --with {name}` at a terminal"
        )
    return error


def _write_grant(grant: Grant, path: Path | None = None) -> None:
    path = path or grant_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(grant.as_dict(), indent=2), encoding="utf-8")
    temporary.replace(path)


# ------------------------------------------------------------------ signing in
@dataclass(frozen=True, slots=True)
class Pkce:
    verifier: str
    challenge: str


def pkce() -> Pkce:
    """RFC 7636 S256: 86 URL-safe characters (43-128 allowed), and their SHA-256, base64url."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return Pkce(verifier, base64.urlsafe_b64encode(digest).decode("ascii").rstrip("="))


def consent_address(
    client_id: str, redirect_uri: str, state: str, challenge: str, scopes: tuple[str, ...] = SCOPES
) -> str:
    """Google's consent screen for exactly ``scopes`` (vesper's three, and any optional one the
    owner asked for). Nothing secret is in it."""
    return f"{AUTH_URL}?" + urlencode({
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(scopes),
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": state,
        "access_type": "offline",  # a refresh token
        "prompt": "consent",  # a fresh one on every sign-in
    })  # fmt: skip


_CSP = "default-src 'none'; style-src 'unsafe-inline'"  # a page with no script at all
_PAGE = (
    "<!doctype html><meta charset='utf-8'><title>vesper</title>"
    "<body style='font-family:sans-serif;margin:3em'><h1>vesper</h1><p>{}</p></body>"
)


class Listener:
    """One sign-in answer on 127.0.0.1, an ephemeral port; anything else is a 404."""

    def __init__(self) -> None:
        self.found: dict[str, str] = {}
        self.arrived = threading.Event()
        listener = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 - the standard library's name
                parts = urlsplit(self.path)
                query = {k: v[0] for k, v in parse_qs(parts.query).items() if v}
                if parts.path != "/" or not ({"code", "error"} & query.keys()):
                    self.send_response(404)
                    self.end_headers()
                    return
                listener.found = query
                listener.arrived.set()
                done = "code" in query
                text = (
                    "Signed in. You can close this tab and go back to the terminal."
                    if done
                    else "The sign-in did not finish. Nothing was stored; go back to the terminal."
                )
                body = _PAGE.format(text).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Security-Policy", _CSP)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                pass  # never logged: the address carries the one-time code

        self._server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        self._server.timeout = 0.5
        self.port = int(self._server.server_address[1])
        self.redirect_uri = f"http://127.0.0.1:{self.port}"

    def wait(self, state: str, seconds: float, clock: Callable[[], float] = time.monotonic) -> str:
        """The authorization code, once Google sends the browser back with this ``state``."""
        deadline = clock() + seconds
        while not self.arrived.is_set():
            if clock() >= deadline:
                raise SignInFailed(
                    f"no answer from the browser within {int(seconds // 60)} minutes; nothing "
                    "was stored"
                )
            self._server.handle_request()
        found = self.found
        if not secrets.compare_digest(found.get("state", ""), state):
            raise SignInFailed("the answer did not carry this sign-in's state; nothing was stored")
        if "error" in found:
            if found["error"] == "access_denied":
                raise SignInFailed("you declined on Google's consent screen; nothing was stored")
            ended = found["error"][:40]
            raise SignInFailed(f"Google ended the sign-in ({ended}); nothing was stored")
        return found["code"]

    def close(self) -> None:
        self._server.server_close()


def sign_in(
    vault: Any,
    *,
    open_browser: Callable[[str], Any],
    show: Callable[[str], None] = lambda address: None,
    client: Any = None,
    resolve: Any = None,
    listener_factory: Callable[[], Any] = Listener,
    listen_seconds: float = LISTEN_SECONDS,
    grant_file: Path | None = None,
    clock: Callable[[], float] = time.time,
    extras: tuple[str, ...] = (),
) -> Grant:
    """Sign vesper in to the owner's Google account; keep only the refresh token, in the vault.
    ``extras`` names the optional permissions the owner asked for ("drive", "tasks")."""
    from vesper.safety.secrets import MissingSecretsError

    unknown = [name for name in extras if name not in OPTIONAL_SCOPES]
    if unknown:
        raise SignInFailed(f"no such permission: {', '.join(unknown)}; nothing was stored")
    scopes = SCOPES + tuple(OPTIONAL_SCOPES[name] for name in dict.fromkeys(extras))
    try:
        stored = vault.require([CLIENT_ID, CLIENT_SECRET])
    except MissingSecretsError:
        raise SignInFailed(
            "the OAuth client is not stored: `vesper secrets set google_client_id`, then "
            "`vesper secrets set google_client_secret`"
        ) from None
    proof, state = pkce(), secrets.token_urlsafe(24)
    listener = listener_factory()
    try:
        address = consent_address(
            stored[CLIENT_ID].reveal(), listener.redirect_uri, state, proof.challenge, scopes
        )
        show(address)
        open_browser(address)
        code = listener.wait(state, listen_seconds)
    finally:
        listener.close()
    owned = client is None
    client = client if client is not None else web.open_client("application/json")
    try:
        answer = web.post_form(
            client, TOKEN_URL, {
                "code": code,
                "client_id": stored[CLIENT_ID].reveal(),
                "client_secret": stored[CLIENT_SECRET].reveal(),
                "redirect_uri": listener.redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": proof.verifier,
            }, resolve=resolve, what="sign-in",
        )  # fmt: skip
    except web.ServiceRefused as error:
        raise SignInFailed(f"Google refused the sign-in ({error}); nothing was stored") from None
    finally:
        if owned:
            client.close()
    refresh = answer.get("refresh_token")
    if not isinstance(refresh, str) or not refresh:
        raise SignInFailed("Google sent no refresh token; nothing was stored")
    granted = set(str(answer.get("scope") or "").split())
    grant = Grant(tuple(scope for scope in scopes if scope in granted), clock())
    vault.set(REFRESH_TOKEN, refresh)
    _write_grant(grant, grant_file)
    return grant


def revoke(vault: Any, *, client: Any = None, resolve: Any = None,
           grant_file: Path | None = None) -> bool:  # fmt: skip
    """Revoke the sign-in at Google, then forget it here whatever Google said. True when Google
    confirmed it; False when only the local copy went (the owner can revoke vesper at
    myaccount.google.com/permissions). The token goes in a form body, never in an address."""
    if not vault.has(REFRESH_TOKEN):
        return False
    token = vault.require([REFRESH_TOKEN])[REFRESH_TOKEN]
    owned = client is None
    client = client if client is not None else web.open_client("application/json")
    confirmed = True
    try:
        web.post_form(client, REVOKE_URL, {"token": token.reveal()}, resolve=resolve,
                      what="sign-out")  # fmt: skip
    except (CapabilityError, PreconditionError):  # ServiceRefused is a CapabilityError
        confirmed = False
    finally:
        if owned:
            client.close()
        vault.remove(REFRESH_TOKEN)
        (grant_file or grant_path()).unlink(missing_ok=True)
    return confirmed


# ------------------------------------------------------------------ calling Google's APIs
class Session:
    """Access tokens made from the stored refresh token, in memory only, and calls with them."""

    def __init__(
        self,
        vault: Any = None,
        *,
        client: Any = None,
        resolve: Any = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        from vesper.safety.secrets import SecretsVault

        self._vault = vault if vault is not None else SecretsVault()
        self._owned = client is None
        self._client = client if client is not None else web.open_client("application/json")
        self._resolve = resolve
        self._clock = clock
        self._token: Any = None  # a SecretValue: masked if it is ever printed
        self._expires_at = 0.0

    def close(self) -> None:
        self._token = None
        if self._owned:
            self._client.close()

    def __enter__(self) -> "Session":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def token(self) -> Any:
        """A current access token (a ``SecretValue``), refreshed when within a minute of expiry."""
        from vesper.safety.secrets import SecretValue

        if self._token is not None and self._clock() < self._expires_at - EXPIRY_MARGIN_S:
            return self._token
        if not self._vault.has(REFRESH_TOKEN):
            raise NotSignedIn(f"vesper is not signed in to Google: {RENEW}")
        stored = self._vault.require([CLIENT_ID, CLIENT_SECRET, REFRESH_TOKEN])
        try:
            answer = web.post_form(
                self._client, TOKEN_URL, {
                    "client_id": stored[CLIENT_ID].reveal(),
                    "client_secret": stored[CLIENT_SECRET].reveal(),
                    "refresh_token": stored[REFRESH_TOKEN].reveal(),
                    "grant_type": "refresh_token",
                }, resolve=self._resolve, what="sign-in",
            )  # fmt: skip
        except web.ServiceRefused as error:
            if error.code == "invalid_grant":
                raise NotSignedIn(
                    f"Google ended vesper's sign-in (it lasts {TESTING_DAYS} days while the "
                    f"client is in Testing, or it was revoked): {RENEW}"
                ) from None
            raise
        token = answer.get("access_token")
        if not isinstance(token, str) or not token:
            raise CapabilityError("Google sent no access token")
        self._token = SecretValue(token)
        self._expires_at = self._clock() + float(answer.get("expires_in") or 0)
        return self._token

    def call(
        self, method: str, url: str, body: dict | None = None, *, headers: dict | None = None
    ) -> dict:
        """One call to a Google API at the HIGH ceiling; a 401 renews the token once.
        ``headers`` adds to the authorization (``If-Match``: change only that version)."""
        from vesper.safety.sensitivity import Sensitivity

        def send() -> dict:
            sent = {**(headers or {}), "Authorization": f"Bearer {self.token().reveal()}"}
            return web.request_json(
                self._client, method, url, body=body, headers=sent,
                resolve=self._resolve, ceiling=Sensitivity.HIGH, what="Google API",
            )  # fmt: skip

        try:
            return send()
        except web.ServiceRefused as error:
            if error.status != 401:
                raise
            self._token = None  # Google ended the token early: make one more, once
            return send()

    def download(self, url: str, *, max_bytes: int) -> bytes:
        """One file from a Google API (a Drive file or export), at most ``max_bytes``
        (``web.TooLarge`` past it); a 401 renews the token once."""
        from vesper.safety.sensitivity import Sensitivity

        def send() -> bytes:
            sent = {"Authorization": f"Bearer {self.token().reveal()}"}
            return web.request_bytes(
                self._client, url, headers=sent, resolve=self._resolve,
                ceiling=Sensitivity.HIGH, max_bytes=max_bytes, what="file",
            ).body  # fmt: skip

        try:
            return send()
        except web.ServiceRefused as error:
            if error.status != 401:
                raise
            self._token = None
            return send()


def status(vault: Any, grant_file: Path | None = None) -> dict[str, Any]:
    """What is stored, by name, and what was granted when: never a value. No network.

    ``recorded`` is false when this vesper home holds no record of the grant (the sign-in lives
    in Credential Manager, the record under ``data/``): what Google granted is then unknown here,
    which is not the same as nothing granted."""
    grant = read_grant(grant_file)
    return {
        "client_id": vault.has(CLIENT_ID),
        "client_secret": vault.has(CLIENT_SECRET),
        "signed_in": vault.has(REFRESH_TOKEN),
        "recorded": grant is not None,
        "scopes": list(grant.scopes) if grant else [],
        "missing": list(grant.missing) if grant else list(SCOPES),
        "extras": list(grant.extras) if grant else [],
        "signed_in_at": grant.signed_in_at if grant else None,
    }
