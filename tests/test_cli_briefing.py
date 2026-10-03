"""The morning briefing: counts from stores vesper already keeps, nothing written to them."""

import json
import time
from dataclasses import dataclass
from enum import Enum

import pytest

from vesper.cli import briefing
from vesper.core.governor import Budget


class FakeState(Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    DONE = "DONE"
    FAILED = "FAILED"


@dataclass(slots=True)
class FakeJob:
    state: FakeState
    finished_at: float | None = None


BUDGET = Budget()


def test_a_quiet_period_says_so():
    report = briefing.build(
        1000.0, trace_conn=[], jobs=[], triggers=[], cost_rows=[], budget=BUDGET
    )
    assert report.quiet
    assert "Nothing since" in briefing.render(report)
    assert "All quiet since" in briefing.render(report, spoken=True)


def test_requests_are_split_into_did_work_and_failed():
    rows = [
        (1001.0, "executed", 100),
        (1002.0, "answered", 100),
        (1003.0, "failed", 100),
        (1004.0, "no_capability", 100),  # not "failed": a wish, not a failure
    ]
    report = briefing.build(
        1000.0, trace_conn=rows, jobs=[], triggers=[], cost_rows=[], budget=BUDGET
    )
    assert report.requests == 4
    assert report.did_work == 2
    assert report.failed == 1
    assert not report.quiet


def test_jobs_split_into_active_and_finished_since():
    jobs = [
        FakeJob(FakeState.RUNNING),
        FakeJob(FakeState.PENDING),
        FakeJob(FakeState.DONE, finished_at=1500.0),  # since the briefing's `since`
        FakeJob(FakeState.FAILED, finished_at=1600.0),
        FakeJob(FakeState.DONE, finished_at=500.0),  # finished before `since`: not counted
    ]
    report = briefing.build(
        1000.0, trace_conn=[], jobs=jobs, triggers=[], cost_rows=[], budget=BUDGET
    )
    assert report.jobs_active == 2
    assert report.jobs_done == 1
    assert report.jobs_failed == 1


def test_trigger_firings_are_counted_and_named():
    triggers = [
        {"trigger_id": "downloads.new_pdf"},
        {"trigger_id": "downloads.new_pdf"},
        {"trigger_id": "health.weekly"},
    ]
    report = briefing.build(
        1000.0, trace_conn=[], jobs=[], triggers=triggers, cost_rows=[], budget=BUDGET
    )
    assert report.trigger_firings == 3
    assert report.triggers_fired == ("downloads.new_pdf", "health.weekly")


def test_cost_comes_from_the_same_build_as_vesper_cost():
    rows = [{"ts": 1000.0, "tier": "hosted", "executed": "gemini/x", "cost_usd": 0.01}]
    report = briefing.build(
        1000.0, trace_conn=[], jobs=[], triggers=[], cost_rows=rows,
        budget=Budget(monthly_usd_cap=1.0),
    )  # fmt: skip
    assert report.month_to_date_usd == pytest.approx(0.01)
    assert report.used_pct == pytest.approx(1.0)


# ------------------------------------------------------------------ rendering
def test_render_names_every_nonzero_count():
    report = briefing.Briefing(
        since=1000.0, requests=5, did_work=4, failed=1, jobs_active=2, jobs_done=3,
        jobs_failed=1, trigger_firings=2, triggers_fired=("downloads.new_pdf",), wish_list=3,
        month_to_date_usd=0.05, monthly_cap_usd=20.0, used_pct=0.25,
    )  # fmt: skip
    typed = briefing.render(report)
    assert "5 request(s), 4 did work" in typed and "1 failed" in typed
    assert "2 job(s) still running" in typed
    assert "3 job(s) finished, 1 failed" in typed
    assert "2 trigger firing(s) (downloads.new_pdf)" in typed
    assert "3 new thing(s) on the wish list" in typed
    assert "$0.05" in typed.replace("0.0500", "0.05")  # the field is to 4 dp
    spoken = briefing.render(report, spoken=True)
    assert spoken.startswith("Since ") and spoken.endswith(".")
    assert "budget" not in spoken  # used_pct is well under the 70% spoken threshold


def test_a_high_spend_is_mentioned_only_when_spoken():
    report = briefing.Briefing(since=1000.0, requests=1, did_work=1, used_pct=75.0)
    assert "budget" in briefing.render(report, spoken=True)
    assert "budget" not in briefing.render(report)  # the typed line always shows the number


def test_as_dict_is_json_safe():
    report = briefing.build(
        1000.0, trace_conn=[], jobs=[], triggers=[], cost_rows=[], budget=BUDGET
    )
    json.dumps(report.as_dict())  # raises if anything is not serialisable


# ------------------------------------------------------------------ remembering "last time"
def test_no_state_file_means_no_last_briefing(tmp_path):
    assert briefing.last_briefing(tmp_path / "last.json") is None


def test_marking_and_reading_round_trips(tmp_path):
    path = tmp_path / "briefing" / "last.json"
    briefing.mark_given(1234.5, path)
    assert briefing.last_briefing(path) == 1234.5


def test_a_corrupt_state_file_is_treated_as_none(tmp_path):
    path = tmp_path / "last.json"
    path.write_text("not json", encoding="utf-8")
    assert briefing.last_briefing(path) is None


# ------------------------------------------------------------------ the command
def test_the_command_reads_and_writes_only_its_own_small_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    from vesper.cli.main import main

    assert main(["briefing"]) == 0
    assert "Nothing since" in capsys.readouterr().out
    assert briefing.last_briefing() is not None
    assert not (tmp_path / "data" / "traces.sqlite").exists()  # never created the real store


def test_the_command_takes_an_explicit_since(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    from vesper.cli.main import main

    assert main(["briefing", "--since", "2026-01-01T00:00:00", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["since"].startswith("2026-01-01")


def test_the_first_briefing_ever_looks_back_one_day(tmp_path, monkeypatch):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    before = time.time()
    from argparse import Namespace

    briefing._run(Namespace(since=None, json=False))
    after = time.time()
    seen = briefing.last_briefing()
    assert before <= seen <= after
