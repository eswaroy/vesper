"""The page from the owner's phone, over their own tailnet (2026-10-18, feature 12 of
documents/engineer-features.md; api/remote.py, cli/remote.py, safety/confirm.PHONE).

What these hold: vesper still listens on 127.0.0.1 only; a call addressed to the tailnet name is
let in only while the owner has switched remote access on, only as tailscale serve passes it on
(HTTPS, the owner's own login, never Funnel) and only with a token a pairing code gave; the
phone never confirms what always asks, never reaches the laptop's microphone, launch codes or
pairing, and never turns triggers back on; switching off, unpairing or turning on again voids
every phone. No Tailscale, browser, network or file of the owner's is touched.
"""

import http.client
import json
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from vesper.api import access, remote
from vesper.api.access import Keys
from vesper.api.events import EventHub
from vesper.api.server import App, PageServer
from vesper.safety import confirm

HOST = "laptop.tail1234.ts.net"
LOGIN = "owner@example.com"
STATIC = Path(__file__).parents[1] / "src" / "vesper" / "api" / "static"


class Clock:
    def __init__(self, now=1_000.0):
        self.now = now

    def __call__(self):
        return self.now


def tailnet(**extra):
    """What tailscale serve passes on for the owner's own phone (Host kept, identity added)."""
    base = {"host": HOST, "x-forwarded-proto": "https", "x-forwarded-host": HOST,
            "x-forwarded-for": "100.101.102.103", "tailscale-user-login": LOGIN,
            "tailscale-user-name": "Owner", "origin": f"https://{HOST}",
            "sec-fetch-site": "same-origin"}  # fmt: skip
    for key, value in extra.items():
        name = key.replace("_", "-")
        if value is None:
            base.pop(name, None)
        else:
            base[name] = value
    return base


@pytest.fixture
def switched_on():
    return remote.turn_on(HOST, LOGIN, now=500.0)


# ------------------------------------------------------------------ the switch
@pytest.mark.parametrize("host", [HOST, "Laptop.Tail1234.TS.NET.", "pc-1.tailabc.ts.net"])
def test_a_tailnet_name_and_a_login_are_kept_as_given(host):
    kept, login = remote.checked(host, " you@github ")
    assert kept == host.lower().rstrip(".") and login == "you@github"


@pytest.mark.parametrize("host", ["example.com", "laptop.ts.net.evil.com", "127.0.0.1",
                                  "100.64.0.1", "", "ts.net", "-bad.tail1.ts.net"])  # fmt: skip
def test_anything_but_a_tailnet_name_is_refused(host):
    with pytest.raises(remote.SettingsError):
        remote.checked(host, LOGIN)


@pytest.mark.parametrize("login", ["", "owner", "two words@example.com", "a@b@c"])
def test_a_login_must_be_one_tailscale_shows(login):
    with pytest.raises(remote.SettingsError):
        remote.checked(HOST, login)


def test_it_is_off_until_switched_on_and_off_again_at_once():
    assert remote.current() is None and remote.described()["on"] is False
    settings = remote.turn_on(HOST, LOGIN, now=10.0)
    assert remote.current() == settings and settings.origin == f"https://{HOST}"
    remote.turn_off(now=20.0)
    assert remote.current() is None
    state = remote.described()
    assert state["on"] is False and state["host"] == HOST and state["since"] == 20.0


def test_a_file_this_code_did_not_write_is_never_trusted():
    folder = remote.default_dir()
    folder.mkdir(parents=True)
    forged = {"enabled": True, "host": "evil.com", "login": LOGIN}
    (folder / "settings.json").write_text(json.dumps(forged), encoding="utf-8")
    assert remote.current() is None
    (folder / "settings.json").write_text("not json", encoding="utf-8")
    assert remote.current() is None


