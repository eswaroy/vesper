"""social.post_bluesky (Phase 4, deliverable 9): one post, exactly the words, only with a yes.

A mock Bluesky and a fake vault: nothing here reaches the network or Credential Manager, and
nothing is ever published.
"""

import json
from pathlib import Path

import httpx
import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.actions import bluesky
from vesper.capabilities.actions.filesystem import PlanError
from vesper.capabilities.errors import CapabilityError, PreconditionError
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools import web
from vesper.core.executor import Executor
from vesper.core.orchestrator import run_request
from vesper.core.parameters import _post_text
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.confirm import NO_TERMINAL, NOT_BY_VOICE, decide, settle
from vesper.safety.redaction import Redactor
from vesper.safety.secrets import SecretValue
from vesper.safety.sensitivity import EgressGate
from vesper.safety.side_effects import assess
from vesper.safety.undo import UndoJournal
from vesper.triggers.spec import Autonomy, TriggerSpec, check_against
from vesper.verify.checks.actions import post_is_what_was_confirmed

FIXTURE = Path(__file__).parent / "fixtures" / "bluesky" / "get_record.json"
PASSWORD = "abcd-efgh-ijkl-mnop"  # a fake app password
DID = "did:plc:examplefixture000000000"


class FakeVault:
    def __init__(self, **values):
        self.values = {"bluesky_handle": "someone.bsky.social",
                       "bluesky_app_password": PASSWORD} | values  # fmt: skip

    def require(self, names):
        missing = [n for n in names if self.values.get(n) is None]
        if missing:
            raise KeyError(", ".join(missing))
        return {n: SecretValue(self.values[n]) for n in names}


class Bluesky:
    """The three calls a post makes; records every request."""

    def __init__(self, *, stored_text=None, sign_in=200, read_back=200, redirect=False):
        self.requests: list[httpx.Request] = []
        self.stored_text = stored_text
        self.sign_in, self.read_back, self.redirect = sign_in, read_back, redirect
        self.created: dict | None = None

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path.endswith("createSession"):
            if self.sign_in != 200:
                refused = {"error": "AuthenticationRequired",
                           "message": "Invalid identifier or password"}  # fmt: skip
                return httpx.Response(self.sign_in, json=refused)
            signed_in = {"did": DID, "accessJwt": "jwt-token", "refreshJwt": "r",
                         "handle": "someone.bsky.social"}  # fmt: skip
            return httpx.Response(200, json=signed_in)
        if path.endswith("createRecord"):
            if self.redirect:
                return httpx.Response(307, headers={"location": "https://elsewhere.example/x"})
            self.created = json.loads(request.content)
            return httpx.Response(200, json={"uri": f"at://{DID}/app.bsky.feed.post/3kabc",
                                             "cid": "bafyabc"})  # fmt: skip
        if path.endswith("getRecord"):
            if self.read_back != 200:
                return httpx.Response(self.read_back)
            text = self.stored_text if self.stored_text is not None else (
                self.created["record"]["text"])  # fmt: skip
            return httpx.Response(200, json={"uri": "x", "value": {"text": text}})
        return httpx.Response(404)

    def calls(self):
        return [r.url.path.rsplit(".", 1)[-1] for r in self.requests]


def public(host, port):
    return ["93.184.216.34"]


@pytest.fixture
def service(monkeypatch):
    fake = Bluesky()
    monkeypatch.setattr(bluesky, "vault_factory", lambda: FakeVault())
    transport = httpx.MockTransport(lambda request: fake.handle(request))
    monkeypatch.setattr(
        bluesky, "client_factory", lambda: httpx.Client(transport=transport, follow_redirects=False)
    )
    monkeypatch.setattr(bluesky, "resolve", public)
    return fake


# ------------------------------------------------------------------ the words
@pytest.mark.parametrize(
    ("request_text", "words"),
    [('post "new release is out: https://example.org/v2" on bluesky',
      "new release is out: https://example.org/v2"),
     ("post to bluesky: shipped the tray today", "shipped the tray today"),
     ("post this to bluesky\n\nLine one of what I copied.\nLine two.",
      "Line one of what I copied.\nLine two.")],
)  # fmt: skip
def test_the_words_are_exactly_the_persons(request_text, words):
    assert _post_text("text", request_text)[0] == words


def test_unclear_words_are_a_question():
    assert _post_text("text", 'post "one" and "two" to bluesky')[0] is None
    value, _, question = _post_text("text", "post something nice to bluesky")
    assert value is None and "double quotes, or after a colon" in question


