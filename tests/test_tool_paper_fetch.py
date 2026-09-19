"""paper.fetch: an arXiv paper or a PDF address, split into the sections it really has.

Nothing here reaches the internet: arXiv's API and its PDF are served by a
``MockTransport``, and the paper is ``tests/paper_fixture.py``'s — the committed
``tests/fixtures/paper_sample.pdf``, or a variant built for the test.
"""

import http.server
import threading
from pathlib import Path

import httpx
import pytest

from paper_fixture import build
from vesper.capabilities.errors import CapabilityError, PreconditionError
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools.paper import ARXIV, fetch, reference
from vesper.core.executor import ExecutionStatus, Executor
from vesper.core.parameters import extract
from vesper.verify import verify
from vesper.verify.checks.paper import paper_sections_hold
from vesper.verify.contract import CheckContext

SAMPLE = Path(__file__).parent / "fixtures" / "paper_sample.pdf"
PUBLIC = ["93.184.216.34"]
SECTIONS = [
    "Front matter", "Abstract", "Introduction", "Method", "Counting Rules",
    "Data Collection", "Results", "Conclusion", "References",
]  # fmt: skip


def public(host, port):
    return PUBLIC


def atom(title="Counting Sheep at Scale", authors=("A. Researcher", "B. Scientist")) -> bytes:
    people = "".join(f"<author><name>{name}</name></author>" for name in authors)
    entry = f"<entry><id>x</id><title>{title}</title>{people}</entry>" if title else ""
    return f'<feed xmlns="http://www.w3.org/2005/Atom">{entry}</feed>'.encode()


class Site:
    def __init__(self, routes):
        self.routes = routes
        self.requests: list[str] = []

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handle), follow_redirects=False)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(str(request.url))
        for prefix, response in self.routes.items():
            if str(request.url).startswith(prefix):
                return response
        return httpx.Response(404)


def pdf_response(body: bytes) -> httpx.Response:
    return httpx.Response(200, content=body, headers={"content-type": "application/pdf"})


def arxiv_site(pdf: bytes = b"", record: bytes | None = None) -> Site:
    return Site(
        {
            f"{ARXIV}/api/query": httpx.Response(
                200, content=atom() if record is None else record,
                headers={"content-type": "application/atom+xml; charset=utf-8"},
            ),
            f"{ARXIV}/pdf/": pdf_response(pdf or SAMPLE.read_bytes()),
        }
    )  # fmt: skip


@pytest.fixture
def run_dir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture(scope="module")
def spec():
    return Registry.load().get("paper.fetch")


# ------------------------------------------------------------------ which paper
@pytest.mark.parametrize(
    ("text", "kind", "value"),
    [
        ("1706.03762", "arxiv", "1706.03762"),
        ("arXiv:1706.03762v5", "arxiv", "1706.03762v5"),
        ("hep-th/9901001", "arxiv", "hep-th/9901001"),
        ("https://arxiv.org/abs/1706.03762", "arxiv", "1706.03762"),
        ("https://arxiv.org/pdf/1706.03762v2.pdf", "arxiv", "1706.03762v2"),
        ("https://export.arxiv.org/html/2401.00001v1", "arxiv", "2401.00001v1"),
        ("https://example.org/papers/sheep.pdf", "pdf", "https://example.org/papers/sheep.pdf"),
    ],
)
def test_a_paper_is_named_by_arxiv_id_arxiv_address_or_pdf_address(text, kind, value):
    ref = reference(text)
    assert (ref.kind, ref.value) == (kind, value)


def test_a_doi_is_refused_with_what_to_give_instead():
    for doi in ("10.1145/3292500.3330701", "https://doi.org/10.1145/3292500.3330701"):
        with pytest.raises(PreconditionError, match="arXiv id or the address of its PDF"):
            reference(doi)


def test_anything_else_names_no_paper():
    with pytest.raises(PreconditionError, match="is not an arXiv id"):
        reference("the attention paper")


