"""W01: what a request asks for beyond the capability that ran it, read by rules.

The positive cases are W00's measured false completions, word for word: a search or a training
run reported done when the words also asked for a summary, an assessment or a suggestion. The
negative cases are the same words where they are a topic, a sheet's name, music, or a question a
tool answers itself: an ask counts only as a clause of its own.
"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from vesper.core.goalwords import asks, unmet


def kinds(text):
    return [ask.kind for ask in asks(text)]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # W00's trials, as the owner said them
        ("summarize the recent research on speculative decoding and suggest one experiment",
         ["summary", "suggestion"]),
        ("Find recent work on speculative decoding and tell me whether it fits our inference "
         "service, with dates and one experiment to try.", ["assessment", "suggestion"]),
        ("What does recent research say about speculative decoding for our Atlas service? Give "
         "sources and a next step.", ["summary", "suggestion"]),
        ("Train atlas-train.ipynb on Kaggle and tell me whether it beats the Atlas baseline.",
         ["assessment"]),
        # the same asks, said otherwise
        ("search arxiv for speculative decoding and summarise the top three", ["summary"]),
        ("convert report.pdf to word and then sum up the findings", ["summary"]),
        ("please summarize report.pdf", ["summary"]),
        ("give me an overview of the papers on LoRA", ["summary"]),
        ("run the notebook on kaggle, then let me know if it does better than v2", ["assessment"]),
        ("find papers on LoRA; recommend one to read first", ["suggestion"]),
        ("check my free slots tomorrow and tell me whether it is worth moving the review",
         ["assessment"]),
    ],
)  # fmt: skip
def test_an_ask_of_its_own_is_read(text, expected):
    assert kinds(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "search arxiv for speculative decoding",
        "find papers that propose new speculative decoding methods",
        "search arxiv for papers comparing LoRA and full fine-tuning",
        "search for papers on summarization",
        "find the paper that summarizes transformer variants",
        "tell me whether the build passed",
        "tell me if my kaggle run finished",
        "will llama 3 8b fit on my gpu",
        "tell me whether qwen 7b fits on my 4GB card",
        "tell me whether it fits my 4GB card",
        "write =SUM(C2:C5) in C7 of atlas.xlsx",
        "set C7 of the summary sheet to 42",
        "search spotify for lo-fi beats",
        "open the proposal.docx",
        "what's on my calendar today",
        "",
    ],
)
def test_the_same_words_inside_a_topic_or_a_tools_own_question_are_not_an_ask(text):
    assert kinds(text) == []


def test_each_kind_is_asked_once_in_the_order_said():
    said = "summarize it, suggest a fix, then summarise the rest and recommend a paper"
    assert kinds(said) == ["summary", "suggestion"]


def test_an_ask_carries_no_words_of_the_request_only_its_kind_and_label():
    (ask,) = asks("Train atlas.ipynb on Kaggle and tell me whether it beats the Atlas baseline.")
    assert ask.kind == "assessment" and ask.label == "the assessment you asked for"
    assert "Atlas" not in ask.label


# ------------------------------------------------------------------ what a capability gives
def spec(examples=(), triggers=()):
    rules = tuple(SimpleNamespace(regex=t) for t in triggers)
    return SimpleNamespace(intent=SimpleNamespace(examples=tuple(examples), triggers=rules))


SEARCH = spec(["search arxiv for speculative decoding", "find papers on LoRA"])


def test_a_capability_that_does_not_write_gives_none_of_the_asks():
    said = "summarize the recent research on speculative decoding and suggest one experiment"
    assert [a.kind for a in unmet(said, SEARCH, writes=False)] == ["summary", "suggestion"]


def test_a_capability_that_writes_gives_every_ask():
    said = "summarize the recent research on speculative decoding and suggest one experiment"
    assert unmet(said, SEARCH, writes=True) == ()


def test_a_capability_gives_an_ask_its_own_examples_make():
    triage = spec(["summarize my newsletters", "sort my inbox"])
    assert unmet("summarize my unread mail", triage, writes=False) == ()


def test_a_capability_gives_an_ask_whose_words_its_own_trigger_takes():
    proposals = spec(["what tools could you write for me"],
                     [r"(?i)\bpropose\s+(?:a\s+|some\s+)?(?:new\s+)?tools?\b"])  # fmt: skip
    assert unmet("propose a tool for my wish list", proposals, writes=False) == ()
    assert [a.kind for a in unmet("list my tools and recommend one", proposals,
                                  writes=False)] == ["suggestion"]  # fmt: skip


def test_no_golden_dispatch_to_a_capability_that_does_not_write_reads_as_partly_done():
    """The false-partial gate: every visible dispatch entry is a request its capability does in
    full, so none may read as asking for more (482 entries, golden v64)."""
    import yaml

    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.core.goals import writes

    registry = Registry.load(embedder=RealisticEmbedder())
    golden = yaml.safe_load(
        (Path(__file__).parents[1] / "src/vesper/eval/golden/phase-1.yaml").read_text("utf-8")
    )
    partly = [
        (entry["id"], [a.kind for a in found])
        for entry in golden["entries"]
        if entry["expect"].get("verdict") == "dispatch"
        and (capability := registry.by_id.get(entry["expect"]["capability"])) is not None
        and (found := unmet(entry["request"], capability, writes=writes(capability, registry)))
    ]
    assert partly == []
