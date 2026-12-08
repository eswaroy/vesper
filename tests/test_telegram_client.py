"""The Telegram Bot API client (capabilities/tools/telegram.py) and the one place a secret goes in
an address (``web.request_json(path_secret=)``, decision TG4): one host, https, no redirect, and
the token never in a checked address, an error, a log or a trace."""

import json
import logging

import httpx
import pytest

from vesper.capabilities.errors import CapabilityError, PreconditionError
from vesper.capabilities.tools import telegram, web
from vesper.safety.redaction import Redactor
from vesper.safety.secrets import MissingSecretsError, SecretValue

# Assembled at run time: no token-shaped literal sits in this file.
TOKEN = "123456789" + ":" + "AA" + "x" * 33
URL = "https://api.telegram.org/bot{secret}/getMe"


def public(host, port):
    return ["149.154.167.220"]


def client_for(answer):
    seen = []

    def respond(request):
        seen.append(request)
        return answer(request) if callable(answer) else answer

    return httpx.Client(transport=httpx.MockTransport(respond)), seen


def ok(result):
    return httpx.Response(200, json={"ok": True, "result": result})


def call(client, url=URL, **options):
    options.setdefault("path_secret", SecretValue(TOKEN))
    return web.request_json(client, "POST", url, body={}, resolve=public, **options)


# ------------------------------------------------------------------ the token in the address
def test_the_secret_is_put_in_only_at_the_transport(monkeypatch):
    checked = []
    real = web.check_outgoing
    monkeypatch.setattr(web, "check_outgoing",
                        lambda url, *a, **k: checked.append(url) or real(url, *a, **k))  # fmt: skip
    client, seen = client_for(ok({}))
    call(client)
    assert str(seen[0].url) == f"https://api.telegram.org/bot{TOKEN}/getMe"
    assert checked and all(TOKEN not in url for url in checked)


@pytest.mark.parametrize("url", [
    "https://evil.example.com/bot{secret}/getMe",
    "https://api.telegram.org.evil.example.com/bot{secret}/getMe",
    "http://api.telegram.org/bot{secret}/getMe",
    "https://api.telegram.org:8443/bot{secret}/getMe",
    "https://api.telegram.org/getMe?token={secret}",
    "https://{secret}.api.telegram.org/getMe",
    "https://api.telegram.org/getMe#{secret}",
    "https://api.telegram.org/bot{secret}/{secret}",
    "https://api.telegram.org/getMe",
])  # fmt: skip
def test_a_secret_goes_only_in_telegrams_own_https_path(url):
    client, seen = client_for(ok({}))
    with pytest.raises(ValueError, match="path secret"):
        call(client, url)
    assert seen == []


@pytest.mark.parametrize("value", ["", "x/../y", "abc?d=1", "a b", "a#b", TOKEN + "/sendMessage"])
def test_a_secret_that_could_change_the_address_is_refused(value):
    client, seen = client_for(ok({}))
    with pytest.raises(PreconditionError) as raised:
        call(client, path_secret=SecretValue(value))
    assert seen == [] and (not value or value not in str(raised.value))


def test_a_redirect_is_never_followed():
    client, seen = client_for(httpx.Response(302, headers={"location": "https://evil.example.com"}))
    with pytest.raises(CapabilityError):
        call(client)
    assert len(seen) == 1


def test_an_error_never_holds_the_token():
    def broken(request):
        raise httpx.ConnectError(f"no route to {request.url}", request=request)

    client, _ = client_for(broken)
    with pytest.raises(CapabilityError) as raised:
        call(client)
    assert TOKEN not in str(raised.value) and raised.value.__suppress_context__


def test_httpx_never_logs_the_address_that_holds_it(caplog):
    client, _ = client_for(ok({}))
    with caplog.at_level(logging.DEBUG):
        call(client)
        client.get("https://example.com/plain")
    assert TOKEN not in caplog.text
    assert "example.com/plain" in caplog.text  # only that record is dropped


def test_the_redactor_masks_a_bot_token_wherever_it_turns_up():
    text = Redactor().redact(f"GET /bot{TOKEN}/getMe and {TOKEN}")
    assert TOKEN not in text and text.count("[REDACTED:telegram_bot_token]") == 2
    assert Redactor().redact("at 12345678:30 we met") == "at 12345678:30 we met"


# ------------------------------------------------------------------ the client
class Vault:
    def __init__(self, token=TOKEN):
        self.token = token

    def require(self, names):
        if self.token is None:
            raise MissingSecretsError(names)
        return {name: SecretValue(self.token) for name in names}


def bot(answer, token=TOKEN):
    client, seen = client_for(answer)
    return telegram.Session(Vault(token), client=client, resolve=public), seen


def body(request):
    return json.loads(request.content)


def test_without_a_token_the_command_that_adds_it_is_said():
    with pytest.raises(PreconditionError, match="vesper secrets set telegram_bot_token"):
        bot(ok({}), token=None)


def test_a_message_is_sent_as_plain_text_without_a_link_preview():
    session, seen = bot(ok({"message_id": 7}))
    assert session.send(42, "CI is green.") == 7
    assert seen[0].url.path.endswith("/sendMessage")
    assert body(seen[0]) == {"chat_id": 42, "text": "CI is green.",
                             "link_preview_options": {"is_disabled": True}}  # fmt: skip


@pytest.mark.parametrize("words", ["Write to someone@example.com.", "Card 4111 1111 1111 1111"])
def test_words_above_normal_never_reach_telegram(words):
    session, seen = bot(ok({"message_id": 7}))
    with pytest.raises(PreconditionError):
        session.send(42, words)
    assert seen == []


