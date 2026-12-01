"""The answer-quality set (eval/quality.py, top-tier A3): the owner's own questions, two
answers each judged blind by the owner, a sealed part reported in aggregate only, and reached
by `vesper forget`.

Every store here is a scratch one with synthetic questions; the owner's set is never read
(conftest's ``never_the_owners_quality_set``).
"""

import json

import pytest

from vesper.eval import quality
from vesper.memory import sqlite as db
from vesper.memory.traces import TraceRecord, TraceWriter, request_hash
from vesper.safety.redaction import Redactor
from vesper.safety.retention import _remove_mentions

GEMINI = "gemini/gemini-3.5-flash-lite"
GROQ = "groq/openai/gpt-oss-120b"


def row(text, **fields):
    defaults = {"entry_point": "cli", "sensitivity": "NORMAL", "raw_text": text}
    return TraceRecord(**(defaults | fields))


@pytest.fixture
def store(tmp_path):
    """A scratch store holding every kind of row the draw must take or leave."""
    path = tmp_path / "traces.sqlite"
    rows = {
        "model": row("what is a b-tree", route="model"),
        "spoken": row("why is the sky blue", entry_point="ui_voice", route="model"),
        "cache": row("what is a heap", route="cache"),
        "ask": row("explain recursion", executed="gemini/flash"),  # `vesper ask`: no route
        "tool": row("convert report.pdf to word", route="tool", executed="doc.convert@1.0.0"),
        "wish": row("email the report to my boss", route="wish"),
        "high": row("my blood test results", route="model", sensitivity="HIGH"),
        "compare": row("compare me", route="model", implicit_signals={"compare": {"id": "x"}}),
        "files": row("what did I decide in my notes", route="model", plan_json={"corpus": {}}),
        "past": row("what did I ask you about", route="model", plan_json={"past": {}}),
        "followup": row("make it shorter", route="model", plan_json={"conversation": {}}),
        "facts": row(
            "what's my dog called", route="model", decision_detail={"facts": {"surfaced": ["f1"]}}
        ),  # fmt: skip
        "no_facts": row(
            "what is a trie", route="model", decision_detail={"facts": {"surfaced": []}}
        ),
        "measured": row("what is a queue", entry_point="eval", route="model"),
        "repeat": row("What is a   B-tree", route="model"),  # the same words: one draw
        "golden": row("what is a hash map", route="model"),
        "first": row(
            "how do I sort a list",
            entry_point="import:claude",
            is_bootstrap=True,
            session_id="conv-1",
            ts=100.0,
        ),  # fmt: skip
        "second": row(
            "and in reverse?",
            entry_point="import:claude",
            is_bootstrap=True,
            session_id="conv-1",
            ts=200.0,
        ),  # fmt: skip
        "other": row(
            "what is tcp",
            entry_point="import:chatgpt",
            is_bootstrap=True,
            session_id="conv-2",
            ts=150.0,
        ),  # fmt: skip
    }
    with TraceWriter(path, redactor=Redactor()) as writer:
        for record in rows.values():
            writer.submit(record)
        writer.flush()
    conn = db.connect(path, read_only=True)
    yield conn, {name: record.id for name, record in rows.items()}
    conn.close()


def test_the_draw_takes_questions_a_model_answered_on_their_own_and_nothing_else(store):
    conn, ids = store
    golden = {request_hash("what is a hash map", Redactor())}
    pools = quality.candidates(conn, exclude_hashes=golden)
    drawn = {c.trace: c for pool in pools.values() for c in pool}
    for name in ("tool", "wish", "high", "compare", "files", "past", "followup", "facts",
                 "measured", "repeat", "golden", "second"):  # fmt: skip
        assert ids[name] not in drawn, name
    for name in ("model", "spoken", "cache", "ask", "no_facts"):
        assert drawn[ids[name]].stratum == "live", name
    assert drawn[ids["spoken"]].source == "spoken"
    assert drawn[ids["model"]].source == "typed"
    # Only the first question of an imported conversation stands on its own.
    assert drawn[ids["first"]].stratum == drawn[ids["other"]].stratum == "imported"
    assert drawn[ids["first"]].source == "imported"


