"""C5: the owner's preferences as pairs, and a reward head trained on them once there are enough
(training/preferences.py, `vesper preferences`). Synthetic stores only."""

from __future__ import annotations

import json

import numpy as np
import pytest

from vesper.memory.traces import TraceRecord, TraceStore, TraceWriter
from vesper.safety.redaction import Redactor
from vesper.training import preferences


@pytest.fixture
def store(tmp_path):
    with TraceWriter(tmp_path / "traces.sqlite", redactor=Redactor()) as writer:
        yield writer


def _compare(writer, question, answers, cid, *, sensitivity="NORMAL"):
    """One judged comparison: answers is [(text, result), ...] in the order shown."""
    ids = []
    for position, (text, result) in enumerate(answers):
        record = TraceRecord(entry_point="cli", raw_text=question, output_text=text,
                             executed=f"model-{position}", sensitivity=sensitivity,
                             implicit_signals={"compare": {"id": cid, "result": result,
                                                           "position": position}})  # fmt: skip
        writer.submit(record)
        ids.append(record.id)
    return ids


def _answer(writer, question, text, *, rating=None, entry_point="ui"):
    record = TraceRecord(entry_point=entry_point, raw_text=question, output_text=text,
                         route="model", explicit_feedback=rating,
                         sensitivity="NORMAL")  # fmt: skip
    writer.submit(record)
    return record.id


def _conn(writer):
    writer.flush()
    return TraceStore(writer.db_path)._conn()


def test_a_judged_comparison_is_a_pair_and_a_tie_is_none(store):
    won, lost = _compare(store, "what is a monad", [("a clear answer", "win"),
                                                    ("a muddled one", "loss")], "c1")  # fmt: skip
    _compare(store, "what is a functor", [("one", "tie"), ("two", "tie")], "c2")
    pairs = preferences.from_compare(_conn(store))
    assert [(p.source, p.chosen, p.rejected) for p in pairs] == [("compare", won, lost)]


def test_a_comparison_above_normal_is_left_out(store):
    _compare(store, "q", [("a", "win"), ("b", "loss")], "c1", sensitivity="HIGH")
    assert preferences.from_compare(_conn(store)) == []


def _quality(entries):
    return {"kind": "vesper answer-quality set", "format": 1, "entries": entries}


def _judged(trace, part, pick, a="ta", b="tb"):
    return {"trace": trace, "text_hash": f"h-{trace}", "part": part, "skip": False,
            "pairs": [{"models": ["m1", "m2"], "answers": {"m1": a, "m2": b},
                       "shown": ["m1", "m2"], "pick": pick}]}  # fmt: skip


def test_the_quality_sets_open_picks_are_pairs_and_its_sealed_part_never_is():
    data = _quality([_judged("q1", "open", "m1", "a1", "b1"),
                     _judged("q2", "open", "m2", "a2", "b2"),
                     _judged("q3", "open", "tie"), _judged("q4", "open", "both_bad"),
                     _judged("q5", "sealed", "m1", "a5", "b5")])  # fmt: skip
    pairs = preferences.from_quality(data)
    assert [(p.chosen, p.rejected) for p in pairs] == [("a1", "b1"), ("b2", "a2")]
    assert all(p.source == "quality" for p in pairs)


def test_a_pick_someone_else_made_for_the_owner_is_never_a_pair():
    # 2026-12-01 the owner delegated the quality set's judging to Claude: its picks are marked
    # labelled_by claude. A reward model of the owner's taste must not learn Claude's.
    by_claude = _judged("q1", "open", "m1", "a1", "b1")
    by_claude["pairs"][0]["labelled_by"] = "claude"
    by_owner = _judged("q2", "open", "m2", "a2", "b2")
    data = _quality([by_claude, by_owner])
    assert [(p.chosen, p.rejected) for p in preferences.from_quality(data)] == [("b2", "a2")]
    assert preferences.judged_by_others(data) == 1


def test_status_says_how_many_picks_were_left_out_as_not_the_owners(store):
    by_claude = _judged("q1", "open", "m1")
    by_claude["pairs"][0]["labelled_by"] = "claude"
    status = preferences.status(_conn(store), _quality([by_claude]))
    assert status["pairs"]["quality"] == 0 and status["not_the_owners"] == 1


def test_a_skipped_question_gives_no_pair():
    entry = _judged("q1", "open", "m1")
    entry["skip"] = True
    assert preferences.from_quality(_quality([entry])) == []


def test_ratings_pair_only_good_and_bad_answers_to_the_same_question(store):
    good = _answer(store, "explain recursion", "good one", rating=1)
    bad = _answer(store, "explain recursion", "bad one", rating=-1)
    _answer(store, "something else", "lonely bad", rating=-1)
    _answer(store, "a third question", "lonely good", rating=1)
    pairs, counts = preferences.from_ratings(_conn(store))
    assert [(p.chosen, p.rejected) for p in pairs] == [(good, bad)]
    assert counts == {"good": 2, "bad": 2}


