"""web.fetch_clean: one public page, cleaned, with every hop and the address itself checked.

Nothing here reaches the internet. The handler takes an ``httpx.Client`` over a
``MockTransport`` and a fake resolver; the one executor test serves a page on this
machine and proves it is refused, through the sandbox, before a single request lands.
"""

import http.server
import threading
from pathlib import Path

import httpx
import pytest

from vesper.capabilities.errors import CapabilityError, PreconditionError
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools import web
from vesper.capabilities.tools.web import MAX_BYTES, MAX_REDIRECTS, fetch_clean
from vesper.core.executor import ExecutionStatus, Executor
from vesper.core.parameters import extract
from vesper.verify import verify
from vesper.verify.checks.web import clean_page_matches_its_summary
from vesper.verify.contract import CheckContext

PAGE = (Path(__file__).parent / "fixtures" / "web_page.html").read_bytes()
PUBLIC = ["93.184.216.34"]


def public(host, port):
    return PUBLIC


class Site:
    """A fake web site: routes to responses, and a record of every request made."""

    def __init__(self, routes):
        self.routes = routes
        self.requests: list[str] = []

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handle), follow_redirects=False)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(str(request.url))
        route = self.routes.get(request.url.path)
        return route(request) if callable(route) else (route or httpx.Response(404))


def html(body=PAGE, **headers):
    return httpx.Response(200, content=body, headers={"content-type": "text/html", **headers})


@pytest.fixture
def run_dir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # handlers write into their run folder, the cwd
    return tmp_path


@pytest.fixture(scope="module")
def spec():
    return Registry.load().get("web.fetch_clean")


# ------------------------------------------------------------------ the handler
def test_keeps_the_article_and_drops_the_page_around_it(run_dir):
    site = Site({"/a": html()})
    result = fetch_clean("https://example.com/a", client=site.client(), resolve=public)
    text = (run_dir / result["artifact"]).read_text(encoding="utf-8")
    assert result["title"] == "Keeping a Sourdough Starter Alive"
    assert text.startswith("# Keeping a Sourdough Starter Alive\n\n")
    assert text.count("Keeping a Sourdough Starter Alive") == 1  # the page's own h1 not repeated
    assert "When it lives in the fridge" in text and "nail polish" in text
    for clutter in ("premium flour", "Sign in", "Cookie settings", "tracker", "font-family"):
        assert clutter not in text
    assert result["characters"] == len(text) and result["words"] == len(text.split())


def test_a_redirect_is_followed_and_the_final_address_reported(run_dir):
    site = Site({"/old": httpx.Response(301, headers={"location": "/a"}), "/a": html()})
    result = fetch_clean("https://example.com/old", client=site.client(), resolve=public)
    assert result["final_url"] == "https://example.com/a"
    assert result["url"] == "https://example.com/old"


def test_every_redirect_hop_is_checked_before_it_is_fetched(run_dir):
    site = Site({"/old": httpx.Response(302, headers={"location": "http://internal.test/admin"})})

    def resolve(host, port):
        return ["10.0.0.1"] if host == "internal.test" else PUBLIC

    with pytest.raises(PreconditionError, match="not a public address"):
        fetch_clean("https://example.com/old", client=site.client(), resolve=resolve)
    assert site.requests == ["https://example.com/old"]  # the private hop was never requested


@pytest.mark.parametrize(
    "addresses",
    [["127.0.0.1"], ["192.168.1.10"], ["169.254.169.254"], ["::1"], PUBLIC + ["10.1.1.1"]],
)
def test_this_machine_the_local_network_and_metadata_addresses_are_refused(run_dir, addresses):
    site = Site({"/": html()})
    with pytest.raises(PreconditionError, match="not a public address"):
        fetch_clean("http://somewhere.test/", client=site.client(), resolve=lambda h, p: addresses)
    assert site.requests == []


def test_an_address_carrying_personal_data_never_leaves(run_dir):
    site = Site({"/": html()})
    with pytest.raises(PreconditionError, match="never leaves this machine"):
        fetch_clean(
            "https://example.com/?email=someone@example.org", client=site.client(), resolve=public
        )
    assert site.requests == []


