"""Read-only search and metadata: arXiv, Hugging Face, GitHub. Never the internet in tests."""

from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools.lookup import (
    arxiv_search,
    gh_repo_info,
    gh_search_repos,
    hf_model_info,
    hf_search,
)
from vesper.verify import verify

FIXTURES = Path(__file__).parent / "fixtures" / "lookup"


def public(host, port):
    return ["93.184.216.34"]  # a public address; nothing is resolved for real


class Site:
    """A MockTransport that serves one fixture and records every request."""

    def __init__(self, body: bytes, content_type: str, status: int = 200):
        self.body, self.content_type, self.status = body, content_type, status
        self.requests: list[httpx.Request] = []

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handle), follow_redirects=False)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(self.status, content=self.body,
                              headers={"content-type": self.content_type})  # fmt: skip


def serve(name: str, content_type: str, status: int = 200) -> Site:
    return Site((FIXTURES / name).read_bytes(), content_type, status)


def run(function, site, **params):
    with site.client() as client:
        return function(**params, client=client, resolve=public)


@pytest.fixture(scope="module")
def registry():
    from test_request_path import RealisticEmbedder

    return Registry.load(embedder=RealisticEmbedder())


# ------------------------------------------------------------------ arXiv
def test_arxiv_search_asks_export_arxiv_and_reads_the_feed(registry):
    site = serve("arxiv_search.xml", "application/atom+xml")
    result = run(arxiv_search, site, query="diffusion models", max_results=5)
    url = urlsplit(str(site.requests[0].url))
    assert url.hostname == "export.arxiv.org"
    query = parse_qs(url.query)
    assert query["search_query"] == ['ti:"diffusion models" OR abs:"diffusion models"']
    assert query["max_results"] == ["5"]
    assert len(site.requests) == 1 and result["matched"].startswith("the words as a phrase")
    assert result["count"] == 2
    first = result["results"][0]
    assert first["title"] == "A Synthetic Study of Diffusion Models for Testing"
    assert first["url"] == "https://arxiv.org/abs/2401.00001v1"
    assert "et al." in first["detail"] and first["published"] == "2024-01-01"
    assert verify(registry.get("arxiv.search"), result, {"query": "x", "max_results": 5}).passed


EMPTY_FEED = (
    b'<?xml version="1.0" encoding="UTF-8"?>'
    b'<feed xmlns="http://www.w3.org/2005/Atom"><title>results</title></feed>'
)


def test_arxiv_falls_back_to_the_words_and_never_requires_one_arxiv_ignores(registry):
    """2026-10-03: "attention is all you need" found 0 papers, because "all:is" was required
    and arXiv's search drops "is". Without a phrase match, the words are searched, minus those,
    after arXiv's three seconds."""
    bodies = [EMPTY_FEED, (FIXTURES / "arxiv_search.xml").read_bytes()]
    requests: list[httpx.Request] = []

    def handle(request):
        requests.append(request)
        return httpx.Response(200, content=bodies.pop(0),
                              headers={"content-type": "application/atom+xml"})  # fmt: skip

    waited: list[float] = []
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        result = arxiv_search("attention is all you need", client=client, resolve=public,
                              pause=waited.append)  # fmt: skip
    asked = [parse_qs(urlsplit(str(r.url)).query)["search_query"][0] for r in requests]
    assert asked == ['ti:"attention is all you need" OR abs:"attention is all you need"',
                     "all:attention AND all:all AND all:you AND all:need"]  # fmt: skip
    assert waited == [3.0] and result["count"] == 2
    assert result["matched"] == "every word: attention all you need"


# ------------------------------------------------------------------ arXiv refusing (2026-10-25)
# The owner's three searches on 2026-10-25 each got 429 on their first request to export.arxiv.org,
# and so did one request 14 minutes later (16 s, no Retry-After): arXiv refusing this network,
# not vesper's pace. Its papers are then found through OpenAlex, which indexes them (arXiv is
# source S4306400194 there), and the result says where they came from.
OPENALEX_ARXIV = {"results": [
    {"id": "https://openalex.org/W2626778328", "display_name": "Attention Is All You Need",
     "publication_year": 2017, "publication_date": "2017-06-12",
     "authorships": [{"author": {"display_name": name}} for name in
                     ("Ashish Vaswani", "Noam Shazeer", "Niki Parmar", "Jakob Uszkoreit")],
     "abstract_inverted_index": {"The": [0], "dominant": [1], "sequence": [2], "models": [3]},
     "locations": [{"source": {"id": "https://openalex.org/S1"},
                    "landing_page_url": "https://x.org/a"},
                   {"source": {"id": "https://openalex.org/S4306400194"},
                    "landing_page_url": "http://arxiv.org/abs/1706.03762"}]},
    {"id": "https://openalex.org/W1", "display_name": "No arXiv place given",
     "publication_year": 2020,
     "locations": [{"source": {"id": "https://openalex.org/S4306400194"},
                    "landing_page_url": "https://example.org/elsewhere"}]},
    # A recent paper's arXiv place is arXiv's DOI (checked live: every newest work's was).
    {"id": "https://openalex.org/W2", "display_name": "A Recent Preprint",
     "publication_date": "2026-10-22",
     "locations": [{"source": {"id": "https://openalex.org/S4306400194"},
                    "landing_page_url": "https://doi.org/10.48550/arxiv.2610.30644"}]},
]}  # fmt: skip


