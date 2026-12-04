"""The resolver: what dispatches, what asks, what falls through, and what cannot run.

Scores are set exactly rather than produced by an embedder: the registry below keeps
its real availability filtering and trigger table but ranks from a dict of scores, so
a test that says "0.82 against 0.80" means precisely that. The real index is exercised
end to end by the CLI tests and the latency measurement.
"""

import pytest

from capability_fixtures import tool
from vesper.capabilities.index import Match
from vesper.capabilities.registry import Registry
from vesper.capabilities.spec import CapabilitySpec
from vesper.core.enums import ResolutionPath, Sensitivity
from vesper.core.resolver import Resolution, Resolver, Thresholds, Verdict
from vesper.memory.traces import TraceRecord


class ScoredRegistry(Registry):
    """A real registry whose intent index is replaced by exact scores."""

    def match(self, vector, *, limit=5, among=None):
        pool = self.specs if among is None else list(among)
        matches = [
            Match(
                spec=spec,
                score=vector.get(spec.id, 0.0),
                positive=vector.get(spec.id, 0.0),
                anti=0.0,
                matched_text=spec.intent.description,
            )
            for spec in pool
        ]
        matches.sort(key=lambda match: (-match.score, match.spec.id))
        return tuple(matches[:limit])


def request(**scores: float) -> dict[str, float]:
    """Scores per capability; ``pdf__extract_text`` means ``pdf.extract_text``."""
    return {key.replace("__", "."): value for key, value in scores.items()}


def make(capability_id, *, triggers=(), **overrides) -> CapabilitySpec:
    words = capability_id.replace(".", " ").replace("_", " ")
    intent = {
        "description": f"Do {words}",
        "examples": [f"please {words}", f"{words} now", f"can you {words}"],
        "anti_examples": [],
        "triggers": [{"regex": regex} for regex in triggers],
    }
    return CapabilitySpec.from_mapping(
        tool(id=capability_id, intent=intent, **overrides), source=capability_id
    )


NETWORKED = {
    "requires_network": True,
    "egress": "vesper.capabilities.tools.web:fetch_egress",
    "side_effects": "NETWORK",
    "max_sensitivity": "NORMAL",
}


@pytest.fixture
def specs():
    return [
        make("pdf.extract_text", triggers=[r"^extract text from \S+\.pdf$"]),
        make("pdf.to_docx"),
        make("web.fetch_clean", requires_secrets=["reader_api_key"], **NETWORKED),
        make("doc.convert"),
        make("old.thing", status="DEPRECATED"),
    ]


@pytest.fixture
def resolver(specs):
    return Resolver(ScoredRegistry(specs))


# ------------------------------------------------------------------ stage 3 thresholds
def test_a_clear_strong_match_dispatches(resolver):
    result = resolver.resolve(
        "turn it into text", request(pdf__extract_text=0.86, pdf__to_docx=0.70)
    )
    assert result.verdict is Verdict.DISPATCH
    assert result.path is ResolutionPath.EMBEDDING
    assert result.capability.id == "pdf.extract_text"
    assert result.gap == pytest.approx(0.16)


def test_close_candidates_in_one_domain_ask_instead_of_guessing(resolver):
    result = resolver.resolve(
        "do the pdf thing", request(pdf__extract_text=0.82, pdf__to_docx=0.80)
    )
    assert result.verdict is Verdict.CLARIFY
    assert result.capability is None
    assert [m.spec.id for m in result.candidates] == ["pdf.extract_text", "pdf.to_docx"]


def test_a_lead_just_under_the_gap_asks(resolver):
    result = resolver.resolve("x", request(pdf__extract_text=0.85, pdf__to_docx=0.805))
    assert result.verdict is Verdict.CLARIFY


def test_a_single_candidate_short_of_direct_is_confirmed_not_assumed(resolver):
    # Expressed against the thresholds, not a literal: the floor is a measured number
    # and has moved once already (0.70 -> 0.76 on 2026-09-18). The rule is what is fixed.
    limits = Thresholds()
    midway = (limits.floor + limits.direct) / 2
    result = resolver.resolve("x", request(pdf__extract_text=midway))
    assert result.verdict is Verdict.CLARIFY
    assert [m.spec.id for m in result.candidates] == ["pdf.extract_text"]


