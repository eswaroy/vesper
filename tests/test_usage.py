"""The daily-use metric and the Phase 2 stop rule, on synthetic rows."""

from datetime import date, datetime, timedelta

import pytest

from fakes import InMemoryBackend
from vesper.cli import main as cli_main
from vesper.cli import secrets as secrets_cli
from vesper.eval.usage import (
    build_report,
    by_capability,
    capability_of,
    format_by_capability,
    format_usage,
)
from vesper.memory.traces import TraceRecord, TraceWriter
from vesper.safety.secrets import SecretsVault

MONDAY = date(2026, 9, 7)  # a Monday


def at(day: date, hour: int = 12) -> float:
    return datetime(day.year, day.month, day.day, hour).timestamp()


def weeks_of(*per_day_counts, outcome="executed", latency=100):
    """Rows for consecutive weeks from MONDAY, each week a constant uses-per-day."""
    rows = []
    for week, per_day in enumerate(per_day_counts):
        for offset in range(7):
            day = MONDAY + timedelta(days=7 * week + offset)
            rows += [(at(day), outcome, latency)] * per_day
    return rows


def test_every_day_is_counted_zeros_included_and_outcomes_are_grouped():
    rows = [
        (at(MONDAY), "executed", 100),
        (at(MONDAY), "dry_run", 50),
        (at(MONDAY), "failed", 900),
        (at(MONDAY + timedelta(days=2)), None, None),  # before outcomes were recorded
    ]
    report = build_report(rows, today=MONDAY + timedelta(days=3))
    assert [d.invocations for d in report.days] == [3, 0, 1, 0]
    first = report.days[0]
    assert (first.did_work, first.stopped, first.failed) == (1, 1, 1)
    assert report.days[2].unrecorded == 1


def test_two_consecutive_falling_weeks_stop_feature_work():
    report = build_report(weeks_of(10, 8, 6), today=MONDAY + timedelta(days=21))
    assert [w.complete for w in report.weeks] == [True, True, True, False]
    assert report.stop and "STOP" in report.verdict


@pytest.mark.parametrize("pattern", [(10, 8, 9), (10, 10, 10), (6, 8, 10), (10, 8, 8)])
def test_anything_short_of_two_falls_in_a_row_does_not_stop(pattern):
    report = build_report(weeks_of(*pattern), today=MONDAY + timedelta(days=21))
    assert not report.stop


def test_the_week_in_progress_is_never_judged():
    rows = weeks_of(10, 9) + [(at(MONDAY + timedelta(days=14)), "executed", 100)]
    report = build_report(rows, today=MONDAY + timedelta(days=15))  # 2 days into week 3
    assert [w.complete for w in report.weeks] == [True, True, False]
    assert not report.stop and "not judged yet" in report.verdict


def test_a_partial_first_week_is_not_judged():
    rows = weeks_of(10, 8, 6)
    since = MONDAY + timedelta(days=3)  # Thursday of week 1
    report = build_report(rows, today=MONDAY + timedelta(days=21), since=since)
    assert [w.complete for w in report.weeks] == [False, True, True, False]
    assert not report.stop  # only two complete weeks


def test_failure_rate_and_latency_per_week():
    rows = weeks_of(2, latency=100) + [(at(MONDAY), "failed", 5000)]
    (week, *_) = build_report(rows, today=MONDAY + timedelta(days=7)).weeks
    assert week.failure_rate == pytest.approx(1 / 15, abs=0.001)
    assert week.latency_p50 == 100.0 and week.latency_p95 == 100.0


def test_the_report_holds_counts_only():
    text = format_usage(build_report(weeks_of(3), today=MONDAY + timedelta(days=7)))
    assert "per day" in text and "3.0" in text


# ------------------------------------------------------------------ the command
@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    monkeypatch.setattr(
        secrets_cli, "vault_factory", lambda: SecretsVault(InMemoryBackend(), service="t")
    )
    store = tmp_path / "data" / "traces.sqlite"
    store.parent.mkdir(parents=True)
    return store


def test_the_command_exits_3_when_the_stop_rule_fires(home, monkeypatch, capsys):
    today = date.today()
    start = today - timedelta(days=today.weekday() + 21)  # three complete weeks back
    with TraceWriter(home) as writer:
        for week, per_day in enumerate((6, 4, 2)):
            for offset in range(7):
                day = start + timedelta(days=7 * week + offset)
                for _ in range(per_day):
                    writer.submit(TraceRecord(entry_point="cli", ts=at(day), outcome="executed"))
        writer.flush()
    assert cli_main.main(["usage"]) == 3
    assert "STOP" in capsys.readouterr().out


