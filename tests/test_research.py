"""The research radar (2026-10-17, feature 2 of the engineer features): research.digest,
research.follow, research.unfollow, research.topics, arxiv.search newest first, and the slice.

Never the internet: arXiv, Hugging Face and GitHub answer from a MockTransport, with dates made
relative to today so the radar's windows are exercised as they run. The store is scratch
(conftest's never_the_owners_research)."""

import json
import re
from datetime import UTC, datetime, timedelta
from xml.sax.saxutils import escape

import httpx
import pytest

from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.tools import research
from vesper.core import researchwords as rw
from vesper.memory.research import ResearchStore, default_path


def public(host, port):
    return ["93.184.216.34"]  # a public address; nothing is resolved for real


def day(offset: int) -> str:
    return (datetime.now(UTC).date() - timedelta(days=offset)).isoformat()


def paper(arxiv_id, title, summary, offset=1, authors=("Ada Lovelace", "Alan Turing")):
    return {"id": arxiv_id, "title": title, "summary": summary, "date": day(offset),
            "authors": list(authors)}  # fmt: skip


ARXIV = [
    paper(
        "2610.00001",
        "Faster Speculative Decoding with Tree Drafts",
        "We study speculative decoding for large language models and propose tree drafts.",
    ),
    paper("2610.00002", "Sparse Experts at Scale", "A mixture of experts model with 64 experts."),
    paper(
        "2609.00003",
        "An Old Speculative Decoding Paper",
        "Speculative decoding, revisited.",
        offset=20,
    ),  # outside the 7 days
]
DAILY = [
    {"paper": {"id": "2610.00001", "title": "Faster Speculative Decoding with Tree Drafts",
               "summary": "We study speculative decoding.", "upvotes": 12,
               "submittedOnDailyAt": f"{day(0)}T00:00:00.000Z",
               "authors": [{"name": "Ada Lovelace"}]}},
    {"paper": {"id": "2610.00009", "title": "Draft Models for Speculative Decoding",
               "summary": "Small draft models make speculative decoding cheap.", "upvotes": 30,
               "submittedOnDailyAt": f"{day(1)}T00:00:00.000Z", "authors": []}},
    {"paper": {"id": "2610.00010", "title": "A Protein Folding Model",
               "summary": "Proteins fold.", "upvotes": 99,
               "submittedOnDailyAt": f"{day(0)}T00:00:00.000Z", "authors": []}},
]  # fmt: skip
RELEASES = [
    {"tag_name": "v0.12.0", "name": "v0.12.0", "draft": False, "prerelease": False,
     "html_url": "https://github.com/vllm-project/vllm/releases/tag/v0.12.0",
     "published_at": f"{day(2)}T10:00:00Z"},
    {"tag_name": "v0.13.0rc1", "name": "Release candidate", "draft": False, "prerelease": True,
     "html_url": "https://github.com/vllm-project/vllm/releases/tag/v0.13.0rc1",
     "published_at": f"{day(1)}T10:00:00Z"},
    {"tag_name": "v0.14.0", "name": "", "draft": True, "prerelease": False,
     "html_url": "https://github.com/vllm-project/vllm/releases/tag/v0.14.0",
     "published_at": f"{day(0)}T10:00:00Z"},
    {"tag_name": "v0.9.0", "name": "", "draft": False, "prerelease": False,
     "html_url": "https://github.com/vllm-project/vllm/releases/tag/v0.9.0",
     "published_at": f"{day(60)}T10:00:00Z"},  # outside the 30 days
]  # fmt: skip


def feed(papers) -> bytes:
    entries = "".join(
        f"<entry><id>http://arxiv.org/abs/{p['id']}v1</id>"
        f"<published>{p['date']}T17:00:00Z</published><title>{escape(p['title'])}</title>"
        f"<summary>{escape(p['summary'])}</summary>"
        + "".join(f"<author><name>{escape(a)}</name></author>" for a in p["authors"])
        + "</entry>"
        for p in papers
    )
    return (
        f'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">{entries}</feed>'.encode()
    )


def terms(group: str) -> list[str]:
    """The words one OR-group of an arXiv query asks an abstract for: abs:word, abs:"a phrase",
    all:word (a title-only part asks nothing of the abstract)."""
    found = []
    for phrase, word, every in re.findall(r'abs:"([^"]+)"|abs:([\w.]+)|all:([\w.]+)', group):
        found.extend((phrase or word or every).lower().split())
    return found


