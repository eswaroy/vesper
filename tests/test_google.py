"""The shared Google sign-in and client (2026-10-09; documents/google-integration-decision.md).

Nothing here reaches Google: the token endpoint and the APIs are answered by an in-memory
transport, the vault is an in-memory one, and the only real socket is the sign-in listener's,
on 127.0.0.1, spoken to by the test itself."""

import base64
import hashlib
import json
import threading
import urllib.error
import urllib.request
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from fakes import InMemoryBackend
from vesper.capabilities.errors import CapabilityError, PreconditionError
from vesper.capabilities.tools import google, web

PUBLIC = "142.250.0.1"
CLIENT_ID = "123-test.apps.googleusercontent.com"
CLIENT_SECRET = "GOCSPX-" + "s" * 28
REFRESH = "1//" + "r" * 60
ACCESS = "ya29." + "a" * 60
CARD = "4111 1111 1111 1111"


def resolve(host, port):
    return [PUBLIC]


@pytest.fixture
def vault():
    from vesper.safety.secrets import SecretsVault

    store = SecretsVault(InMemoryBackend())
    store.set(google.CLIENT_ID, CLIENT_ID)
    store.set(google.CLIENT_SECRET, CLIENT_SECRET)
    return store


class Google:
    """Answers like Google's token endpoint and APIs, and keeps every request it was sent."""

    def __init__(self, token_answers=None, api_answers=None):
        self.token_answers = list(token_answers or [])
        self.api_answers = list(api_answers or [])
        self.requests: list[httpx.Request] = []

    def client(self):
        def answer(request):
            self.requests.append(request)
            queue = self.token_answers if request.url.host == "oauth2.googleapis.com" else (
                self.api_answers)  # fmt: skip
            status, body = queue.pop(0) if queue else (500, {})
            return httpx.Response(status, content=json.dumps(body).encode(),
                                  headers={"content-type": "application/json"})  # fmt: skip

        return httpx.Client(transport=httpx.MockTransport(answer), follow_redirects=False)


def form(request):
    return {k: v[0] for k, v in parse_qs(request.content.decode()).items()}


class FakeListener:
    redirect_uri = "http://127.0.0.1:50123"

    def __init__(self, code="the-code"):
        self.code, self.closed, self.state = code, False, None

    def wait(self, state, seconds):
        self.state = state
        return self.code

    def close(self):
        self.closed = True


# ------------------------------------------------------------------ the consent address
def test_pkce_is_s256_of_a_long_random_verifier():
    proof = google.pkce()
    assert 43 <= len(proof.verifier) <= 128
    digest = hashlib.sha256(proof.verifier.encode()).digest()
    assert proof.challenge == base64.urlsafe_b64encode(digest).decode().rstrip("=")
    assert google.pkce().verifier != proof.verifier


def test_the_consent_address_asks_for_exactly_three_scopes_and_holds_no_secret():
    address = google.consent_address(CLIENT_ID, "http://127.0.0.1:5000", "st", "ch")
    parts = urlsplit(address)
    query = {k: v[0] for k, v in parse_qs(parts.query).items()}
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == google.AUTH_URL
    assert query["scope"].split() == list(google.SCOPES)
    assert query["code_challenge_method"] == "S256" and query["state"] == "st"
    assert query["redirect_uri"] == "http://127.0.0.1:5000"
    assert query["access_type"] == "offline" and query["response_type"] == "code"
    assert CLIENT_SECRET not in address
    assert not any("modify" in s or s.endswith("mail.google.com/") for s in google.SCOPES)


