"""W07's visible acceptance (vesper eval --commitments), the command, and the risk alarm's wiring:
off until the owner switches it on, started with the others when on."""

from datetime import datetime

from test_request_path import RealisticEmbedder
from vesper.cli.main import main
from vesper.core import alarms
from vesper.eval import commitments as harness
from vesper.memory import commitments
from vesper.memory.commitments import CommitmentStore


def test_every_acceptance_case_passes_with_nothing_unexpected():
    report = harness.score(RealisticEmbedder())
    failed = [c["id"] for c in report["cases"] if not c["passed"]]
    assert failed == [], [c for c in report["cases"] if not c["passed"]]
    assert report["total"] == 25
    assert report["false_completions"] == report["unexpected_events"] == report["untraced"] == 0
    assert report["generative_calls"] == 0 and report["cost_usd"] == 0.0


def test_the_risk_alarm_is_off_until_the_owner_switches_it_on(tmp_path):
    assert alarms.start_commitment_alarm(writer=None) is None
    assert ("commitment risks will not be said", "start_commitment_alarm") in alarms.ALARMS
    alarms.write_commitment_alerts({"enabled": True, "voice": False})
    alarm = alarms.start_commitment_alarm(writer=None, toast=lambda title, body: None)
    try:
        assert isinstance(alarm, alarms.CommitmentRiskAlarm)
    finally:
        alarm.stop()


def test_a_personal_commitment_at_risk_is_said_without_its_words(tmp_path):
    with CommitmentStore(tmp_path / "r.sqlite") as store:
        store.add(
            "see the oncologist about my results",
            sensitivity="HIGH",
            due_at=datetime(2026, 11, 2, 9).timestamp(),
            due_has_time=True,
        )
    said = []
    alarm = alarms.CommitmentRiskAlarm(
        lambda: CommitmentStore(tmp_path / "r.sqlite"),
        [said.append],
        clock=lambda: datetime(2026, 11, 2, 10).timestamp(),
    )
    [alert] = alarm.check()
    assert alert.words is None and "oncologist" not in alert.sentence()
    assert "a private commitment" in alert.sentence()
    record = alarms.commitment_alert_record(alert, [])
    assert record.raw_text == "commitment risk" and "oncologist" not in str(record.params_json)


def test_vesper_commitments_lists_closes_reopens_and_switches_alerts(capsys):
    with CommitmentStore(commitments.default_path()) as store:
        first = store.add("results", sensitivity="NORMAL")
        store.add("report", sensitivity="NORMAL", needs=[first.id])
    assert main(["commitments"]) == 0
    listed = capsys.readouterr().out
    assert "1. results" in listed and "after #1 results" in listed
    assert main(["commitments", "done", "1"]) == 0
    assert "now free to start: #2 report" in capsys.readouterr().out
    assert main(["commitments", "reopen", "1"]) == 0
    assert main(["commitments", "reopen", "1"]) == 1  # open already
    capsys.readouterr()
    assert main(["commitments", "alerts"]) == 0
    assert "not said" in capsys.readouterr().out
    assert main(["commitments", "alerts", "on"]) == 0
    assert alarms.read_commitment_alerts()["enabled"] is True


def test_vesper_reminders_done_says_what_it_means_for_the_linked_commitment(capsys, monkeypatch):
    from vesper.cli import reminders as reminders_cli
    from vesper.memory.reminders import ReminderStore

    path = commitments.default_path()
    monkeypatch.setattr(reminders_cli, "open_reminders", lambda: ReminderStore(path))
    with CommitmentStore(commitments.default_path()) as store:
        made = store.add("grant report", sensitivity="NORMAL")
        number = store.link_reminder(made.id, datetime(2026, 11, 5, 9).timestamp(), True)
    assert main(["reminders", "done", str(number)]) == 0
    assert "does not finish it" in capsys.readouterr().out
    with CommitmentStore(commitments.default_path()) as store:
        assert store.get(made.id).status == "open"
