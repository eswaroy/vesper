"""paper.download: a paper's PDF, saved exactly as published, into a folder the person chose.

No network: arXiv's record and its PDF are served by a ``MockTransport``, the same fixture
(``tests/paper_fixture.py``) ``paper.fetch``'s own tests use.
"""

from pathlib import Path

import httpx
import pytest

from vesper.capabilities.actions.filesystem import PlanError
from vesper.capabilities.actions.papers import download_paper
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools.paper import ARXIV
from vesper.core.executor import Executor
from vesper.core.parameters import extract
from vesper.core.resolver import Resolver, Verdict
from vesper.safety.undo import UndoJournal
from vesper.verify.checks.actions import paper_download_is_the_paper_asked

SAMPLE = Path(__file__).parent / "fixtures" / "paper_sample.pdf"
PUBLIC = ["93.184.216.34"]


def public(host, port):
    return PUBLIC


def atom(title="Counting Sheep at Scale") -> bytes:
    entry = f"<entry><id>x</id><title>{title}</title></entry>" if title else ""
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
    return Site({
        f"{ARXIV}/api/query": httpx.Response(
            200, content=atom() if record is None else record,
            headers={"content-type": "application/atom+xml; charset=utf-8"},
        ),
        f"{ARXIV}/pdf/": pdf_response(pdf or SAMPLE.read_bytes()),
    })  # fmt: skip


@pytest.fixture
def folder(tmp_path):
    target = tmp_path / "papers"
    target.mkdir()
    return target


@pytest.fixture
def journal(tmp_path):
    with UndoJournal(tmp_path / "undo", trash=lambda p: None) as opened:
        yield opened


@pytest.fixture(scope="module")
def spec():
    return Registry.load().get("paper.download")


# ------------------------------------------------------------------ the plan (read-only)
def test_the_plan_names_an_arxiv_paper_by_title(folder):
    site = arxiv_site()
    plan = download_paper.plan("1706.03762", str(folder), client=site.client(), resolve=public)
    assert plan.title == "Counting Sheep at Scale"
    assert plan.target == folder / "counting-sheep-at-scale.pdf"
    assert not plan.target.exists()


def test_a_bare_pdf_address_is_named_from_its_own_url(folder):
    plan = download_paper.plan("https://example.org/notes/paper.pdf", str(folder))
    assert plan.target == folder / "paper.pdf"
    assert plan.title == ""


def test_a_pdf_address_with_no_clear_name_falls_back(folder):
    plan = download_paper.plan("https://example.org/download?id=42", str(folder))
    assert plan.target == folder / "downloaded-paper.pdf"


def test_plan_refusals(folder):
    site = arxiv_site()
    (folder / "counting-sheep-at-scale.pdf").write_bytes(b"x")
    with pytest.raises(PlanError, match="already exists"):
        download_paper.plan("1706.03762", str(folder), client=site.client(), resolve=public)
    with pytest.raises(PlanError, match="does not exist"):
        download_paper.plan("https://example.org/p.pdf", str(folder / "missing"))
    with pytest.raises(PlanError, match="not an arXiv"):
        download_paper.plan("not a paper reference", str(folder))


# ------------------------------------------------------------------ apply
def test_apply_writes_exactly_the_fetched_bytes(folder, journal):
    site = arxiv_site()
    plan = download_paper.plan("1706.03762", str(folder), client=site.client(), resolve=public)
    result = download_paper.apply(
        plan, journal=journal, trace_id="t1", client=site.client(), resolve=public
    )
    assert result["planned"] == 1 and result["skipped"] == []
    target = Path(result["path"])
    assert target == plan.target and target.read_bytes() == SAMPLE.read_bytes()
    assert result["bytes"] == len(SAMPLE.read_bytes())
    assert result["title"] == "Counting Sheep at Scale"


def test_apply_refuses_if_the_target_appeared_since_planning(folder, journal):
    site = arxiv_site()
    plan = download_paper.plan("1706.03762", str(folder), client=site.client(), resolve=public)
    plan.target.write_bytes(b"already here")
    with pytest.raises(PlanError, match="already exists"):
        download_paper.apply(
            plan, journal=journal, trace_id="t1", client=site.client(), resolve=public
        )


def test_a_non_pdf_response_is_refused(folder, journal):
    site = Site({
        f"{ARXIV}/api/query": httpx.Response(
            200, content=atom(), headers={"content-type": "application/atom+xml"}
        ),
        f"{ARXIV}/pdf/": httpx.Response(200, content=b"<html>nope</html>",
                                          headers={"content-type": "text/html"}),
    })  # fmt: skip
    plan = download_paper.plan("1706.03762", str(folder), client=site.client(), resolve=public)
    from vesper.capabilities.errors import PreconditionError

    with pytest.raises(PreconditionError, match="not a PDF"):
        download_paper.apply(
            plan, journal=journal, trace_id="t1", client=site.client(), resolve=public
        )


