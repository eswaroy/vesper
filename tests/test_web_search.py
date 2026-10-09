"""web.search (2026-10-09, the owner's request; documents/capability-expansion.md, "web.search").

Nothing here reaches the internet: every request is answered by an in-memory transport, and the
vault is an in-memory one holding a made-up key."""

import json
from pathlib import Path

import httpx
import pytest

from fakes import InMemoryBackend
from test_request_path import RealisticEmbedder
from vesper.capabilities.errors import CapabilityError, PreconditionError
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools import websearch
from vesper.core.parameters import named_in_request, web_query
from vesper.verify.checks.lookup import web_results_hold

KEY = "tvly-fake-key-0123456789"
PUBLIC = "93.184.216.34"
FIXTURE = Path(__file__).parent / "fixtures" / "lookup" / "tavily_search.json"


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def vault(monkeypatch):
    from vesper.safety.secrets import SecretsVault

    store = SecretsVault(InMemoryBackend())
    store.set("tavily_api_key", KEY)
    monkeypatch.setattr(websearch, "vault_factory", lambda: store)
    return store


class Service:
    """Answers like Tavily, and remembers every request it was sent."""

    def __init__(self, status=200, body=None, headers=None):
        self.status, self.headers = status, headers or {}
        self.body = FIXTURE.read_bytes() if body is None else body
        self.requests: list[httpx.Request] = []

    def client(self):
        def answer(request):
            self.requests.append(request)
            return httpx.Response(self.status, content=self.body, headers={
                "content-type": "application/json", **self.headers})  # fmt: skip

        return httpx.Client(transport=httpx.MockTransport(answer), follow_redirects=False)


def search(service, query="mechanical keyboards", **kw):
    return websearch.web_search(query, client=service.client(),
                                resolve=lambda host, port: [PUBLIC], **kw)  # fmt: skip


# ------------------------------------------------------------------ which words ask for it
@pytest.mark.parametrize(("words", "query"), [
    ("search the web for the latest python release notes", "the latest python release notes"),
    ("google how long to boil an egg", "how long to boil an egg"),
    ("look up the opening hours of the national museum online",
     "the opening hours of the national museum"),
    ("do a web search for rust async runtimes comparison", "rust async runtimes comparison"),
    ("can you search the internet for the python 3.14 changelog?", "the python 3.14 changelog"),
    ("find train timetables from chennai to bangalore on the web",
     "train timetables from chennai to bangalore"),
    ("web search: best hiking boots", "best hiking boots"),
    ('google search for "attention is all you need" please', "attention is all you need"),
])  # fmt: skip
def test_only_words_that_ask_for_the_web_are_a_web_search(words, query):
    assert web_query(words) == query


@pytest.mark.parametrize("words", [
    "google drive is not syncing my files, how do I fix it",  # a product, not a search
    "search my documents for the python release notes",  # the owner's own files
    "search online for my notes about the trip",
    "what did I ask you about python online",  # the owner's own past questions
    "how do web search engines rank pages",  # a question about search
    "find me cheap flights to delhi next week",  # never says the web
    "search github for web search libraries",
])  # fmt: skip
def test_nothing_else_is_ever_sent_to_a_search_engine(words, registry):
    assert web_query(words) is None
    assert not named_in_request(registry.get("web.search"), "query", words)


# ------------------------------------------------------------------ the handler
def test_one_post_with_the_key_in_a_header_and_nothing_else(vault):
    service = Service()
    result = search(service, max_results=5)
    [request] = service.requests
    assert request.method == "POST" and str(request.url) == websearch.SERVICE
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert KEY not in str(request.url)  # never an address
    body = json.loads(request.content)
    assert body == {"query": "mechanical keyboards", "search_depth": "basic", "max_results": 5,
                    "include_answer": False, "include_raw_content": False,
                    "include_images": False}  # fmt: skip
    assert KEY not in json.dumps(result)
    assert [item["url"] for item in result["results"]] == [
        "https://keyboards.example.com/reviews/budget",
        "https://forum.example.org/t/switches",
    ]
    assert result["count"] == 2 and result["source"] == "tavily"  # javascript: is never listed
    params = {"query": "mechanical keyboards", "max_results": 5}
    assert web_results_hold(result, params, None).passed


