"""notes.compose: fetch a paper -> study notes citing its sections (MODEL) -> a Word document.

No network: the provider is a MockTransport, and the chain's paper.fetch is a stand-in tool
writing a fixed paper (``executor_tools.fake_paper``); paper.fetch itself is tested in
``test_tool_paper_fetch.py``. pandoc runs for real (it is in .venv).
"""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from executor_tools import PAPER_MD
from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
from test_request_path import RealisticEmbedder
from vesper.capabilities.models.teaching import (
    MAX_EXTRACT_CHARS,
    NOT_STATED,
    citation_problems,
    egress,
    extract,
    normalise,
    read_paper,
    teach_paper,
)
from vesper.capabilities.registry import Registry
from vesper.capabilities.spec import CapabilitySpec, Handler
from vesper.core.cascade import TraceBreaker
from vesper.core.composite import CompositeRunner, CompositeStatus, plan_composite
from vesper.core.executor import Executor
from vesper.core.governor import Governor
from vesper.core.model_registry import ladder
from vesper.core.model_runtime import ModelRuntime
from vesper.core.parameters import named_in_request
from vesper.memory.traces import TraceStore
from vesper.safety.sandbox.passthrough import DEFAULT_ALLOWED_PACKAGES, PassThroughBackend
from vesper.safety.sensitivity import EgressGate
from vesper.verify.checks.authoring import notes_cite_the_paper

TESTS_DIR = Path(__file__).parent

GOOD = """# Study notes: Counting Sheep at Scale
## In short
The paper counts sheep with flock hashing. It is far faster than counting by hand.
## Key findings
- Flock hashing counts a thousand sheep in one second [§ 3 Results]
- Hand counting takes an hour [§ Results; § 1 Introduction]
## Techniques
- Each sheep gets a number, and the numbers are summed in one pass [§ Method]
## Limitations
- Every sheep must stand still [§ 4 Limitations]
## Glossary
- **flock hashing**: giving each sheep a number so they can be counted in one pass
"""
UNCITED = GOOD.replace(" [§ Method]", "")
INVENTED = GOOD.replace("[§ 3 Results]", "[§ 5 Discussion]")


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def paper(tmp_path):
    path = tmp_path / "paper.md"
    path.write_text(PAPER_MD, encoding="utf-8")
    return path


# ------------------------------------------------------------------ reading and cutting the paper
def test_the_paper_is_read_as_titled_sections():
    title, sections = read_paper(PAPER_MD)
    assert title == "Counting Sheep at Scale"
    assert [s.title for s in sections] == [
        "Abstract", "1 Introduction", "2 Method", "3 Results", "4 Limitations"
    ]  # fmt: skip


def test_the_extract_leaves_out_contact_lines_and_says_so():
    text, stats = extract(PAPER_MD)
    assert "sheep@example.org" not in text and stats["withheld_lines"] == 1
    assert "1 line(s) with contact details or identifiers left out" in text
    assert "§ 2 Method\nFlock hashing assigns each sheep a number." in text
    assert stats["shown"] == stats["total"]  # a short paper is shown whole


def test_a_long_paper_is_cut_to_the_budget_section_by_section():
    sentences = " ".join(f"Sentence {i} of this long section says something." for i in range(400))
    long_paper = "# Long\n\n" + "".join(f"## {n} Part {n}\n\n{sentences}\n\n" for n in range(1, 9))
    text, stats = extract(long_paper)
    assert len(text) <= MAX_EXTRACT_CHARS
    assert all(f"§ {n} Part {n}\n" in text for n in range(1, 9))  # every section keeps a voice
    assert text.count("[...]") == 8 and stats["shown"] < stats["total"] / 4
    assert "Sentence 0 of this long section says something." in text  # openings, whole sentences


# ------------------------------------------------------------------ citations
@pytest.mark.parametrize(
    ("written", "known"),
    [("3 Results", "Results"), ("Method", "2 Method"), ("results.", "3. Results"),
     ("II. Related Work", "Related work"), ("A. Proofs", "Proofs")],
)  # fmt: skip
def test_a_citation_matches_its_section_however_numbered(written, known):
    assert normalise(written) == normalise(known)