def test_updates_are_asked_for_by_long_polling_messages_only():
    session, seen = bot(ok([{"update_id": 5}]))
    assert session.updates(offset=5, wait_s=50) == [{"update_id": 5}]
    kinds = ["message", "my_chat_member", "callback_query", "stopped_message_generation",
             "message_reaction"]  # fmt: skip
    assert body(seen[0]) == {"offset": 5, "timeout": 50, "allowed_updates": kinds}


@pytest.mark.parametrize(("status", "words"), [
    (401, "vesper secrets set telegram_bot_token"), (404, "vesper secrets set telegram_bot_token"),
    (409, "another program"),
])  # fmt: skip
def test_a_refusal_is_said_in_words_never_telegrams_own(status, words):
    session, _ = bot(httpx.Response(status, json={"ok": False, "description": "secret prose"}))
    with pytest.raises(PreconditionError, match=words) as raised:
        session.call("getMe", {})
    assert "prose" not in str(raised.value) and TOKEN not in str(raised.value)


def test_too_many_calls_carries_how_long_to_wait():
    session, _ = bot(httpx.Response(429, json={"ok": False, "parameters": {"retry_after": 9}}))
    with pytest.raises(telegram.SlowDown) as raised:
        session.call("getMe", {})
    assert raised.value.retry_after == 9


def test_an_answer_that_is_not_ok_is_a_failure():
    session, _ = bot(httpx.Response(200, json={"ok": False}))
    with pytest.raises(CapabilityError):
        session.call("getMe", {})


# ------------------------------------------------------------------ a file the owner sent
def test_a_file_is_fetched_with_the_token_only_at_the_transport(monkeypatch):
    checked = []
    real = web.check_outgoing
    monkeypatch.setattr(web, "check_outgoing",
                        lambda url, *a, **k: checked.append(url) or real(url, *a, **k))  # fmt: skip

    def answer(request):
        if request.method == "GET":
            return httpx.Response(200, content=b"%PDF")
        return ok({"file_path": "documents/file_12.pdf", "file_size": 4})

    session, seen = bot(answer)
    # the shape Telegram gives: the gate must not take it for a key
    assert (
        session.file("BQACAgUAAxkBAAIBY2dYc3RhbmQtaW4tZm9yLWEtZmlsZS1pZAACpQ4AAuXW8FZ") == b"%PDF"
    )
    assert str(seen[1].url) == f"https://api.telegram.org/file/bot{TOKEN}/documents/file_12.pdf"
    assert all(TOKEN not in url for url in checked)


@pytest.mark.parametrize("where", [
    "../../x", "https://evil.example.com/x", "a/../b.pdf", "/etc/passwd", "a b.pdf", "", None,
    "x.pdf?y=1", "C:/Windows/x.pdf",
])  # fmt: skip
def test_a_file_path_that_is_not_telegrams_own_is_never_asked_for(where):
    session, seen = bot(ok({"file_path": where}))
    with pytest.raises(CapabilityError):
        session.file("x")
    assert len(seen) == 1


# ------------------------------------------------------------------ a file to the owner (T5)
def session_for(answer):
    from types import SimpleNamespace

    client, seen = client_for(answer)
    vault = SimpleNamespace(require=lambda names: {telegram.TOKEN_NAME: SecretValue(TOKEN)})
    return telegram.Session(vault, client=client, resolve=public), seen


def test_a_document_goes_as_one_multipart_post_with_its_name():
    session, seen = session_for(ok({"message_id": 7}))
    assert session.send_document(1111, "notes.md", b"# B-trees") == 7
    assert str(seen[0].url) == f"https://api.telegram.org/bot{TOKEN}/sendDocument"
    body = seen[0].read()
    assert b'name="chat_id"' in body and b'filename="notes.md"' in body and b"# B-trees" in body


@pytest.mark.parametrize(("name", "data"), [
    ("notes.md", "card 4111 1111 1111 1111"),
    ("4111111111111111.md", "nothing"),
    ("notes.exe", "nothing"),
])  # fmt: skip
def test_a_file_that_holds_something_private_never_leaves(name, data):
    session, seen = session_for(ok({"message_id": 7}))
    with pytest.raises(PreconditionError):
        session.send_document(1111, name, data.encode())
    assert seen == []


def test_a_file_is_never_sent_again_to_a_redirect():
    moved = httpx.Response(307, headers={"location": "https://evil.example.com/"})
    session, seen = session_for(moved)
    with pytest.raises(CapabilityError, match="redirected"):
        session.send_document(1111, "notes.md", b"hello")
    assert len(seen) == 1


def test_a_refused_file_says_how_long_to_wait():
    session, _ = session_for(
        httpx.Response(429, json={"ok": False, "parameters": {"retry_after": 9}}))  # fmt: skip
    with pytest.raises(telegram.SlowDown) as slow:
        session.send_document(1111, "notes.md", b"hello")
    assert slow.value.retry_after == 9


def test_a_voice_answers_words_are_what_is_checked():
    session, seen = session_for(ok({"message_id": 7}))
    assert session.send_voice(1111, "It is at 80 percent.", b"OggS") == 7
    assert b'name="voice"' in seen[0].read()
    with pytest.raises(PreconditionError):
        session.send_voice(1111, "card 4111 1111 1111 1111", b"OggS")
    assert len(seen) == 1