def test_only_candidates_above_the_floor_are_offered_and_at_most_three(specs):
    extra = [make("pdf.merge"), make("pdf.split")]
    all_specs = specs + extra
    registry = ScoredRegistry(all_specs)
    limits = Thresholds(candidates=3)
    resolver = Resolver(registry, limits)
    # Three candidates packed just above the floor; pdf.merge and pdf.split score 0
    # and must not be offered however few there are.
    result = resolver.resolve(
        "x",
        request(
            pdf__extract_text=limits.floor + 0.02,
            pdf__to_docx=limits.floor + 0.01,
            doc__convert=limits.floor + 0.005,
        ),
    )
    assert result.verdict is Verdict.CLARIFY
    assert len(result.candidates) == 3
    assert all(m.score >= limits.floor for m in result.candidates)


def test_strong_matches_in_different_domains_mean_several_steps(resolver):
    result = resolver.resolve(
        "convert it and pull the text out", request(pdf__extract_text=0.84, doc__convert=0.82)
    )
    assert result.verdict is Verdict.MULTI_STEP
    assert result.path is ResolutionPath.PLANNER


def test_below_the_floor_is_a_plain_answer_not_a_capability(resolver):
    # With bge-small, generic questions score 0.58-0.68: the plan's 0.55 floor would
    # have offered capabilities for "explain how b-trees work".
    result = resolver.resolve("explain how b-trees work", request(pdf__extract_text=0.68))
    assert result.verdict is Verdict.NO_CAPABILITY
    assert result.path is ResolutionPath.NONE
    assert "pdf.extract_text at 0.680" in result.reason


# ------------------------------------------------------------------ stage 1 triggers
def test_an_exact_trigger_dispatches_without_any_embedding(resolver):
    result = resolver.resolve("extract text from report.pdf", None)
    assert result.verdict is Verdict.DISPATCH
    assert result.path is ResolutionPath.TRIGGER
    assert result.capability.id == "pdf.extract_text"


def test_a_trigger_wins_even_when_the_index_disagrees(resolver):
    result = resolver.resolve("extract text from report.pdf", request(pdf__to_docx=0.95))
    assert result.path is ResolutionPath.TRIGGER
    assert result.capability.id == "pdf.extract_text"
    assert result.top.spec.id == "pdf.to_docx"  # logged: a disagreement worth reviewing


def test_two_triggers_firing_are_trusted_by_neither(specs):
    specs = [
        *specs[1:],
        make("pdf.extract_text", triggers=["report"]),
        make("doc.summary", triggers=["report"]),
    ]
    resolver = Resolver(ScoredRegistry(specs))
    result = resolver.resolve("summarise my report", request(doc__convert=0.72))
    assert result.path is not ResolutionPath.TRIGGER
    assert "all fired, so none was trusted" in result.reason


def test_without_a_vector_or_a_trigger_nothing_resolves(resolver):
    result = resolver.resolve("something vague", None)
    assert result.verdict is Verdict.NO_CAPABILITY
    assert "not embedded" in result.reason


# ------------------------------------------------------------------ availability
def test_the_best_match_being_offline_is_said_not_silently_rerouted(resolver):
    result = resolver.resolve(
        "read this page",
        request(web__fetch_clean=0.9, doc__convert=0.72),
        offline=True,
        secrets_present=["reader_api_key"],
    )
    assert result.verdict is Verdict.UNAVAILABLE
    assert "needs the network" in result.reason


def test_critical_content_is_never_routed_to_a_capability_that_sends_it(resolver):
    result = resolver.resolve(
        "read this page",
        request(web__fetch_clean=0.9),
        sensitivity=Sensitivity.CRITICAL,
        secrets_present=["reader_api_key"],
    )
    assert result.verdict is Verdict.UNAVAILABLE
    assert result.capability is None
    assert "CRITICAL" in result.reason and "NORMAL" in result.reason


