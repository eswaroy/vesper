"""doc.compose: a MODEL step writes a document's Markdown, pandoc writes the .docx.

No network: the provider is a MockTransport. pandoc runs for real (it is in .venv).
"""

import json

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
from test_request_path import RealisticEmbedder
from vesper.capabilities.models.documents import compose_document, egress
from vesper.capabilities.models.markdown import spaced, unfence
from vesper.capabilities.registry import Registry
from vesper.core.cascade import TraceBreaker
from vesper.core.composite import CompositeRunner, CompositeStatus, plan_composite
from vesper.core.executor import Executor
from vesper.core.governor import Governor
from vesper.core.model_registry import ladder
from vesper.core.model_runtime import ModelRuntime
from vesper.core.parameters import _topic, extract, named_in_request
from vesper.core.resolver import _unsuited_for
from vesper.memory.traces import TraceStore
from vesper.safety.sensitivity import EgressGate
from vesper.verify.checks.authoring import document_draft_is_usable

BODY = " ".join(["Panels made of silicon cells turn sunlight into electric current."] * 6)
GOOD = f"""# How Solar Panels Work

## What a solar cell is
{BODY}

## From light to current
{BODY}

## What a household gets from it
- Lower bills over time, [to fill in: your own monthly usage]
- Power on sunny days, stored or sold back

## Limits
{BODY}
"""
THIN = "# Solar panels\n\n## One\nShort.\n\n## Two\nShort.\n"


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


# ------------------------------------------------------------------ the handler and its check
def test_the_prompt_is_stable_instructions_then_the_topic():
    system, user = compose_document.messages({"topic": "how solar panels work"})
    assert system["role"] == "system" and "[to fill in:" in system["content"]
    assert user == {"role": "user", "content": "Topic: how solar panels work"}


def test_parse_spaces_headings_counts_placeholders_and_refuses_a_preamble():
    cramped = GOOD.replace("\n\n## ", "\n## ")
    parsed = compose_document.parse("```markdown\n" + cramped + "```", {})
    assert "\n\n## From light to current\n\n" in parsed["markdown"]  # pandoc needs the gaps
    assert parsed["placeholders"] == 1
    with pytest.raises(ValueError, match="before the"):
        compose_document.parse("Sure! Here it is:\n" + GOOD, {})
    with pytest.raises(ValueError, match="title"):
        compose_document.parse("no title here", {})


def test_the_markdown_helpers():
    assert unfence("```md\n# T\n```") == "# T" and unfence("# T") == "# T"
    assert spaced("text\n- item\n# H\nbody") == "text\n\n- item\n\n# H\n\nbody"


@pytest.mark.parametrize(
    ("markdown", "topic", "passes", "why"),
    [
        (GOOD, "how solar panels work", True, ""),
        (THIN, "solar panels", False, "words"),
        (GOOD.replace("## ", "### "), "solar panels", False, "section"),
        (GOOD, "the history of chess", False, "topic"),
        ("A title missing\n" + GOOD, "solar panels", False, "title"),
    ],
)
def test_the_draft_check(markdown, topic, passes, why):
    result = document_draft_is_usable({"markdown": markdown}, {"topic": topic}, None)
    assert result.passed is passes
    if not passes:
        assert result.repairable and why in result.reason


def test_what_leaves_is_the_topic_to_the_ladders_hosts():
    [(what, where)] = egress(topic="how solar panels work")
    assert "how solar panels work" in what and GEMINI_HOST in where and GROQ_HOST in where


# ------------------------------------------------------------------ when it is offered
@pytest.mark.parametrize(
    ("text", "named"),
    [
        ("write a report about renewable energy as a word document", True),
        ("please make a docx about the history of chess", True),
        ("write me an essay about the french revolution", False),
        ("summarise report.docx for me", False),  # a file named is a source, not a format asked
        ("write a report about chess as a pdf", False),  # a format, but not the one it makes
    ],
)
def test_it_needs_word_named_in_the_words(registry, text, named):
    assert named_in_request(registry.get("doc.compose"), "target_format", text) is named


@pytest.mark.parametrize(
    ("text", "topic"),
    [
        ("write a report about renewable energy as a word document", "renewable energy"),
        ("create a word document explaining how solar panels work", "how solar panels work"),
        ("make a presentation about cats as a powerpoint and save it", "cats"),
        ("write a report on security in word processing software",
         "security in word processing software"),
    ],
)  # fmt: skip
def test_the_format_asked_for_is_not_part_of_the_topic(text, topic):
    assert _topic(text) == topic


def test_the_parameters_come_from_the_words(registry, tmp_path):
    spec = registry.get("doc.compose")
    extraction = extract(spec, "make a docx about the history of chess", cwd=tmp_path)
    assert extraction.complete and extraction.params["topic"] == "the history of chess"
    assert extraction.params["target_format"] == "docx"


def test_not_question_hides_a_capability_from_questions_only(registry):
    specs = [registry.get("docx.create_from_markdown")]
    assert _unsuited_for("how do I add a table of contents to a word document", specs)
    assert not _unsuited_for("make a docx out of the notes above", specs)  # text: offered
    assert not _unsuited_for("turn this markdown into a word document", specs)


# ------------------------------------------------------------------ the chain
def replies(*texts):
    queue = [ok(text) for text in texts]
    return lambda request: queue.pop(0)(request)


def chain(registry, recorder, store, tmp_path):
    vault = vault_with_keys()
    models = ModelRuntime(
        ladder(), vault, EgressGate(vault.redactor()), recorder.client(),
        Governor(store.spend_since), TraceBreaker(store.recent_provider_attempts),
    )  # fmt: skip
    return CompositeRunner(
        Executor(runs_root=tmp_path / "runs", models=models), registry,
        tasks_root=tmp_path / "tasks",
    )  # fmt: skip


def test_the_plan_is_valid(registry):
    plan, problems = plan_composite(registry.get("doc.compose"), registry)
    assert problems == [] and plan is not None


def test_a_word_document_end_to_end(registry, db_path, tmp_path):
    from pathlib import Path

    recorder = Recorder({GEMINI_HOST: ok(GOOD), GROQ_HOST: ok("unused")})
    params = {"topic": "how solar panels work", "target_format": "docx"}
    with TraceStore(db_path) as store:
        run = chain(registry, recorder, store, tmp_path).run(registry.get("doc.compose"), params)
    assert run.status is CompositeStatus.SUCCEEDED, run.reason
    assert Path(run.result["artifact"]).suffix == ".docx" and run.result["placeholders"] == 1
    assert run.result["words"] > 150
    sent = json.loads(recorder.requests[0].content)["messages"][-1]["content"]
    assert sent == "Topic: how solar panels work"


def test_a_thin_draft_is_repaired_on_the_same_rung(registry, db_path, tmp_path):
    recorder = Recorder({GEMINI_HOST: replies(THIN, GOOD), GROQ_HOST: ok("unused")})
    params = {"topic": "how solar panels work", "target_format": "docx"}
    with TraceStore(db_path) as store:
        run = chain(registry, recorder, store, tmp_path).run(registry.get("doc.compose"), params)
    assert run.status is CompositeStatus.SUCCEEDED, run.reason
    assert recorder.hosts() == [GEMINI_HOST, GEMINI_HOST]
    assert run.as_trace_fields()["repaired"] is True