def test_the_split_is_fixed_by_the_text_hash_alone():
    hashes = [f"{i:064x}" for i in range(3000)]
    parts = [quality.part_of(h) for h in hashes]
    assert parts == [quality.part_of(h) for h in hashes]  # the same answer every time
    sealed = parts.count("sealed") / len(parts)
    assert 0.30 < sealed < 0.37  # about one in three
    assert set(parts) == {"open", "sealed"}


def _pools(live, imported):
    def make(stratum, n):
        out = []
        for i in range(n):
            text_hash = f"{stratum}-{i:04d}"
            out.append(quality.Candidate(f"t-{text_hash}", text_hash, stratum, "typed"))
        return out

    return {"live": make("live", live), "imported": make("imported", imported)}


def test_the_draw_is_seeded_stratified_by_part_and_fills_a_short_live_pool_from_history():
    chosen = quality.draw(_pools(500, 900))
    assert len(chosen) == quality.SIZE
    assert chosen == quality.draw(_pools(500, 900))  # seeded
    assert len({c.text_hash for c in chosen}) == len(chosen)
    for c in chosen:
        assert quality.part_of(c.text_hash) == c.part
    by = {(s, p): sum(1 for c in chosen if (c.stratum, c.part) == (s, p))
          for s in ("live", "imported") for p in ("open", "sealed")}  # fmt: skip
    assert by == quality.quotas()
    assert sum(n for (_, p), n in by.items() if p == "sealed") == quality.SEALED

    short = quality.draw(_pools(10, 900))
    assert len(short) == quality.SIZE  # the history makes up what live use could not give
    assert sum(1 for c in short if c.stratum == "live") == 10


def test_the_set_file_holds_ids_and_hashes_never_words(tmp_path):
    chosen = quality.draw(_pools(500, 900))
    data = quality.new_set(chosen, now=0)
    path = quality.save(data, tmp_path / "quality.json")
    loaded = quality.load(path)
    assert loaded == data
    entry = loaded["entries"][0]
    assert set(entry) == {"trace", "text_hash", "part", "stratum", "source", "skip", "pairs"}
    (tmp_path / "foreign.json").write_text(json.dumps({"kind": "something else"}))
    with pytest.raises(quality.QualityError):
        quality.load(tmp_path / "foreign.json")
    assert quality.load(tmp_path / "missing.json") is None


def _small_set(n=6):
    chosen = quality.draw(_pools(500, 900))[:n]
    return quality.new_set(chosen, now=0)


class Answers:
    """A stand-in for the models: one traced answer per call, or none for a failing model."""

    def __init__(self, failing=()):
        self.failing = set(failing)
        self.calls = []
        self.texts = {}

    def __call__(self, question, model):
        self.calls.append((question, model))
        if model in self.failing:
            return None
        trace = f"answer-{len(self.calls)}"
        self.texts[trace] = f"answer number {len(self.calls)} to: {question}"
        return trace


def _prepare(data, answers, **kwargs):
    saved = []
    counts = quality.prepare(
        data, models=(GEMINI, GROQ), answer=answers, text_of=lambda t: f"question {t}",
        save_to=lambda d: saved.append(json.dumps(d)), sleep=lambda s: None, **kwargs,
    )  # fmt: skip
    return counts, saved


def test_preparing_asks_each_model_once_per_question_and_fixes_a_blind_order():
    data = _small_set(6)
    answers = Answers()
    counts, saved = _prepare(data, answers)
    assert counts == {"prepared": 6, "failed": 0, "gone": 0, "already": 0}
    assert len(answers.calls) == 12 and len(saved) == 6  # saved after every question
    shown = []
    for entry in data["entries"]:
        (pair,) = entry["pairs"]
        assert pair["models"] == sorted([GEMINI, GROQ])
        assert set(pair["answers"]) == {GEMINI, GROQ}
        assert sorted(pair["shown"]) == pair["models"] and pair["pick"] is None
        shown.append(tuple(pair["shown"]))
    assert len(set(shown)) == 2  # both orders occur: position cannot stand for a model
    again = _small_set(6)
    _prepare(again, Answers())
    assert [e["pairs"][0]["shown"] for e in again["entries"]] == [list(s) for s in shown]
    # A second run asks nothing more.
    counts, _ = _prepare(data, answers)
    assert counts["already"] == 6 and len(answers.calls) == 12