def refusing_arxiv(openalex_status=200, body=OPENALEX_ARXIV):
    asked: list[httpx.Request] = []

    def handle(request):
        asked.append(request)
        if request.url.host == "export.arxiv.org":
            return httpx.Response(429, content=b"Rate exceeded.",
                                  headers={"content-type": "text/plain"})  # fmt: skip
        return httpx.Response(openalex_status, json=body)

    return httpx.Client(transport=httpx.MockTransport(handle)), asked


def test_when_arxiv_refuses_its_papers_are_found_through_openalex(registry):
    client, asked = refusing_arxiv()
    with client:
        result = arxiv_search("attention is all you need", client=client, resolve=public,
                              pause=lambda seconds: None)  # fmt: skip
    paper, recent = result["results"]  # a work without an arXiv address is not listed
    assert (paper["title"], paper["arxiv_id"]) == ("Attention Is All You Need", "1706.03762")
    assert paper["url"] == "https://arxiv.org/abs/1706.03762"
    assert (recent["arxiv_id"], recent["url"]) == ("2610.30644", "https://arxiv.org/abs/2610.30644")
    assert paper["detail"] == "Ashish Vaswani, Noam Shazeer, Niki Parmar et al. (2017-06-12)"
    assert "429" in result["matched"] and "OpenAlex" in result["matched"]
    assert [r.url.host for r in asked] == ["export.arxiv.org", "api.openalex.org"]  # arXiv once
    query = parse_qs(urlsplit(str(asked[1].url)).query)
    assert query["filter"] == ["locations.source.id:S4306400194"]  # arXiv's papers only
    assert query["search"] == ["attention is all you need"]
    assert verify(registry.get("arxiv.search"), result, {"query": "x", "max_results": 10}).passed


def test_a_newest_first_search_stays_newest_first_through_openalex():
    """By date, OpenAlex's ranked search matches too loosely (checked live: the newest works for
    "attention is all you need" held none of its words); its title-and-abstract filter does not."""
    client, asked = refusing_arxiv()
    with client:
        arxiv_search("speculative decoding", client=client, resolve=public, order="newest",
                     pause=lambda seconds: None)  # fmt: skip
    query = parse_qs(urlsplit(str(asked[1].url)).query)
    assert query["sort"] == ["publication_date:desc"] and "search" not in query
    assert query["filter"] == [
        "locations.source.id:S4306400194,title_and_abstract.search:speculative decoding"
    ]


def test_when_arxiv_and_openalex_both_refuse_the_reason_given_is_arxivs():
    from vesper.capabilities.errors import CapabilityError

    client, _ = refusing_arxiv(openalex_status=503)
    with client, pytest.raises(CapabilityError, match="arXiv is refusing.*429.*OpenAlex"):
        arxiv_search("attention is all you need", client=client, resolve=public,
                     pause=lambda seconds: None)  # fmt: skip


def test_what_leaves_names_openalex_too():
    from vesper.capabilities.tools.lookup import arxiv_egress

    hosts = [host for _, host in arxiv_egress("diffusion models")]
    assert hosts[0] == "export.arxiv.org" and "api.openalex.org" in hosts[1]


# ------------------------------------------------------------------ Hugging Face
def test_hf_search_lists_models_and_skips_malformed_ids(registry):
    site = serve("hf_search.json", "application/json")
    result = run(hf_search, site, query="sentence embedding")
    assert urlsplit(str(site.requests[0].url)).hostname == "huggingface.co"
    assert [r["title"] for r in result["results"]] == ["example-org/embed-small",
                                                       "another-org/embed-base"]  # fmt: skip
    assert result["results"][0]["url"] == "https://huggingface.co/example-org/embed-small"
    assert verify(registry.get("hf.search"), result, {"query": "x"}).passed