def titles():
    return [s.title for s in read_paper(PAPER_MD)[1]]


def test_good_notes_cite_only_real_sections():
    assert citation_problems(GOOD, titles()) == []


def test_an_uncited_claim_and_an_invented_section_are_named():
    assert any("cites no section" in p for p in citation_problems(UNCITED, titles()))
    invented = citation_problems(INVENTED, titles())
    assert invented == ["'§ 5 Discussion' is not a section of the paper"]


def test_a_sections_own_number_is_a_citation_and_a_missing_number_is_not():
    notes = GOOD.replace("[§ Method]", "[§ 2]").replace("[§ 3 Results]", "[§ 3.]")
    assert citation_problems(notes, titles()) == []
    wrong = GOOD.replace("[§ Method]", "[§ 7.2]").replace("[§ 3 Results]", "[§ 7.2]")
    assert citation_problems(wrong, titles()) == ["'§ 7.2' is not a section of the paper"]


def test_not_stated_needs_no_citation_but_something_must_be_cited():
    notes = GOOD.replace("- Every sheep must stand still [§ 4 Limitations]", f"- {NOT_STATED}")
    assert citation_problems(notes, titles()) == []
    bare = "# N\n## Key findings\n## Techniques\n## Limitations\n- " + NOT_STATED + "\n"
    assert citation_problems(bare, titles()) == ["no claim cites a section of the paper"]


def test_the_check_is_repairable_and_lists_the_real_sections(paper):
    result = notes_cite_the_paper({"markdown": INVENTED}, {"paper": str(paper)}, None)
    assert not result.passed and result.repairable
    assert "5 Discussion" in result.reason and "Cite only these sections: Abstract" in result.reason
    assert notes_cite_the_paper({"markdown": GOOD}, {"paper": str(paper)}, None).passed


# ------------------------------------------------------------------ the handler
def test_the_prompt_is_stable_instructions_then_the_extract(paper):
    system, user = teach_paper.messages({"paper": str(paper)})
    assert system["role"] == "system" and "[§ Section title]" in system["content"]
    assert user["content"].startswith("Paper: Counting Sheep at Scale")
    assert "sheep@example.org" not in user["content"]


def test_parse_keeps_the_notes_and_reads_the_summary(paper):
    parsed = teach_paper.parse("```markdown\n" + GOOD + "```", {"paper": str(paper)})
    assert parsed["markdown"].startswith("# Study notes: Counting Sheep at Scale")
    assert parsed["summary"] == (
        "The paper counts sheep with flock hashing. It is far faster than counting by hand."
    )
    assert "from an extract of the paper (100% of its text, 5 sections)" in parsed["markdown"]
    with pytest.raises(ValueError, match="Limitations"):
        teach_paper.parse(GOOD.replace("## Limitations", "## Caveats"), {"paper": str(paper)})
    with pytest.raises(ValueError, match="title line"):
        teach_paper.parse("Here are your notes:\n" + GOOD, {"paper": str(paper)})


def test_what_leaves_is_an_extract_to_the_ladders_hosts():
    [(what, where)] = egress()
    assert "extract of the fetched paper" in what and "contact details left out" in what
    assert GEMINI_HOST in where and GROQ_HOST in where


# ------------------------------------------------------------------ when it is offered
@pytest.mark.parametrize(
    ("text", "named"),
    [("make study notes from arXiv 1706.03762", True),
     ("teach me https://arxiv.org/abs/2005.11401", True),
     ("explain how attention works in transformers", False),
     ("make study notes about the attention paper", False)],
)  # fmt: skip
def test_it_needs_a_paper_named_in_the_words(registry, text, named):
    assert named_in_request(registry.get("notes.compose"), "paper", text) is named


def test_fetching_is_an_instruction_and_notes_are_not_a_fetch(registry):
    assert registry.get("paper.fetch").intent.mood == "instruction"
    assert registry.get("model.teach_paper").intent.step_only


# ------------------------------------------------------------------ the chain
def test_two_steps_may_both_call_their_file_artifact(registry):
    plan, problems = plan_composite(registry.get("notes.compose"), registry)
    assert problems == [] and plan is not None
    fetch = next(s for s in plan.steps if s.step.id == "fetch")
    assert dict(fetch.bindings) == {"paper_text": "artifact", "title": "title"}