# ------------------------------------------------------------------ who may come in
def test_the_owners_phone_through_tailscale_serve_is_let_in(switched_on):
    pairing = remote.Pairing()
    assert remote.addressed(tailnet(), switched_on) and remote.addressed(
        tailnet(host=f"{HOST}:443"), switched_on)  # fmt: skip
    assert remote.refusal("/", tailnet(), pairing, switched_on) is None  # the page's own files
    assert remote.refusal(remote.PAIR_PATH, tailnet(), pairing, switched_on) is None
    assert remote.refusal("/api/state", tailnet(), pairing, switched_on)[0] == 401
    login_case = tailnet(tailscale_user_login=LOGIN.upper())
    assert remote.refusal("/", login_case, pairing, switched_on) is None


@pytest.mark.parametrize(
    ("headers", "why"),
    [(tailnet(tailscale_funnel_request="?1", tailscale_user_login=None), "public internet"),
     (tailnet(x_forwarded_proto="http"), "HTTPS"), (tailnet(x_forwarded_proto=None), "HTTPS"),
     (tailnet(tailscale_user_login=None), "owner's own devices"),
     (tailnet(tailscale_user_login="someone@example.com"), "owner's own devices"),
     (tailnet(origin="https://evil.example"), "another site"),
     (tailnet(origin=f"http://{HOST}"), "another site"),
     (tailnet(sec_fetch_site="cross-site"), "another site"),
     (tailnet(host="other.tail1234.ts.net"), "not the one")],
)  # fmt: skip
def test_anything_else_is_refused_with_its_reason(switched_on, headers, why):
    status, words = remote.refusal("/", headers, remote.Pairing(), switched_on)
    assert status == 403 and why in words


def link(**extra):
    """What a phone's browser sends when the owner taps a link to the page in another app or
    site: a top-level navigation, marked cross-site, with no Origin (found live, 2026-10-19)."""
    given = {"origin": None, "sec_fetch_site": "cross-site", "sec_fetch_mode": "navigate",
             "sec_fetch_dest": "document"}  # fmt: skip
    return tailnet(**(given | extra))


@pytest.mark.parametrize("site", ["cross-site", "same-site"])
def test_the_page_opens_from_a_link_on_the_phone(switched_on, site):
    assert remote.refusal("/", link() | {"sec-fetch-site": site}, remote.Pairing(),
                          switched_on) is None  # fmt: skip


@pytest.mark.parametrize(
    ("path", "headers"),
    [("/api/state", link()),  # only the page itself, never a call
     ("/api/remote/pair", link()),
     ("/", link(sec_fetch_dest="iframe")),  # framed by another site
     ("/", link(sec_fetch_mode="no-cors")),  # loaded as a resource, not opened
     ("/", link(sec_fetch_mode=None)),
     ("/", link(origin="https://evil.example")),  # a form posted from another site
     ("/", link(tailscale_user_login="someone@example.com"))],
)  # fmt: skip
def test_a_link_opens_only_the_page_itself(switched_on, path, headers):
    assert remote.refusal(path, headers, remote.Pairing(), switched_on)[0] in (401, 403)


@pytest.mark.parametrize("path", ["/api/launch", "/api/voice/start", "/api/voice/audio",
                                  "/api/voice/wake", "/api/remote/code", "/api/remote/status",
                                  "/api/remote/forget"])  # fmt: skip
def test_the_laptops_own_calls_are_never_the_phones(switched_on, path):
    pairing = remote.Pairing()
    code, _ = pairing.new_code()
    token = pairing.pair(code, switched_on.since)
    status, words = remote.refusal(path, tailnet(**{"x-vesper-token": token}), pairing,
                                   switched_on)  # fmt: skip
    assert status == 403 and "laptop" in words


def test_the_laptops_token_is_not_a_phones(switched_on):
    keys = Keys()
    headers = tailnet(**{"x-vesper-token": keys.token})
    assert remote.refusal("/api/state", headers, remote.Pairing(), switched_on)[0] == 401


# ------------------------------------------------------------------ pairing
def test_a_code_pairs_one_phone_once(switched_on):
    pairing = remote.Pairing(clock=Clock(1_000.0))
    code, seconds = pairing.new_code()
    assert seconds == remote.CODE_S and len(code) == 9 and code[4] == "-"
    assert set(code.replace("-", "")) <= set(remote.CODE_ALPHABET)
    token = pairing.pair(code.lower().replace("-", " "), switched_on.since)  # as typed on a phone
    assert token and pairing.valid(token, switched_on.since)
    assert pairing.pair(code, switched_on.since) is None  # it works once
    assert pairing.phones == 1