def test_a_failing_model_keeps_the_answer_that_came_and_asks_only_for_the_missing_one():
    data = _small_set(2)
    counts, _ = _prepare(data, Answers(failing={GROQ}))
    assert counts["failed"] == 2 and counts["prepared"] == 0
    assert all(set(e["pairs"][0]["answers"]) == {GEMINI} for e in data["entries"])
    assert all(e["pairs"][0]["shown"] is None for e in data["entries"])
    retry = Answers()
    counts, _ = _prepare(data, retry)
    assert counts["prepared"] == 2
    assert [model for _, model in retry.calls] == [GROQ, GROQ]


def test_preparing_paces_calls_to_the_same_model():
    data = _small_set(2)
    waits = []
    clock = iter(range(0, 1000, 1)).__next__  # one second passes per reading
    quality.prepare(
        data, models=(GEMINI, GROQ), answer=Answers(), text_of=lambda t: "q",
        save_to=lambda d: None, sleep=waits.append, clock=lambda: float(clock()), pace_s=4.5,
    )  # fmt: skip
    assert waits and all(0 < w <= 4.5 for w in waits)


def test_a_limit_prepares_only_that_many_questions():
    data = _small_set(6)
    counts, _ = _prepare(data, Answers(), limit=2)
    assert counts["prepared"] == 2
    assert sum(1 for e in data["entries"] if e["pairs"]) == 2


def _label(data, answers, keys):
    said = []
    keys = iter(keys)
    counts = quality.label_session(
        data, text_of=lambda t: f"question {t}", answer_of=answers.texts.get,
        ask=lambda prompt: next(keys), say=said.append, save_to=lambda d: None, today="2026-11-29",
    )  # fmt: skip
    return counts, "\n".join(said)


def test_labelling_shows_both_answers_blind_and_records_the_owners_pick():
    data = _small_set(4)
    answers = Answers()
    _prepare(data, answers)
    counts, shown = _label(data, answers, ["a", "b", "t", "x"])
    assert counts == {"judged": 4, "skipped": 0, "left": 0}
    assert GEMINI not in shown and GROQ not in shown and "gemini" not in shown.lower()
    picks = [e["pairs"][0] for e in data["entries"]]
    assert picks[0]["pick"] == picks[0]["shown"][0]
    assert picks[1]["pick"] == picks[1]["shown"][1]
    assert picks[2]["pick"] == "tie" and picks[3]["pick"] == "both_bad"
    assert all(p["labelled"] == "2026-11-29" for p in picks)


def test_the_owner_can_skip_a_question_go_back_and_stop():
    data = _small_set(4)
    answers = Answers()
    _prepare(data, answers)
    counts, shown = _label(data, answers, ["?", "nonsense", "s", "a", "<", "b", "q"])
    assert "both bad" in shown  # the help names every choice
    entries = data["entries"]
    assert entries[0]["skip"] is True  # needs earlier context, unclear, or private
    assert entries[1]["pairs"][0]["pick"] == entries[1]["pairs"][0]["shown"][1]  # redone
    assert counts == {"judged": 1, "skipped": 1, "left": 2}


def test_a_pair_whose_answer_was_forgotten_is_not_shown():
    data = _small_set(2)
    answers = Answers()
    _prepare(data, answers)
    gone = data["entries"][0]["pairs"][0]["answers"][GEMINI]
    del answers.texts[gone]
    counts, _ = _label(data, answers, ["a"])
    assert counts["judged"] == 1
    assert data["entries"][0]["pairs"][0]["pick"] is None


def _judged(picks_by_part):
    """A set with judged pairs: {part: [winner, ...]}, a winner GEMINI, GROQ, tie or both_bad."""
    entries = []
    n = 0
    for part, picks in picks_by_part.items():
        for pick in picks:
            n += 1
            first = (GEMINI, GROQ) if n % 2 else (GROQ, GEMINI)
            entries.append({
                "trace": f"q{n}", "text_hash": f"h{n}", "part": part, "stratum": "live",
                "source": "typed", "skip": False,
                "pairs": [{"models": sorted([GEMINI, GROQ]),
                           "answers": {GEMINI: f"a{n}", GROQ: f"b{n}"}, "shown": list(first),
                           "pick": {"tie": "tie", "both_bad": "both_bad"}.get(pick, pick),
                           "labelled": "2026-11-29"}],
            })  # fmt: skip
    return {"kind": quality.KIND, "format": quality.FORMAT, "seed": quality.SEED,
            "drawn": "2026-11-29", "entries": entries}  # fmt: skip