# ------------------------------------------------------------------ the verifier
def test_the_check_confirms_the_file_matches_what_was_fetched(folder, journal):
    site = arxiv_site()
    plan = download_paper.plan("1706.03762", str(folder), client=site.client(), resolve=public)
    result = download_paper.apply(
        plan, journal=journal, trace_id="t1", client=site.client(), resolve=public
    )
    outcome = paper_download_is_the_paper_asked(result, {}, None)
    assert outcome.passed


def test_the_check_catches_a_tampered_file(folder, journal):
    site = arxiv_site()
    plan = download_paper.plan("1706.03762", str(folder), client=site.client(), resolve=public)
    result = download_paper.apply(
        plan, journal=journal, trace_id="t1", client=site.client(), resolve=public
    )
    Path(result["path"]).write_bytes(b"not the paper anymore")
    outcome = paper_download_is_the_paper_asked(result, {}, None)
    assert not outcome.passed and "does not match" in outcome.reason


# ------------------------------------------------------------------ through the executor
def test_through_the_executor(folder, journal, tmp_path, spec, monkeypatch):
    from vesper.capabilities.actions import papers as papers_module

    site = arxiv_site()
    monkeypatch.setattr(papers_module.web, "open_client", lambda accept: site.client())
    monkeypatch.setattr(papers_module.web, "_addresses", lambda host, port: PUBLIC)
    executor = Executor(runs_root=tmp_path / "runs")
    params = {"paper": "1706.03762", "folder": str(folder)}
    planned = executor.plan_action(spec, params)
    assert planned.planned, planned.reason
    execution = executor.execute(spec, params, journal=journal, trace_id="t1", plan=planned.plan)
    assert execution.succeeded, execution.reason


# ------------------------------------------------------------------ resolution
@pytest.fixture(scope="module")
def fake_embed_registry():
    from test_request_path import RealisticEmbedder

    embedder = RealisticEmbedder()
    return Registry.load(embedder=embedder), embedder.embed


@pytest.mark.parametrize(
    "text",
    [
        "download arxiv paper 1706.03762 and save it to my downloads",
        "download arxiv 1706.03762 and save it in D:\\Papers",
        "get the pdf of arXiv:2310.06825 and put it in my documents",
        "download the pdf at https://example.org/paper.pdf into my downloads folder",
    ],
)
def test_the_requests_dispatch_to_paper_download_by_trigger(text):
    registry = Registry.load()
    resolution = Resolver(registry).resolve(text, None)
    assert resolution.verdict is Verdict.DISPATCH and resolution.capability.id == "paper.download"


def test_paper_fetch_still_dispatches_without_a_destination():
    registry = Registry.load()
    resolution = Resolver(registry).resolve("fetch arxiv paper 1706.03762", None)
    assert resolution.verdict is Verdict.DISPATCH and resolution.capability.id == "paper.fetch"


def test_splitting_into_sections_never_reaches_paper_download(fake_embed_registry):
    registry, embed = fake_embed_registry
    text = "download this arxiv paper and split it into sections"
    resolution = Resolver(registry).resolve(text, embed([text])[0])
    assert resolution.capability is None or resolution.capability.id != "paper.download"


# ------------------------------------------------------------------ from the request
def test_extraction_reads_the_paper_and_the_folder(folder):
    registry = Registry.load()
    spec = registry.get("paper.download")
    extraction = extract(
        spec, f'download arxiv paper 1706.03762 and save it to "{folder}"', cwd=folder
    )
    assert extraction.params == {"paper": "arXiv:1706.03762", "folder": str(folder)}


def test_an_arxiv_lookup_failure_is_a_planning_refusal(folder):
    site = Site({f"{ARXIV}/api/query": httpx.Response(500)})
    with pytest.raises(PlanError, match="answered 500"):
        download_paper.plan("1706.03762", str(folder), client=site.client(), resolve=public)


def test_the_plan_names_its_one_change_for_the_gate(folder):
    site = arxiv_site()
    plan = download_paper.plan("1706.03762", str(folder), client=site.client(), resolve=public)
    (change,) = plan.changes
    assert change.operation == "create" and change.target == plan.target
    assert "Counting Sheep at Scale" in change.describe() and str(plan.target) in change.describe()


def test_the_applied_change_reports_its_real_size(folder, journal):
    site = arxiv_site()
    plan = download_paper.plan("1706.03762", str(folder), client=site.client(), resolve=public)
    result = download_paper.apply(
        plan, journal=journal, trace_id="t1", client=site.client(), resolve=public
    )
    (applied,) = result["applied"]
    assert applied["bytes"] == len(SAMPLE.read_bytes()) and applied["operation"] == "create"
