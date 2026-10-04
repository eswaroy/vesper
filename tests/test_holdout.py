"""The held-out golden slice (eval/holdout.py): drawn from real requests, labelled by the owner,
reported in aggregate only, and reached by `vesper forget`.

Every store here is a scratch one with synthetic requests; the owner's slice is never read
(conftest's ``never_the_owners_held_out_slice``).
"""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_eval_runner import FakeEmbedder, RouteRegistry
from vesper.core.enums import ResolutionPath
from vesper.core.resolver import Resolution, Verdict
from vesper.eval import holdout
from vesper.eval.golden import GoldenEntry, GoldenSet
from vesper.eval.report import format_report, format_sealed
from vesper.eval.runner import run_eval
from vesper.memory import sqlite as db
from vesper.memory.traces import TraceRecord, TraceWriter, request_hash
from vesper.safety.redaction import Redactor
from vesper.safety.retention import _remove_mentions

REPO = Path(__file__).resolve().parents[1]
CAPABILITIES = {
    "doc.convert": "convert a document",
    "docx.create_from_markdown": "markdown to word",
    "fs.organise": "organise a folder",
}


def row(text, **fields):
    defaults = {"entry_point": "cli", "sensitivity": "NORMAL", "raw_text": text}
    return TraceRecord(**(defaults | fields))


@pytest.fixture
def store(tmp_path):
    """A scratch store: every kind of row the sampler must take or leave."""
    path = tmp_path / "traces.sqlite"
    rows = {
        "dispatched": row("convert report.pdf to word", route="tool", executed="doc.convert@1.0.0"),
        "action": row("organise my downloads", entry_point="voice", route="action"),
        "model": row("what is a b-tree", route="model"),
        "ask": row("explain recursion", executed="gemini/flash"),  # `vesper ask`: no route
        "wish": row("email the report to my boss", route="wish"),
        "repeat": row("What is a   B-tree", route="model"),  # the same words: one draw
        "high": row("my blood test results", route="model", sensitivity="HIGH"),
        "unrated": row("an unrated request", route="model", sensitivity=None),
        "compare": row("compare me", route="model", implicit_signals={"compare": {"id": "x"}}),
        "trigger": row("a new pdf", entry_point="trigger:downloads.new_pdf", route="action"),
        "undo": row("undo that", executed="vesper.undo"),
        "golden": row("turn this docx into a pdf", route="tool"),
        "imported": row("how do I sort a list", entry_point="import:claude", is_bootstrap=True),
        "imported2": row("what is a b-tree", entry_point="import:claude", is_bootstrap=True),
    }
    with TraceWriter(path, redactor=Redactor()) as writer:
        for record in rows.values():
            writer.submit(record)
        writer.flush()
    conn = db.connect(path, read_only=True)
    yield conn, {name: record.id for name, record in rows.items()}
    conn.close()


def test_the_sample_reads_ids_and_routes_and_leaves_out_what_is_not_a_request(store):
    conn, ids = store
    golden = {request_hash("turn this docx into a pdf", Redactor())}
    pools = holdout.candidates(conn, exclude_hashes=golden)
    drawn = {c.trace: c for pool in pools.values() for c in pool}
    for name in ("high", "unrated", "compare", "trigger", "undo", "golden", "imported2"):
        assert ids[name] not in drawn, name  # imported2 repeats a live request's words
    assert drawn[ids["dispatched"]].stratum == "live-dispatched"
    assert drawn[ids["action"]].stratum == "live-dispatched"
    assert drawn[ids["action"]].source == "spoken"
    assert drawn[ids["model"]].stratum == "live-model"
    assert drawn[ids["ask"]].stratum == "live-model"
    assert drawn[ids["wish"]].stratum == "live-other"
    assert drawn[ids["imported"]].source == "imported"
    assert ids["repeat"] not in drawn  # one per distinct text (the stored hash is normalised)


def test_the_draw_is_seeded_stratified_and_fills_a_short_stratum_from_the_history():
    def pool(name, n):
        return [
            holdout.Candidate(f"{name}-{i:03d}", f"h-{name}-{i}", name, "typed") for i in range(n)
        ]

    pools = {
        "live-dispatched": pool("live-dispatched", 50),
        "live-model": pool("live-model", 5),  # short by 15
        "live-other": pool("live-other", 40),
        "imported": pool("imported", 500),
    }
    first = holdout.draw(pools, seed=7)
    assert first == holdout.draw(pools, seed=7)
    assert first != holdout.draw(pools, seed=8)
    by = {name: sum(1 for c in first if c.stratum == name) for name, _ in holdout.STRATA}
    assert by == {"live-dispatched": 30, "live-model": 5, "live-other": 15, "imported": 50}
    assert [c.stratum for c in first[:5]] != ["live-dispatched"] * 5  # shuffled, not in strata


def answers(*typed):
    queue = list(typed)
    return lambda prompt: queue.pop(0)