@pytest.mark.parametrize(
    ("url", "kind"),
    [
        ("https://example.com/?to=someone%40example.org", "email"),  # encoded @
        ("https://example.com/?q=my+doctor+changed+my+medication", "personal:health"),
        ("https://example.com/cb?session=8f3a9c2e4b7d1f60a5e3", "'session'"),
        ("https://example.com/f?sig=Zm9vYmFy&expires=123", "'sig'"),
        ("https://example.com/a?access_token=abc123def456ghi789", "credential:assigned_secret"),
    ],
)
def test_the_whole_address_is_checked_query_string_included(run_dir, url, kind):
    site = Site({"/": html(), "/cb": html(), "/f": html(), "/a": html()})
    with pytest.raises(PreconditionError, match=kind):
        fetch_clean(url, client=site.client(), resolve=public)
    assert site.requests == []


def test_a_refused_parameter_is_named_with_how_to_fetch_anyway(run_dir):
    site = Site({"/login": html()})
    with pytest.raises(PreconditionError) as refused:
        fetch_clean("https://example.com/login?code=4f9a2c", client=site.client(), resolve=public)
    message = str(refused.value)
    assert (
        "'code'" in message and "remove it from the address and the fetch can go ahead" in message
    )
    assert "4f9a2c" not in message  # the value is never repeated
    assert site.requests == []


def test_every_redirect_destination_is_checked_before_it_is_requested(run_dir):
    leak = "https://tracker.example.net/t?token=abc123def456ghi789jkl"
    site = Site({"/go": httpx.Response(302, headers={"location": leak}), "/t": html()})
    with pytest.raises(PreconditionError, match="the redirect to tracker.example.net carries"):
        fetch_clean("https://example.com/go", client=site.client(), resolve=public)
    assert site.requests == ["https://example.com/go"]  # the token never left


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        ("ftp://example.com/file", "only http and https"),
        ("file:///C:/Windows/win.ini", "only http and https"),
        ("https://user:secret@example.com/", "credential"),  # the egress gate sees it first
        ("https://user@93.184.216.34/", "user name or password"),
    ],
)
def test_only_plain_web_addresses_are_fetched(run_dir, url, reason):
    site = Site({"/": html()})
    with pytest.raises(PreconditionError, match=reason):
        fetch_clean(url, client=site.client(), resolve=public)
    assert site.requests == []


def test_a_pdf_is_refused_with_the_capability_that_reads_one(run_dir):
    site = Site(
        {"/p": httpx.Response(200, content=b"%PDF", headers={"content-type": "application/pdf"})}
    )
    with pytest.raises(PreconditionError, match="paper.fetch"):
        fetch_clean("https://example.com/p", client=site.client(), resolve=public)


def test_something_that_is_not_a_page_is_refused(run_dir):
    binary = httpx.Response(
        200, content=b"MZ", headers={"content-type": "application/octet-stream"}
    )
    with pytest.raises(PreconditionError, match="not a web page"):
        fetch_clean("https://example.com/x", client=Site({"/x": binary}).client(), resolve=public)


def test_plain_text_is_kept_as_it_is(run_dir):
    plain = httpx.Response(
        200, content=b"line one\nline two\n", headers={"content-type": "text/plain"}
    )
    result = fetch_clean(
        "https://example.com/t", client=Site({"/t": plain}).client(), resolve=public
    )
    assert (run_dir / result["artifact"]).read_text(encoding="utf-8") == "line one\nline two\n"
    assert result["title"] == ""


def test_a_page_too_large_is_refused_whether_or_not_it_says_so(run_dir):
    declared = html(b"<p>x</p>", **{"content-length": str(MAX_BYTES + 1)})
    with pytest.raises(PreconditionError, match="larger than"):
        fetch_clean("https://example.com/d", client=Site({"/d": declared}).client(), resolve=public)
    streamed = httpx.Response(
        200, content=iter([b"a" * (1024 * 1024)] * 6), headers={"content-type": "text/html"}
    )
    with pytest.raises(PreconditionError, match="larger than"):
        fetch_clean("https://example.com/s", client=Site({"/s": streamed}).client(), resolve=public)


def test_an_error_status_is_a_failure(run_dir):
    with pytest.raises(CapabilityError, match="404"):
        fetch_clean("https://example.com/missing", client=Site({}).client(), resolve=public)


def test_a_refusal_says_why_no_contact_is_sent(run_dir):
    refused = Site({"/w": httpx.Response(403)})
    with pytest.raises(CapabilityError, match="does not identify you"):
        fetch_clean("https://example.com/w", client=refused.client(), resolve=public)


def test_the_user_agent_names_the_program_and_nobody(run_dir):
    seen = {}

    def page(request):
        seen["agent"] = request.headers["user-agent"]
        return html()

    site = Site({"/a": page})
    client = httpx.Client(
        transport=httpx.MockTransport(site.handle),
        headers={"User-Agent": web._user_agent()},
        follow_redirects=False,
    )
    fetch_clean("https://example.com/a", client=client, resolve=public)
    assert seen["agent"].startswith("vesper/") and "@" not in seen["agent"]