def test_status_counts_by_source_and_says_how_far_from_enough(store):
    _compare(store, "q", [("a", "win"), ("b", "loss")], "c1")
    data = _quality([_judged("q1", "open", "m1"), _judged("q2", "open", "tie")])
    status = preferences.status(_conn(store), data)
    assert status["pairs"] == {"compare": 1, "quality": 1, "ratings": 0}
    assert status["total"] == 2 and status["enough"] == preferences.ENOUGH
    assert status["ready"] is False
    assert "pairs" not in json.dumps(status["ratings"])  # counts, never words
    text = json.dumps(status)
    assert "q1" not in text and "a" not in status  # no ids, no words


def test_the_same_pair_from_two_sources_counts_once(store):
    won, lost = _compare(store, "q", [("a", "win"), ("b", "loss")], "c1")
    data = _quality([{**_judged("x", "open", "m1", won, lost)}])
    pairs = preferences.gather(_conn(store), data)
    assert len(pairs) == 1


def test_the_split_is_by_question_so_one_question_is_never_on_both_sides():
    pairs = [preferences.Pair("compare", f"h{i % 40}", f"c{i}", f"r{i}") for i in range(400)]
    sides: dict[str, set[str]] = {}
    for pair in pairs:
        sides.setdefault(pair.question, set()).add(preferences.side(pair))
    assert all(len(s) == 1 for s in sides.values())
    dev = sum(1 for p in pairs if preferences.side(p) == "dev")
    assert 0 < dev < len(pairs)


class Embedder:
    """Vectors where the chosen kind of answer points one way: learnable, like a real taste."""

    model_name = "stand-in"

    def embed(self, texts):
        out = []
        for text in texts:
            rng = np.random.default_rng(abs(hash(text)) % (2**32))
            v = rng.normal(size=8) * 0.1
            v[0] += 1.0 if "clear" in text else -1.0
            out.append(v.tolist())
        return out


def _many(store, n):
    for i in range(n):
        _compare(store, f"question {i}", [(f"clear answer {i}", "win"),
                                          (f"muddled answer {i}", "loss")], f"c{i}")  # fmt: skip


def test_training_is_refused_until_there_are_enough_pairs(store, tmp_path):
    _many(store, 20)
    with pytest.raises(preferences.PreferenceError, match="20 of"):
        preferences.train(_conn(store), None, embedder=Embedder(), out=tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_a_reward_head_learns_the_taste_and_is_kept_as_json_not_a_pickle(store, tmp_path,
                                                                         monkeypatch):  # fmt: skip
    monkeypatch.setattr(preferences, "ENOUGH", 60)
    _many(store, 80)
    report = preferences.train(_conn(store), None, embedder=Embedder(), out=tmp_path / "out")
    assert report["dev"]["pairs"] > 0 and report["dev"]["accuracy"] >= 0.9
    assert "longer_wins" in report["dev"]  # the trivial rule it must beat
    kept = json.loads((tmp_path / "out" / "reward.json").read_text(encoding="utf-8"))
    assert len(kept["weights"]) == 8 and kept["embedder"] == "stand-in"
    assert kept["admitted"] is False  # nothing reads it until the owner admits it
    assert len(kept["answers"]) == 160  # the answers trained on, by id: forget can tell
    assert not list((tmp_path / "out").glob("*.pkl"))


def test_a_trained_head_says_when_answers_it_learnt_from_are_gone(store, tmp_path, monkeypatch):
    monkeypatch.setattr(preferences, "ENOUGH", 60)
    _many(store, 80)
    preferences.train(_conn(store), None, embedder=Embedder(), out=tmp_path / "out")
    conn = _conn(store)
    gone = json.loads((tmp_path / "out" / "reward.json").read_text(encoding="utf-8"))["answers"][0]
    conn.execute("DELETE FROM traces WHERE id = ?", (gone,))
    trained = preferences.trained(conn, out=tmp_path / "out")
    assert trained["forgotten"] == 1 and trained["stale"] is True


# ------------------------------------------------------------------ the command
@pytest.fixture
def home(monkeypatch, tmp_path):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    with TraceWriter(tmp_path / "data" / "traces.sqlite", redactor=Redactor()) as writer:
        _compare(writer, "a private question", [("the secret answer", "win"),
                                                ("another", "loss")], "c1")  # fmt: skip
    return tmp_path


def test_status_prints_counts_and_never_a_word(home, capsys):
    from vesper.cli.main import main

    assert main(["preferences"]) == 0
    out = capsys.readouterr().out
    assert "1 pairs of 300 needed (1 from compare, 0 from quality, 0 from ratings)" in out
    assert "No reward head is trained." in out
    assert "private" not in out and "secret" not in out


def test_train_says_how_far_from_enough_and_writes_nothing(home, capsys, monkeypatch):
    from vesper.cli import preferences as cli
    from vesper.cli.main import main

    monkeypatch.setattr("vesper.triage.embed.BgeSmallEmbedder", lambda: Embedder())
    traced = []
    monkeypatch.setattr(cli, "_trace", lambda started: traced.append(started))
    assert main(["preferences", "train"]) == 1
    assert "Not trained: 1 of 300 pairs" in capsys.readouterr().out
    assert traced == [] and not (home / "data" / "training").exists()
