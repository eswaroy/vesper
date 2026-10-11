"""The views in words (2026-10-10, the owner's request; documents/capability-expansion.md).

gaps.list, jobs.list, briefing.give and models.list: each a thin TOOL over the function its
colon command or view already calls, on a scratch VESPER_HOME (never the owner's stores), with an
in-memory vault (never the real Credential Manager). The wish list's listing is stored in its own
request's row, so it quotes only requests rated NORMAL.
"""

import os
import time

import pytest

from vesper.capabilities.tools import awareness
from vesper.memory.traces import TraceRecord, TraceStore, TraceWriter, default_db_path
from vesper.safety.redaction import Redactor
from vesper.verify.checks.awareness import (
    briefing_was_given,
    jobs_listing_holds,
    models_listing_holds,
    wishes_listing_holds,
)


@pytest.fixture(autouse=True)
def scratch_home(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("VESPER_HOME", str(home))


class FirstWord:
    """Grouping by the first word: a stand-in for meaning (the test is not about bge-small)."""

    def embed(self, texts):
        firsts = sorted({t.split()[0].lower() for t in texts})
        return [[1.0 if f == t.split()[0].lower() else 0.0 for f in firsts] for t in texts]


def unmet(text, sensitivity="NORMAL", outcome="no_capability"):
    return TraceRecord(entry_point="cli", raw_text=text, ts=time.time(), outcome=outcome,
                       sensitivity=sensitivity)  # fmt: skip


@pytest.fixture
def wishes(monkeypatch):
    from vesper.cli import gaps as gaps_cli

    monkeypatch.setattr(gaps_cli, "_embedder", lambda requests: FirstWord().embed)
    with TraceWriter(default_db_path(), redactor=Redactor()) as writer:
        for record in (unmet("compress my videos folder"), unmet("compress the photos too"),
                       unmet("book a table for two tonight"),
                       unmet("cancel my hospital appointment", sensitivity="HIGH")):  # fmt: skip
            writer.submit(record)
        writer.flush()


def test_the_wish_list_quotes_normal_requests_and_only_counts_the_rest(wishes):
    result = awareness.list_wishes()
    assert result["requests"] == 3 and result["withheld"] == 1
    assert "1 more, rated personal or sensitive, are counted and not quoted" in result["said"]
    quoted = " ".join(result["wishes"])
    assert "compress" in quoted and "hospital" not in quoted
    assert wishes_listing_holds(result, {}, None).passed


def test_the_check_refuses_a_listing_that_quotes_more_than_normal(wishes):
    result = awareness.list_wishes()
    leaked = {**result, "wishes": [*result["wishes"], 'to do: "cancel my hospital appointment"']}
    assert not wishes_listing_holds(leaked, {}, None).passed


def test_an_empty_wish_list_says_so(monkeypatch):
    with TraceStore(default_db_path()):
        pass  # an empty store
    result = awareness.list_wishes()
    assert result["said"] == "Your wish list is empty." and result["wishes"] == []


def test_the_jobs_are_the_queues_own():
    from vesper.jobs.queue import JobStore

    store = JobStore()
    record = {"id": "t" * 32, "entry_point": "cli", "raw_text": "clone x"}
    job = store.submit(capability="gh.clone", version="1.1.0", params={}, record=record)
    result = awareness.list_jobs()
    assert result["count"] == 1 and result["active"] == 1
    assert result["jobs"][0].startswith(job.id[:8] + " gh.clone: pending")
    assert jobs_listing_holds(result, {}, None).passed
    assert not jobs_listing_holds({**result, "jobs": ["deadbeef x: done"]}, {}, None).passed


def test_no_jobs_is_said_plainly():
    result = awareness.list_jobs()
    assert result["count"] == 0 and result["said"].startswith("No jobs yet")


def test_the_briefing_is_counts_and_is_marked_given():
    from vesper.cli import briefing as briefing_cli

    assert briefing_cli.last_briefing() is None
    result = awareness.give_briefing()
    assert briefing_cli.last_briefing() is not None and result["quiet"]
    assert briefing_was_given(result, {}, None).passed
    assert not briefing_was_given({**result, "since": time.time() + 3600}, {}, None).passed


class Vault:
    def __init__(self, *names):
        self.names = set(names)

    def has(self, name):
        return name in self.names


def test_the_models_are_the_pickers_own_and_say_why_one_is_missing(monkeypatch):
    from vesper.cli import secrets as secrets_cli
    from vesper.core.model_registry import selectable

    monkeypatch.setattr(secrets_cli, "vault_factory", lambda: Vault("gemini_api_key"))
    result = awareness.list_models()
    choices = selectable(has_secret=Vault("gemini_api_key").has, offline=False)
    assert result["count"] == len(choices) and result["available"] == sum(
        1 for c in choices if c["available"])  # fmt: skip
    assert any("not available" in line for line in result["models"])
    assert models_listing_holds(result, {}, None).passed
    assert not models_listing_holds({**result, "models": result["models"][1:]}, {}, None).passed


def test_with_no_vault_every_hosted_model_reads_as_missing(monkeypatch):
    from vesper.cli import secrets as secrets_cli

    def broken():
        raise RuntimeError("no Credential Manager here")

    monkeypatch.setattr(secrets_cli, "vault_factory", broken)
    result = awareness.list_models()
    assert result["count"] >= 1 and models_listing_holds(result, {}, None).passed


def test_asked_in_words_the_wish_list_runs_and_its_row_holds_no_sensitive_words(
    wishes, tmp_path, monkeypatch
):
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.core.executor import Executor
    from vesper.core.orchestrator import run_request
    from vesper.safety.sensitivity import EgressGate

    scratch = os.environ["VESPER_HOME"]
    monkeypatch.delenv("VESPER_HOME")  # the registry reads its fixtures from the repository
    registry = Registry.load(embedder=RealisticEmbedder())
    monkeypatch.setenv("VESPER_HOME", scratch)
    with (
        TraceWriter(default_db_path(), redactor=Redactor()) as writer,
        TraceStore(writer.db_path) as store,
    ):
        outcome = run_request(
            "what's on my wish list", registry=registry, embedder=RealisticEmbedder(),
            executor=Executor(runs_root=tmp_path / "runs"), writer=writer, store=store,
            gate=EgressGate(Redactor()), cwd=tmp_path,
        )  # fmt: skip
        writer.flush()
        row = store.get(outcome.trace_id)
    assert outcome.status == "executed" and row["matched_capability"].startswith("gaps.list")
    assert "compress" in row["output_text"] and "hospital" not in row["output_text"]


# The words each view needs (core/parameters._ASKED_READERS). Replayed on the owner's real
# requests (counts only), a meaning match alone sent questions about choosing a model, and a
# request for their reminders, to these views; the rules keep every spec example and nothing else.
ASKED = {
    "own_models_in_request": (
        [
            "which models can you use",
            "what ai models do you have",
            "show me your models",
            "list the models you can answer with",
            "is the local model available",
            "which language models are set up",
            "what models do you use",
        ],
        [
            "what is a large language model",
            "train a model on my data",
            "my model you know is broken",
            "the best ai models for coding",
            "show me model airplanes",
        ],
    ),
    "briefing_in_request": (
        [
            "give me my briefing",
            "catch me up",
            "what did I miss while I was away",
            "what happened while I was gone",
            "any updates since this morning",
        ],
        ["what is the capital of france", "summarise this pdf", "write a cover letter"],
    ),
    "wishes_in_request": (
        [
            "what's on my wish list",
            "read me my wish list",
            "which of my requests could you not handle",
            "what have I asked for that you can't do yet",
            "list the things you couldn't do for me",
        ],
        ["show me the list", "what are my reminders", "list my tasks for today"],
    ),
    "trigger_words_in_request": (
        [
            "what triggers do I have",
            "list my triggers",
            "what automations do you have set up for me",
            "are my triggers paused",
        ],
        ["show me the list", "what are my reminders", "what jobs are running"],
    ),
}


@pytest.mark.parametrize("source", sorted(ASKED))
def test_each_view_needs_words_that_ask_for_it(source):
    from vesper.capabilities.spec import NEEDS_SOURCES
    from vesper.core.parameters import _ASKED_READERS

    asked, not_asked = ASKED[source]
    assert source in NEEDS_SOURCES
    assert all(_ASKED_READERS[source](text) for text in asked)
    assert not any(_ASKED_READERS[source](text) for text in not_asked)


def test_every_view_example_says_what_its_needs_read():
    from vesper.capabilities.loader import load_specs
    from vesper.core.parameters import named_in_request

    views = {"gaps.list", "briefing.give", "models.list", "triggers.list"}
    for spec in (s for s in load_specs() if s.id in views):
        assert spec.intent.needs, spec.id
        for example in spec.intent.examples:
            assert all(named_in_request(spec, name, example) for name in spec.intent.needs), (
                spec.id,
                example,
            )


# core/missing.py (main's, 2026-10-10) replaces a model's denial of a held-back capability. The
# views' subjects are narrow: a denial about something else is never answered with them.
@pytest.mark.parametrize(
    ("capability", "denial", "replaced"),
    [
        ("triggers.enable", "I can't identify your migraine triggers.", False),
        ("triggers.enable", "I can't change vesper's triggers from here.", True),
        ("models.list", "I can't train your models.", False),
        ("models.list", "I can't tell you which models I can use.", True),
        ("briefing.give", "I can't check for software updates.", False),
        ("briefing.give", "I can't give you a briefing yet.", True),
        ("gaps.list", "I can't add that to your Amazon cart.", False),
        ("gaps.list", "I can't read the wish list.", True),
    ],
)
def test_a_denial_is_replaced_only_when_it_names_the_view(capability, denial, replaced):
    from vesper.capabilities.index import Match
    from vesper.capabilities.registry import Registry
    from vesper.core import missing
    from vesper.core.enums import ResolutionPath
    from vesper.core.resolver import Resolution, Verdict

    scratch = os.environ.pop("VESPER_HOME", None)
    try:
        registry = Registry.load()
    finally:
        if scratch is not None:
            os.environ["VESPER_HOME"] = scratch
    resolution = Resolution(
        Verdict.NO_CAPABILITY, ResolutionPath.NONE, "nothing scored enough",
        held_back_by_needs=(capability,),
        held_back_matches=(Match(registry.get(capability), 0.74, 0.74, 0.0, ""),),
    )  # fmt: skip
    found = missing.denial_replaced(denial, "something else entirely", resolution)
    assert (found is not None) is replaced