def test_hf_model_info_reports_licence_and_weight_formats(registry):
    site = serve("hf_model.json", "application/json")
    result = run(hf_model_info, site, model="example-org/embed-small")
    assert str(site.requests[0].url) == "https://huggingface.co/api/models/example-org/embed-small"
    assert result["license"] == "mit" and result["safetensors"] is True
    assert (
        "pickle (pytorch .bin)" in result["weight_formats"] and "onnx" in result["weight_formats"]
    )
    assert verify(
        registry.get("hf.model_info"), result, {"model": "example-org/embed-small"}
    ).passed


def test_a_record_with_no_task_library_or_licence_still_verifies(registry):
    """W12: the Hub gives null for these on real models, and the check refused the whole answer."""
    import json

    record = {
        "id": "example-org/bare",
        "sha": None,
        "pipeline_tag": None,
        "library_name": None,
        "cardData": {},
        "tags": [],
        "siblings": [{"rfilename": "model.safetensors"}],
    }
    site = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, text=json.dumps(record),
                                       headers={"content-type": "application/json"})))  # fmt: skip
    result = hf_model_info(model="example-org/bare", client=site, resolve=public)
    assert verify(registry.get("hf.model_info"), result, {"model": "example-org/bare"}).passed


def test_a_record_for_another_id_fails_its_check(registry):
    site = serve("hf_model.json", "application/json")
    result = run(hf_model_info, site, model="example-org/embed-small")
    verification = verify(registry.get("hf.model_info"), result, {"model": "someone/else"})
    assert not verification.passed and "not 'someone/else'" in verification.diagnosis()


# ------------------------------------------------------------------ GitHub
def test_gh_search_asks_the_api_without_any_credential(registry):
    site = serve("gh_search.json", "application/json")
    result = run(gh_search_repos, site, query="rust web framework", max_results=3)
    request = site.requests[0]
    assert urlsplit(str(request.url)).hostname == "api.github.com"
    assert "authorization" not in request.headers and "cookie" not in request.headers
    assert result["results"][0]["detail"].startswith("5,400 stars; Rust")
    assert result["results"][1]["license"] is None
    assert verify(registry.get("gh.search_repos"), result, {"query": "x", "max_results": 3}).passed


def test_gh_repo_info(registry):
    site = serve("gh_repo.json", "application/json")
    result = run(gh_repo_info, site, repo="example/fast-web")
    assert result["stars"] == 5400 and result["license"] == "MIT" and not result["archived"]
    assert verify(registry.get("gh.repo_info"), result, {"repo": "example/fast-web"}).passed


def test_github_rate_limit_says_so():
    site = Site(b'{"message": "API rate limit exceeded"}', "application/json", status=403)
    with pytest.raises(PreconditionError, match="ten a minute"):
        run(gh_search_repos, site, query="anything")


def test_a_repository_that_does_not_exist():
    site = Site(b'{"message": "Not Found"}', "application/json", status=404)
    with pytest.raises(PreconditionError, match="no public repository"):
        run(gh_repo_info, site, repo="nobody/nothing")


# ------------------------------------------------------------------ what never leaves
def test_search_words_carrying_an_email_never_leave():
    site = serve("gh_search.json", "application/json")
    with pytest.raises(PreconditionError):
        run(gh_search_repos, site, query="repos by someone@example.com")
    assert site.requests == []


@pytest.mark.parametrize("bad", ["../etc/passwd", "no-slash", "a/b/c", "https://github.com/x/y"])
def test_only_an_owner_name_id_is_asked_for(bad):
    site = serve("gh_repo.json", "application/json")
    with pytest.raises(PreconditionError):
        run(gh_repo_info, site, repo=bad)
    assert site.requests == []


def test_listing_links_must_stay_on_the_sources_host(registry):
    item = {"title": "a/b", "url": "https://evil.example/a/b", "detail": ""}
    result = {"query": "x", "source": "github", "count": 1, "results": [item]}
    verification = verify(registry.get("gh.search_repos"), result, {"query": "x"})
    assert not verification.passed and "links outside github.com" in verification.diagnosis()


# ------------------------------------------------------------------ reaching them
@pytest.mark.parametrize(
    ("text", "capability"),
    [
        ("search arxiv for papers about diffusion models", "arxiv.search"),
        ("search github for rust web frameworks", "gh.search_repos"),
        ("find embedding models on hugging face", "hf.search"),
        ("search hugging face for speech models", "hf.search"),
    ],
)
def test_triggers_reach_the_right_tool(registry, text, capability):
    assert [spec.id for spec in registry.triggers(text)] == [capability]


