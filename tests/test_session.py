"""The session layer: "it", "the pdf", "do it again" — bound from the session, or asked."""

import shutil
from pathlib import Path

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.core import session as ladder
from vesper.core.executor import Executor
from vesper.core.orchestrator import run_request
from vesper.core.parameters import extract
from vesper.memory.traces import TraceRecord, TraceStore, TraceWriter
from vesper.safety.confirm import decide
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate
from vesper.safety.side_effects import assess

FIXTURES = Path(__file__).parent / "fixtures"
SESSION = "s" * 32


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def traces(tmp_path):
    with TraceWriter(tmp_path / "traces.sqlite") as writer, TraceStore(writer.db_path) as store:
        yield writer, store


def executed(writer, capability, params, result=None, *, ts, session=SESSION, **extra):
    import json

    record = TraceRecord(
        entry_point="cli",
        session_id=session,
        ts=ts,
        matched_capability=capability,
        resolution_path="trigger",
        outcome=extra.pop("outcome", "executed"),
        params_json=params,
        output_text=json.dumps(result) if result is not None else None,
        **extra,
    )
    writer.submit(record)
    return record.id


@pytest.fixture
def files(tmp_path):
    folder = tmp_path / "work"
    folder.mkdir()
    for name in ("report.pdf", "report.docx", "notes.md", "budget.xlsx", "other.pdf"):
        (folder / name).write_bytes(b"x")
    return folder


def state_of(traces, registry):
    writer, store = traces
    writer.flush()
    return ladder.load_session(store, SESSION, registry)


def missing_source(registry, text, cwd):
    spec = registry.by_id["pdf.extract_text"]
    return spec, extract(spec, text, cwd=cwd)


# ------------------------------------------------------------------ the session
def test_the_session_is_read_from_the_trace_store(traces, registry, files):
    writer, _ = traces
    first = executed(
        writer,
        "doc.convert",
        {"source_path": str(files / "report.pdf")},
        {"artifact": str(files / "report.docx")},
        ts=1.0,
    )
    executed(
        writer,
        "doc.convert",
        {"source_path": str(files / "notes.md")},
        ts=2.0,
        session="another-session",
    )
    executed(
        writer, "doc.convert", {"source_path": str(files / "notes.md")}, ts=3.0, is_shadow=True
    )
    executed(
        writer, "doc.convert", {"source_path": str(files / "notes.md")}, ts=4.0, outcome="failed"
    )
    state = state_of(traces, registry)
    assert [past.trace_id for past in state.requests] == [first]
    kinds = [(Path(a.path).name, a.kind) for a in state.recent_artifacts]
    assert kinds == [("report.docx", "output"), ("report.pdf", "input")]


def test_a_copy_the_person_has_stands_in_for_the_output(traces, registry, files, tmp_path):
    writer, _ = traces
    parent = executed(
        writer,
        "doc.convert",
        {"source_path": str(files / "report.pdf")},
        {"artifact": str(tmp_path / "runs" / "report.docx")},
        ts=1.0,
    )
    writer.submit(
        TraceRecord(
            entry_point="cli",
            parent_id=parent,
            executed="workspace.deliver",
            params_json={"destination": str(files), "files": ["report.docx"]},
        )
    )
    state = state_of(traces, registry)
    assert state.recent_artifacts[0].path == str(files / "report.docx")
    assert state.recent_artifacts[0].kind == "copy"
    assert all(a.kind != "output" for a in state.recent_artifacts)


# ------------------------------------------------------------------ levels 1 and 3
def test_it_binds_the_one_file_the_last_request_made(traces, registry, files):
    writer, _ = traces
    executed(
        writer,
        "doc.convert",
        {"source_path": str(files / "notes.md")},
        {"artifact": str(files / "report.pdf")},
        ts=1.0,
    )
    spec, extraction = missing_source(registry, "extract the text from it", files)
    assert not extraction.complete
    filled, bindings = ladder.resolve_references(
        spec, extraction, "extract the text from it", state_of(traces, registry)
    )
    assert filled.complete and filled.params["source_path"] == str(files / "report.pdf")
    (binding,) = bindings
    assert binding.level == 1 and binding.kind == "output"
    assert binding.rung == "recent_artifacts[1]"
    assert "report.pdf" not in str(binding.as_trace_detail())  # the path lives in params_json