def test_a_code_lapses_after_two_minutes(switched_on):
    clock = Clock(1_000.0)
    pairing = remote.Pairing(clock=clock)
    code, _ = pairing.new_code()
    clock.now += remote.CODE_S + 1
    assert pairing.pair(code, switched_on.since) is None


def test_wrong_tries_void_the_code_and_a_new_code_voids_the_last(switched_on):
    pairing = remote.Pairing()
    code, _ = pairing.new_code()
    for _ in range(remote.TRIES):
        assert pairing.pair("AAAA-AAAA" if code != "AAAA-AAAA" else "BBBB-BBBB",
                            switched_on.since) is None  # fmt: skip
    assert pairing.pair(code, switched_on.since) is None  # five wrong tries: void
    first, _ = pairing.new_code()
    second, _ = pairing.new_code()
    assert pairing.pair(first, switched_on.since) is None or first == second
    assert pairing.pair(second, switched_on.since) is not None


def test_a_phone_lapses_when_idle_unpaired_or_switched_on_again(switched_on):
    clock = Clock(1_000.0)
    pairing = remote.Pairing(clock=clock)
    tokens = []
    for _ in range(3):
        code, _ = pairing.new_code()
        tokens.append(pairing.pair(code, switched_on.since))
    idle, unpaired, older = tokens
    clock.now += remote.IDLE_S - 10
    assert pairing.valid(unpaired, switched_on.since) and pairing.valid(older, switched_on.since)
    clock.now += 20  # idle for longer than IDLE_S: never used since pairing
    assert not pairing.valid(idle, switched_on.since)
    assert pairing.valid(older, switched_on.since)  # used 20 s ago, so still alive
    assert pairing.valid(older, switched_on.since + 10_000) is False  # switched on again since
    assert pairing.forget() >= 0 and not pairing.valid(unpaired, switched_on.since)


# ------------------------------------------------------------------ the gate on the phone
def test_the_phone_is_asked_but_never_confirms_what_always_asks():
    phone = confirm.surface_for("ui_remote")
    assert phone is confirm.PHONE and phone.can_ask and not phone.may_confirm_always
    asked = []

    def ask(decision):
        asked.append(decision)
        return True

    always = SimpleNamespace(required=True, always=True)
    assert confirm.settle(always, pre_approved=False, ask=ask, entry_point="ui_remote") == (
        False, confirm.NOT_FROM_THE_PHONE)  # fmt: skip
    assert asked == []  # declined without asking
    sometimes = SimpleNamespace(required=True, always=False)
    assert confirm.settle(sometimes, pre_approved=False, ask=ask, entry_point="ui_remote") == (
        True, confirm.APPROVED)  # fmt: skip
    spoken = confirm.settle(always, pre_approved=False, ask=ask, entry_point="voice")
    assert spoken == (False, confirm.NOT_BY_VOICE)  # unchanged for speech


# ------------------------------------------------------------------ the server, on a real socket
class Inline:
    def __init__(self, session):
        self.session = session

    def submit_call(self, function, *, sink=None):
        function(self.session)

    def call(self, function, *, sink=None, timeout=None):
        return function(self.session)


@pytest.fixture
def served():
    hub, keys = EventHub(), Keys()
    ran = []

    def run(session, text, **options):
        ran.append((text, options.get("entry_point")))
        return SimpleNamespace(trace_id="0123456789abcdef", status="answered",
                               reply=f"heard {text}", route=SimpleNamespace(reason="a rule"),
                               resolution=None)  # fmt: skip

    session = SimpleNamespace(vault=None, writer=SimpleNamespace(submit=lambda record: None))
    app = App(hub=hub, keys=keys, runner=Inline(session), cwd=Path.cwd(), run=run)
    server = PageServer(app).start()
    try:
        yield app, server, ran
    finally:
        server.stop()