def test_a_missing_key_is_named_with_how_to_add_it(resolver):
    result = resolver.resolve("read this page", request(web__fetch_clean=0.9), secrets_present=[])
    assert result.verdict is Verdict.UNAVAILABLE
    assert "reader_api_key" in result.reason and "vesper secrets set" in result.reason


def test_a_better_available_match_is_not_overridden_by_a_weaker_unavailable_one(resolver):
    result = resolver.resolve("x", request(doc__convert=0.9, web__fetch_clean=0.82), offline=True)
    assert result.verdict is Verdict.DISPATCH
    assert result.capability.id == "doc.convert"


def test_a_trigger_for_a_capability_that_cannot_run_says_why(specs):
    specs = [*specs, make("web.read_url", triggers=[r"^read https?://"], **NETWORKED)]
    resolver = Resolver(ScoredRegistry(specs))
    result = resolver.resolve("read https://example.com", None, offline=True)
    assert result.verdict is Verdict.UNAVAILABLE
    assert "matched exactly but it needs the network" in result.reason


def test_a_deprecated_capability_is_never_offered_or_reported(resolver):
    result = resolver.resolve("x", request(old__thing=0.95, doc__convert=0.5))
    assert result.verdict is Verdict.NO_CAPABILITY
    assert all(m.spec.id != "old.thing" for m in result.candidates)


# ------------------------------------------------------------------ disambiguation seam
class FakeDisambiguator:
    path = ResolutionPath.RERANK

    def __init__(self, pick):
        self.pick = pick
        self.seen = None

    def choose(self, text, candidates):
        self.seen = [m.spec.id for m in candidates]
        return next((m for m in candidates if m.spec.id == self.pick), None)


def test_a_disambiguator_decides_close_calls_and_its_path_is_recorded(specs):
    chooser = FakeDisambiguator("pdf.to_docx")
    resolver = Resolver(ScoredRegistry(specs), disambiguator=chooser)
    result = resolver.resolve("x", request(pdf__extract_text=0.82, pdf__to_docx=0.80))
    assert result.verdict is Verdict.DISPATCH
    assert result.path is ResolutionPath.RERANK
    assert result.capability.id == "pdf.to_docx"
    assert chooser.seen == ["pdf.extract_text", "pdf.to_docx"]


def test_a_disambiguator_that_declines_falls_back_to_asking(specs):
    resolver = Resolver(ScoredRegistry(specs), disambiguator=FakeDisambiguator("nothing"))
    result = resolver.resolve("x", request(pdf__extract_text=0.82, pdf__to_docx=0.80))
    assert result.verdict is Verdict.CLARIFY


def test_a_disambiguator_is_not_consulted_for_a_clear_dispatch(specs):
    chooser = FakeDisambiguator("pdf.to_docx")
    resolver = Resolver(ScoredRegistry(specs), disambiguator=chooser)
    resolver.resolve("x", request(pdf__extract_text=0.9, pdf__to_docx=0.5))
    assert chooser.seen is None


# ------------------------------------------------------------------ output
def test_the_clarifying_question_numbers_the_options_in_plain_words(resolver):
    result = resolver.resolve("x", request(pdf__extract_text=0.82, pdf__to_docx=0.80))
    question = result.clarification()
    assert question.startswith("Which of these did you mean?")
    assert "1. Do pdf extract text (pdf.extract_text)" in question
    assert "2. Do pdf to docx (pdf.to_docx)" in question


def test_only_a_clarify_verdict_has_a_question(resolver):
    assert resolver.resolve("x", request(pdf__extract_text=0.9)).clarification() is None


def test_trace_fields_fit_the_trace_schema_for_every_verdict(resolver):
    cases = [
        request(pdf__extract_text=0.9, pdf__to_docx=0.5),  # dispatch
        request(pdf__extract_text=0.82, pdf__to_docx=0.80),  # clarify
        request(pdf__extract_text=0.84, doc__convert=0.82),  # multi-step
        request(pdf__extract_text=0.5),  # none
    ]
    for vector in cases:
        fields = resolver.resolve("x", vector).as_trace_fields()
        TraceRecord(entry_point="cli", raw_text="x", **fields)  # validates types and ranges
        assert fields["propensity"] == 1.0