class Sources:
    """arXiv, Hugging Face and GitHub as recorded answers; every request kept."""

    def __init__(self, arxiv=ARXIV, daily=DAILY, releases=RELEASES):
        self.arxiv, self.daily, self.releases = arxiv, daily, releases
        self.failing: dict[str, int] = {}
        self.requests: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        host = request.url.host
        if host in self.failing:
            return httpx.Response(self.failing[host])
        if host == "export.arxiv.org":  # as arXiv: the papers whose abstract holds a group's words
            query = request.url.params["search_query"].split(" AND (cat:")[0]
            groups = [terms(g) for g in query.split(" OR ")]
            found = [p for p in self.arxiv if any(
                g and all(w in p["summary"].lower() for w in g) for g in groups)]  # fmt: skip
            return httpx.Response(200, content=feed(found),
                                  headers={"content-type": "application/atom+xml"})  # fmt: skip
        if host == "huggingface.co":
            return httpx.Response(200, json=self.daily)
        if host == "api.github.com":
            return httpx.Response(200, json=self.releases)
        return httpx.Response(404)

    def client(self, accept):
        return httpx.Client(transport=httpx.MockTransport(self.handle), follow_redirects=False)

    def to(self, host):
        return [r for r in self.requests if r.url.host == host]


@pytest.fixture
def sources(monkeypatch):
    found = Sources()
    monkeypatch.setattr(research, "client_factory", found.client)
    monkeypatch.setattr(research, "resolver", public)
    return found


def follow_all(*things):
    for thing in things:
        research.follow(thing)


# ------------------------------------------------------------------ the words
@pytest.mark.parametrize(("words", "followed"), [
    ("follow papers on speculative decoding", "speculative decoding"),
    ("track new research about KV cache compression", "KV cache compression"),
    ("keep me posted on papers about RAG please", "RAG"),
    ("follow diffusion research", "diffusion"),
    ("add mixture of experts to my research topics", "mixture of experts"),
    ("watch releases of vllm-project/vllm", "vllm-project/vllm"),
    ("follow huggingface/transformers releases", "huggingface/transformers"),
    ("tell me when ggml-org/llama.cpp has a new release", "ggml-org/llama.cpp"),
    ("follow the instructions in the readme", None), ("follow up on my email", None),
    ("stop following me", None), ("watch this video on youtube", None),
    ("follow me on twitter", None), ("follow papers on it", None),
    ("follow huggingface/transformers", None),  # a repository only with "releases"
])  # fmt: skip
def test_following_is_said_with_papers_research_or_releases(words, followed):
    assert rw.follow(words) == followed


@pytest.mark.parametrize(("words", "stopped"), [
    ("stop following papers on speculative decoding", "speculative decoding"),
    ("unfollow diffusion research", "diffusion"),
    ("remove mixture of experts from my research topics", "mixture of experts"),
    ("stop watching releases of vllm-project/vllm", "vllm-project/vllm"),
    ("stop following me", None), ("unfollow him", None), ("stop watching the video", None),
])  # fmt: skip
def test_stopping_mirrors_following(words, stopped):
    assert rw.unfollow(words) == stopped


@pytest.mark.parametrize(("words", "digest", "listed"), [
    ("what's new in my research areas", True, False), ("any new papers on my topics", True, False),
    ("research digest", True, False), ("anything new from the repos I watch", True, False),
    ("catch me up on my research", True, False), ("what's new on my research radar", True, False),
    ("what's new", False, False), ("what's new in AI", False, False),
    ("find the latest papers on speculative decoding", False, False),
    ("give me my briefing", False, False), ("research briefing", False, False),
    ("what research topics do I follow", False, True), ("which repos am I watching", False, True),
    ("what's on my research radar", False, True), ("what are my reminders", False, False),
])  # fmt: skip
def test_the_digest_and_the_list_are_asked_for_what_is_followed(words, digest, listed):
    assert (rw.digest_asked(words) is not None) is digest
    assert (rw.topics_asked(words) is not None) is listed


@pytest.mark.parametrize(("words", "newest"), [
    ("find the latest papers on speculative decoding", True),
    ("any recent research papers on lora", True), ("find me some new preprints about rag", True),
    ("search arxiv for papers about diffusion", False),
    ("search arxiv for new york city traffic", False),
])  # fmt: skip
def test_a_search_asks_for_the_newest_in_its_words(words, newest):
    assert (rw.newest(words) == "newest") is newest