def test_two_files_that_fit_are_a_question_never_a_pick(traces, registry, files):
    writer, _ = traces
    executed(
        writer,
        "text.diff_and_merge",
        {"left_path": str(files / "report.pdf"), "right_path": str(files / "other.pdf")},
        ts=1.0,
    )
    spec, extraction = missing_source(registry, "extract the text from it", files)
    filled, bindings = ladder.resolve_references(
        spec, extraction, "extract the text from it", state_of(traces, registry)
    )
    assert not filled.complete and not bindings
    assert "more than one file" in filled.problems[0] and "say which" in filled.problems[0]


def test_a_file_that_has_gone_is_never_offered(traces, registry, files):
    writer, _ = traces
    executed(
        writer,
        "doc.convert",
        {"source_path": str(files / "notes.md")},
        {"artifact": str(files / "gone.pdf")},
        ts=1.0,
    )
    spec, extraction = missing_source(registry, "extract the text from it", files)
    filled, _ = ladder.resolve_references(
        spec, extraction, "extract the text from it", state_of(traces, registry)
    )
    # the output is gone, so the file it read is the newest thing that fits
    assert filled.params["source_path"] == str(files / "notes.md")


def test_the_pdf_names_by_type_and_the_report_by_name(traces, registry, files):
    writer, _ = traces
    executed(
        writer,
        "doc.convert",
        {"source_path": str(files / "report.pdf")},
        {"artifact": str(files / "report.docx")},
        ts=1.0,
    )
    state = state_of(traces, registry)
    spec, extraction = missing_source(registry, "extract the text from the pdf", files)
    filled, (binding,) = ladder.resolve_references(
        spec, extraction, "extract the text from the pdf", state
    )
    assert filled.params["source_path"] == str(files / "report.pdf") and binding.level == 3
    spec, extraction = missing_source(registry, "extract the text from the report", files)
    filled, bindings = ladder.resolve_references(
        spec, extraction, "extract the text from the report", state
    )
    assert not bindings and "report.docx" in filled.problems[0]  # two reports: asked


def test_a_named_path_that_is_missing_is_never_replaced(traces, registry, files):
    writer, _ = traces
    executed(
        writer,
        "doc.convert",
        {"source_path": str(files / "notes.md")},
        {"artifact": str(files / "report.pdf")},
        ts=1.0,
    )
    text = "extract the text from missing.pdf"
    spec, extraction = missing_source(registry, text, files)
    filled, bindings = ladder.resolve_references(spec, extraction, text, state_of(traces, registry))
    assert not bindings and not filled.complete


def test_no_cue_no_session_read(registry):
    assert not ladder.refers("extract the text from report.pdf")
    assert ladder.refers("convert it to pdf") and ladder.refers("open the report")


# ------------------------------------------------------------------ level 2
@pytest.mark.parametrize(
    "text",
    [
        "do it again",
        "again",
        "Do that again.",
        "repeat",
        "same again",
        "do the same",
        "run it again please",
        "do it",
    ],
)
def test_repeat_phrasings(text):
    assert ladder.asks_to_repeat(text)


@pytest.mark.parametrize("text", ["convert it again as pdf", "do my taxes", "again and again?"])
def test_not_a_repeat(text):
    assert not ladder.asks_to_repeat(text)


def test_do_the_same_for_substitutes_the_one_file(traces, registry, files):
    writer, _ = traces
    first = executed(
        writer,
        "pdf.extract_text",
        {"source_path": str(files / "report.pdf"), "include_fields": True},
        ts=1.0,
    )
    state = state_of(traces, registry)
    again = ladder.repeat_request("do it again", state, registry, files)
    assert again.spec.id == "pdf.extract_text" and again.from_trace == first
    assert again.params["source_path"] == str(files / "report.pdf")
    other = ladder.repeat_request("do the same for other.pdf", state, registry, files)
    assert other.params["source_path"] == str(files / "other.pdf")
    assert other.params["include_fields"] is True  # everything else as it was
    assert other.bindings[0].level == 2
    # W01: what the repeated request was, before the file changed, for the goal's checks
    # ("do the same for X" sums the column it summed before).
    assert other.earlier["source_path"] == str(files / "report.pdf")
    assert other.earlier is not other.params


