"""W10: research briefs and current evidence, by rules. Synthetic papers, scratch stores, no
network: the sources are recorded, and no model is called here (the acceptance harness drives
the whole path with a scripted model: tests/test_eval_research_briefs.py)."""

from datetime import date
from pathlib import Path

import httpx
import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.models import brief as brief_model
from vesper.capabilities.smoke import _routes
from vesper.capabilities.tools import briefs
from vesper.core import briefwords, evidence, freshness
from vesper.eval import research_briefs
from vesper.eval import research_sources as sources
from vesper.verify.checks import research as checks

PUBLIC = ["93.184.216.34"]


# ------------------------------------------------------------------ evidence rules
PASSAGE = (
    "We propose speculative decoding with a small draft model, which speeds up inference "
    "by 2.5x without changing outputs, at a cost of 12% more memory."
)


@pytest.mark.parametrize(
    ("claim", "held"),
    [
        ("Speculative decoding speeds up inference by 2.5x [1]", True),
        ("The draft model costs 12 percent more memory [1]", True),
        ("Speculative decoding speeds up inference by 3x [1]", False),  # a number not stated
        ("Speculative decoding does not speed up inference [1]", False),  # a 'not' it lacks
        ("Quantization halves memory use [1]", False),  # words that are not the passage's
    ],
)
def test_a_claim_is_held_only_by_what_its_passage_says(claim, held):
    assert evidence.supports(claim, PASSAGE)[0] is held


def test_one_paper_by_any_of_its_identities():
    a = {"arxiv_id": "2401.01234v3", "title": "Fast Decoding"}
    b = {"doi": "https://doi.org/10.48550/arXiv.2401.01234", "title": "Other"}
    c = {"title": "FAST decoding!"}
    assert evidence.keys(a) & evidence.keys(b) and evidence.keys(a) & evidence.keys(c)


def test_a_source_is_current_only_dated_inside_its_window():
    today = date(2026, 11, 6)
    assert evidence.current("2026-10-01", 365, today)
    assert not evidence.current("2020-01-01", 365, today)
    assert not evidence.current("", 365, today)  # undated is never current
    assert not evidence.current("2027-01-01", 365, today)  # from the future


# ------------------------------------------------------------------ the words
@pytest.mark.parametrize(
    ("text", "topic", "window", "compare"),
    [
        ("write a source-backed brief on speculative decoding", "speculative decoding", 0, False),
        (
            "find strong recent work on KV-cache compression, compare it with my approach, and "
            "identify one experiment worth trying",
            "KV-cache compression",
            730,
            True,
        ),
        (
            "give me a literature review of retrieval augmented generation from the last 3 years",
            "retrieval augmented generation",
            1095,
            False,
        ),
        (
            "Research whether speculative decoding fits the synthetic Atlas inference service and "
            "write a source-backed brief with dates, limitations and a next experiment.",
            "speculative decoding",
            0,
            True,
        ),
    ],
)
def test_a_brief_is_read_with_its_topic_window_and_comparison(text, topic, window, compare):
    found = briefwords.asked(text)
    assert found is not None
    assert (found.topic, found.window_days, found.compare) == (topic, window, compare)


@pytest.mark.parametrize(
    "text",
    [
        "find papers on diffusion models",  # arxiv.search's
        "search arxiv for speculative decoding",
        "what's new in my field",  # research.digest's
        "write a brief for the client meeting",
        "brief me on my day",
        "write a brief summary of this email",
        "make a brief on the atlas project",
        "how do I write a literature review",
        "teach me arxiv 1706.03762",
        "what is the state of the art in speech recognition",  # a question: freshness's
    ],
)
def test_what_is_not_a_research_brief(text):
    assert briefwords.asked(text) is None


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("what is the latest version of numpy", "release"),
        ("what is the price of bitcoin", "price"),
        ("any news about the mars sample return", "news"),
        ("who won the champions league final", "result"),
        ("what is the latest research on kv cache compression", "research"),
        ("who is the current ceo of openai", "role"),
    ],
)
def test_a_question_whose_answer_changes_has_a_kind_and_a_window(text, kind):
    found = freshness.asked(text)
    assert found is not None and found.kind == kind and found.window_days > 0