def test_labelling_shows_the_words_never_what_vesper_did_and_saves_every_answer(tmp_path):
    chosen = [
        holdout.Candidate("t1", "h1", "live-dispatched", "typed"),
        holdout.Candidate("t2", "h2", "live-model", "spoken"),
        holdout.Candidate("t3", "h3", "imported", "imported"),
        holdout.Candidate("t4", "h4", "live-other", "typed"),
        holdout.Candidate("gone", "h5", "imported", "imported"),
    ]
    data = holdout.new_slice(chosen, seed=1)
    texts = {"t1": "convert a.pdf to word", "t2": "what is a b-tree", "t3": "sort a list",
             "t4": "email it to my boss"}  # fmt: skip
    shown: list[str] = []
    saved: list[int] = []
    result = holdout.label_session(
        data, text_of=texts.get, capabilities=CAPABILITIES,
        # ambiguous, then unique prefix; b goes back and t1 is answered again; ? lists; then m, s, w
        ask=answers("doc", "doc.c", "b", "doc.convert", "?", "m", "s", "w"),
        say=shown.append, save_to=lambda d: saved.append(1), today="2026-10-04",
    )  # fmt: skip
    labels = [e["label"] for e in data["entries"]]
    assert labels[0] == {"verdict": "dispatch", "capability": "doc.convert"}
    assert labels[1] == {"verdict": "no_capability", "route": "model"}
    assert labels[2] == holdout.SKIP
    assert labels[3] == {"verdict": "no_capability", "route": "wish"}
    assert labels[4] is None  # its trace was forgotten: nothing to show, nothing labelled
    assert result == {"answered": 5, "left": 1}
    assert len(saved) == 5
    everything = "\n".join(shown)
    assert "convert a.pdf to word" in everything and "(spoken)" in everything
    for hidden in ("live-dispatched", "live-model", "live-other", "stratum"):
        assert hidden not in everything  # what vesper did is never shown
    assert "more than one fits" in everything and "docx.create_from_markdown" in everything


def test_q_stops_and_keeps_what_was_answered():
    data = holdout.new_slice([holdout.Candidate("t1", "h1", "imported", "imported"),
                              holdout.Candidate("t2", "h2", "imported", "imported")])  # fmt: skip
    result = holdout.label_session(
        data, text_of=lambda t: "words", capabilities=CAPABILITIES,
        ask=answers("w", "q"), say=lambda s: None, save_to=lambda d: None,
    )  # fmt: skip
    assert result == {"answered": 1, "left": 1}


def labelled_slice(labels):
    data = holdout.new_slice(
        [holdout.Candidate(f"t{i}", f"h{i}", "imported", "imported") for i in range(len(labels))]
    )
    for entry, label in zip(data["entries"], labels, strict=True):
        entry["label"] = label
    return data


DISPATCH = {"verdict": "dispatch", "capability": "doc.convert"}
MODEL = {"verdict": "no_capability", "route": "model"}
WISH = {"verdict": "no_capability", "route": "wish"}


def test_the_file_round_trips_atomically_and_its_hash_follows_the_labels(tmp_path):
    data = labelled_slice([DISPATCH, MODEL, None, holdout.SKIP])
    path = holdout.save(data, tmp_path / "eval" / "held-out.json")
    assert holdout.load(path) == data
    assert not path.with_name(path.name + ".tmp").exists()
    before = holdout.slice_hash(data)
    data["entries"][2]["label"] = WISH
    assert holdout.slice_hash(data) != before
    assert holdout.status(data) | {"drawn_on": None} == {
        "drawn": 4, "drawn_on": None, "labelled": 3, "skipped": 1, "unlabelled": 0,
        "forgotten": 0, "by_kind": {"dispatch": 1, "model": 1, "wish": 1},
        "by_stratum": {"imported": 4}, "hash": holdout.slice_hash(data)[:12],
    }  # fmt: skip


def test_a_foreign_or_hand_broken_file_is_refused(tmp_path):
    other = tmp_path / "other.json"
    other.write_text(json.dumps({"kind": "something else"}), encoding="utf-8")
    with pytest.raises(holdout.HeldOutError):
        holdout.load(other)
    broken = labelled_slice([{"verdict": "dispatch"}])
    with pytest.raises(holdout.HeldOutError):
        holdout.to_golden(broken, lambda t: "words")


def test_scoring_reads_the_words_from_the_store_and_counts_what_is_gone_or_stale():
    data = labelled_slice([DISPATCH, MODEL, WISH, {"verdict": "dispatch", "capability": "x.gone"}])
    texts = {"t0": "convert a.pdf to word", "t1": "what is a b-tree", "t3": "anything"}
    sealed = holdout.to_golden(data, texts.get, known=["doc.convert", "fs.organise"])
    assert sealed.golden.sealed
    kept = [e.request for e in sealed.golden.entries]
    assert kept == ["convert a.pdf to word", "what is a b-tree"]
    assert (sealed.gone, sealed.stale) == (1, 1)
    assert sealed.hash == holdout.slice_hash(data)