# ------------------------------------------------------------------ the word rule
def test_every_word_of_an_alternative_must_be_there():
    have = research.words("Draft models for speculative-decoding of LLMs")
    assert research.matches("speculative decoding", have)
    assert research.matches("LLM drafts", have)  # singular and plural are one word
    assert not research.matches("speculative sampling", have)
    assert research.matches("speculative sampling, draft models", have)  # either alternative
    assert research.alternatives("RLHF and preference optimization") == [
        ["rlhf", "preference", "optimization"]
    ]  # "and" asks for both
    assert research.alternatives("RAG / retrieval-augmented generation") == [
        ["rag"],
        ["retrieval", "augmented", "generation"],
    ]


def test_one_arxiv_search_for_every_topic_in_ai_categories():
    terms = research.arxiv_terms(["speculative decoding", "LoRA", "lora"])
    assert terms.startswith("((abs:speculative AND abs:decoding) OR abs:lora) AND (cat:cs.AI")
    assert "cat:stat.ML" in terms and terms.count("abs:lora") == 1


# ------------------------------------------------------------------ following
def test_following_keeps_a_topic_or_a_repository(sources):
    first = research.follow("speculative decoding")
    assert first["new"] and isinstance(first["follow_id"], int)
    assert first["said"] == 'Following papers on "speculative decoding".'
    again = research.follow("Speculative  Decoding")
    assert not again["new"] and "follow_id" not in again  # forget must not take the first
    repo = research.follow("vllm-project/vllm")
    assert repo["followed"] == "releases of vllm-project/vllm"
    with ResearchStore(default_path()) as store:
        assert [(f.kind, f.value) for f in store.follows()] == [
            ("topic", "speculative decoding"),
            ("repo", "vllm-project/vllm"),
        ]
    assert sources.requests == []  # following sends nothing


def test_a_personal_topic_is_never_followed_and_a_long_one_is_said_to_miss():
    with pytest.raises(PreconditionError, match="sent to arXiv"):
        research.follow("my diabetes treatment")
    long = research.follow("efficient LLM inference and serving")
    assert "two or three words catches the most" in long["note"]


def test_stopping_names_one_follow_or_asks():
    follow_all("speculative decoding", "speculative sampling", "mixture of experts")
    assert research.unfollow("mixture of experts")["unfollowed"] == 'papers on "mixture of experts"'
    with pytest.raises(PreconditionError, match="could be"):
        research.unfollow("speculative")
    with pytest.raises(PreconditionError, match="you do not follow"):
        research.unfollow("diffusion")
    assert research.unfollow("sampling")["unfollowed"] == 'papers on "speculative sampling"'


def test_the_list_says_what_is_followed():
    assert research.topics()["following"] == []
    follow_all("speculative decoding", "vllm-project/vllm")
    found = research.topics()
    assert found["following"] == ['papers on "speculative decoding"',
                                  "releases of vllm-project/vllm"]  # fmt: skip
    assert found["last_digest"] == "never"


# ------------------------------------------------------------------ the digest
def test_nothing_followed_is_said():
    with pytest.raises(PreconditionError, match="you follow no research topics"):
        research.digest()


def test_the_digest_lists_what_is_new_once(sources):
    follow_all("speculative decoding", "mixture of experts", "vllm-project/vllm")
    found = research.digest()
    titles = [p["title"] for p in found["papers"]]
    # Hugging Face's picks first (most upvoted), then the newest; the protein paper matches no
    # topic, the 20-day-old one is outside the week
    assert titles == [
        "Draft Models for Speculative Decoding",
        "Faster Speculative Decoding with Tree Drafts",
        "Sparse Experts at Scale",
    ]
    both = found["papers"][1]
    assert "12 upvotes on Hugging Face" in both["detail"] and "Ada Lovelace" in both["detail"]
    assert [r["title"] for r in found["releases"]] == ["vllm-project/vllm v0.13.0rc1",
                                                       "vllm-project/vllm v0.12.0"]  # fmt: skip
    assert "a pre-release" in found["releases"][0]["detail"]  # the draft never, 60 days ago never
    assert found["count"] == 5 and found["problems"] == []
    assert found["note"].startswith("Following 2 topics and 1 repository; in the last 7 days: "
                                    "3 new papers and 2 new releases.")  # fmt: skip
    assert found["said"].startswith("3 new papers in the last 7 days: Draft Models for "
                                    "Speculative Decoding;")  # fmt: skip
    query = sources.to("export.arxiv.org")[0].url.params["search_query"]
    assert "abs:speculative AND abs:decoding" in query and "cat:cs.LG" in query
    assert sources.to("export.arxiv.org")[0].url.params["sortBy"] == "submittedDate"
    assert len(sources.to("huggingface.co")) == 1 and len(sources.to("api.github.com")) == 1
    again = research.digest()  # within six hours: the kept listing, and nothing new
    assert again["count"] == 0 and again["said"].startswith("Nothing new on your research radar")
    assert len(sources.requests) == 3