@pytest.mark.parametrize(
    "text",
    [
        "when was the eiffel tower built",
        "what is my latest reminder",
        "how do I install the latest numpy",
        "what is the capital of france",
        "latest news",
    ],
)
def test_a_stable_fact_or_the_persons_own_question_is_not_fresh(text):
    assert freshness.asked(text) is None


def test_a_fresh_answer_must_cite_what_states_it():
    given = [
        {
            "title": "NumPy 3.1.0 released",
            "text": "NumPy 3.1.0 was released.",
            "published": "2026-10-28",
            "source": "web",
            "url": "https://numpy.org/",
        }
    ]
    assert freshness.problems("NumPy 3.1.0 was released [1].", given) == []
    assert freshness.problems("NumPy 3.1.0 was released.", given)  # cites nothing
    assert freshness.problems("NumPy 4.0 was released [1].", given)  # a version not stated
    assert freshness.problems("NumPy 3.1.0 was released [2].", given)  # not given
    assert freshness.problems(freshness.NO_ANSWER, given) == []


def test_without_current_evidence_nothing_is_answered_from_before():
    fresh = freshness.asked("what is the price of bitcoin")
    gathered = freshness.Gathered(
        older=[{"title": "BTC in 2021", "url": "https://x.example/", "published": "2021-01-01"}],
        report={"web": "ok"},
        retrieved="2026-11-05",
    )
    said = freshness.without_evidence(fresh, gathered)
    assert "won't answer it from what I knew before" in said and "1 Jan 2021" in said
    assert "offline" in freshness.without_evidence(fresh, None, offline=True)


def test_gather_sorts_by_age_and_reports_each_source():
    fresh = freshness.asked("what is the latest research on kv cache compression")
    today = date(2026, 11, 6)
    found = freshness.gather(
        fresh,
        today=today,
        sources={
            "web": lambda f: [
                {
                    "source": "web",
                    "title": "new",
                    "url": "https://a/",
                    "published": "2026-10-01",
                    "text": "t",
                },
                {
                    "source": "web",
                    "title": "old",
                    "url": "https://b/",
                    "published": "2019-01-01",
                    "text": "t",
                },
            ],
            "arxiv": lambda f: (_ for _ in ()).throw(RuntimeError("429 too many")),
        },
    )
    assert [i["title"] for i in found.current] == ["new"] and len(found.older) == 1
    assert found.report["web"] == "ok" and "429" in found.report["arxiv"]


# ------------------------------------------------------------------ discovery
def _client(recording: Path) -> httpx.Client:
    routes = _routes(recording)

    def answer(request):
        status, body, kind = routes[request.url.host]
        return httpx.Response(status, content=body, headers={"content-type": kind})

    return httpx.Client(transport=httpx.MockTransport(answer))


def _discover(recording: Path, window: int = 0) -> dict:
    with _client(recording) as client:
        return briefs.discover(
            "speculative decoding",
            window,
            client=client,
            resolve=lambda h, p: PUBLIC,
            pause=lambda s: None,
        )


def _papers():
    return [*sources.SPECULATIVE, sources.STALE, sources.OFF_TOPIC, sources.NO_ABSTRACT]


def test_discovery_merges_duplicates_and_keeps_each_papers_own_dates(tmp_path):
    found = _discover(sources.write(tmp_path, _papers()))
    coverage = found["coverage"]
    assert coverage["duplicates_merged"] == 2 and coverage["off_topic"] == 1
    reviewed = next(e for e in found["evidence"] if e["kind"] == "peer-reviewed")
    assert reviewed["venue"] == "Proceedings of MLSys 2026" and reviewed["arxiv_id"]
    first = sources.SPECULATIVE[0]
    draft = next(e for e in found["evidence"] if e["title"] == first.title)
    assert (draft["published"], draft["updated"], draft["version"]) == (
        first.published,
        first.updated,
        "v2",
    )
    assert {e["examined"] for e in found["evidence"]} == {"abstract"}
    assert any(x["why"].startswith("no abstract") for x in coverage["listed_not_used"])
    assert checks.discovery_holds(found, {"window_days": 0}, None).passed