def test_looking_at_the_metric_is_not_a_use(home, capsys):
    with TraceWriter(home) as writer:
        writer.submit(TraceRecord(entry_point="cli", outcome="executed"))
        writer.flush()
    before = home.read_bytes()
    cli_main.main(["usage"])
    cli_main.main(["usage", "--json"])
    assert home.read_bytes() == before


# ------------------------------------------------------------------ by capability
@pytest.mark.parametrize(
    ("columns", "expected"),
    [
        (("vesper.undo", None, None, "undone"), "vesper undo"),
        (("gemini/gemini-3.5-flash-lite", None, None, "answered"), "vesper ask"),
        ((None, None, None, "blocked"), "vesper ask"),  # an ask refused before sending
        (("doc.convert", "trigger", "doc.convert", "executed"), "doc.convert"),
        ((None, "embedding", "fs.organise", "dry_run"), "fs.organise"),
        ((None, "clarify", "doc.convert", "executed"), "doc.convert"),  # the person picked
        # the top candidate is kept for calibration, but nothing was dispatched
        ((None, "none", "fs.search", "no_capability"), "(no capability)"),
        ((None, "clarify", "doc.convert", "ambiguous"), "(no capability)"),
        ((None, "unavailable", "web.fetch_clean", "unavailable"), "(no capability)"),
        ((None, "none", "fs.search", None), "(no capability)"),  # before outcomes existed
        # Phase 6: a question a model answered keeps its closest capability; never its use
        (("gemini/gemini-3.5-flash-lite", "none", "deck.compose", "answered"), "(no capability)"),
        ((None, "none", "social.post_bluesky", "answered"), "(no capability)"),  # a rule's answer
        (("image.ask@1.0.0", "embedding", "image.ask", "answered"), "image.ask"),  # it ran
        (("arxiv.search@1.1.0", "model", "arxiv.search", "executed"), "arxiv.search"),
        (("gh.search_repos@1.0.0", "model", "arxiv.search", "executed"), "gh.search_repos"),
    ],
)
def test_each_request_counts_for_the_capability_that_ran(columns, expected):
    assert capability_of(*columns) == expected


def test_capability_weeks_count_uses_outcomes_and_days():
    rows = [
        (at(MONDAY), "executed", "doc.convert"),
        (at(MONDAY), "executed", "doc.convert"),
        (at(MONDAY + timedelta(days=2)), "failed", "doc.convert"),
        (at(MONDAY + timedelta(days=3)), "executed", "fs.organise"),
        (at(MONDAY + timedelta(days=3)), "dry_run", "fs.organise"),
        (at(MONDAY + timedelta(days=8)), "executed", "doc.convert"),
    ]
    weeks = by_capability(rows, today=MONDAY + timedelta(days=9))
    first = {w.capability: w for w in weeks if w.start == MONDAY}
    convert, organise = first["doc.convert"], first["fs.organise"]
    assert (convert.uses, convert.did_work, convert.failed, convert.days_used) == (3, 2, 1, 1)
    assert (organise.uses, organise.did_work, organise.stopped) == (2, 1, 1)
    assert convert.complete
    (second,) = [w for w in weeks if w.start != MONDAY]
    assert not second.complete


def test_a_partial_first_week_is_not_complete_by_capability_either():
    rows = [(at(MONDAY + timedelta(days=3)), "executed", "doc.convert")]
    (week,) = by_capability(
        rows, today=MONDAY + timedelta(days=10), since=MONDAY + timedelta(days=3)
    )
    assert not week.complete


def test_conversion_and_organisation_are_totalled_per_week():
    rows = [
        (at(MONDAY), "executed", "doc.convert"),
        (at(MONDAY + timedelta(days=1)), "executed", "pdf.extract_text"),
        (at(MONDAY + timedelta(days=1)), "executed", "fs.organise"),
        (at(MONDAY + timedelta(days=2)), "executed", "fs.search"),  # neither
        (at(MONDAY + timedelta(days=2)), "failed", "doc.convert"),
    ]
    text = format_by_capability(by_capability(rows, today=MONDAY + timedelta(days=7)))
    assert "conversion and organisation: 3 did work on 2 day(s), 1 failed" in text


def test_the_command_splits_by_capability(home, capsys):
    import json

    with TraceWriter(home) as writer:
        writer.submit(
            TraceRecord(
                entry_point="cli",
                outcome="executed",
                resolution_path="trigger",
                matched_capability="doc.convert",
                executed="doc.convert",
            )
        )
        writer.flush()
    assert cli_main.main(["usage", "--by-capability"]) == 0
    assert "doc.convert" in capsys.readouterr().out
    assert cli_main.main(["usage", "--by-capability", "--json"]) == 0
    (entry,) = json.loads(capsys.readouterr().out)["by_capability"]
    assert entry["capability"] == "doc.convert" and entry["did_work"] == 1