# ------------------------------------------------------------------ fetching and splitting
def test_an_arxiv_paper_is_fetched_titled_and_split_by_its_outline(run_dir):
    site = arxiv_site()
    result = fetch("1706.03762", client=site.client(), resolve=public)
    assert site.requests == [
        f"{ARXIV}/api/query?id_list=1706.03762",
        f"{ARXIV}/pdf/1706.03762",
    ]
    assert result["title"] == "Counting Sheep at Scale"
    assert result["authors"] == ["A. Researcher", "B. Scientist"]
    assert result["source"] == "arXiv:1706.03762" and result["method"] == "outline"
    assert [s["title"] for s in result["sections"]] == SECTIONS
    assert [s["level"] for s in result["sections"]][3:6] == [1, 2, 2]
    assert (run_dir / result["pdf"]).read_bytes() == SAMPLE.read_bytes()
    markdown = (run_dir / result["artifact"]).read_text(encoding="utf-8")
    assert markdown.startswith("# Counting Sheep at Scale\n\nA. Researcher, B. Scientist\n\n")
    assert "\n\n### Counting Rules\n\n" in markdown


def test_a_figure_label_does_not_steal_a_heading(run_dir):
    result = fetch("1706.03762", client=arxiv_site().client(), resolve=public)
    words = {s["title"]: s["words"] for s in result["sections"]}
    assert words["Data Collection"] == words["Introduction"]  # the same body, nothing more


def test_without_an_outline_the_layout_finds_the_same_sections(run_dir, tmp_path):
    plain = build(tmp_path / "plain.pdf", outline=False).read_bytes()
    result = fetch("1706.03762", client=arxiv_site(plain).client(), resolve=public)
    assert result["method"] == "layout"
    titles = [s["title"] for s in result["sections"]]
    assert titles == [
        "Front matter", "Abstract", "1 Introduction", "2 Method", "2.1 Counting Rules",
        "2.2 Data Collection", "3 Results", "4 Conclusion", "References",
    ]  # fmt: skip


def test_a_pdf_address_is_titled_from_the_pdf_itself(run_dir):
    site = Site({"https://example.org/sheep.pdf": pdf_response(SAMPLE.read_bytes())})
    result = fetch("https://example.org/sheep.pdf", client=site.client(), resolve=public)
    assert result["title"] == "Counting Sheep at Scale" and result["authors"] == []
    assert result["source"] == "https://example.org/sheep.pdf"


def test_a_paper_with_no_headings_is_returned_whole_and_says_so(run_dir):
    import pymupdf

    document = pymupdf.open()
    document.new_page().insert_text((72, 72), "Just one plain line of prose here, nothing else.")
    site = Site({"https://example.org/p.pdf": pdf_response(document.tobytes())})
    result = fetch("https://example.org/p.pdf", client=site.client(), resolve=public)
    assert result["method"] == "none" and [s["title"] for s in result["sections"]] == ["Full text"]


def test_an_unknown_arxiv_id_is_said(run_dir):
    site = arxiv_site(record=atom(title=None))
    with pytest.raises(PreconditionError, match="arXiv has no paper 9999.99999"):
        fetch("9999.99999", client=site.client(), resolve=public)
    assert len(site.requests) == 1  # no PDF requested


def test_a_web_page_is_not_a_paper(run_dir):
    page = httpx.Response(200, content=b"<html></html>", headers={"content-type": "text/html"})
    site = Site({"https://example.org/": page})
    with pytest.raises(PreconditionError, match="web.fetch_clean"):
        fetch("https://example.org/", client=site.client(), resolve=public)


def test_a_scanned_paper_is_refused(run_dir):
    import pymupdf

    document = pymupdf.open()
    document.new_page()
    site = Site({"https://example.org/s.pdf": pdf_response(document.tobytes())})
    with pytest.raises(PreconditionError, match="no text layer"):
        fetch("https://example.org/s.pdf", client=site.client(), resolve=public)