def test_a_new_follow_fetches_again(sources):
    follow_all("speculative decoding")
    research.digest()
    research.follow("mixture of experts")
    found = research.digest()
    assert [p["title"] for p in found["papers"]] == ["Sparse Experts at Scale"]
    assert len(sources.to("export.arxiv.org")) == 2


def test_a_source_that_fails_is_said_and_the_rest_given(sources):
    sources.failing["export.arxiv.org"] = 503
    follow_all("speculative decoding", "vllm-project/vllm")
    found = research.digest()
    assert [p["title"] for p in found["papers"]] == [
        "Draft Models for Speculative Decoding",
        "Faster Speculative Decoding with Tree Drafts",
    ]
    assert any(p.startswith("arXiv could not be read") for p in found["problems"])
    assert "Not read: arXiv could not be read" in found["note"]


def test_a_listing_every_source_failed_for_is_not_kept(sources):
    for host in ("export.arxiv.org", "huggingface.co", "api.github.com"):
        sources.failing[host] = 503
    follow_all("speculative decoding")
    assert research.digest()["count"] == 0
    with ResearchStore(default_path()) as store:
        assert store.state("listing") is None


def test_a_personal_topic_never_leaves_even_if_kept_before(sources):
    with ResearchStore(default_path()) as store:  # a follow kept by an older rule
        store.follow("topic", "my diabetes treatment")
    found = research.digest()
    assert found["problems"] and sources.to("export.arxiv.org") == []


# ------------------------------------------------------------------ the checks
def test_the_checks_read_the_store_back(sources):
    from vesper.verify.checks.research import (
        research_digest_holds,
        research_follow_kept,
        research_topics_hold,
        research_unfollowed,
    )

    kept = research.follow("speculative decoding")
    assert research_follow_kept(kept, {}, None).passed
    assert not research_follow_kept({**kept, "followed": "papers on x"}, {}, None).passed
    found = research.digest()
    assert research_digest_holds(found, {}, None).passed
    assert not research_digest_holds({**found, "count": 9}, {}, None).passed
    with ResearchStore(default_path()) as store:
        store.conn.execute("DELETE FROM seen")
        store.conn.commit()
    assert not research_digest_holds(found, {}, None).passed  # not marked seen
    assert research_topics_hold(research.topics(), {}, None).passed
    gone = research.unfollow("speculative decoding")
    assert research_unfollowed(gone, {}, None).passed


# ------------------------------------------------------------------ the morning, forget, voice
def test_the_morning_counts_and_marks_nothing_seen(sources):
    assert research.morning_line() == ""  # nothing followed
    follow_all("speculative decoding", "vllm-project/vllm")
    assert research.morning_line() == "On your research radar: 2 new papers and 2 new releases."
    assert research.digest()["count"] == 4  # the briefing marked none of them seen


def test_the_briefing_says_the_radar(monkeypatch):
    from vesper.core import morning

    day = morning.gather(datetime(2026, 10, 17, 8, 0), session_factory=lambda: None,
                         reminders=lambda: None, runs=lambda: None, offline=False,
                         research=lambda: "On your research radar: 2 new papers.")  # fmt: skip
    assert day.research == "On your research radar: 2 new papers."
    assert "On your research radar: 2 new papers." in morning.compose(day)
    quiet = morning.gather(datetime(2026, 10, 17, 8, 0), reminders=lambda: None,
                           runs=lambda: None, offline=True,
                           research=lambda: pytest.fail("offline: no fetch"))  # fmt: skip
    assert quiet.research == ""