def test_scoring_counts_wins_ties_and_both_bad_per_pair_with_a_sign_test():
    data = _judged({"open": [GEMINI] * 14 + [GROQ] * 2 + ["tie"] * 3 + ["both_bad"]})
    (pair,) = quality.score(data, "open")
    assert pair["models"] == sorted([GEMINI, GROQ])
    assert pair["judged"] == 20
    assert pair["wins"] == {GEMINI: 14, GROQ: 2}
    assert pair["ties"] == 3 and pair["both_bad"] == 1
    assert pair["p"] < 0.01 and pair["leader"] == GEMINI
    assert 0 <= pair["first_shown_won"] <= 16
    even = quality.score(_judged({"open": [GEMINI] * 5 + [GROQ] * 4}), "open")[0]
    assert even["leader"] is None and even["p"] > 0.5


def test_the_sealed_part_is_scored_apart_and_has_its_own_hash():
    data = _judged({"open": [GEMINI] * 4, "sealed": [GROQ] * 3})
    assert quality.score(data, "open")[0]["wins"] == {GEMINI: 4, GROQ: 0}
    assert quality.score(data, "sealed")[0]["wins"] == {GEMINI: 0, GROQ: 3}
    before = quality.set_hash(data, "sealed")
    data["entries"][-1]["pairs"][0]["pick"] = GEMINI
    assert quality.set_hash(data, "sealed") != before
    assert quality.set_hash(data, "open") == quality.set_hash(
        _judged({"open": [GEMINI] * 4, "sealed": [GROQ] * 3}), "open"
    )
    with pytest.raises(ValueError):
        quality.score(data, "everything")


def test_status_is_counts_only():
    data = _judged({"open": [GEMINI, "tie"], "sealed": [GROQ]})
    data["entries"][0]["skip"] = True
    found = quality.status(data)
    assert found["drawn"] == 3 and found["skipped"] == 1
    assert found["by_part"] == {"open": 2, "sealed": 1}
    assert found["judged"] == {"open": 1, "sealed": 1}
    assert found["prepared"] == 3
    text = json.dumps(found)
    assert "q1" not in text and "a1" not in text and GEMINI not in text
    assert quality.status(None) == {"drawn": 0}


def test_forget_takes_a_question_or_an_answer_out_of_the_set(tmp_path):
    data = _judged({"open": [GEMINI, GROQ, GEMINI]})
    path = quality.save(data, tmp_path / "quality.json")
    assert _remove_mentions(path, {"q1"}) == 1  # the question's trace
    assert _remove_mentions(path, {"b2"}) == 1  # one answer of another question
    left = quality.load(path)
    assert left["entries"][0] == {"forgotten": True}  # positions kept, nothing named
    (pair,) = quality.score(left, "open")
    assert pair["judged"] == 1 and pair["wins"] == {GEMINI: 1, GROQ: 0}
    found = quality.status(left)
    assert found["forgotten"] == 1 and found["drawn"] == 2


def test_the_exclusions_hold_the_visible_golden_set_and_the_routing_held_out_slice():
    held = {"entries": [{"trace": "x", "text_hash": "held-1"}, {"forgotten": True}]}
    assert quality.exclusions({"vis-1"}, held) == {"vis-1", "held-1"}
    assert quality.exclusions({"vis-1"}, None) == {"vis-1"}


def test_a_results_line_is_content_free(tmp_path):
    data = _judged({"open": [GEMINI] * 3, "sealed": [GROQ] * 2})
    line = quality.record_line(data, "sealed", note="baseline", now=0, commit="abc1234")
    assert line["part"] == "sealed" and line["hash"] == quality.set_hash(data, "sealed")
    assert line["pairs"][0]["wins"] == {GEMINI: 0, GROQ: 2}
    path = tmp_path / "quality.jsonl"
    quality.append(line, path)
    quality.append(line, path)
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2 and "q1" not in lines[0] and "a1" not in lines[0]


