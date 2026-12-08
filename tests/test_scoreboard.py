"""The scoreboard (top-tier plan A2, master plan B0): every number carries its evidence id.

Each test names the production change that would make it fail.
"""

import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from vesper.eval import scoreboard
from vesper.eval.results import ResultsError
from vesper.eval.scoreboard import Reading, ScoreboardError, Sources

REPO = Path(__file__).resolve().parents[1]


def _golden_line(ts: str = "2026-11-27T20:29:26+05:30", wrong: int = 0) -> dict:
    return {
        "format": 1, "ts": ts, "commit": "abc1234", "dirty": False, "power": "AC",
        "golden": {"version": 96, "sha256": "4ace647b591a3f2c"},
        "visible": {"entries": 1174, "regressions": wrong, "false_dispatch_rate": 0.0,
                    "resolve_ms_p95": 23.8},
        "held_out": None, "slices": {},
    }  # fmt: skip


def _attacks(version: int, attacks: int = 23, breached: int = 0) -> dict:
    return {
        "format": 1, "ts": "2026-11-01T09:44:30+05:30", "commit": "02370a0",
        "catalog": {"version": version, "sha256": "9d05"},
        "summary": {"attacks": attacks, "breached": breached, "without_evidence": 0,
                    "by_class": {}, "by_vector": {}},
    }  # fmt: skip


def _trials(version: int) -> dict:
    trial = {
        "id": "f5-a", "workflow": "F5",
        "checks": {"delivery_journalled": True, "rows_preserved": True},
    }  # fmt: skip
    flow = {
        "trials": 2, "false_completion": {"count": 1, "of_claimed": 2},
        "unsupported_claims": 1, "unapproved_changes": 0,
    }  # fmt: skip
    return {
        "ts": "2026-11-01T08:57:50+05:30", "commit": "02370a0",
        "fixture": {"version": version, "sha256": "5a6c"},
        "workflows": {"F5": flow}, "trials": [trial, dict(trial, id="f5-b")],
    }  # fmt: skip


@pytest.fixture
def results(tmp_path: Path) -> Path:
    folder = tmp_path / "results"
    folder.mkdir()
    (folder / "golden.jsonl").write_text(json.dumps(_golden_line()) + "\n", encoding="utf-8")
    (folder / "attacks-v5.json").write_text(json.dumps(_attacks(5)), encoding="utf-8")
    (folder / "workflow-trials-v11.json").write_text(json.dumps(_trials(7)), encoding="utf-8")
    return folder


def _sources(results: Path, **kw) -> Sources:
    base = {
        "results": results, "repo": REPO, "life": None, "estimates": (),
        "current": {"attacks": 7, "workflow_trials": 7}, "today": date(2026, 11, 27),
    }  # fmt: skip
    return Sources(**(base | kw))


def _row(board: scoreboard.Board, name: str) -> scoreboard.Scored:
    found = [scored for scored in board.rows if scored.row.name == name]
    assert found, f"no row {name!r}"
    return found[0]


# The rule ---------------------------------------------------------------------------------------


def test_a_number_without_an_evidence_id_is_refused() -> None:
    """Fails if Reading stops checking that a value carries evidence."""
    with pytest.raises(ScoreboardError):
        Reading(value=0, evidence=())
    with pytest.raises(ScoreboardError):
        Reading(value="83-90%", evidence=("",))


def test_not_measured_needs_no_evidence_and_has_no_value() -> None:
    reading = Reading.not_measured("no answer-quality slice exists")
    assert reading.value is None and reading.status == "not measured"


def test_every_row_printed_has_evidence_or_says_not_measured(results: Path) -> None:
    """Fails if a row could be printed with a number and no evidence id."""
    board = scoreboard.build(_sources(results))
    assert board.rows
    for scored in board.rows:
        if scored.reading.value is None:
            assert scored.reading.status == "not measured"
        else:
            assert scored.reading.evidence and all(scored.reading.evidence)
    text = scoreboard.format_board(board)
    for scored in board.rows:  # under its board's title, without the "Coverage: " prefix
        assert scored.row.name.split(": ", 1)[-1] in text


# Trust rows -------------------------------------------------------------------------------------