def test_a_clarified_request_still_records_what_the_index_thought(resolver):
    # Below-floor and clarified requests are exactly the data that calibrates the
    # thresholds; dropping their top candidate would throw it away.
    fields = resolver.resolve(
        "x", request(pdf__extract_text=0.82, pdf__to_docx=0.80)
    ).as_trace_fields()
    assert fields["matched_capability"] == "pdf.extract_text"
    assert fields["match_runner_up"] == "pdf.to_docx"
    assert fields["match_gap"] == pytest.approx(0.02)
    assert fields["resolution_path"] is ResolutionPath.CLARIFY


def test_resolution_is_timed(resolver):
    assert resolver.resolve("x", request(pdf__extract_text=0.9)).duration_ms > 0


def test_thresholds_must_be_ordered():
    with pytest.raises(ValueError, match="floor <= direct"):
        Thresholds(floor=0.9, direct=0.8)
    with pytest.raises(ValueError, match="two candidates"):
        Thresholds(candidates=1)


def test_resolution_properties_with_no_candidates():
    empty = Resolution(Verdict.NO_CAPABILITY, ResolutionPath.NONE, "nothing")
    assert (empty.top, empty.runner_up, empty.gap) == (None, None, None)
    assert empty.as_trace_fields()["matched_capability"] is None


# ------------------------------------------------------------------ intent.mood (Phase 2)
def instruction_only(capability_id, **overrides):
    spec = make(capability_id, triggers=[r"\borganise\b"], **overrides)
    from dataclasses import replace

    return replace(spec, intent=replace(spec.intent, mood="instruction"))


@pytest.fixture
def organiser():
    return Resolver(ScoredRegistry([instruction_only("fs.organise"), make("doc.convert")]))


@pytest.mark.parametrize(
    "text", ["organise my downloads", "can you organise my downloads", "please organise it"]
)
def test_an_instruction_reaches_an_instruction_only_capability(organiser, text):
    for vector in (None, request(fs__organise=0.95)):
        result = organiser.resolve(text, vector)
        assert result.verdict is Verdict.DISPATCH and result.capability.id == "fs.organise"


@pytest.mark.parametrize(
    "text", ["how should I organise my downloads", "what is the best way to organise files?"]
)
def test_a_question_never_reaches_it_by_trigger_or_by_embedding(organiser, text):
    result = organiser.resolve(text, request(fs__organise=0.95))
    assert result.verdict is Verdict.NO_CAPABILITY
    assert "not offered: the request reads as a question" in result.reason


def test_a_question_excluded_by_mood_is_not_reported_as_unavailable(organiser):
    result = organiser.resolve("how do I organise my downloads", request(fs__organise=0.99))
    assert result.verdict is not Verdict.UNAVAILABLE


def test_other_capabilities_are_untouched_by_the_mood_of_the_request(organiser):
    result = organiser.resolve("how do I convert this", request(doc__convert=0.95))
    assert result.verdict is Verdict.DISPATCH and result.capability.id == "doc.convert"


def test_an_unknown_intent_mood_is_refused():
    from capability_fixtures import with_intent

    with pytest.raises(Exception, match="intent.mood must be one of"):
        CapabilitySpec.from_mapping(with_intent(mood="sometimes"), source="t.yaml")


def test_the_lead_is_kept_when_only_one_candidate_is_offered(resolver):
    # C4: an asked request offers only candidates above the floor, so the runner-up's score
    # was lost with it; the lead over the whole ranking is what calibration reads.
    result = resolver.resolve("x", request(pdf__extract_text=0.78, pdf__to_docx=0.70))
    assert result.verdict is Verdict.CLARIFY
    assert [m.spec.id for m in result.candidates] == ["pdf.extract_text"]
    assert result.lead == pytest.approx(0.08)
    assert result.as_decision_detail(Thresholds())["lead"] == pytest.approx(0.08)


def test_the_lead_of_a_lone_capability_is_none(specs):
    lone = Resolver(ScoredRegistry([make("pdf.to_docx")]))
    assert lone.resolve("x", request(pdf__to_docx=0.9)).lead is None