# ------------------------------------------------------------------ the plan (no network)
def test_the_plan_shows_the_exact_words_and_where_they_go(service):
    plan = bluesky.post_bluesky.plan(text="  hello world  ")
    assert plan.text == "hello world" and plan.handle == "someone.bsky.social"
    assert plan.changes[0].describe() == (
        'post publicly to Bluesky as @someone.bsky.social (11 characters): "hello world"'
    )
    assert "hello" not in json.dumps(plan.as_trace_detail())  # the words stay in params_json
    assert service.requests == []  # planning never touches the network


@pytest.mark.parametrize(
    ("text", "reason"),
    [("", "nothing to post"), ("x" * 301, "300 characters"),
     ("write to me at someone@example.com", "never posts that"),
     ("my card is 4111 1111 1111 1111", "never posts that")],
)  # fmt: skip
def test_what_must_not_be_posted_is_refused_before_anyone_is_asked(service, text, reason):
    with pytest.raises(PlanError, match=reason):
        bluesky.post_bluesky.plan(text=text)


def test_a_missing_or_odd_handle_is_refused(monkeypatch):
    monkeypatch.setattr(bluesky, "vault_factory", lambda: FakeVault(bluesky_handle=None))
    with pytest.raises(PlanError, match="vesper secrets set bluesky_handle"):
        bluesky.post_bluesky.plan(text="hi")
    monkeypatch.setattr(bluesky, "vault_factory", lambda: FakeVault(bluesky_handle="not a handle"))
    with pytest.raises(PlanError, match="not a handle"):
        bluesky.post_bluesky.plan(text="hi")


def test_links_are_marked_by_byte_offsets():
    text = "café \U0001f389 see https://example.org/a."
    [facet] = bluesky.link_facets(text)
    start = len("café \U0001f389 see ".encode())
    assert facet["index"] == {"byteStart": start, "byteEnd": start + len(b"https://example.org/a")}
    assert facet["features"][0]["uri"] == "https://example.org/a"


# ------------------------------------------------------------------ publishing (mock)
def test_publishing_signs_in_posts_once_and_reads_it_back(service):
    plan = bluesky.post_bluesky.plan(text="see https://example.org")
    result = bluesky.post_bluesky.apply(plan, journal=None, trace_id="t")
    assert service.calls() == ["createSession", "createRecord", "getRecord"]
    session_body = json.loads(service.requests[0].content)
    assert session_body == {"identifier": "someone.bsky.social", "password": PASSWORD}
    assert service.requests[1].headers["authorization"] == "Bearer jwt-token"
    record = service.created["record"]
    assert record["text"] == "see https://example.org" and record["facets"]
    assert service.created["repo"] == DID
    [post] = result["posted"]
    assert post["url"] == "https://bsky.app/profile/someone.bsky.social/post/3kabc"
    assert PASSWORD not in json.dumps(result) and "jwt-token" not in json.dumps(result)
    assert post_is_what_was_confirmed(result, {"text": "see https://example.org"}, None).passed


def test_a_failed_sign_in_posts_nothing(service):
    service.sign_in = 401
    plan = bluesky.post_bluesky.plan(text="hello")
    with pytest.raises(CapabilityError, match="Invalid identifier or password"):
        bluesky.post_bluesky.apply(plan, journal=None, trace_id="t")
    assert service.calls() == ["createSession"]


def test_a_redirected_send_is_never_sent_again(service):
    service.redirect = True
    with pytest.raises(CapabilityError, match="redirected"):
        bluesky.post_bluesky.apply(bluesky.post_bluesky.plan(text="hello"), journal=None,
                                   trace_id="t")  # fmt: skip
    assert service.calls() == ["createSession", "createRecord"]


def test_different_text_held_by_bluesky_fails_the_check(service):
    service.stored_text = "something else"
    result = bluesky.post_bluesky.apply(bluesky.post_bluesky.plan(text="hello"), journal=None,
                                        trace_id="t")  # fmt: skip
    check = post_is_what_was_confirmed(result, {"text": "hello"}, None)
    assert not check.passed and "different text" in check.reason


def test_a_post_that_cannot_be_read_back_still_reports_its_address(service):
    service.read_back = 500
    result = bluesky.post_bluesky.apply(bluesky.post_bluesky.plan(text="hello"), journal=None,
                                        trace_id="t")  # fmt: skip
    assert result["posted"][0]["confirmed_text"] is None
    check = post_is_what_was_confirmed(result, {"text": "hello"}, None)
    assert not check.passed and "bsky.app/profile" in check.reason