def test_a_stale_paper_is_listed_never_evidence(tmp_path):
    found = _discover(sources.write(tmp_path, _papers()), window=730)
    assert all(e["title"] != sources.STALE.title for e in found["evidence"])
    assert any(
        x["title"] == sources.STALE.title and "older than" in x["why"]
        for x in found["coverage"]["listed_not_used"]
    )
    assert checks.discovery_holds(found, {"window_days": 730}, None).passed


def test_an_unavailable_source_is_said_and_the_other_still_counts(tmp_path):
    found = _discover(sources.write(tmp_path, _papers(), arxiv_status=429))
    searched = {s["source"]: s["status"] for s in found["coverage"]["searched"]}
    assert searched == {"arxiv": "unavailable", "openalex": "ok"}
    assert found["evidence"]


def test_no_source_at_all_is_a_refusal_never_a_brief(tmp_path):
    with pytest.raises(PreconditionError, match="no source answered"):
        _discover(sources.write(tmp_path, _papers(), arxiv_status=429, openalex_status=503))


def test_a_private_topic_never_leaves(tmp_path):
    with (
        pytest.raises(PreconditionError, match="not sent"),
        _client(sources.write(tmp_path, _papers())) as client,
    ):
        briefs.discover(
            "decoding for jane.doe@example.com",
            client=client,
            resolve=lambda h, p: PUBLIC,
            pause=lambda s: None,
        )


# ------------------------------------------------------------------ project context
@pytest.fixture
def project(tmp_path, monkeypatch):
    from vesper.memory.facts import FactStore
    from vesper.memory.projects import ProjectStore

    embedder = RealisticEmbedder()

    def make(constraints, decisions, name="atlas"):
        with ProjectStore(tmp_path / "p.sqlite") as store:
            made = store.create(name, str(tmp_path))
            store.set_active(made.id)
            for text, level in decisions:
                store.log(made.id, text, level)
        with FactStore(tmp_path / "f.sqlite") as facts:
            for text, level in constraints:
                facts.add(
                    text,
                    sensitivity=level,
                    model="t",
                    project_id=made.id,
                    vector=embedder.embed([text])[0],
                )

    monkeypatch.setattr(briefs, "projects_factory", lambda: ProjectStore(tmp_path / "p.sqlite"))
    monkeypatch.setattr(briefs, "facts_factory", lambda: FactStore(tmp_path / "f.sqlite"))
    return make


def test_the_projects_items_that_bear_on_the_topic_are_given_private_ones_withheld(project):
    project(
        [("the inference GPU has 2 GB of memory", "NORMAL")],
        [
            ("use speculative decoding when memory allows", "NORMAL"),
            ("speculative decoding is tied to my salary review", "HIGH"),
            ("move invoices to postgres", "NORMAL"),
        ],
    )
    found = briefs.project_context("speculative decoding")
    items = found["context"]["items"]
    assert [i["label"] for i in items] == ["C1", "D2"]
    assert all("salary" not in i["text"] and "postgres" not in i["text"] for i in items)
    assert found["context"]["withheld"] == 1
    assert checks.project_context_holds(found, {}, None).passed


def test_a_project_that_shares_nothing_with_the_topic_is_no_match(project):
    project([("backups run nightly at 2am", "NORMAL")], [("move invoices to postgres", "NORMAL")])
    found = briefs.project_context("speculative decoding")
    assert found["match"] == "none" and found["context"]["items"] == []
    assert "no comparison is made" in found["said"]


def test_no_project_and_no_comparison_asked(project):
    assert "No comparison" in briefs.project_context("x", compare=False)["said"]


# ------------------------------------------------------------------ the brief's rules
GOOD = research_briefs.GOOD  # the acceptance's own scripted brief, every claim held


