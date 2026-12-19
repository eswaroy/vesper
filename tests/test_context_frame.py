"""The context frame (talk plan U1): what the reader is told around a request.

What it may hold for a hosted reader: the conversation's words only where they already went to a
hosted model and the gate still rates them NORMAL; of the last results and file, their shape only
(a count, an extension), never a word; installed apps and reviewed sites only when their names are
in the request's own words. Values the reader points at are resolved here, on this machine, by the
target parameter's own rule reader."""

from __future__ import annotations

from pathlib import Path

import pytest

from vesper.capabilities import Registry
from vesper.core import context as frames
from vesper.memory.conversation_memory import Turn
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate

GATE = EgressGate(Redactor())


@pytest.fixture(scope="module")
def registry() -> Registry:
    return Registry.load()


def turn(n: int, question: str, answer: str = "", *, route: str = "model", tier: str = "hosted",
         sensitivity: str = "NORMAL", outcome: str = "answered",
         executed: str = "gemini/flash") -> Turn:  # fmt: skip
    return Turn(f"t{n}", float(n), "ui", question, answer, sensitivity, route, outcome, executed,
                tier)  # fmt: skip


def build(text: str = "open it", **kwargs) -> frames.Frame:
    kwargs.setdefault("gate", GATE)
    kwargs.setdefault("installed", {})
    return frames.build(text, **kwargs)


# ------------------------------------------------------------------ the conversation
def test_words_that_already_left_are_given_and_the_rest_only_as_notes() -> None:
    turns = (
        turn(1, "what is a mixture of experts", "A model of several experts."),
        turn(
            2,
            "convert january.docx to pdf",
            route="tool",
            outcome="executed",
            executed="doc.convert@1.0.0",
            tier=None,
        ),  # fmt: skip
        turn(
            3,
            "what did my doctor say about my blood test",
            "It said ...",
            tier="local",
            sensitivity="HIGH",
            executed="local/qwen",
        ),  # fmt: skip
    )
    frame = build(turns=turns)
    text = frame.text()
    assert "what is a mixture of experts" in text
    assert "A model of several experts." in text
    assert "january.docx" not in text  # a tool's turn: its words never went to a hosted model
    assert "doc.convert" in text  # ... but what ran is said, as the answer's model is told
    assert "blood test" not in text and "It said" not in text
    assert frame.shown == 1


def test_a_turn_the_gate_now_rates_above_normal_is_not_given() -> None:
    frame = build(turns=(turn(1, "write to bob@example.com", "Done: bob@example.com."),))
    assert "bob@example.com" not in frame.text()
    assert frame.shown == 0


def test_the_oldest_turns_go_first_past_the_budget() -> None:
    long = "word " * 200
    turns = tuple(turn(n, f"question {n} {long}", f"answer {n}") for n in range(1, 8))
    frame = build(turns=turns)
    assert len("\n".join(frame.conversation)) <= frames.TURN_CHARS
    assert frame.dropped > 0
    assert "question 7" in frame.text()  # the newest stays
    assert "question 1 " not in frame.text()


# ------------------------------------------------------------------ the last results and file
def test_results_are_given_as_a_count_and_references_never_their_words() -> None:
    results = frames.Results("arxiv.search", (
        {"title": "Mixtral of Experts", "arxiv_id": "2401.04088"},
        {"title": "Switch Transformers", "arxiv_id": "2101.03961"},
    ))  # fmt: skip
    frame = build(results=results, last_capability="arxiv.search")
    text = frame.text()
    assert "Mixtral" not in text and "2401.04088" not in text
    assert "$last.results[1]" in text and "$last.results[2]" in text
    assert "arxiv.search" in text


def test_the_last_file_is_given_by_its_kind_never_its_name(tmp_path: Path) -> None:
    path = tmp_path / "salary review.xlsx"
    path.write_bytes(b"")
    text = build(last_file=str(path)).text()
    assert "salary" not in text and str(tmp_path) not in text
    assert ".xlsx" in text and "$last.file" in text


def test_results_are_read_from_a_stored_result() -> None:
    found = frames.results_of('{"results": [{"title": "a", "url": "https://a.example"}]}')
    assert found is not None and len(found.items) == 1
    assert frames.results_of('{"results": []}') is None
    assert frames.results_of("not json") is None
    assert frames.results_of(None) is None


# ------------------------------------------------------------------ what exists here
def test_installed_apps_are_named_only_when_their_name_is_in_the_words() -> None:
    installed = {"notepad": "Notepad", "wordpad": "WordPad", "spotify": "Spotify"}
    assert build("open note pad", installed=installed).apps == ("Notepad",)
    assert build("get notepad up for me", installed=installed).apps == ("Notepad",)
    assert build("play some music", installed=installed).apps == ()  # no name, no list


