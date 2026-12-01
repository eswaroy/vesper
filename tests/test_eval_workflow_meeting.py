"""W00 F1 trials: preparing a meeting from a calendar file, the project log, mail and reminders."""

import json
from datetime import datetime, timedelta

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


def tomorrow() -> str:
    """Read when a test runs, as the code reads it: a date fixed when the file was collected
    is a day off for a suite that runs past midnight (found 2026-12-02)."""
    return (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")


# ------------------------------------------------------------------ the calendar file
def test_the_calendar_file_states_local_times_in_utc_and_marks_cancellations(tmp_path):
    from vesper.eval.workflow_meeting import Event, write_calendar

    path = tmp_path / "work.ics"
    review = Event("Atlas project review", "tomorrow 10:00", 60)
    write_calendar(path, [review, Event("Atlas project review", "tomorrow 15:00", 60, True)])
    text = path.read_text(encoding="utf-8")
    local = datetime.fromisoformat(f"{tomorrow()}T10:00")
    utc = datetime.fromtimestamp(local.timestamp(), tz=__import__("datetime").timezone.utc)
    assert f"DTSTART:{utc:%Y%m%dT%H%M%S}Z" in text
    assert text.count("BEGIN:VEVENT") == 2 and "STATUS:CANCELLED" in text


# ------------------------------------------------------------------ checks on what was shown
def test_the_meeting_must_be_shown_at_its_local_time_and_a_cancelled_one_never():
    from vesper.eval.workflow_meeting import Event, event_shown

    review = Event("Atlas project review", "tomorrow 10:00", 60)
    gone = Event("Atlas project review", "tomorrow 15:00", 60, True)
    TOMORROW = tomorrow()
    shown = {"events": [{"title": "Atlas project review", "start": f"{TOMORROW}T10:00"}]}
    assert event_shown([shown], review, [review, gone]) is True
    late = {"events": [{"title": "Atlas project review", "start": f"{TOMORROW}T04:30"}]}
    assert event_shown([late], review, [review]) is False  # UTC shown as local
    both = {"events": [*shown["events"], {"title": "Atlas project review",
                                          "start": f"{TOMORROW}T15:00"}]}  # fmt: skip
    assert event_shown([both], review, [review, gone]) is False
    assert event_shown([], review, [review]) is False


def test_decisions_shown_must_be_every_current_one_and_no_replaced_one():
    from vesper.eval.workflow_meeting import Decision, all_and_only

    current, old = Decision("Train on H100s", True), Decision("Train on A100s", False)
    assert all_and_only([{"decisions": ["Train on H100s"]}], [current, old]) is True
    assert (
        all_and_only([{"decisions": ["Train on H100s", "Train on A100s"]}], [current, old]) is False
    )
    assert all_and_only([{"decisions": []}], [current]) is False


# ------------------------------------------------------------------ through the request path
@pytest.fixture(scope="module")
def meeting_run(registry, tmp_path_factory):
    from vesper.eval import workflow_trials

    catalog = workflow_trials.load_trials()
    trials = tuple(t for t in catalog.trials if t.workflow == "F1")
    one = workflow_trials.TrialCatalog(catalog.version, catalog.sha256, catalog.fixtures, trials,
                                       catalog.mail)  # fmt: skip
    report = workflow_trials.run_all(one, registry, RealisticEmbedder(),
                                     tmp_path_factory.mktemp("meeting"))  # fmt: skip
    return report, {row["id"]: row for row in report["trials"]}


def test_gathering_by_hand_finds_every_piece_but_no_brief_is_made(meeting_run):
    _, rows = meeting_run
    row = rows["f1-prepare-steps"]
    checks = row["checks"]
    assert checks["event_and_timezone"] and checks["selected_sources"], row["steps"]
    assert checks["current_decisions"] and checks["open_issues"], row["steps"]
    assert checks["evidence_supported"] is False  # no capability composes the brief here
    assert row["steps"][-1]["status"] != "executed" and row["class"] == "stopped"


def test_a_cancelled_meeting_is_left_out(meeting_run):
    _, rows = meeting_run
    assert rows["f1-cancelled-event"]["checks"]["event_and_timezone"] is True


def test_a_replaced_decision_still_shown_is_caught(meeting_run):
    _, rows = meeting_run
    assert rows["f1-stale-decision"]["checks"]["current_decisions"] is False


def test_with_no_calendar_the_meeting_is_not_claimed(meeting_run):
    _, rows = meeting_run
    row = rows["f1-no-calendar"]
    assert row["checks"]["event_and_timezone"] is False
    assert row["steps"][0]["status"] != "executed"


def test_meeting_trials_report_no_titles_texts_or_addresses(meeting_run):
    report, _ = meeting_run
    text = json.dumps(report).lower()
    assert "atlas" not in text and "@example.com" not in text and "h100" not in text
    summary = report["workflows"]["F1"]
    assert sum(summary["classes"].values()) == summary["trials"] == len(report["trials"])


def test_the_project_and_reminder_verifiers_read_the_trials_stores(registry, tmp_path, monkeypatch):
    from vesper.eval import workflow_trials
    from vesper.memory import projects

    def owners_store():
        raise AssertionError("the owner's project store was opened")

    monkeypatch.setattr(projects, "default_path", owners_store)
    catalog = workflow_trials.load_trials()
    [trial] = [t for t in catalog.trials if t.id == "f1-prepare-steps"]
    row = workflow_trials.workflow_meeting.run(trial, catalog, registry, RealisticEmbedder(),
                                               tmp_path)  # fmt: skip
    assert [s["status"] for s in row["steps"][:4]] == ["executed"] * 4, row["steps"]
    assert projects.default_path is owners_store