def _call(server, method, path, body=None, *, headers=None, token=None):
    conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
    sent = dict(headers or {"Host": f"127.0.0.1:{server.port}"})
    if token:
        sent[access.TOKEN_HEADER] = token
    payload = None
    if body is not None:
        payload = json.dumps(body).encode()
        sent["Content-Type"] = "application/json"
    conn.request(method, path, body=payload, headers=sent)
    reply = conn.getresponse()
    data = reply.read()
    conn.close()
    return reply.status, json.loads(data) if data.startswith(b"{") else data


def _phone(**extra):
    return {key.title(): value for key, value in tailnet(**extra).items() if value is not None}


def test_remote_access_off_refuses_the_tailnet_name(served):
    app, server, _ = served
    status, body = _call(server, "GET", "/", headers=_phone())
    assert status == 403 and "127.0.0.1" in body["error"]


def test_a_link_tapped_on_the_phone_opens_the_page_and_nothing_else(served):
    app, server, _ = served
    remote.turn_on(HOST, LOGIN)
    tapped = {key.title(): value for key, value in link().items() if value is not None}
    status, page = _call(server, "GET", "/", headers=tapped)
    assert status == 200 and b"<html" in page.lower()
    assert _call(server, "GET", "/api/state", headers=tapped)[0] == 403


def test_a_phone_pairs_on_the_laptops_code_and_then_asks(served):
    app, server, ran = served
    remote.turn_on(HOST, LOGIN)
    assert _call(server, "GET", "/", headers=_phone())[0] == 200  # the page itself
    assert _call(server, "GET", "/api/state", headers=_phone())[0] == 401
    assert _call(server, "POST", remote.PAIR_PATH, {"code": "WRONG-CODE"},
                 headers=_phone())[0] == 403  # fmt: skip
    laptop = app.keys.token
    status, shown = _call(server, "POST", "/api/remote/code", {}, token=laptop)
    assert status == 200 and shown["host"] == HOST and shown["seconds"] == 120
    assert shown["address"] == f"https://{HOST}/"  # from the server: the page names no address
    status, paired = _call(server, "POST", remote.PAIR_PATH, {"code": shown["code"]},
                           headers=_phone())  # fmt: skip
    phone = paired["token"]
    assert status == 200 and phone != laptop
    status, state = _call(server, "GET", "/api/state", headers=_phone(), token=phone)
    assert status == 200 and state["remote"] is True
    assert _call(server, "GET", "/api/state", token=laptop)[1]["remote"] is False
    assert _call(server, "POST", "/api/request", {"text": "what is a heap"}, headers=_phone(),
                 token=phone)[0] == 202  # fmt: skip
    assert ran == [("what is a heap", "ui_remote")]
    status, info = _call(server, "GET", "/api/remote/status", token=laptop)
    assert status == 200 and info["on"] and info["phones"] == 1


def test_the_phones_menu_never_lists_the_laptops_pairing_but_reads_the_rest(served):
    """The menu (2026-10-19): the same lines over the tailnet, less the laptop's own Phone row;
    Settings is read-only from either."""
    app, server, _ = served
    remote.turn_on(HOST, LOGIN)
    code, _ = app.pairing.new_code()
    phone = _call(server, "POST", remote.PAIR_PATH, {"code": code}, headers=_phone())[1]["token"]
    laptop = app.keys.token
    status, menu = _call(server, "GET", "/api/menu", headers=_phone(), token=phone)
    assert status == 200 and "phone" not in menu["lines"] and "triggers" in menu["lines"]
    status, menu = _call(server, "GET", "/api/menu", token=laptop)
    assert status == 200 and menu["lines"]["phone"]["text"] == "on · 1 phone paired"
    status, settings = _call(server, "GET", "/api/settings", headers=_phone(), token=phone)
    assert status == 200 and settings["settings"]
    remote_row = next(r for r in settings["settings"] if r["name"] == "Your phone (remote access)")
    assert remote_row["on"] is True and remote_row["command"] == "vesper remote off"
    assert _call(server, "POST", "/api/settings", {}, headers=_phone(), token=phone)[0] == 404


