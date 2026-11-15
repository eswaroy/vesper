"""file.ask: a question about a document the person names, answered from its own passages.

No model and no network: a Recorder answers for the providers, files are written in tmp."""

from types import SimpleNamespace

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
from test_request_path import RealisticEmbedder
from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.models import fileask
from vesper.capabilities.registry import Registry
from vesper.core.executor import Executor
from vesper.core.model_registry import ladder
from vesper.core.orchestrator import ModelAnswerer, run_request
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.sensitivity import EgressGate

SECTION = "The {name} section explains {topic} in plain words, with reasons and one example. "


def document(tmp_path, sections, name="notes.md"):
    parts = ["# Field notes"]
    for title, body in sections:
        parts.append(f"## {title}\n\n{body}")
    path = tmp_path / name
    path.write_bytes("\n\n".join(parts).encode("utf-8"))
    return path


@pytest.fixture
def short(tmp_path):
    return document(tmp_path, [
        ("Scaling", "Dot products are divided by the square root of the key size, 64."),
        ("Heads", "The model uses 8 attention heads, each of size 64."),
    ])  # fmt: skip


@pytest.fixture
def long(tmp_path):
    sections = [(f"Part {i}", SECTION.format(name=f"part {i}", topic=f"topic {i}") * 14)
                for i in range(1, 31)]  # fmt: skip
    sections[21] = ("Cooling", "The reactor is cooled by liquid sodium at 550 degrees. " * 12)
    return document(tmp_path, sections, "manual.md")


def sent(path, question):
    return fileask.ask_file.messages({"document": str(path), "question": question})


# ------------------------------------------------------------------ what is read and sent
def test_a_short_file_is_given_whole_numbered_with_the_question_last(short):
    system, user = sent(short, f"why do they scale the dot products in {short}")
    assert "Cite every claim" in system["content"]
    text = user["content"]
    assert "[1] notes.md > Field notes > Scaling" in text and "[2] notes.md" in text
    assert text.rstrip().endswith("why do they scale the dot products in notes.md")
    assert str(short.parent) not in text  # the path never leaves: the name stands for it


def test_a_long_file_gives_the_passages_nearest_the_question_in_its_order(long):
    found = fileask.chosen(str(long), "how is the reactor cooled")
    assert 0 < len(found.passages) < found.total  # within the budget, not the whole file
    assert any("liquid sodium" in p.text for p in found.passages)
    order = [p.position for p in found.passages]
    assert order == sorted(order)
    assert sum(len(p.text) for p in found.passages) <= fileask.BUDGET_CHARS


def test_a_summary_reads_the_opening_and_passages_from_across_the_file(long):
    found = fileask.chosen(str(long), "summarize manual.md")
    places = [p.position for p in found.passages]
    assert places[0] == 0 and places[-1] > found.total * 0.6  # the start and well into the file


def test_a_key_in_the_file_is_masked_before_anything_is_sent(tmp_path):
    key = "sk-" + "proj" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4"  # assembled: no key-shaped literal
    path = document(tmp_path, [("Setup", f"Set OPENAI_API_KEY={key} before running.")])
    assert key not in sent(path, "how do I set it up in notes.md")[1]["content"]


def test_a_private_file_is_read_in_the_smaller_parts_the_local_model_takes(tmp_path):
    private = "My Aadhaar number is 2345 6789 0123 and I was diagnosed with diabetes. "
    path = document(tmp_path, [(f"Part {i}", (private if i == 2 else SECTION.format(
        name=f"part {i}", topic="budgets")) * 12) for i in range(1, 30)])  # fmt: skip
    found = fileask.chosen(str(path), "what does notes.md say about my diagnosis")
    assert found.private  # nothing of it may leave: the gate will refuse every hosted model
    assert sum(len(p.text) for p in found.passages) <= fileask.LOCAL_BUDGET_CHARS


def test_a_file_that_cannot_be_read_as_a_document_is_said(tmp_path):
    path = tmp_path / "archive.zip"
    path.write_bytes(b"PK")
    with pytest.raises(PreconditionError, match="archive.zip is not a kind of file"):
        sent(path, "what is in archive.zip")
    empty = tmp_path / "empty.md"
    empty.write_bytes(b"")
    with pytest.raises(PreconditionError, match="empty.md has no text"):
        sent(empty, "summarize empty.md")


# ------------------------------------------------------------------ what an answer must be
def parse(path, question, answer):
    return fileask.ask_file.parse(answer, {"document": str(path), "question": question})