def test_a_send_to_a_private_address_is_refused():
    transport = httpx.MockTransport(lambda request: httpx.Response(200))
    with (
        httpx.Client(transport=transport) as client,
        pytest.raises(PreconditionError, match="not a public address"),
    ):
        web.post_json(client, "https://bsky.social/x", {}, resolve=lambda h, p: ["10.0.0.1"])


# ------------------------------------------------------------------ the gate and the rules
@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


def test_nothing_ever_pre_approves_a_post(registry):
    spec = registry.get("social.post_bluesky")
    gate = decide(spec, assess("post to bluesky: hello", spec.side_effects), {"text": "hello"})
    assert gate.required and gate.always and not gate.reversible
    assert gate.undo == "some of it cannot be undone"
    assert settle(gate, pre_approved=True, ask=None) == (False, NO_TERMINAL)
    assert settle(gate, pre_approved=True, ask=lambda g: True, entry_point="voice") == (
        False, NOT_BY_VOICE,
    )  # fmt: skip


def test_no_trigger_may_post_by_itself(registry):
    trigger = TriggerSpec.from_mapping({
        "id": "test.post", "description": "post", "source": "SCHEDULE", "enabled": False,
        "config": {"at": "daily 09:00"},
        "action": {"capability": "social.post_bluesky", "params": {"text": "good morning"},
                   "request": "post to bluesky: good morning"},
        "rate_limit": {"max_per_hour": 1, "max_per_day": 1},
        "loop_guard": {"max_depth": 0, "ignore_self_writes": True},
    })  # fmt: skip
    problems = check_against(trigger, registry, Autonomy.AUTO)
    assert any("IRREVERSIBLE" in p for p in problems)
    assert any("always asks first" in p for p in problems)


# ------------------------------------------------------------------ the whole request path
@pytest.fixture
def traces(tmp_path):
    with (
        TraceWriter(tmp_path / "traces.sqlite", redactor=Redactor()) as writer,
        TraceStore(writer.db_path) as store,
    ):
        yield writer, store


def ask(text, registry, traces, tmp_path, *, confirm, secrets=bluesky.SECRETS):
    writer, store = traces
    return run_request(
        text, registry=registry, embedder=RealisticEmbedder(),
        executor=Executor(runs_root=tmp_path / "runs", secrets_present=frozenset(secrets)),
        writer=writer, store=store, gate=EgressGate(Redactor()), cwd=tmp_path, confirm=confirm,
        journal=UndoJournal(tmp_path / "undo"),
    )  # fmt: skip


def test_a_request_posts_only_after_the_person_says_yes(service, registry, traces, tmp_path):
    asked = []
    outcome = ask("post to bluesky: shipped voice today", registry, traces, tmp_path,
                  confirm=lambda gate: asked.append(gate) or True)  # fmt: skip
    assert outcome.status == "executed", outcome.reason
    assert '"shipped voice today"' in asked[0].writes[0]
    assert any("bsky.social" in sent for sent in asked[0].sends)
    assert service.calls() == ["createSession", "createRecord", "getRecord"]


def test_a_no_publishes_nothing(service, registry, traces, tmp_path):
    outcome = ask("post to bluesky: not today", registry, traces, tmp_path,
                  confirm=lambda gate: False)  # fmt: skip
    assert outcome.status == "declined" and service.requests == []


def test_without_the_app_password_it_says_how_to_add_it(service, registry, traces, tmp_path):
    outcome = ask("post to bluesky: hello", registry, traces, tmp_path, confirm=lambda g: True,
                  secrets=("bluesky_handle",))  # fmt: skip
    assert outcome.status == "failed" and service.requests == []
    assert "vesper secrets set bluesky_app_password" in outcome.reason


@pytest.mark.parametrize(
    "text",
    ["draft a bluesky post about my new project", "how do I post on bluesky",
     "post to twitter: hello", "delete my last bluesky post"],
)  # fmt: skip
def test_asking_for_words_or_about_bluesky_never_publishes(service, registry, traces, tmp_path,
                                                           text):  # fmt: skip
    outcome = ask(text, registry, traces, tmp_path, confirm=lambda g: True)
    executed = getattr(outcome.execution, "capability_id", None)
    assert executed != "social.post_bluesky" and service.requests == []