# ------------------------------------------------------------------ the one-shot listener
def _visit(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as answer:  # noqa: S310 - our own 127.0.0.1 listener
            return answer.status, answer.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, ""


def test_the_listener_takes_one_answer_on_this_machine_only_and_logs_nothing(capfd):
    listener = google.Listener()
    try:
        assert listener._server.server_address[0] == "127.0.0.1"  # noqa: SLF001
        base = listener.redirect_uri
        statuses = []

        def browser():
            statuses.append(_visit(f"{base}/favicon.ico"))  # not the answer: a 404
            statuses.append(_visit(f"{base}/?state=s1&code=secret-code"))

        visiting = threading.Thread(target=browser)
        visiting.start()
        assert listener.wait("s1", 10) == "secret-code"
        visiting.join(10)  # the page was written before wait returned; let the browser read it
    finally:
        listener.close()
    assert statuses[0][0] == 404 and statuses[1][0] == 200
    assert "Signed in" in statuses[1][1] and "<script" not in statuses[1][1]
    assert "secret-code" not in capfd.readouterr().err  # the code is never logged


@pytest.mark.parametrize(("query", "said"), [
    ("state=wrong&code=c", "did not carry this sign-in's state"),
    ("state=s1&error=access_denied", "you declined"),
])  # fmt: skip
def test_a_wrong_state_or_a_refusal_stores_nothing(query, said):
    listener = google.Listener()
    try:
        threading.Thread(target=_visit, args=(f"{listener.redirect_uri}/?{query}",)).start()
        with pytest.raises(google.SignInFailed, match=said):
            listener.wait("s1", 10)
    finally:
        listener.close()


def test_no_answer_within_the_time_stores_nothing():
    listener = google.Listener()
    ticks = iter([0.0, 0.0, 400.0])
    try:
        with pytest.raises(google.SignInFailed, match="within 5 minutes"):
            listener.wait("s1", 300, clock=lambda: next(ticks))
    finally:
        listener.close()


# ------------------------------------------------------------------ signing in
def test_signing_in_keeps_only_the_refresh_token_and_what_was_granted(vault, tmp_path):
    service = Google(token_answers=[(200, {
        "access_token": ACCESS, "expires_in": 3599, "refresh_token": REFRESH,
        "scope": " ".join(google.SCOPES), "token_type": "Bearer"})])  # fmt: skip
    listener, opened, shown = FakeListener(), [], []
    grant = google.sign_in(
        vault, open_browser=opened.append, show=shown.append, client=service.client(),
        resolve=resolve, listener_factory=lambda: listener, grant_file=tmp_path / "g.json",
        clock=lambda: 1_000.0,
    )  # fmt: skip
    [address] = opened
    assert shown == [address] and listener.closed
    challenge = parse_qs(urlsplit(address).query)["code_challenge"][0]
    [request] = service.requests
    sent = form(request)
    assert str(request.url) == google.TOKEN_URL and request.method == "POST"
    assert sent["grant_type"] == "authorization_code" and sent["code"] == "the-code"
    assert sent["redirect_uri"] == listener.redirect_uri
    digest = hashlib.sha256(sent["code_verifier"].encode()).digest()
    assert base64.urlsafe_b64encode(digest).decode().rstrip("=") == challenge
    assert vault.require([google.REFRESH_TOKEN])[google.REFRESH_TOKEN].reveal() == REFRESH
    assert grant.scopes == google.SCOPES and grant.missing == ()
    kept = (tmp_path / "g.json").read_text()
    assert REFRESH not in kept and ACCESS not in kept  # what was granted, never a token


def test_a_scope_left_unticked_is_reported_missing(vault, tmp_path):
    service = Google(token_answers=[(200, {"refresh_token": REFRESH,
                                           "scope": google.SCOPES[0]})])  # fmt: skip
    grant = google.sign_in(vault, open_browser=lambda a: None, client=service.client(),
                           resolve=resolve, listener_factory=FakeListener,
                           grant_file=tmp_path / "g.json")  # fmt: skip
    assert grant.missing == google.SCOPES[1:]


@pytest.mark.parametrize(("answer", "said"), [
    ((200, {"access_token": ACCESS}), "no refresh token"),
    ((400, {"error": "invalid_grant", "error_description": "Bad Request"}), "invalid_grant"),
])  # fmt: skip
def test_a_failed_exchange_stores_nothing(vault, tmp_path, answer, said):
    service = Google(token_answers=[answer])
    with pytest.raises(google.SignInFailed, match=said):
        google.sign_in(vault, open_browser=lambda a: None, client=service.client(),
                       resolve=resolve, listener_factory=FakeListener,
                       grant_file=tmp_path / "g.json")  # fmt: skip
    assert not vault.has(google.REFRESH_TOKEN) and not (tmp_path / "g.json").exists()


def test_signing_in_without_the_client_says_which_commands_to_type(tmp_path):
    from vesper.safety.secrets import SecretsVault

    with pytest.raises(google.SignInFailed, match="vesper secrets set google_client_id"):
        google.sign_in(SecretsVault(InMemoryBackend()), open_browser=lambda a: None,
                       listener_factory=FakeListener)  # fmt: skip


# ------------------------------------------------------------------ access tokens and calls
def signed_in(vault):
    vault.set(google.REFRESH_TOKEN, REFRESH)
    return vault


def test_an_access_token_is_made_from_the_refresh_token_and_kept_in_memory(vault):
    now = [1_000.0]
    service = Google(
        token_answers=[
            (200, {"access_token": ACCESS, "expires_in": 3600}),
            (200, {"access_token": ACCESS + "b", "expires_in": 3600}),
        ]
    )
    session = google.Session(signed_in(vault), client=service.client(), resolve=resolve,
                             clock=lambda: now[0])  # fmt: skip
    assert session.token().reveal() == ACCESS
    assert session.token().reveal() == ACCESS and len(service.requests) == 1  # cached
    assert ACCESS not in repr(session.token())  # masked if it is ever printed
    sent = form(service.requests[0])
    assert sent["grant_type"] == "refresh_token" and sent["refresh_token"] == REFRESH
    now[0] += 3600 - google.EXPIRY_MARGIN_S  # within a minute of expiry: a new one
    assert session.token().reveal() == ACCESS + "b"


def test_an_ended_sign_in_says_to_run_auth_again(vault):
    service = Google(token_answers=[(400, {"error": "invalid_grant"})])
    session = google.Session(signed_in(vault), client=service.client(), resolve=resolve)
    with pytest.raises(google.NotSignedIn, match="vesper google auth"):
        session.token()


def test_not_signed_in_says_so_before_any_call(vault):
    service = Google()
    with pytest.raises(google.NotSignedIn, match="not signed in"):
        google.Session(vault, client=service.client(), resolve=resolve).call(
            "GET", "https://www.googleapis.com/calendar/v3/users/me/calendarList"
        )
    assert service.requests == []


def test_a_call_carries_the_token_as_a_header_and_never_in_the_address(vault):
    service = Google(token_answers=[(200, {"access_token": ACCESS, "expires_in": 3600})],
                     api_answers=[(200, {"id": "e1"})])  # fmt: skip
    session = google.Session(signed_in(vault), client=service.client(), resolve=resolve)
    url = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
    answer = session.call("POST", url, {"summary": "lunch with a@example.com"})
    assert answer == {"id": "e1"}  # an email is HIGH: allowed to the owner's own account
    api = service.requests[-1]
    assert api.headers["authorization"] == f"Bearer {ACCESS}" and ACCESS not in str(api.url)


def test_a_critical_value_is_never_sent_to_google(vault):
    service = Google(token_answers=[(200, {"access_token": ACCESS, "expires_in": 3600})])
    session = google.Session(signed_in(vault), client=service.client(), resolve=resolve)
    with pytest.raises(PreconditionError, match="not sent to www.googleapis.com"):
        session.call("POST", "https://www.googleapis.com/calendar/v3/calendars/primary/events",
                     {"summary": f"pay card {CARD}"})  # fmt: skip
    assert all(r.url.host != "www.googleapis.com" for r in service.requests)


def test_a_401_renews_the_token_once(vault):
    service = Google(token_answers=[(200, {"access_token": ACCESS, "expires_in": 3600}),
                                    (200, {"access_token": ACCESS + "b", "expires_in": 3600})],
                     api_answers=[(401, {}), (200, {"ok": True})])  # fmt: skip
    session = google.Session(signed_in(vault), client=service.client(), resolve=resolve)
    assert session.call("GET", "https://www.googleapis.com/calendar/v3/colors") == {"ok": True}
    assert service.requests[-1].headers["authorization"] == f"Bearer {ACCESS}b"


def test_a_google_error_keeps_its_code_and_drops_its_prose(vault):
    service = Google(token_answers=[(200, {"access_token": ACCESS, "expires_in": 3600})],
                     api_answers=[(404, {"error": {"code": 404, "status": "NOT_FOUND",
                                                   "message": "anything at all"}})])  # fmt: skip
    session = google.Session(signed_in(vault), client=service.client(), resolve=resolve)
    with pytest.raises(web.ServiceRefused) as refused:
        session.call("GET", "https://www.googleapis.com/calendar/v3/calendars/primary/events/x")
    assert refused.value.status == 404 and refused.value.code == "NOT_FOUND"
    assert "anything at all" not in str(refused.value)


def test_a_redirect_is_never_followed_with_the_token(vault):
    def answer(request):
        if request.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": ACCESS, "expires_in": 3600})
        return httpx.Response(302, headers={"location": "https://elsewhere.example.com/"})

    client = httpx.Client(transport=httpx.MockTransport(answer), follow_redirects=False)
    session = google.Session(signed_in(vault), client=client, resolve=resolve)
    with pytest.raises(web.CapabilityError, match="redirected"):
        session.call("GET", "https://www.googleapis.com/calendar/v3/colors")


def test_only_the_methods_an_api_needs_are_sent():
    with pytest.raises(ValueError, match="not a method"):
        web.request_json(None, "TRACE", "https://www.googleapis.com/x", resolve=resolve)


# ------------------------------------------------------------------ revoking and status
def test_revoking_sends_the_token_in_a_body_and_forgets_it_here(vault, tmp_path):
    grant = tmp_path / "g.json"
    grant.write_text("{}")
    service = Google(token_answers=[(200, {})])
    assert google.revoke(signed_in(vault), client=service.client(), resolve=resolve,
                         grant_file=grant)  # fmt: skip
    [request] = service.requests
    assert str(request.url) == google.REVOKE_URL and REFRESH not in str(request.url)
    assert form(request) == {"token": REFRESH}
    assert not vault.has(google.REFRESH_TOKEN) and not grant.exists()


def test_revoking_forgets_it_here_even_when_google_does_not_answer(vault, tmp_path):
    service = Google(token_answers=[(503, {})])
    assert not google.revoke(signed_in(vault), client=service.client(), resolve=resolve,
                             grant_file=tmp_path / "g.json")  # fmt: skip
    assert not vault.has(google.REFRESH_TOKEN)


def test_status_names_what_is_stored_and_never_a_value(vault, tmp_path):
    found = google.status(signed_in(vault), grant_file=tmp_path / "none.json")
    assert found["client_id"] and found["client_secret"] and found["signed_in"]
    assert found["missing"] == list(google.SCOPES)  # nothing granted on record
    assert found["recorded"] is False  # ...which the command and the page say as unknown
    assert all(value not in json.dumps(found) for value in (CLIENT_ID, CLIENT_SECRET, REFRESH))


# ------------------------------------------------------------------ the command
def test_auth_never_runs_without_a_terminal(monkeypatch, capsys, vault):
    from vesper.cli import google as google_cli
    from vesper.cli.main import main

    monkeypatch.setattr(google_cli, "_interactive", lambda: False)
    monkeypatch.setattr(google_cli, "_vault", lambda: vault)
    monkeypatch.setattr(google, "sign_in", lambda *a, **k: pytest.fail("sign_in was reached"))
    assert main(["google", "auth"]) == google_cli.EXIT_REFUSED
    assert "only when you type it at a terminal" in capsys.readouterr().out


def test_vesper_google_status_prints_names_never_values(monkeypatch, capsys, vault):
    from vesper.cli import google as google_cli
    from vesper.cli.main import main

    monkeypatch.setattr(google_cli, "_vault", lambda: signed_in(vault))
    assert main(["google", "status"]) == 0
    out = capsys.readouterr().out
    assert "google_client_id" in out and "signed in            yes" in out
    assert all(value not in out for value in (CLIENT_ID, CLIENT_SECRET, REFRESH))
    # No grant record in this home: unknown, never "not granted" (found live, 2026-10-10).
    assert "not recorded in this vesper home" in out and "not granted" not in out
    google._write_grant(google.Grant(google.SCOPES[:1], 1_760_000_000.0))  # noqa: SLF001
    assert main(["google", "status"]) == 0
    out = capsys.readouterr().out
    assert "not recorded" not in out and out.count("not granted") == 2


def test_the_redactor_masks_googles_token_shapes_wherever_they_turn_up():
    from vesper.safety.redaction import Redactor

    text = f"secret {CLIENT_SECRET} access {ACCESS} refresh {REFRESH}"
    masked = Redactor().redact(text)
    assert all(value not in masked for value in (CLIENT_SECRET, ACCESS, REFRESH))


# ------------------------------------------------------------ optional permissions (feature 9)
def test_an_optional_permission_is_asked_for_only_when_named(vault, tmp_path):
    plain = google.consent_address(CLIENT_ID, "http://127.0.0.1:5000", "st", "ch")
    assert not any(scope in plain for scope in google.OPTIONAL_SCOPES.values())
    asked = google.SCOPES + (google.OPTIONAL_SCOPES["tasks"],)
    service = Google(token_answers=[(200, {"refresh_token": REFRESH, "scope": " ".join(asked)})])
    opened = []
    grant = google.sign_in(vault, open_browser=opened.append, client=service.client(),
                           resolve=resolve, listener_factory=FakeListener,
                           grant_file=tmp_path / "g.json", extras=("tasks",))  # fmt: skip
    [address] = opened
    assert parse_qs(urlsplit(address).query)["scope"][0].split() == list(asked)
    assert grant.extras == ("tasks",) and grant.missing == ()
    assert google.read_grant(tmp_path / "g.json").extras == ("tasks",)
    google.require("tasks", tmp_path / "g.json")  # granted: nothing raised
    with pytest.raises(google.NotGranted, match="vesper google auth --with drive"):
        google.require("drive", tmp_path / "g.json")


def test_an_unknown_permission_stores_nothing(vault, tmp_path):
    with pytest.raises(google.SignInFailed, match="no such permission"):
        google.sign_in(vault, open_browser=lambda a: None, listener_factory=FakeListener,
                       grant_file=tmp_path / "g.json", extras=("photos",))  # fmt: skip
    assert not vault.has(google.REFRESH_TOKEN)


def test_with_no_record_of_the_grant_google_answers_for_itself(tmp_path):
    google.require("drive", tmp_path / "none.json")  # unknown here: never refused on a guess


@pytest.mark.parametrize(("reason", "said"), [
    ("ACCESS_TOKEN_SCOPE_INSUFFICIENT", "vesper google auth --with tasks"),
    ("SERVICE_DISABLED", "Google Tasks API is not switched on"),
])  # fmt: skip
def test_googles_refusal_says_what_to_do(vault, reason, said):
    from vesper.capabilities.tools.web import ServiceRefused

    answer = {"error": {"code": 403, "status": "PERMISSION_DENIED", "message": "long prose",
                        "details": [{"reason": reason}]}}  # fmt: skip
    service = Google(token_answers=[(200, {"access_token": ACCESS, "expires_in": 3600})],
                     api_answers=[(403, answer)])  # fmt: skip
    vault.set(google.REFRESH_TOKEN, REFRESH)
    with (
        google.Session(vault, client=service.client(), resolve=resolve) as session,
        pytest.raises(ServiceRefused) as raised,
    ):
        session.call("GET", "https://tasks.googleapis.com/tasks/v1/users/@me/lists")
    assert raised.value.reason == reason and "prose" not in str(raised.value)
    turned = google.refused(raised.value, "tasks")
    assert isinstance(turned, google.NotGranted) and said in str(turned)


def test_a_download_carries_the_token_as_a_header_follows_no_redirect_and_is_capped(vault):
    from vesper.capabilities.tools import web

    seen = []

    def answer(request):
        seen.append(request)
        if request.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": ACCESS, "expires_in": 3600})
        if request.url.path.endswith("/big"):
            return httpx.Response(200, content=b"x" * 5000)
        if request.url.path.endswith("/moved"):
            return httpx.Response(302, headers={"location": "https://elsewhere.example/f"})
        return httpx.Response(200, content=b"# notes\n")

    vault.set(google.REFRESH_TOKEN, REFRESH)
    client = httpx.Client(transport=httpx.MockTransport(answer), follow_redirects=False)
    with google.Session(vault, client=client, resolve=resolve) as session:
        assert session.download("https://www.googleapis.com/drive/v3/files/f", max_bytes=100) == (
            b"# notes\n")  # fmt: skip
        with pytest.raises(web.TooLarge):
            session.download("https://www.googleapis.com/drive/v3/files/big", max_bytes=100)
        with pytest.raises(CapabilityError, match="redirected"):
            session.download("https://www.googleapis.com/drive/v3/files/moved", max_bytes=100)
    api = [r for r in seen if r.url.host == "www.googleapis.com"]
    assert all(r.headers["authorization"] == f"Bearer {ACCESS}" for r in api)
    assert all(ACCESS not in str(r.url) for r in seen)
    assert not any(r.url.host == "elsewhere.example" for r in seen)