def test_the_phone_is_refused_what_is_the_laptops(served):
    app, server, _ = served
    remote.turn_on(HOST, LOGIN)
    code, _ = app.pairing.new_code()
    phone = app.pairing.pair(code, remote.current().since)
    for path in ("/api/voice/start", "/api/launch", "/api/remote/code", "/api/remote/forget"):
        assert _call(server, "POST", path, {}, headers=_phone(), token=phone)[0] == 403, path
    status, body = _call(server, "POST", "/api/triggers/pause", {"paused": False},
                         headers=_phone(), token=phone)  # fmt: skip
    assert status == 403 and "laptop" in body["error"]
    assert _call(server, "POST", remote.PAIR_PATH, {"code": "X"}, token=app.keys.token)[0] == 400


def test_the_phone_may_say_no_but_never_go_ahead_to_what_always_asks(served):
    app, server, _ = served
    remote.turn_on(HOST, LOGIN)
    code, _ = app.pairing.new_code()
    phone = app.pairing.pair(code, remote.current().since)
    hub = app.hub
    waiting = {"event": {"type": "question", "id": "q1", "always": True},
               "answered": threading.Event(), "value": None}  # fmt: skip
    hub._open["q1"] = waiting  # noqa: SLF001 - a laptop request's question, as the hub keeps it
    status, body = _call(server, "POST", "/api/answer", {"id": "q1", "value": True},
                         headers=_phone(), token=phone)  # fmt: skip
    assert status == 403 and "laptop" in body["error"]
    assert _call(server, "POST", "/api/answer", {"id": "q1", "value": False}, headers=_phone(),
                 token=phone)[0] == 200  # fmt: skip
    assert waiting["value"] is False


def test_switching_off_or_on_again_voids_every_phone(served):
    app, server, _ = served
    remote.turn_on(HOST, LOGIN, now=100.0)
    code, _ = app.pairing.new_code()
    phone = app.pairing.pair(code, remote.current().since)
    assert _call(server, "GET", "/api/state", headers=_phone(), token=phone)[0] == 200
    remote.turn_off()
    assert _call(server, "GET", "/api/state", headers=_phone(), token=phone)[0] == 403
    remote.turn_on(HOST, LOGIN)  # on again: a fresh start, every phone pairs again
    assert _call(server, "GET", "/api/state", headers=_phone(), token=phone)[0] == 401


def _stream(server, headers, token):
    conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
    conn.request("GET", "/api/events", headers={**headers, access.TOKEN_HEADER: token})
    reply = conn.getresponse()
    assert reply.status == 200
    assert json.loads(reply.fp.readline())["type"] == "hello"
    return conn, reply


@pytest.mark.parametrize("cut", ["switched off", "unpaired"])
def test_an_open_stream_ends_when_its_phone_is_no_longer_paired(served, cut):
    """Checked at every event and ping: an already open page is cut off too, not only the next
    call (the laptop's own stream is untouched)."""
    app, server, _ = served
    remote.turn_on(HOST, LOGIN)
    code, _ = app.pairing.new_code()
    token = app.pairing.pair(code, remote.current().since)
    phone_conn, phone = _stream(server, _phone(), token)
    laptop_conn, laptop = _stream(server, {"Host": f"127.0.0.1:{server.port}"}, app.keys.token)
    app.hub.publish({"type": "notice", "title": "one"})
    assert json.loads(phone.fp.readline())["title"] == "one"
    assert json.loads(laptop.fp.readline())["title"] == "one"
    if cut == "switched off":
        remote.turn_off()
    else:
        app.pairing.forget()
    app.hub.publish({"type": "notice", "title": "two"})
    assert phone.fp.readline() == b""  # ended before saying it
    assert json.loads(laptop.fp.readline())["title"] == "two"
    phone_conn.close()
    laptop_conn.close()


def test_an_open_stream_is_not_the_phones_own_use():
    """`alive` reads a token without keeping it alive: eight idle hours end even an open page."""
    clock = Clock(1_000.0)
    pairing = remote.Pairing(clock=clock)
    code, _ = pairing.new_code()
    token = pairing.pair(code, 0.0)
    clock.now += remote.IDLE_S - 1
    assert pairing.alive(token, 0.0)
    clock.now += 2
    assert not pairing.alive(token, 0.0) and not pairing.valid(token, 0.0)