# ------------------------------------------------------------------ never shown
SECRET_WORDS = "please convert the quarterly figures for my landlord"


def sealed_report():
    entries = (
        GoldenEntry(id="held-000", request=SECRET_WORDS, verdict="no_capability", route="model"),
        GoldenEntry(
            id="held-001", request="what is a b-tree", verdict="no_capability", route="model"
        ),
    )

    class Resolver:  # dispatches the first wrongly: a false dispatch only aggregates may reveal
        def resolve(self, text, vector, **kwargs):
            if text == SECRET_WORDS:
                spec = SimpleNamespace(id="doc.convert", capability_class="TOOL")
                return Resolution(Verdict.DISPATCH, ResolutionPath.EMBEDDING, "x", capability=spec)
            return Resolution(Verdict.NO_CAPABILITY, ResolutionPath.NONE, "nothing")

    golden = GoldenSet(entries=entries, source=Path("held-out.json"), sealed=True)
    return run_eval(golden, RouteRegistry(), FakeEmbedder(), resolver=Resolver(), execute=True)


def test_the_slice_is_reported_in_aggregate_only():
    report = sealed_report()
    assert not report.executed  # routing only, whatever was asked
    summary = report.as_dict()
    assert summary["wrong"] == 1 and summary["false_dispatch_rate"] == 0.5
    assert summary["wrong_by_expected"] == {"model": 1}
    text = format_sealed(report, slice_hash="ab" * 32)
    for view in (json.dumps(summary), text):
        assert "held-000" not in view and "held-001" not in view
        assert "landlord" not in view and "b-tree" not in view
        assert "failures" not in view
    with pytest.raises(ValueError, match="sealed"):
        format_report(report)


# ------------------------------------------------------------------ forget reaches it
def test_forget_leaves_a_tombstone_and_the_slice_still_loads(tmp_path):
    data = labelled_slice([DISPATCH, MODEL])
    path = holdout.save(data, tmp_path / "held-out.json")
    removed = _remove_mentions(path, {"t0"})
    assert removed == 1
    after = holdout.load(path)
    assert holdout.status(after)["forgotten"] == 1 and holdout.status(after)["labelled"] == 1
    assert holdout.slice_hash(after) != holdout.slice_hash(data)  # a new slice from here on


# ------------------------------------------------------------------ the command
def test_labelling_refuses_without_a_terminal_and_shows_nothing(capsys):
    from vesper.cli.main import main

    assert main(["holdout", "label"]) == 2
    out = capsys.readouterr()
    assert "labelled by you, at a terminal" in out.err and out.out == ""


def test_status_prints_counts_only(capsys, tmp_path):
    from vesper.cli.main import main

    holdout.save(labelled_slice([DISPATCH, MODEL, None]))
    assert main(["holdout", "status"]) == 0
    out = capsys.readouterr().out
    assert "3 requests" in out and "labelled 2" in out and "t0" not in out


def test_no_slice_is_not_an_error(capsys):
    from vesper.cli.main import main

    assert main(["holdout", "status"]) == 0
    assert "No held-out slice yet" in capsys.readouterr().out
    assert holdout.load() is None


def test_tests_never_see_the_owners_slice(tmp_path):
    assert holdout.default_path().is_relative_to(tmp_path)  # conftest's scratch folder


def test_vesper_eval_scores_a_labelled_slice_from_the_store_in_aggregate(tmp_path, monkeypatch):
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.cli import eval as eval_cli
    from vesper.memory.traces import default_db_path

    monkeypatch.setenv("VESPER_HOME", str(tmp_path / "home"))
    records = [row("convert notes.md to an odt document"), row(SECRET_WORDS)]
    with TraceWriter(default_db_path(), redactor=Redactor()) as writer:
        for record in records:
            writer.submit(record)
        writer.flush()
    data = holdout.new_slice([holdout.Candidate(r.id, "h", "live-other", "typed") for r in records])
    data["entries"][0]["label"] = DISPATCH
    data["entries"][1]["label"] = MODEL
    holdout.save(data)
    registry = Registry.load(embedder=RealisticEmbedder(), project_home=REPO)
    run = eval_cli._held_out(registry, RealisticEmbedder())
    assert run is not None and run.report is not None
    assert run.report.total == 2
    shown = run.text() + json.dumps(run.as_dict())
    assert "landlord" not in shown and "notes.md" not in shown and records[0].id not in shown
    assert run.as_dict()["hash"] == holdout.slice_hash(data)


def test_vesper_eval_says_why_a_slice_was_not_scored(tmp_path, monkeypatch):
    from vesper.cli import eval as eval_cli

    monkeypatch.setenv("VESPER_HOME", str(tmp_path / "home"))
    assert eval_cli._held_out(None, None) is None  # no slice: nothing to say
    holdout.save(labelled_slice([MODEL]))
    run = eval_cli._held_out(None, None)
    assert run.report is None and "no trace store" in run.text()