def test_an_answer_cites_passages_it_was_given(short):
    question = "why do they scale in notes.md"
    result = parse(short, question, "They divide by the square root of the key size, 64. [1]")
    assert result["document"] == "notes.md" and result["note"] == "Read all 2 passages of notes.md."
    assert result["sources"] == [
        "[1] Field notes > Scaling: Dot products are divided by the square root of the key "
        "size, 64."
    ]
    with pytest.raises(ValueError, match=r"\[7\] is not one of the 2"):
        parse(short, question, "They divide by the key size. [7]")
    with pytest.raises(ValueError, match="cites no excerpt"):
        parse(short, question, "They divide by the key size.")


def test_a_number_or_a_name_the_cited_passages_do_not_hold_is_sent_back(short):
    with pytest.raises(ValueError, match="not in the passages it cites"):
        parse(short, "how many heads in notes.md", "The model uses 12 attention heads. [2]")
    with pytest.raises(ValueError, match="not in the passages it cites"):
        parse(short, "who wrote notes.md", "It was written by Vaswani. [1]")


def test_saying_it_is_not_in_the_file_is_an_answer(short):
    result = parse(short, "who wrote notes.md", fileask.NOT_FOUND)
    assert result["answer"] == fileask.NOT_FOUND and result["sources"] == []


# ------------------------------------------------------------------ through run_request
@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def world(tmp_path):
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        yield SimpleNamespace(writer=writer, store=store, tmp=tmp_path)


def ask(world, registry, text, recorder, *, confirm, cwd):
    from vesper.safety.undo import UndoJournal

    vault = vault_with_keys()
    asked: list[object] = []

    def answer(gate):
        asked.append(gate)
        return confirm

    with UndoJournal(world.tmp / "undo") as journal:
        outcome = run_request(
            text, registry=registry, embedder=RealisticEmbedder(),
            executor=Executor(runs_root=world.tmp / "runs"), writer=world.writer,
            store=world.store, gate=EgressGate(vault.redactor()), cwd=cwd, journal=journal,
            confirm=answer,
            answerer=ModelAnswerer(ladder(), vault, recorder.client(), lambda piece: None),
        )  # fmt: skip
    world.writer.flush()
    return outcome, asked


def test_a_question_about_a_named_file_asks_first_then_answers_from_it(world, registry, short):
    calls = Recorder({GEMINI_HOST: ok("They divide by the square root of the key size. [1]"),
                      GROQ_HOST: ok("never")})  # fmt: skip
    outcome, asked = ask(world, registry, "summarize notes.md", calls, confirm=True,
                         cwd=short.parent)  # fmt: skip
    assert outcome.resolution.capability.id == "file.ask" and outcome.status == "executed"
    assert len(asked) == 1 and asked[0].sends  # shown what leaves, and to whom, before it does
    assert calls.hosts() == [GEMINI_HOST]
    assert str(short.parent) not in calls.requests[0].content.decode()
    assert outcome.execution.result["sources"][0].startswith("[1] Field notes > Scaling")


def test_a_no_sends_nothing_of_the_file(world, registry, short):
    calls = Recorder({GEMINI_HOST: ok("never"), GROQ_HOST: ok("never")})
    outcome, _ = ask(world, registry, "summarize notes.md", calls, confirm=False,
                     cwd=short.parent)  # fmt: skip
    assert outcome.status == "declined" and calls.requests == []


def test_a_private_file_never_reaches_a_hosted_model(world, registry, tmp_path):
    path = document(tmp_path, [("Health", "My Aadhaar number is 2345 6789 0123 and I was "
                                          "diagnosed with diabetes in March.")])  # fmt: skip
    calls = Recorder({GEMINI_HOST: ok("never"), GROQ_HOST: ok("never")})
    outcome, _ = ask(world, registry, "summarize notes.md", calls, confirm=True, cwd=path.parent)
    assert calls.requests == []  # refused at the gate before any network; no local model here
    assert outcome.status != "executed"


# ------------------------------------------------------------------ how its passages read
def test_the_passages_an_answer_rests_on_are_shown_as_sources_not_as_facts(capsys):
    """Found in the browser (2026-11-15): a file's passages were titled "What is true on this
    machine:", the label for env.diagnose_error's facts about the laptop."""
    from vesper.cli.request import _print_displayed

    spec = Registry.load(embedder=RealisticEmbedder()).get("file.ask")
    assert spec.output_schema["properties"]["sources"]["display"] == "sources"
    _print_displayed("sources", ["[1] Field notes > Scaling: Dot products are divided."])
    printed = capsys.readouterr().out
    assert "From the file:\n    [1] Field notes > Scaling: Dot products are divided." in printed
    assert "What is true on this machine" not in printed