def test_a_broken_pdf_is_refused(run_dir):
    site = Site({"https://example.org/b.pdf": pdf_response(b"%PDF-1.7 not really")})
    with pytest.raises(PreconditionError, match="not readable"):
        fetch("https://example.org/b.pdf", client=site.client(), resolve=public)


def test_the_same_guards_as_any_fetch(run_dir):
    site = arxiv_site()
    with pytest.raises(PreconditionError, match="not a public address"):
        fetch("1706.03762", client=site.client(), resolve=lambda h, p: ["127.0.0.1"])
    assert site.requests == []
    with pytest.raises(CapabilityError, match="404"):
        fetch("https://example.org/missing.pdf", client=Site({}).client(), resolve=public)


# ------------------------------------------------------------------ the check
def test_the_check_passes_a_real_result_and_catches_a_wrong_one(spec, run_dir):
    result = fetch("1706.03762", client=arxiv_site().client(), resolve=public)
    result = dict(
        result, artifact=str(run_dir / result["artifact"]), pdf=str(run_dir / result["pdf"])
    )
    verification = verify(spec, result, {"paper": "1706.03762"})
    assert verification.passed, verification

    context = CheckContext(spec=spec)
    sections = [dict(s) for s in result["sections"]]
    sections[2]["words"] += 1
    assert not paper_sections_hold(dict(result, sections=sections), {}, context).passed
    assert not paper_sections_hold(dict(result, page_count=7), {}, context).passed
    dropped = [s for s in result["sections"] if s["title"] != "Results"]
    outcome = paper_sections_hold(dict(result, sections=dropped), {}, context)
    assert not outcome.passed and "section(s)" in outcome.reason


# ------------------------------------------------------------------ through the executor
class _Counter(http.server.BaseHTTPRequestHandler):
    hits = 0

    def do_GET(self):  # noqa: N802  the http.server name
        type(self).hits += 1
        self.send_response(200)
        self.send_header("content-type", "application/pdf")
        self.end_headers()
        self.wfile.write(SAMPLE.read_bytes())

    def log_message(self, *args):
        pass


def test_a_local_address_is_refused_through_the_sandbox(spec, tmp_path):
    server = http.server.HTTPServer(("127.0.0.1", 0), _Counter)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/sheep.pdf"
        execution = Executor(runs_root=tmp_path / "runs").execute(spec, {"paper": url})
    finally:
        server.shutdown()
    assert execution.status is ExecutionStatus.PRECONDITION_FAILED
    assert "not a public address" in execution.reason and _Counter.hits == 0


# ------------------------------------------------------------------ from the request
@pytest.mark.parametrize(
    ("request_text", "paper"),
    [
        ("fetch arxiv paper 1706.03762", "arXiv:1706.03762"),
        ("get the sections of arXiv:1706.03762v5", "arXiv:1706.03762v5"),
        ("download https://arxiv.org/abs/1706.03762 and split it", "https://arxiv.org/abs/1706.03762"),
        ("the paper at https://arxiv.org/abs/1706.03762 (arXiv:1706.03762)", "https://arxiv.org/abs/1706.03762"),
        ("fetch hep-th/9901001 from arxiv", "arXiv:hep-th/9901001"),
        ("fetch this paper https://example.org/sheep.pdf", "https://example.org/sheep.pdf"),
    ],
)  # fmt: skip
def test_the_paper_comes_from_the_words(spec, request_text, paper):
    extraction = extract(spec, request_text)
    assert extraction.complete and extraction.params["paper"] == paper


def test_two_papers_are_a_question(spec):
    extraction = extract(spec, "fetch arxiv 1706.03762 and 2401.00001")
    assert "paper" in extraction.missing


def test_a_title_is_not_guessed(spec):
    assert "paper" in extract(spec, "fetch the attention is all you need paper").missing