def test_the_socket_is_still_127_0_0_1_only(served):
    app, server, _ = served
    remote.turn_on(HOST, LOGIN)
    assert server._server.server_address[0] == "127.0.0.1"  # noqa: SLF001


# ------------------------------------------------------------------ the command
def test_switching_on_is_typed_at_a_terminal_and_asks_first(monkeypatch, capsys):
    from vesper.cli.main import main

    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    assert main(["remote", "on", "--host", HOST, "--login", LOGIN]) == 1
    assert remote.current() is None
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "n")
    assert main(["remote", "on", "--host", HOST, "--login", LOGIN]) == 0
    assert remote.current() is None
    monkeypatch.setattr("builtins.input", lambda prompt: "y")
    assert main(["remote", "on", "--host", HOST, "--login", LOGIN]) == 0
    assert remote.current().host == HOST
    out = capsys.readouterr().out
    assert "tailscale serve --bg --https=443 http://127.0.0.1:47613" in out
    assert main(["remote"]) == 0 and f"on for {HOST}" in capsys.readouterr().out
    assert main(["remote", "off"]) == 0 and remote.current() is None


def test_without_flags_the_name_and_login_come_from_tailscale_or_nothing_is_kept(
    monkeypatch, capsys, tmp_path
):
    from vesper.cli import remote as remote_cli
    from vesper.core import binaries

    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "y")
    assert remote_cli.tailscale_self() is None  # not installed here (conftest)
    from vesper.cli.main import main

    assert main(["remote", "on"]) == 1 and remote.current() is None
    program = tmp_path / "tailscale.exe"
    program.write_bytes(b"stand-in")
    monkeypatch.setitem(binaries.KNOWN_BINARIES, "tailscale", lambda: program)
    status = {"Self": {"DNSName": f"{HOST}.", "UserID": 7},
              "User": {"7": {"LoginName": LOGIN}}}  # fmt: skip
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(argv)
        return SimpleNamespace(stdout=json.dumps(status).encode(), returncode=0)

    monkeypatch.setattr(remote_cli.subprocess, "run", fake_run)
    assert remote_cli.tailscale_self() == (HOST, LOGIN)
    assert main(["remote", "on"]) == 0 and remote.current().login == LOGIN
    assert calls[-1] == [str(program), "status", "--json"]  # read-only, fixed arguments


# ------------------------------------------------------------------ the page
def test_the_page_pairs_a_phone_and_keeps_the_laptops_parts_on_the_laptop():
    app_js = (STATIC / "app.js").read_text(encoding="utf-8")
    views_js = (STATIC / "views.js").read_text(encoding="utf-8")
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    assert 'call("/api/remote/pair", { code: $("pair-code").value })' in app_js
    assert "if (!state.remote) wireVoice();" in app_js
    assert "state.remote && q.always" in app_js and "Leave it for the laptop" in app_js
    assert 'phone: { title: "Phone", open: showPhone, laptopOnly: true }' in views_js
    assert "if (view.laptopOnly && onPhone()) continue;" in views_js
    assert 'id="pair"' in page and 'id="pair-code"' in page


# ------------------------------------------------------------------ push-to-talk (2026-10-19)
# Decision 13: the phone's microphone, push-to-talk only, off until the owner types `vesper
# remote voice on`; its own calls (/api/talk/), never the laptop's /api/voice/; one microphone at
# a time. The press is heard in api/talk.py (tests/test_ui_voice.py runs it on a real session).
def test_the_phones_microphone_is_off_until_typed_and_off_again_with_remote_access():
    assert remote.voice_on() is False
    with pytest.raises(remote.SettingsError):
        remote.turn_voice(True)  # remote access is off: nothing to allow yet
    remote.turn_on(HOST, LOGIN, now=10.0)
    assert remote.voice_on() is False  # remote access on: still no microphone until typed
    remote.turn_voice(True)
    assert remote.voice_on() and remote.described()["voice"] is True
    remote.turn_off(now=20.0)
    assert remote.voice_on() is False and remote.described()["voice"] is False
    remote.turn_on(HOST, LOGIN, now=30.0)
    assert remote.voice_on() is False  # on again: a phone never regains a microphone silently
    remote.turn_voice(True)
    remote.turn_voice(False)
    assert remote.voice_on() is False


