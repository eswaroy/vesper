"""Versioned evaluation results (eval/results.py): append-only, content-free, and the held-out
gate that compares a slice only with its own record."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from vesper.eval import results

REPO = Path(__file__).resolve().parents[1]
WHEN = datetime(2026, 10, 4, 12, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))

VISIBLE = {
    "entries": 3,
    "routing_accuracy": 0.6667,
    "recall_at_1": 0.5,
    "false_dispatch_rate": 0.0,
    "route_accuracy": 0.6667,
    "model_answered": ["neg-1"],
    "unanswered": [],
    "regressions": 0,
    "failures": [{"id": "b-2", "outcome": "clarified", "reason": "a request's words"}],
    "not_copied_from_specs": {"recall_at_1": 0.5},
    "questions": {"asked": 2, "needless": 1, "top_right": 1, "nothing_wanted": 0},
    "golden_source": "C:/somewhere/phase-1.yaml",
}


def line(held=None, *, now=WHEN, **kwargs):
    return results.build_line(
        golden_version=28, golden_sha="ab" * 32, visible=VISIBLE, held_out=held,
        slices={"sensitivity_regressions": 0}, commit="abc1234", dirty=True, power="battery",
        now=now, **kwargs,
    )  # fmt: skip


def test_a_line_keeps_numbers_and_ids_never_words_or_paths():
    built = line(note="v28 and the Word fix")
    encoded = json.dumps(built)
    assert built["visible"]["failed"] == ["b-2"]
    assert built["visible"]["model_answered"] == 1  # a count here, ids live in the eval output
    assert built["visible"]["questions"]["needless"] == 1  # C4's gate number, kept
    assert "a request's words" not in encoded and "somewhere" not in encoded
    assert built["golden"] == {"version": 28, "sha256": "ab" * 8}
    assert built["note"] == "v28 and the Word fix" and built["ts"].startswith("2026-10-04T12:00")


def test_the_file_is_append_only_and_in_order(tmp_path):
    path = tmp_path / "golden.jsonl"
    results.append(line(), path)
    results.append(line(now=WHEN + timedelta(minutes=5)), path)
    assert len(results.read(path)) == 2
    assert path.read_bytes().count(b"\r") == 0
    with pytest.raises(results.ResultsError, match="older"):
        results.append(line(now=WHEN - timedelta(days=1)), path)
    assert len(results.read(path)) == 2


def test_a_foreign_line_is_refused(tmp_path):
    path = tmp_path / "golden.jsonl"
    path.write_text('{"something": "else"}\n', encoding="utf-8")
    with pytest.raises(results.ResultsError):
        results.read(path)


HELD = {"scored": True, "hash": "f00d" * 16, "entries": 80, "wrong": 1, "routing_accuracy": 0.8}


def test_the_held_out_gate_compares_a_slice_only_with_its_own_record():
    lines = [line(HELD)]
    assert results.held_out_regression(lines, HELD["hash"], wrong_now=1) is None
    assert results.held_out_regression(lines, HELD["hash"], wrong_now=0) is None
    failed = results.held_out_regression(lines, HELD["hash"], wrong_now=2)
    assert failed and "more than the 1 recorded" in failed and "never look" in failed
    assert results.held_out_regression(lines, "another" * 9, wrong_now=5) is None  # a new slice


def test_the_newest_record_of_a_slice_is_the_baseline():
    later = dict(HELD, wrong=0)
    lines = [line(HELD), line(later, now=WHEN + timedelta(hours=1))]
    assert results.held_out_regression(lines, HELD["hash"], wrong_now=1) is not None


def test_history_prints_one_row_per_record():
    text = results.format_history([line(HELD), line(None, now=WHEN + timedelta(hours=1))])
    rows = text.splitlines()
    assert len(rows) == 3 and "abc1234" in rows[1] and "80 @ f00df00d" in rows[1]
    assert rows[2].rstrip().endswith("(battery)")
    assert "No results recorded" in results.format_history([])


def test_the_golden_hash_ignores_line_endings(tmp_path):
    lf, crlf = tmp_path / "lf.yaml", tmp_path / "crlf.yaml"
    lf.write_bytes(b"version: 1\nentries: []\n")
    crlf.write_bytes(b"version: 1\r\nentries: []\r\n")
    assert results.golden_hash(lf) == results.golden_hash(crlf)


def test_the_base_commit_is_read_with_the_projects_own_git():
    commit, dirty = results.base_commit(REPO)
    assert commit is None or (len(commit) >= 7 and isinstance(dirty, bool))


def test_every_committed_line_is_one_this_code_reads():
    committed = REPO / "src" / "vesper" / "eval" / "results" / "golden.jsonl"
    for recorded in results.read(committed):  # the real, committed history
        assert recorded["golden"]["version"] >= 27
        assert "failures" not in recorded["visible"]  # ids only, never reasons


def test_tests_never_append_to_the_committed_history(tmp_path):
    assert results.RESULTS.is_relative_to(tmp_path)  # conftest's scratch file