def test_forget_reaches_a_follow_and_voice_says_the_digest(sources):
    from vesper.core.voice import spoken_result
    from vesper.safety.derived import remove_all, stores

    kept = research.follow("speculative decoding")
    assert remove_all(stores(), [json.dumps(kept)], None) == {"research topics it followed": 1}
    assert research.topics()["following"] == []
    research.follow("speculative decoding")
    found = research.digest()
    assert spoken_result(found) == found["said"]


# ------------------------------------------------------------------ arxiv.search newest first
def test_a_search_for_the_latest_asks_arxiv_for_the_newest(sources):
    from vesper.capabilities.tools.lookup import arxiv_search

    with sources.client("application/atom+xml") as client:
        newest = arxiv_search("speculative decoding", client=client, resolve=public,
                              pause=lambda seconds: None, order="newest")  # fmt: skip
        plain = arxiv_search("speculative decoding", client=client, resolve=public,
                             pause=lambda seconds: None)  # fmt: skip
    sent = [r.url.params["sortBy"] for r in sources.to("export.arxiv.org")]
    assert sent == ["submittedDate", "relevance"]
    assert newest["matched"].endswith("newest first") and not plain["matched"].endswith("first")
    with pytest.raises(PreconditionError, match="not an order"):
        arxiv_search("x", order="oldest")


# ------------------------------------------------------------------ the slice and the command
def test_the_slice_measures_the_radar_s_own_rule():
    from vesper.eval.research import word_rule

    found = word_rule()
    assert (found["shown"], found["right"], found["positives"]) == (35, 32, 62)


def test_the_slice_scores_similarity_pairs():
    from fakes import FakeEmbedder
    from vesper.eval.research import chosen, pairs, table

    scored = pairs(FakeEmbedder())
    assert len(scored) == 12 * 70 and sum(labelled for _, labelled in scored) == 62
    rows = table(scored)
    assert rows[0]["threshold"] == 0.60 and all(0 <= r["precision"] <= 1 for r in rows)
    assert (
        chosen([{"right": 0, "precision": 1.0}, {"right": 3, "precision": 0.95, "threshold": 0.8}])[
            "threshold"
        ]
        == 0.8
    )


def test_the_command(capsys, sources):
    from vesper.cli.main import main

    assert main(["research", "follow", "speculative", "decoding"]) == 0
    assert main(["research"]) == 0
    assert main(["research", "digest"]) == 0
    assert main(["research", "unfollow", "nothing", "like", "this"]) == 1
    out = capsys.readouterr().out
    assert 'Following papers on "speculative decoding".' in out
    assert "Draft Models for Speculative Decoding" in out
    assert "Not done: you do not follow" in out


@pytest.mark.parametrize(("words", "query", "order"), [
    ("search arxiv for the newest papers on state space models", "state space models", "newest"),
    ("search arxiv for recent papers on lora", "lora", "newest"),
    ("search arxiv for new papers about model merging", "model merging", "newest"),
    ("search arxiv for papers about diffusion", "diffusion", None),
])  # fmt: skip
def test_how_recent_is_the_order_never_the_query(words, query, order):
    from vesper.capabilities.registry import Registry
    from vesper.core.parameters import extract

    found = extract(Registry.load().get("arxiv.search"), words)
    assert found.params.get("query") == query and found.params.get("order") == order


def test_new_stays_in_a_query_unless_a_kind_of_thing_follows():
    from vesper.core.parameters import _query

    assert _query("search github for new york city maps") == "new york city maps"


def test_a_title_that_holds_the_topic_comes_first(monkeypatch):
    popular = {
        "paper": {
            "id": "2610.00077",
            "title": "Agents That Plan Ahead",
            "summary": "Planning; we also use speculative decoding for speed.",
            "upvotes": 50,
            "submittedOnDailyAt": f"{day(0)}T00:00:00.000Z",
        }
    }
    found = Sources(daily=[*DAILY, popular])
    monkeypatch.setattr(research, "client_factory", found.client)
    monkeypatch.setattr(research, "resolver", public)
    research.follow("speculative decoding")
    titles = [p["title"] for p in research.digest()["papers"]]
    assert titles == [
        "Draft Models for Speculative Decoding",
        "Faster Speculative Decoding with Tree Drafts",
        "Agents That Plan Ahead",
    ]