def test_words_carrying_an_email_never_leave(vault):
    service = Service()
    with pytest.raises(PreconditionError, match="not sent to api.tavily.com"):
        search(service, "find someone@example.com on the web")
    assert service.requests == []


def test_no_key_says_how_to_add_one(monkeypatch):
    from vesper.safety.secrets import SecretsVault

    monkeypatch.setattr(websearch, "vault_factory", lambda: SecretsVault(InMemoryBackend()))
    service = Service()
    with pytest.raises(PreconditionError, match="vesper secrets set tavily_api_key"):
        search(service)
    assert service.requests == []


@pytest.mark.parametrize(("status", "said"), [
    (401, "refused the key"), (429, "used up"), (500, "answered 500"),
])  # fmt: skip
def test_a_refusal_is_said_plainly_and_never_shows_the_key(vault, status, said):
    with pytest.raises((PreconditionError, CapabilityError), match=said) as raised:
        search(Service(status=status, body=b'{"detail": {"error": "no"}}'))
    assert KEY not in str(raised.value)


def test_a_redirect_is_never_followed_with_the_key(vault):
    service = Service(status=307, body=b"", headers={"location": "https://elsewhere.example.com/"})
    with pytest.raises(CapabilityError, match="redirected"):
        search(service)
    assert len(service.requests) == 1  # the header went to api.tavily.com only


def test_more_results_than_asked_are_cut_and_repeats_dropped(vault):
    page = {"results": [{"title": f"t{n % 3}", "url": f"https://site.example.com/{n % 3}",
                         "content": "x"} for n in range(9)]}  # fmt: skip
    result = search(Service(body=json.dumps(page).encode()), max_results=2)
    assert [item["url"] for item in result["results"]] == [
        "https://site.example.com/0",
        "https://site.example.com/1",
    ]


def test_the_check_refuses_what_the_handler_must_never_return():
    params = {"query": "x", "max_results": 2}
    bad = {
        "query": "x",
        "count": 2,
        "results": [
            {"title": "a", "url": "javascript:alert(1)"},
            {"title": "b", "url": "https://b.example/"},
        ],
    }
    assert "not an ordinary web address" in web_results_hold(bad, params, None).reason
    other = {"query": "y", "count": 0, "results": []}
    assert not web_results_hold(other, params, None).passed


def test_the_recorded_smoke_answer_goes_through_the_real_handler(vault):
    from vesper.capabilities import smoke

    result = smoke.with_recorded_http(
        "vesper.capabilities.tools.websearch:web_search", str(FIXTURE), query="keyboards"
    )
    assert result["count"] == 2


# ------------------------------------------------------------------ routing
def test_an_explicit_web_search_dispatches_and_its_words_are_read(registry):
    from vesper.core.parameters import extract
    from vesper.core.resolver import Resolver

    text = "search the web for reviews of the framework laptop 13"
    vector = RealisticEmbedder().embed([text])[0]
    resolution = Resolver(registry).resolve(text, vector, offline=False, sensitivity="NORMAL",
                                            secrets_present={"tavily_api_key"})  # fmt: skip
    assert str(resolution.verdict) == "dispatch" and resolution.capability.id == "web.search"
    filled = extract(registry.get("web.search"), text, cwd=Path.cwd())
    assert filled.params["query"] == "reviews of the framework laptop 13"


def test_without_the_key_it_is_unavailable_and_says_how_to_add_it(registry):
    from vesper.core.resolver import Resolver

    text = "search the web for reviews of the framework laptop 13"
    vector = RealisticEmbedder().embed([text])[0]
    resolution = Resolver(registry).resolve(text, vector, offline=False, sensitivity="NORMAL",
                                            secrets_present=set())  # fmt: skip
    assert str(resolution.verdict) == "unavailable"
    assert "tavily_api_key" in resolution.reason