@pytest.mark.parametrize(
    "text",
    [
        "search my files for github notes",
        "fetch arxiv paper 1706.03762",
        "clone the requests repository from github",
        "how do I upload a model to hugging face",
    ],
)
def test_triggers_do_not_fire_where_they_do_not_belong(registry, text):
    fired = {spec.id for spec in registry.triggers(text)}
    assert not fired & {"arxiv.search", "gh.search_repos", "hf.search"}


# ------------------------------------------------------------------ intent.needs
def test_a_lookup_of_a_named_thing_is_not_offered_without_a_name(registry):
    from test_request_path import RealisticEmbedder
    from vesper.core.resolver import Resolver

    resolver = Resolver(registry)
    embed = RealisticEmbedder().embed
    unnamed = resolver.resolve("clone the flask repository from github", embed(["x"])[0])
    offered = {match.spec.id for match in unnamed.candidates}
    assert "gh.repo_info" not in offered
    assert "names no owner/name" in unnamed.reason or unnamed.verdict.value == "dispatch"
    named = resolver.resolve("tell me about pallets/flask on github", embed(["y"])[0])
    assert "gh.repo_info" in {match.spec.id for match in named.candidates}


def test_needs_must_name_a_words_only_parameter():
    from vesper.capabilities.spec import CapabilitySpec, SpecError

    data = {
        "id": "x.y", "version": "1.0.0", "class": "TOOL", "status": "ACTIVE",
        "intent": {"description": "d", "examples": ["a", "b", "c"], "needs": ["folder"]},
        "input_schema": {"type": "object", "required": ["folder"], "properties": {
            "folder": {"type": "string", "format": "dir-path"}}},
        "output_schema": {"type": "object", "properties": {}},
        "side_effects": "NONE", "reversible": True, "confirmation": "AUTO",
        "cost_model": {"money_usd": 0.0}, "verifier": ["output_matches_schema"],
        "handler": {"entrypoint": "vesper.capabilities.tools.text:diff_and_merge"},
    }  # fmt: skip
    with pytest.raises(SpecError, match="read from the words alone"):
        CapabilitySpec.from_mapping(data)


@pytest.mark.parametrize(
    ("text", "query"),
    [
        ("search arxiv for papers about diffusion models", "diffusion models"),
        ("search github for repos about rust web frameworks", "rust web frameworks"),
        ('find "speech to text" models on hugging face', "speech to text"),
        ("look for python libraries for pdf parsing on github", "python libraries for pdf parsing"),
        ("search arxiv please", None),
        # 2026-10-25, the owner's words: what a thing is called is the search, never "called".
        ("search on arxiv for paper called attention is all you need", "attention is all you need"),
        ("find the paper titled attention is all you need on arxiv", "attention is all you need"),
        ("search github for a repo named vesper", "vesper"),
    ],
)
def test_what_to_search_for_is_read_never_guessed(text, query):
    from vesper.core.parameters import _query

    assert _query(text) == query


@pytest.mark.parametrize(
    ("text", "ids"),
    [
        ("info on https://github.com/pallets/flask", ["pallets/flask"]),
        ("what is Qwen/Qwen2.5-1.5B-Instruct", ["Qwen/Qwen2.5-1.5B-Instruct"]),
        ("open docs/readme.md", []),
        ("compare torvalds/linux and rust-lang/rust", ["torvalds/linux", "rust-lang/rust"]),
        # The owner's report (2026-10-03): typed without a scheme, as people actually write it.
        ("clone github.com/pytorch/pytorch into my projects folder", ["pytorch/pytorch"]),
        ("clone www.github.com/pytorch/pytorch.git", ["pytorch/pytorch"]),
        ("download huggingface.co/Qwen/Qwen2.5-1.5B-Instruct", ["Qwen/Qwen2.5-1.5B-Instruct"]),
        # Still never a false match on a word that merely contains "github"/"huggingface":
        # no owner/name boundary is readable around a domain glued onto another word either.
        ("read mygithub.com/owner/name", []),
        # Phase 5 review: a subdomain or a reserved site page is not a repository.
        ("look at gist.github.com/someone/0a1b2c3d4e", []),
        ("see docs.github.com/en/get-started for details", []),
        ("open huggingface.co/datasets/owner/name", []),
        ("https://github.com/orgs/pallets/repositories", []),
        ("https://www.github.com/pallets/flask", ["pallets/flask"]),
    ],
)
def test_owner_names_are_read_and_a_file_path_is_not_one(text, ids):
    from vesper.core.parameters import _repo_ids

    assert _repo_ids(text) == ids