def test_a_produced_name_must_be_a_name(registry):
    spec = registry.get("notes.compose")
    steps = list(spec.steps)
    steps[0] = replace(steps[0], produces=("paper text=artifact", "title"))
    _, problems = plan_composite(replace(spec, steps=tuple(steps)), registry)
    assert any("not a usable name" in p for p in problems)


def chain(registry, recorder, store, tmp_path):
    fake_fetch = replace(
        registry.get("paper.fetch"),
        handler=Handler(entrypoint="executor_tools:fake_paper", sandbox=True),
        verifier=("output_matches_schema",),  # the stand-in's PDF is not a PDF
    )
    steps = Registry([fake_fetch, registry.get("model.teach_paper"),
                      registry.get("docx.create_from_markdown")])  # fmt: skip
    vault = vault_with_keys()
    models = ModelRuntime(
        ladder(), vault, EgressGate(vault.redactor()), recorder.client(),
        Governor(store.spend_since), TraceBreaker(store.recent_provider_attempts),
    )  # fmt: skip
    backend = PassThroughBackend(
        allowed_packages=(*DEFAULT_ALLOWED_PACKAGES, "executor_tools"), extra_sys_path=(TESTS_DIR,)
    )
    executor = Executor(runs_root=tmp_path / "runs", backends=[backend], models=models)
    return CompositeRunner(executor, steps, tasks_root=tmp_path / "tasks")


def notes_spec(registry) -> CapabilitySpec:
    return registry.get("notes.compose")


def test_study_notes_end_to_end(registry, db_path, tmp_path):
    recorder = Recorder({GEMINI_HOST: ok(GOOD), GROQ_HOST: ok("unused")})
    with TraceStore(db_path) as store:
        run = chain(registry, recorder, store, tmp_path).run(
            notes_spec(registry), {"paper": "arXiv:2401.00001"}
        )
    assert run.status is CompositeStatus.SUCCEEDED, run.reason
    assert Path(run.result["artifact"]).suffix == ".docx" and Path(run.result["artifact"]).exists()
    assert run.result["title"] == "Counting Sheep at Scale" and run.result["headings"] >= 6
    assert run.result["summary"].startswith("The paper counts sheep")
    sent = json.loads(recorder.requests[0].content)["messages"][-1]["content"]
    assert "§ 3 Results" in sent and "sheep@example.org" not in sent
    assert recorder.hosts() == [GEMINI_HOST]


def replies(*texts):
    queue = [ok(text) for text in texts]
    return lambda request: queue.pop(0)(request)


def test_an_invented_section_is_repaired_on_the_same_rung(registry, db_path, tmp_path):
    recorder = Recorder({GEMINI_HOST: replies(INVENTED, GOOD), GROQ_HOST: ok("unused")})
    with TraceStore(db_path) as store:
        run = chain(registry, recorder, store, tmp_path).run(
            notes_spec(registry), {"paper": "arXiv:2401.00001"}
        )
    assert run.status is CompositeStatus.SUCCEEDED, run.reason
    assert recorder.hosts() == [GEMINI_HOST, GEMINI_HOST]
    repair = json.loads(recorder.requests[1].content)["messages"][-1]["content"]
    assert "5 Discussion" in repair
    fields = run.as_trace_fields()  # the request's row says a step was repaired
    assert fields["repaired"] is True and fields["escalated"] is False


def test_an_escalated_step_is_on_the_request_row(registry, db_path, tmp_path):
    # Rung 1 keeps citing a missing section (repaired once, still wrong): one rung up passes.
    recorder = Recorder({GEMINI_HOST: ok(INVENTED), GROQ_HOST: ok(GOOD)})
    with TraceStore(db_path) as store:
        run = chain(registry, recorder, store, tmp_path).run(
            notes_spec(registry), {"paper": "arXiv:2401.00001"}
        )
    assert run.status is CompositeStatus.SUCCEEDED, run.reason
    fields = run.as_trace_fields()
    assert fields["escalated"] is True and "step teach" in fields["escalation_reason"]