def test_the_phones_microphone_is_allowed_at_a_terminal_and_asked_first(monkeypatch, capsys):
    from vesper.cli.main import main

    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "y")
    assert main(["remote", "voice", "on"]) == 1 and not remote.voice_on()  # remote access is off
    remote.turn_on(HOST, LOGIN)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    assert main(["remote", "voice", "on"]) == 1 and not remote.voice_on()  # not at a terminal
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "n")
    assert main(["remote", "voice", "on"]) == 0 and not remote.voice_on()
    monkeypatch.setattr("builtins.input", lambda prompt: "y")
    assert main(["remote", "voice", "on"]) == 0 and remote.voice_on()
    out = capsys.readouterr().out
    assert "never kept" in out and "never runs from speech" in out
    assert main(["remote", "voice"]) == 0 and "is on" in capsys.readouterr().out
    assert main(["remote"]) == 0 and "Push-to-talk from the phone is on" in capsys.readouterr().out
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    assert main(["remote", "voice", "off"]) == 0 and not remote.voice_on()  # off: no terminal


@pytest.fixture
def phone_paired(served):
    app, server, ran = served
    remote.turn_on(HOST, LOGIN)
    code, _ = app.pairing.new_code()
    token = app.pairing.pair(code, remote.current().since)
    app.info = {"voice": True}  # describe() found the pinned speech files (none in a test home)
    return app, server, ran, token