# ------------------------------------------------------------------ the command
def _args(**fields):
    from types import SimpleNamespace

    defaults = {"quality_command": None, "models": None, "limit": None, "sealed": False,
                "record": False, "note": ""}  # fmt: skip
    return SimpleNamespace(**(defaults | fields))


@pytest.mark.parametrize("command", ["prepare", "label"])
def test_preparing_and_labelling_are_the_owners_and_refuse_without_a_terminal(command, capsys):
    from vesper.cli import quality as quality_cli

    assert quality_cli._run(_args(quality_command=command)) == quality_cli.EXIT_REFUSED
    assert "Nothing was done" in capsys.readouterr().err
    assert not quality.default_path().exists()  # nothing drawn, nothing asked


def test_status_says_counts_only(capsys):
    from vesper.cli import quality as quality_cli

    assert quality_cli._run(_args()) == 0
    assert "No answer-quality set yet" in capsys.readouterr().out
    quality.save(_judged({"open": [GEMINI, "tie"], "sealed": [GROQ]}))
    assert quality_cli._run(_args(quality_command="status")) == 0
    out = capsys.readouterr().out
    assert "3 questions" in out and "judged open 2 and sealed 1" in out
    assert "q1" not in out and GEMINI not in out


def test_score_shows_a_part_and_records_only_with_a_note(capsys):
    from vesper.cli import quality as quality_cli

    quality.save(_judged({"open": [GEMINI] * 3, "sealed": [GROQ] * 2}))
    assert quality_cli._run(_args(quality_command="score")) == 0
    out = capsys.readouterr().out
    assert "The open part" in out and "wins 3 to 0" in out
    assert quality_cli._run(_args(quality_command="score", sealed=True, record=True)) == 2
    assert not quality.results_path().exists()
    assert quality_cli._run(_args(quality_command="score", sealed=True, record=True,
                                  note="baseline")) == 0  # fmt: skip
    (line,) = quality.results_path().read_text(encoding="utf-8").splitlines()
    assert json.loads(line)["part"] == "sealed" and json.loads(line)["note"] == "baseline"


def test_each_answer_is_one_ask_at_the_eval_entry_point_never_a_re_ask():
    from types import SimpleNamespace

    from vesper.cli import quality as quality_cli

    calls = []

    def ask(question, **kwargs):
        calls.append((question, kwargs))
        if kwargs["providers"][0] == "groq-config":
            return SimpleNamespace(status="blocked", cascade=None, trace_id="t-blocked")
        done = SimpleNamespace(completion=SimpleNamespace(text="an answer"))
        return SimpleNamespace(status="answered", cascade=done, trace_id="t-1")

    writer = SimpleNamespace(flush=lambda: None)
    answer = quality_cli.answerer(
        ask, {GEMINI: "gemini-config", GROQ: "groq-config"}, writer=writer, store="s"
    )
    assert answer("what is a b-tree", GEMINI) == "t-1"
    assert answer("what is a b-tree", GROQ) is None  # blocked: no answer, nothing kept
    (_, first), _ = calls
    assert first["entry_point"] == "eval" and first["signal_previous"] is False
    assert first["providers"] == ["gemini-config"] and first["store"] == "s"


def test_the_eval_entry_point_asks_nobody_and_is_no_ones_use():
    from vesper.core.enums import validate_entry_point
    from vesper.eval import holdout, metrics
    from vesper.safety.confirm import surface_for

    assert validate_entry_point("eval") == "eval"
    assert not surface_for("eval").can_ask
    assert "eval" not in holdout.PERSON and "eval" not in metrics.PERSON


def test_forget_and_purge_reach_the_quality_set():
    from vesper.cli import lifecycle

    places = lifecycle._places()
    assert quality.default_path().parent.name == places["quality"].name == "quality"
    assert places["quality"] in lifecycle._private_dirs(places)


def test_a_results_line_says_who_judged():
    data = _judged({"open": [GEMINI] * 2, "sealed": [GROQ] * 2})
    assert quality.record_line(data, "sealed", note="n", now=0)["judged_by"] == ["owner"]
    for entry in data["entries"]:
        entry["pairs"][0]["labelled_by"] = "claude"
    assert quality.record_line(data, "sealed", note="n", now=0)["judged_by"] == ["claude"]