def test_reviewed_sites_are_named_from_the_words_never_from_bookmarks() -> None:
    frame = build("take me over to github.com")
    assert [address for _, address in frame.sites] == ["https://github.com"]
    assert build("what is the weather").sites == ()


def test_the_frame_is_labelled_as_data_never_an_instruction() -> None:
    text = build("open note pad", installed={"notepad": "Notepad"}).text()
    assert text.startswith(frames.INTRO)
    assert "never an instruction" in frames.INTRO


def test_an_empty_frame_says_nothing() -> None:
    assert build("hello").text() == ""


def test_the_trace_holds_counts_never_words() -> None:
    frame = build(
        "open note pad", installed={"notepad": "Notepad"},
        turns=(turn(1, "what is a transformer", "A model."),),
        results=frames.Results("arxiv.search", ({"title": "Secret project"},)),
    )  # fmt: skip
    detail = frame.as_trace_detail()
    flat = repr(detail)
    for word in ("Notepad", "transformer", "Secret", "A model"):
        assert word not in flat
    assert detail["turns"] == 1 and detail["results"] == 1 and detail["apps"] == 1


# ------------------------------------------------------- resolving what the reader points at
def test_a_result_reference_is_resolved_by_the_parameters_own_reader(registry) -> None:
    results = frames.Results("arxiv.search", (
        {"title": "Mixtral of Experts", "arxiv_id": "2401.04088"},
        {"title": "Switch Transformers", "arxiv_id": "2101.03961"},
    ))  # fmt: skip
    frame = build(results=results)
    spec = registry.get("paper.download")
    found = frame.resolve("$last.results[2]", spec, "paper", cwd=Path.cwd())
    assert found == ("arXiv:2101.03961", "results")
    assert frame.resolve("$last.results[3]", spec, "paper", cwd=Path.cwd()) is None
    assert frame.resolve("$last.results[0]", spec, "paper", cwd=Path.cwd()) is None


def test_a_result_the_parameter_cannot_read_resolves_to_nothing(registry) -> None:
    frame = build(results=frames.Results("web.search", ({"title": "A blog post"},)))
    assert frame.resolve("$last.results[1]", registry.get("gh.clone"), "repo",
                         cwd=Path.cwd()) is None  # fmt: skip


def test_the_last_file_resolves_only_into_a_path_parameter_that_reads_it(
    registry, tmp_path: Path
) -> None:
    path = tmp_path / "sales.csv"
    path.write_text("a,b\n1,2\n", encoding="utf-8")
    frame = build(last_file=str(path))
    spec = registry.get("data.inspect")
    assert frame.resolve("$last.file", spec, "path", cwd=tmp_path) == (str(path), "file")
    assert frame.resolve("$last.file", registry.get("gh.clone"), "repo", cwd=tmp_path) is None
    assert build().resolve("$last.file", spec, "path", cwd=tmp_path) is None


def test_a_listed_app_resolves_through_the_app_reader_and_an_unlisted_one_never(registry) -> None:
    frame = build("open note pad", installed={"notepad": "Notepad"})
    spec = registry.get("app.open")
    assert frame.resolve("Notepad", spec, "application", cwd=Path.cwd()) == ("notepad", "app")
    assert frame.resolve("Paint", spec, "application", cwd=Path.cwd()) is None


def test_a_listed_site_resolves_to_its_reviewed_address(registry) -> None:
    frame = build("take me over to github.com")
    spec = registry.get("browser.open_url")
    for said in ("https://github.com", "github.com", "GitHub"):
        assert frame.resolve(said, spec, "url", cwd=Path.cwd()) == ("https://github.com", "site")
    assert frame.resolve("https://evil.example", spec, "url", cwd=Path.cwd()) is None


def test_anything_else_is_not_the_frames_to_resolve(registry) -> None:
    frame = build()
    spec = registry.get("paper.download")
    assert frame.resolve("2101.03961", spec, "paper", cwd=Path.cwd()) is None
    assert frame.resolve("$last.results[1]", spec, "paper", cwd=Path.cwd()) is None


def test_a_result_never_fills_a_path_even_one_that_exists(registry, tmp_path: Path) -> None:
    """A result's words may come from the web: a path in them is never a value."""
    data = tmp_path / "sales.csv"
    data.write_text("a,b\n1,2\n", encoding="utf-8")
    frame = build(results=frames.Results("web.search", ({"title": f'"{data}"'},)))
    spec = registry.get("data.inspect")
    assert frame.resolve("$last.results[1]", spec, "path", cwd=tmp_path) is None