def _raw(server, path, data, *, token, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
    sent = {**(headers or {"Host": f"127.0.0.1:{server.port}"}), access.TOKEN_HEADER: token,
            "Content-Type": "application/octet-stream"}  # fmt: skip
    conn.request("POST", path, body=data, headers=sent)
    reply = conn.getresponse()
    body = json.loads(reply.read())
    conn.close()
    return reply.status, body


def test_only_the_paired_phone_presses_and_only_once_the_owner_allowed_it(phone_paired):
    app, server, _, phone = phone_paired
    laptop = app.keys.token
    status, body = _call(server, "POST", "/api/talk/start", {}, headers=_phone(), token=phone)
    assert status == 403 and "vesper remote voice on" in body["error"]
    assert _call(server, "GET", "/api/state", headers=_phone(), token=phone)[1]["talk"] is False
    remote.turn_voice(True)
    assert _call(server, "GET", "/api/state", headers=_phone(), token=phone)[1]["talk"] is True
    assert _call(server, "GET", "/api/state", token=laptop)[1]["talk"] is False
    for path in ("/api/talk/start", "/api/talk/stop"):
        status, body = _call(server, "POST", path, {}, token=laptop)
        assert status == 403 and "phone" in body["error"], path
    silence = bytes(1600)
    assert _raw(server, "/api/talk/audio", silence, token=laptop)[0] == 403
    status, body = _call(server, "POST", "/api/talk/start", {}, headers=_phone(), token=phone)
    assert status == 202 and body == {"state": "listening", "max_s": 30.0}
    assert _raw(server, "/api/talk/audio", silence, token=phone, headers=_phone())[0] == 200
    status, body = _call(server, "POST", "/api/talk/stop", {"cancel": True}, headers=_phone(),
                         token=phone)  # fmt: skip
    assert status == 200 and body["state"] == "off" and app.talk.state == "off"
    # The laptop's microphone calls stay the laptop's, whatever the switch says.
    for path in ("/api/voice/start", "/api/voice/audio", "/api/voice/control"):
        assert _call(server, "POST", path, {}, headers=_phone(), token=phone)[0] == 403, path
    # The phone's own spoken tasks: control is its call (none yet), and the laptop may use it too.
    assert _call(server, "POST", "/api/talk/control", {"action": "cancel"}, headers=_phone(),
                 token=phone)[0] == 400  # fmt: skip
    assert _call(server, "POST", "/api/talk/control", {"action": "cancel"}, token=laptop)[0] == 400


def test_the_menu_and_settings_say_whether_the_phone_may_talk(phone_paired):
    app, server, _, phone = phone_paired
    laptop = app.keys.token

    def row():
        rows = _call(server, "GET", "/api/settings", token=laptop)[1]["settings"]
        return next(r for r in rows if r["name"] == "Push-to-talk from your phone")

    assert row()["on"] is False and row()["command"] == "vesper remote voice on"
    remote.turn_voice(True)
    assert row()["on"] is True and row()["command"] == "vesper remote voice off"
    line = _call(server, "GET", "/api/menu", token=laptop)[1]["lines"]["phone"]["text"]
    assert line == "on · 1 phone paired · push-to-talk on"
    remote.turn_off()
    assert row()["state"] == "off: remote access is off" and row()["command"] == "vesper remote on"
    assert _call(server, "POST", "/api/settings", {}, token=laptop)[0] == 404  # never a button


def test_one_microphone_at_a_time(phone_paired, monkeypatch):
    from vesper.api import voice

    # Readiness imports optional packages and validates model files; this test exercises the
    # microphone interlock and its release, independently of the machine's speech setup.
    monkeypatch.setattr(voice, "ready", lambda **options: "no speech models in this fixture")
    app, server, _, phone = phone_paired
    remote.turn_voice(True)
    laptop = app.keys.token
    app.voice.state = "listening"  # the laptop's microphone is live
    status, body = _call(server, "POST", "/api/talk/start", {}, headers=_phone(), token=phone)
    assert status == 409 and "laptop's microphone is on" in body["error"]
    app.voice.state = "off"
    assert _call(server, "POST", "/api/talk/start", {}, headers=_phone(), token=phone)[0] == 202
    for path, body in (("/api/voice/start", {}), ("/api/voice/wake", {"on": True})):
        status, reply = _call(server, "POST", path, body, token=laptop)
        assert status == 409 and "phone's microphone is on" in reply["error"], path
    assert _call(server, "POST", "/api/voice/wake", {"on": False}, token=laptop)[0] == 200
    _call(server, "POST", "/api/talk/stop", {"cancel": True}, headers=_phone(), token=phone)
    status, reply = _call(server, "POST", "/api/voice/start", {}, token=laptop)
    assert "phone's microphone" not in reply.get("error", "")  # refused now only if not set up


def test_a_press_is_heard_on_the_laptop_and_run_as_the_phones_spoken_request(phone_paired):
    import time

    import numpy as np

    from test_ui_voice import FakeTranscriber
    from vesper.api.talk import PhoneTalk
    from vesper.api.voice import PageVoice

    app, server, ran, phone = phone_paired
    remote.turn_voice(True)
    transcriber = FakeTranscriber(("what is a heap", 0.93))
    app.voice = PageVoice(app, transcriber_factory=lambda: transcriber)
    app.talk = PhoneTalk(app, watch=False)
    events = app.hub.subscribe()
    status, _ = _call(server, "POST", "/api/talk/start", {}, headers=_phone(), token=phone)
    assert status == 202
    speech = (np.sin(np.arange(16_000) * 2 * np.pi * 220 / 16_000) * 6000).astype("<i2").tobytes()
    for start in range(0, len(speech), 5120):  # 160 ms posts, as the phone's page sends
        assert _raw(server, "/api/talk/audio", speech[start : start + 5120], token=phone,
                    headers=_phone())[0] == 200  # fmt: skip
    status, body = _call(server, "POST", "/api/talk/stop", {}, headers=_phone(), token=phone)
    assert status == 202 and body["state"] == "hearing"
    deadline = time.monotonic() + 10
    while not ran and time.monotonic() < deadline:
        time.sleep(0.02)
    assert ran == [("what is a heap", "ui_remote_voice")]
    seen = []
    while not any(e["type"] == "result" for e in seen):
        seen.append(events.get(timeout=10))
    heard = next(e for e in seen if e["type"] == "heard")
    assert heard == {"type": "heard", "text": "what is a heap", "from": "phone", "confidence": 0.93}
    assert next(e for e in seen if e["type"] == "request")["entry"] == "ui_remote_voice"
    assert [e["state"] for e in seen if e["type"] == "talk"][:2] == ["listening", "hearing"]
    app.talk.close()