def test_repeat_questions(traces, registry, files):
    writer, _ = traces
    assert "nothing in this session" in ladder.repeat_request(
        "do it again", ladder.SessionState(SESSION, ()), registry, files
    )
    executed(writer, "pdf.extract_text", {"source_path": str(files / "gone.pdf")}, ts=1.0)
    state = state_of(traces, registry)
    assert "no longer there" in ladder.repeat_request("again", state, registry, files)
    assert "not in" in ladder.repeat_request("do the same for nothing.pdf", state, registry, files)


def test_a_masked_value_is_never_repeated(traces, registry, files):
    writer, _ = traces
    executed(
        writer,
        "fs.write_text",
        {"path": str(files / "a.txt"), "content": "key [REDACTED:api_key]"},
        ts=1.0,
    )
    question = ladder.repeat_request("again", state_of(traces, registry), registry, files)
    assert "type it again in full" in question


# ------------------------------------------------------------------ the gate
def test_an_action_with_a_value_from_the_session_always_asks(registry):
    spec = registry.by_id["fs.make_folder"]
    decision = decide(
        spec,
        assess("make it", spec.side_effects),
        {"path": "C:/x"},
        references=["path = C:/x (the file vesper made, from request 1234abcd)"],
    )
    assert decision.required and decision.always  # --yes cannot cover it
    assert any("picked this from your session" in reason for reason in decision.reasons)
    tool = registry.by_id["pdf.extract_text"]
    plain = decide(tool, assess("x", tool.side_effects), {}, references=["source_path = y"])
    assert not plain.required  # a tool writing only into vesper's run folder does not ask


# ------------------------------------------------------------------ the request path
def run(text, registry, traces, cwd, tmp_path):
    writer, store = traces
    return run_request(
        text,
        registry=registry,
        embedder=RealisticEmbedder(),
        executor=Executor(runs_root=tmp_path / "runs"),
        writer=writer,
        store=store,
        gate=EgressGate(Redactor()),
        cwd=cwd,
    )


def test_the_request_path_binds_repeats_and_records_it(registry, traces, tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    shutil.copy(FIXTURES / "three_page.pdf", work / "report.pdf")
    first = run("extract the text from report.pdf", registry, traces, work, tmp_path)
    assert first.status == "executed", first.reason

    by_type = run("extract the text from the pdf", registry, traces, work, tmp_path)
    assert by_type.status == "executed", by_type.reason
    assert by_type.extraction.params["source_path"] == str(work / "report.pdf")
    assert by_type.references[0].level == 3

    again = run("do it again", registry, traces, work, tmp_path)
    assert again.status == "executed", again.reason
    writer, store = traces
    writer.flush()
    row = store.get(again.trace_id)
    assert row["resolution_path"] == "session" and row["route"] == "tool"
    assert row["decision_detail"]["references"][0]["level"] == 2
    assert row["latency_by_stage"]["5_references"] >= 0


def test_repeating_nothing_is_one_question(registry, traces, tmp_path):
    outcome = run("do it again", registry, traces, tmp_path, tmp_path)
    assert outcome.status == "needs_input" and "nothing in this session" in outcome.question
    writer, store = traces
    writer.flush()
    row = store.get(outcome.trace_id)
    assert row["route"] == "clarify" and row["outcome"] == "needs_input"


def test_reading_the_session_fits_stage_5(traces, registry, files):
    """Ten requests of this session among 3,000 other rows: well inside stage 5's 5 ms."""
    import time

    writer, store = traces
    for n in range(3000):
        writer.submit(
            TraceRecord(
                entry_point="cli",
                session_id=f"other{n % 50}",
                ts=float(n),
                matched_capability="doc.convert",
                resolution_path="trigger",
                outcome="executed",
                params_json={"source_path": "C:/x.pdf"},
            )
        )
    for n in range(10):
        executed(
            writer,
            "doc.convert",
            {"source_path": str(files / "report.pdf")},
            {"artifact": str(files / "report.docx")},
            ts=5000.0 + n,
        )
    writer.flush()
    timings = []
    for _ in range(30):
        started = time.perf_counter()
        state = ladder.load_session(store, SESSION, registry)
        _ = state.recent_artifacts
        timings.append((time.perf_counter() - started) * 1000)
    timings.sort()
    assert len(state.requests) == 10
    assert timings[len(timings) // 2] < 5.0, f"median {timings[len(timings) // 2]:.2f} ms"
