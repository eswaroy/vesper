"""The prompt box's model picker (refinement 4.2, 2026-10-08): the list comes from
``core/model_registry.selectable``, a pick reaches ``run_request(model=)`` for ``ui`` and
``ui_voice`` only, "automatic" is no pick at all, and the page hardcodes no model.

No network, no model, no real vault or store: a scratch home, an in-memory vault, a recording
``run``. The pick's own rules (no fallback, the egress gate, offline) are local-models' and are
held by ``tests/test_model_choice.py``; here, that the page's choice arrives intact and traced.
"""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from vesper.api.access import Keys
from vesper.api.events import EventHub
from vesper.api.server import AUTOMATIC, STATIC, App, picked_model
from vesper.core.provider_config import PROVIDERS


@pytest.fixture(autouse=True)
def scratch_home(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("VESPER_HOME", str(home))  # no local model's files: said, not guessed
    return home


class Inline:
    def __init__(self, session):
        self.session = session

    def submit_call(self, function, *, sink=None):
        function(self.session)

    def call(self, function, *, sink=None, timeout=600.0):
        return function(self.session)


def _app(vault=None):
    seen: list[dict] = []

    def run(session, text, **options):
        seen.append({"text": text, **options})
        return SimpleNamespace(trace_id="0123456789abcdef", status="answered", reply="ok",
                               route=SimpleNamespace(reason="a rule"), resolution=None)  # fmt: skip

    app = App(hub=EventHub(), keys=Keys(), runner=Inline(SimpleNamespace(vault=vault)),
              cwd=Path.cwd(), static={}, run=run)  # fmt: skip
    return app, seen


def test_automatic_is_no_pick_and_only_a_known_model_is_one():
    for value in (None, "", AUTOMATIC):
        assert picked_model(value) == (None, None)
    for name in PROVIDERS:
        assert picked_model(name) == (name, None)
    for wrong in ("gpt-5", "GEMINI", 3, ["groq"], True):
        model, why = picked_model(wrong)
        assert model is None and "not a model vesper knows" in why


def test_a_typed_request_carries_the_pick_to_run_request():
    app, seen = _app()
    page = app.hub.subscribe()
    assert app.submit({"text": "what is a monad", "model": "groq"})[0] == 202
    assert seen[-1]["model"] == "groq" and seen[-1]["entry_point"] == "ui"
    said = page.get(timeout=2)
    assert said["type"] == "request" and said["options"] == {"model": "groq"}  # shown on the turn
    app.submit({"text": "what is a monad", "model": AUTOMATIC})
    assert seen[-1]["model"] is None  # vesper's own order, exactly as before the picker
    app.submit({"text": "what is a monad"})  # an older page, or the corner pill
    assert seen[-1]["model"] is None


def test_an_unknown_pick_is_refused_before_anything_runs():
    app, seen = _app()
    status, body = app.submit({"text": "what is a monad", "model": "gpt-5"})
    assert status == 400 and "not a model vesper knows" in body["error"]
    assert seen == []


def test_what_is_said_into_the_page_follows_the_picker():
    app, seen = _app()
    assert app.pick_for_voice({"model": "local"}) == (200, {"model": "local"})
    app.run_heard("what is a monad")
    assert seen[-1]["model"] == "local" and seen[-1]["entry_point"] == "ui_voice"
    assert app.pick_for_voice({"model": "nope"})[0] == 400
    assert app.heard_model == "local"  # a wrong value changes nothing
    assert app.pick_for_voice({"model": AUTOMATIC}) == (200, {"model": AUTOMATIC})
    app.run_heard("what is a monad")
    assert "model" not in seen[-1]


def test_the_list_is_selectable_with_this_sessions_keys_and_network(monkeypatch):
    from fakes import vault_with_keys
    from vesper.core import network

    monkeypatch.setattr(network, "offline_now", lambda *a, **k: False)
    app, _ = _app(vault_with_keys())
    status, body = app.views.model_choices()
    assert status == 200
    choices = body["choices"]
    assert {c["id"] for c in choices} == set(PROVIDERS)  # a new pin appears with nothing to edit
    by_id = {c["id"]: c for c in choices}
    assert by_id["gemini"]["available"] and by_id["groq"]["available"]
    assert not by_id["local"]["available"] and "models/" in by_id["local"]["why_unavailable"]
    assert set(by_id["gemini"]) >= {"label", "where", "accepts", "status", "why_unavailable"}

    keyless, _ = _app(None)  # no vault: no hosted model can be asked
    none = {c["id"]: c for c in keyless.views.model_choices()[1]["choices"]}
    assert none["groq"]["why_unavailable"].startswith("no key stored")

    monkeypatch.setattr(network, "offline_now", lambda *a, **k: True)
    offline = {c["id"]: c for c in app.views.model_choices()[1]["choices"]}
    assert offline["gemini"]["why_unavailable"] == "vesper is offline"


def test_the_page_names_no_model_and_sends_the_pick():
    """Which models exist is the server's to say: the page lists what /api/model-choices
    returns and hardcodes none of them (so a new local model needs no page edit)."""
    script = (STATIC / "app.js").read_text(encoding="utf-8")
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    for name in set(PROVIDERS) - {"local"}:  # "local" is also the list's `where` value
        assert f'"{name}"' not in script and f"'{name}'" not in script
        assert name not in page.replace('id="model"', "")
    assert "/api/model-choices" in script and 'id="model"' in page
    assert 'model: state.model || "automatic"' in script
    assert "/api/voice/model" in script


def test_the_choices_route_is_served(monkeypatch):
    import http.client

    from fakes import vault_with_keys
    from vesper.api.server import PageServer
    from vesper.core import network

    monkeypatch.setattr(network, "offline_now", lambda *a, **k: False)
    app, _ = _app(vault_with_keys())
    server = PageServer(app).start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
        conn.request("GET", "/api/model-choices", headers={
            "Host": f"127.0.0.1:{server.port}", "X-Vesper-Token": app.keys.token})  # fmt: skip
        reply = conn.getresponse()
        body = json.loads(reply.read())
        assert reply.status == 200 and body["choices"][0]["id"] == "gemini"
        conn.request("GET", "/api/model-choices", headers={"Host": f"127.0.0.1:{server.port}"})
        refused = conn.getresponse()
        refused.read()  # read whole and closed: an unread reply resets the server's waiting read
        conn.close()
        assert refused.status == 401  # the token, as for every other call
    finally:
        server.stop()