@pytest.fixture
def inputs(tmp_path):
    found = _discover(sources.write(tmp_path, list(sources.SPECULATIVE)))
    return {
        "topic": "speculative decoding",
        "evidence": found["evidence"],
        "coverage": found["coverage"],
        "context": {"items": [], "said": "No comparison with a project was asked for."},
    }


def test_a_brief_held_by_its_evidence_gets_sources_and_coverage_by_rule(inputs):
    result = brief_model.compose_brief.parse(GOOD.replace("{comparison}", "x"), inputs)
    assert result["dropped"] == 0 and result["findings"] == 3
    markdown = result["markdown"]
    assert "## Sources" in markdown and "## Coverage" in markdown
    assert "No comparison with a project was asked for." in markdown  # the rule's, not the model's
    assert "Vesper's inference (not stated by the sources)" in markdown
    assert checks.brief_is_grounded(result, inputs, None).passed


def test_an_unsupported_finding_is_dropped_and_counted(inputs):
    text = GOOD.replace("{comparison}", "x").replace(
        "## Disagreements",
        "- Speculative decoding triples throughput everywhere [2]\n## Disagreements",
    )
    result = brief_model.compose_brief.parse(text, inputs)
    assert result["dropped"] == 1 and "triples" not in result["markdown"]


def test_a_brief_mostly_unsupported_or_vague_is_sent_back(inputs):
    findings = GOOD.split("## Findings\n", 1)[1].split("\n## ", 1)[0]
    bad = GOOD.replace(findings, "- It is 9x faster [1]\n- It never costs memory [2]")
    with pytest.raises(ValueError, match="not in the abstracts"):
        brief_model.compose_brief.parse(bad, inputs)
    vague = GOOD.replace("p95 latency at least 20% lower with peak memory within 50 MB", "it works")
    with pytest.raises(ValueError, match="number or a comparison"):
        brief_model.compose_brief.parse(vague, inputs)


def test_a_one_sided_disagreement_is_dropped(inputs):
    lines = GOOD.split("## Disagreements\n", 1)[1].split("\n## ", 1)[0]
    text = GOOD.replace(lines, "- Self-speculative decoding is slower [2]")
    result = brief_model.compose_brief.parse(text, inputs)
    assert brief_model.NONE_FOUND in result["markdown"]


def test_a_comparison_must_cite_the_projects_own_items(inputs):
    inputs["context"] = {
        "project": "atlas",
        "items": [{"label": "C1", "kind": "constraint", "text": "the GPU has 2 GB"}],
    }
    kept = GOOD.replace("{comparison}", "On a 2 GB GPU the draft model does not fit (C1) [1]")
    assert "(C1)" in brief_model.compose_brief.parse(kept, inputs)["markdown"]
    invented = GOOD.replace("{comparison}", "This matches the team's plan (C7) [1]")
    assert "(C7)" not in brief_model.compose_brief.parse(invented, inputs)["markdown"]


def test_routes_answer_each_host_its_own(tmp_path):
    recording = sources.write(tmp_path, list(sources.SPECULATIVE), openalex_status=503)
    routes = _routes(recording)
    assert routes["export.arxiv.org"][0] == 200 and routes["api.openalex.org"][0] == 503
    assert _routes(tmp_path / "arxiv.xml") is None


def test_a_models_typography_is_read_as_plain_text(inputs):
    """Found live (gpt-oss-120b): bold field labels, a non-breaking hyphen and a narrow no-break
    space made a held brief read as unheld."""
    assert evidence.supports(
        "Self‑speculative decoding speeds up generation by 1.8 × [2]",
        "Self-speculative decoding speeds up generation by 1.8x.",
    )[0]
    bold = (
        GOOD.replace("- Hypothesis:", "- **Hypothesis:**")
        .replace("- Acceptance criteria:", "- **Acceptance criteria:**")
        .replace("{comparison}", "x")
    )
    assert brief_model.compose_brief.parse(bold, inputs)["findings"] == 3