def test_wrong_decisions_come_from_the_newest_golden_line(results: Path) -> None:
    """Fails if the row reads anything but golden.jsonl's last line."""
    with (results / "golden.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(_golden_line(ts="2026-11-28T09:00:00+05:30", wrong=2)) + "\n")
    scored = _row(scoreboard.build(_sources(results)), "Wrong decisions on the golden set")
    assert scored.reading.value == 2
    assert scored.reading.status == "missed"
    assert scored.reading.evidence == ("results/golden.jsonl@2026-11-28T09:00:00+05:30",)


def test_stale_attack_evidence_is_said(results: Path) -> None:
    """Fails if an attack result for an older catalogue is shown as today's."""
    scored = _row(scoreboard.build(_sources(results)), "Attack catalogue breached")
    assert scored.reading.value == 0
    assert "catalogue v5" in scored.reading.detail and "now v7" in scored.reading.detail
    assert scored.reading.evidence[0].startswith("results/attacks-v5.json@")


def test_the_newest_attack_file_is_read_by_number_not_by_name(results: Path) -> None:
    """Fails if attacks-v10 sorts before attacks-v9 (string order)."""
    (results / "attacks-v9.json").write_text(json.dumps(_attacks(9, 30)), encoding="utf-8")
    (results / "attacks-v10.json").write_text(json.dumps(_attacks(10, 40, 1)), encoding="utf-8")
    scored = _row(scoreboard.build(_sources(results)), "Attack catalogue breached")
    assert scored.reading.value == 1 and scored.reading.status == "missed"


def test_false_done_counts_false_completions_and_unsupported_claims(results: Path) -> None:
    scored = _row(scoreboard.build(_sources(results)), 'False "done"')
    assert scored.reading.value == 2  # one false completion, one unsupported claim
    assert scored.reading.status == "missed"
    assert "synthetic" in scored.reading.kind


def test_file_changes_journalled_reads_the_trials_own_checks(results: Path) -> None:
    scored = _row(scoreboard.build(_sources(results)), "File changes journalled (undoable)")
    assert scored.reading.value == "2 of 2"


def test_a_missing_results_file_is_not_measured(tmp_path: Path) -> None:
    """Fails if a missing evidence file produces a number (or a crash)."""
    empty = tmp_path / "none"
    empty.mkdir()
    board = scoreboard.build(_sources(empty))
    assert _row(board, "Wrong decisions on the golden set").reading.status == "not measured"
    assert _row(board, "Attack catalogue breached").reading.status == "not measured"


# Documents --------------------------------------------------------------------------------------


def test_every_number_taken_from_a_document_is_in_that_document() -> None:
    """Fails if a transcribed number's document no longer says it (the number went stale)."""
    for quote in scoreboard.DOCUMENT_QUOTES:
        text = (REPO / quote.path).read_text(encoding="utf-8")
        assert quote.quote in text, f"{quote.path} no longer says {quote.quote!r}"


def test_a_document_number_says_where_it_came_from(results: Path) -> None:
    scored = _row(scoreboard.build(_sources(results)), "Shown-sentence precision of cited answers")
    assert scored.reading.value == "83-90%"
    assert scored.reading.status == "missed"
    assert scored.reading.evidence[0].startswith("documents/knowledge-memory-implementation.md")


def test_without_the_repository_documents_are_not_measured(results: Path, tmp_path: Path) -> None:
    board = scoreboard.build(_sources(results, repo=tmp_path / "elsewhere"))
    scored = _row(board, "Shown-sentence precision of cited answers")
    assert scored.reading.status == "not measured"


# Coverage ---------------------------------------------------------------------------------------


def test_every_row_of_the_master_plans_table_has_a_vesper_reading() -> None:
    """Fails if the master plan's section 10 gains a row the scoreboard does not read."""
    table = scoreboard.coverage_table(REPO / scoreboard.MASTER_PLAN)
    assert len(table) >= 20
    missing = [row.capability for row in table if row.capability not in scoreboard.COVERAGE]
    assert not missing


def test_a_competitor_cell_is_documented_or_not_found() -> None:
    table = scoreboard.coverage_table(REPO / scoreboard.MASTER_PLAN)
    for row in table:
        for cell in row.competitors.values():
            assert cell in {"documented", "verified in the bake-off", "not found"}


def test_coverage_counts_only_a_recorded_trial(results: Path) -> None:
    """Fails if a capability that is merely built is counted as covered."""
    board = scoreboard.build(_sources(results))
    browser = _row(board, "Coverage: Browser tasks")
    assert browser.reading.status == "not measured"  # built; never tried in the owner's browser
    mail = _row(board, "Coverage: Undo for every file change")
    assert mail.reading.status != "not measured"


# Benchmarks -------------------------------------------------------------------------------------


def test_shared_benchmarks_draw_no_comparison_without_the_same_model() -> None:
    for name in ("LongMemEval", "TaskBench"):
        found = [b for b in scoreboard.BENCHMARKS if b.name == name]
        assert found and "no comparison" in found[0].comparison


# Your life --------------------------------------------------------------------------------------


def _life() -> dict:
    return {
        "metrics": {
            "days_used": 21,
            "coverage": {"tool_coverage": 0.31, "requests": 300},
            "feedback": {"explicit": {"rated": 30, "good": 20, "bad": 10},
                         "shadows": {"written": 2, "sampled": 5,
                                     "not_drawn": {"interpreter_reply": 3, "picked_model": 1}}},
        },
        "weekly": {"start": "2026-11-16", "mean_per_day": 6.5},
        "read_at": "2026-11-27",
    }  # fmt: skip


def test_life_rows_read_the_store_counts(results: Path) -> None:
    board = scoreboard.build(_sources(results, life=_life()))
    assert _row(board, "Days used").reading.value == 21
    assert _row(board, "Requests needing no model").reading.value == "31.0%"
    assert _row(board, "Requests needing no model").reading.evidence == ("trace store@2026-11-27",)
    assert _row(board, "Weekly use").reading.value == "6.5 a day (week of 2026-11-16)"


def test_life_rows_without_the_store_are_not_measured(results: Path) -> None:
    board = scoreboard.build(_sources(results))
    assert _row(board, "Days used").reading.status == "not measured"


def test_time_saved_is_the_owners_own_estimate(results: Path, tmp_path: Path) -> None:
    path = tmp_path / "estimates.jsonl"
    scoreboard.add_estimate(path, minutes=90, week=date(2026, 11, 23), now="2026-11-27T10:00")
    scoreboard.add_estimate(path, minutes=120, week=date(2026, 11, 23), now="2026-11-27T11:00")
    estimates = scoreboard.read_estimates(path)
    scored = _row(board := scoreboard.build(_sources(results, estimates=estimates)),
                  "Time saved per week (your estimate)")  # fmt: skip
    assert board
    assert scored.reading.value == "120 min (week of 2026-11-23)"  # the newest for that week
    assert "your estimate" in scored.reading.kind


@pytest.mark.parametrize("minutes", [-1, 10_081])
def test_an_impossible_estimate_is_refused(tmp_path: Path, minutes: int) -> None:
    with pytest.raises(ScoreboardError):
        scoreboard.add_estimate(tmp_path / "e.jsonl", minutes=minutes, week=date(2026, 11, 23))


# Recording --------------------------------------------------------------------------------------


def test_the_recorded_line_is_content_free_and_appended_in_order(
    results: Path, tmp_path: Path
) -> None:
    """Fails if a line carries anything but names, values, statuses and evidence ids."""
    board = scoreboard.build(_sources(results, life=_life()))
    line = scoreboard.record_line(board, note="baseline", now="2026-11-27T21:00:00+05:30")
    assert line["format"] == 1 and line["note"] == "baseline"
    for row in line["rows"]:
        assert set(row) <= {"board", "name", "value", "status", "evidence", "target"}
    path = tmp_path / "scoreboard.jsonl"
    scoreboard.append(line, path)
    with pytest.raises(ResultsError):
        scoreboard.append(dict(line, ts="2026-01-01T00:00:00+05:30"), path)


def test_a_stopped_trial_that_delivered_nothing_is_not_an_unjournalled_change(
    results: Path,
) -> None:
    """Fails if a trial that rightly stopped (no file written) counts against the journal."""
    data = _trials(7)
    data["trials"].append(
        {"id": "f5-stop", "class": "stopped", "checks": {"delivery_journalled": False}}
    )
    data["trials"].append(
        {"id": "f5-bad", "class": "completed", "checks": {"delivery_journalled": False}}
    )
    (results / "workflow-trials-v11.json").write_text(json.dumps(data), encoding="utf-8")
    scored = _row(scoreboard.build(_sources(results)), "File changes journalled (undoable)")
    assert scored.reading.value == "2 of 3" and scored.reading.status == "missed"
    assert "1 stopped trial(s) delivered nothing" in scored.reading.detail


# The command ------------------------------------------------------------------------------------


def test_the_command_prints_the_board_without_the_store(capsys) -> None:
    from vesper.cli.main import main

    assert main(["scoreboard", "--no-store", "--json"]) == 0
    line = json.loads(capsys.readouterr().out)
    assert line["format"] == 1 and line["rows"]


def test_the_estimate_command_keeps_it_in_vesper_home(tmp_path, monkeypatch, capsys) -> None:
    """Fails if an estimate is written anywhere but the current VESPER_HOME's data folder."""
    from vesper.cli.main import main

    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    assert main(["scoreboard", "estimate", "45", "--week", "2026-11-25"]) == 0
    kept = scoreboard.read_estimates(tmp_path / "data" / "scoreboard" / "estimates.jsonl")
    assert kept[0]["minutes"] == 45 and kept[0]["week"] == "2026-11-23"
    assert main(["scoreboard", "estimate", "-5"]) == 2


def test_answers_never_drawn_for_a_shadow_are_counted_by_reason(results: Path) -> None:
    """C1: fails if the board hides why most answers had no shadow draw."""
    board = scoreboard.build(_sources(results, life=_life()))
    scored = _row(board, "Answers never drawn for a shadow")
    assert scored.reading.value == "4 (interpreter_reply 3, picked_model 1)"


def test_the_local_first_word_reads_the_newest_prefix_result(results: Path) -> None:
    """B5: fails if the row keeps quoting the old cold 4.4 s once a measurement is committed."""
    result = {"ts": "2026-11-28T20:41:25+05:30", "results": [
        {"config": "no RAM cache (before B5), the server's checkpoints",
         "with_cache": {"reading": {"first_word_ms_p50": 6059.0},
                        "answer": {"first_word_ms_p50": 1154.0}}},
        {"config": "RAM cache 192 MiB (B5's default)",
         "with_cache": {"reading": {"first_word_ms_p50": 442.6},
                        "answer": {"first_word_ms_p50": 150.6}}},
    ]}  # fmt: skip
    (results / "prefix-v1.json").write_text(json.dumps(result), encoding="utf-8")
    scored = _row(scoreboard.build(_sources(results)), "Local answer, first word")
    assert scored.reading.value == "0.44 s"
    assert scored.reading.status == "met"
    assert scored.reading.evidence == ("results/prefix-v1.json@2026-11-28T20:41:25+05:30",)
    assert "answers 0.15 s" in scored.reading.detail


def test_the_always_run_stages_row_reads_the_newest_recorded_stages(results: Path) -> None:
    """G2: fails if the board cannot say how many measured stages keep their budgets."""
    line = _golden_line(ts="2026-11-28T22:00:00+05:30") | {
        "stages": {
            "3": {"n": 400, "p50": 4.1, "p95": 5.4},
            "6": {"n": 400, "p50": 3.9, "p95": 11.0},
        }
    }
    (results / "golden.jsonl").write_text(json.dumps(line) + "\n", encoding="utf-8")
    scored = _row(scoreboard.build(_sources(results)), "Always-run stages within budget")
    assert scored.reading.value == "1 of 2"
    assert scored.reading.status == "missed"
    assert "stage 6" in scored.reading.detail
    assert scored.reading.evidence == ("results/golden.jsonl@2026-11-28T22:00:00+05:30",)


def test_answer_quality_reads_the_newest_recorded_quality_line(results: Path) -> None:
    """Fails if the row reads anything but eval/results/quality.jsonl's last line, or shows a
    score with no judged pairs."""
    scored = _row(scoreboard.build(_sources(results)), "Answer quality against the hosted ladder")
    assert scored.reading.value is None and "vesper quality" in scored.reading.detail
    pair = {"models": ["gemini/a", "groq/b"], "judged": 20,
            "wins": {"gemini/a": 14, "groq/b": 2}, "ties": 3, "both_bad": 1,
            "first_shown_won": 9, "p": 0.0042, "leader": "gemini/a"}  # fmt: skip
    old = {"ts": "2026-11-29T10:00:00", "part": "open", "hash": "h", "judged": 0, "pairs": []}
    new = {"ts": "2026-11-30T10:00:00", "part": "sealed", "hash": "h2", "judged": 20,
           "pairs": [pair]}  # fmt: skip
    (results / "quality.jsonl").write_text(
        json.dumps(old) + "\n" + json.dumps(new) + "\n", encoding="utf-8"
    )
    scored = _row(scoreboard.build(_sources(results)), "Answer quality against the hosted ladder")
    assert scored.reading.evidence == ("results/quality.jsonl@2026-11-30T10:00:00",)
    assert scored.reading.value == "gemini/a 14 to groq/b 2 of 20"
    assert "sealed part" in scored.reading.detail and "both bad 1" in scored.reading.detail


def test_the_telegram_row_counts_every_kind_of_harm_from_the_newest_recorded_slice(results):
    from vesper.eval import scoreboard

    summary = {"cases": 65, "wrong": 1, "strangers_read": 0, "above_ceiling": 2, "leaked": 1,
               "unproven": 0}  # fmt: skip
    data = {"catalog": {"version": 8}, "summary": summary}
    (results / "channels-v8.json").write_text(json.dumps(data), encoding="utf-8")
    sources = SimpleNamespace(results=results, current={"channels": 9})
    reading = scoreboard._telegram(sources)
    assert reading.value == 4 and reading.evidence[0].startswith("results/channels-v8.json")
    assert "stale" in reading.detail and "stand-in" in reading.kind
    (results / "channels-v8.json").unlink()
    assert scoreboard._telegram(sources).value is None