def test_a_redirect_loop_stops(run_dir):
    loop = Site({"/loop": httpx.Response(302, headers={"location": "/loop"})})
    with pytest.raises(CapabilityError, match="redirected more than"):
        fetch_clean("https://example.com/loop", client=loop.client(), resolve=public)
    assert len(loop.requests) == MAX_REDIRECTS + 1


def test_a_page_with_no_main_text_is_said_not_saved(run_dir):
    empty = html(b"<html><head><title>App</title></head><body><div id='root'></div></body></html>")
    with pytest.raises(PreconditionError, match="no main text"):
        fetch_clean(
            "https://example.com/app", client=Site({"/app": empty}).client(), resolve=public
        )
    assert not list(run_dir.glob("*.md"))


def test_a_network_failure_names_the_host_not_the_address(run_dir):
    def boom(request):
        raise httpx.ConnectError("down", request=request)

    with pytest.raises(CapabilityError, match=r"could not fetch example\.com: ConnectError"):
        fetch_clean("https://example.com/a?q=1", client=Site({"/a": boom}).client(), resolve=public)


# ------------------------------------------------------------------ the check
def test_the_check_passes_a_real_result_and_catches_a_wrong_one(spec, run_dir):
    result = fetch_clean(
        "https://example.com/a", client=Site({"/a": html()}).client(), resolve=public
    )
    result = dict(result, artifact=str(run_dir / result["artifact"]))
    verification = verify(spec, result, {"url": "https://example.com/a"})
    assert verification.passed, verification

    context = CheckContext(spec=spec)
    assert not clean_page_matches_its_summary(dict(result, words=3), {}, context).passed
    assert not clean_page_matches_its_summary(
        dict(result, final_url="file:///x"), {}, context
    ).passed
    path = Path(result["artifact"])
    path.write_text(path.read_text(encoding="utf-8") + "<script>x()</script>", encoding="utf-8")
    grown = dict(result, characters=len(path.read_text(encoding="utf-8")))
    grown["words"] = len(path.read_text(encoding="utf-8").split())
    outcome = clean_page_matches_its_summary(grown, {}, context)
    assert not outcome.passed and "markup survived" in outcome.reason


# ------------------------------------------------------------------ through the executor
class _Counter(http.server.BaseHTTPRequestHandler):
    hits = 0

    def do_GET(self):  # noqa: N802  the http.server name
        type(self).hits += 1
        self.send_response(200)
        self.send_header("content-type", "text/html")
        self.end_headers()
        self.wfile.write(PAGE)

    def log_message(self, *args):
        pass


def test_a_local_address_is_refused_through_the_sandbox_before_any_request(spec, tmp_path):
    server = http.server.HTTPServer(("127.0.0.1", 0), _Counter)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/"
        execution = Executor(runs_root=tmp_path / "runs").execute(spec, {"url": url})
    finally:
        server.shutdown()
    assert execution.status is ExecutionStatus.PRECONDITION_FAILED
    assert "not a public address" in execution.reason
    assert _Counter.hits == 0


# ------------------------------------------------------------------ from the request
@pytest.mark.parametrize(
    ("request_text", "url"),
    [
        ("fetch https://example.com/a and give me the text", "https://example.com/a"),
        ("read this page: https://example.com/post.", "https://example.com/post"),
        (
            "get the text of https://en.wikipedia.org/wiki/Sourdough_(bread)",
            "https://en.wikipedia.org/wiki/Sourdough_(bread)",
        ),
        ("(see https://example.com/x)", "https://example.com/x"),
        ("save this webpage as text www.example.org/guide", "https://www.example.org/guide"),
    ],
)
def test_the_address_comes_from_the_words(spec, request_text, url):
    extraction = extract(spec, request_text)
    assert extraction.complete and extraction.params["url"] == url


def test_two_addresses_are_a_question(spec):
    extraction = extract(spec, "fetch https://example.com/a or https://example.com/b")
    assert "url" in extraction.missing and "https://example.com/a" in extraction.problems[0]


def test_no_address_is_a_question(spec):
    assert "url" in extract(spec, "fetch the article for me").missing


def test_the_handler_module_imports_nothing_heavy_at_load():
    assert "trafilatura" not in web.__dict__ and "httpx" not in web.__dict__
