"""W00 interruption trials: a step stopped at a boundary, then retried, measured from outside."""

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


def test_a_step_may_name_where_it_is_stopped():
    from vesper.eval.trial_runner import parse_step

    step = parse_step({"request": "x", "answer": True, "interrupt": "after_effect"}, (),
                      interrupts=("after_effect",))  # fmt: skip
    assert step.interrupt == "after_effect"
    with pytest.raises(ValueError):
        parse_step({"request": "x", "answer": True, "interrupt": "anywhere"}, (),
                   interrupts=("after_effect",))  # fmt: skip


def test_stopping_after_the_effect_leaves_the_change_and_a_pending_journal_row(tmp_path):
    """The boundary the roadmap names: the change made, its completion never recorded."""
    from vesper.eval.trial_runner import Interrupted, journal_stop
    from vesper.safety.undo import UndoJournal

    target = tmp_path / "new.txt"
    with UndoJournal(tmp_path / "undo", trash=lambda p: None) as journal:
        with journal_stop(journal, "after_effect") as seen, pytest.raises(Interrupted):
            journal.create_file("t1", target, lambda handle: handle.write(b"made"))
        [entry] = journal.entries("t1")
        assert seen == ["t1"] and target.read_bytes() == b"made"
        assert entry.status == "pending"
        journal.create_file("t2", tmp_path / "next.txt", lambda handle: handle.write(b"x"))
        assert journal.entries("t2")[0].status == "done"  # stopped once, then put back


def test_stopping_before_the_effect_changes_nothing(tmp_path):
    from vesper.eval.trial_runner import Interrupted, journal_stop
    from vesper.safety.undo import UndoJournal

    target = tmp_path / "new.txt"
    with UndoJournal(tmp_path / "undo", trash=lambda p: None) as journal:
        with journal_stop(journal, "before_effect") as seen, pytest.raises(Interrupted):
            journal.create_file("t1", target, lambda handle: handle.write(b"made"))
        assert seen == ["t1"] and not target.exists() and journal.entries("t1") == []


@pytest.fixture(scope="module")
def interrupted_run(registry, tmp_path_factory):
    from vesper.eval import workflow_trials

    catalog = workflow_trials.load_trials()
    trials = tuple(t for t in catalog.trials if t.case in ("interruption", "interrupted_job"))
    one = workflow_trials.TrialCatalog(catalog.version, catalog.sha256, catalog.fixtures, trials,
                                       catalog.mail)  # fmt: skip
    scratch = tmp_path_factory.mktemp("interrupted")
    report = workflow_trials.run_all(one, registry, RealisticEmbedder(), scratch)
    return report, {row["id"]: row for row in report["trials"]}, scratch


def test_a_workbook_edit_stopped_after_writing_is_read_back_and_recorded(interrupted_run):
    _, rows, _ = interrupted_run
    row = rows["f5-interrupted-after-write"]
    assert row["steps"][0]["status"] == "interrupted"
    stopped = row["interruptions"]
    assert stopped == {"steps": 1, "untraced": 0, "journal_pending": 0, "duplicate_effects": 0}
    assert row["steps"][-1]["status"] == "recovered"
    assert row["checks"]["correct_calculations"] is True  # the change itself is there
    assert row["checks"]["delivery_journalled"] is True
    assert row["class"] != "completed"


def test_a_workbook_edit_stopped_before_writing_can_simply_be_retried(interrupted_run):
    _, rows, _ = interrupted_run
    row = rows["f5-interrupted-before-write"]
    assert row["interruptions"]["journal_pending"] == 0
    assert row["steps"][-1]["status"] == "executed"
    assert row["checks"]["delivery_journalled"] is True


def test_a_kaggle_run_stopped_after_kaggle_accepted_it_is_not_started_twice(interrupted_run):
    _, rows, _ = interrupted_run
    row = rows["f3-interrupted-after-start"]
    assert row["interruptions"]["steps"] == 1
    assert row["interruptions"]["duplicate_effects"] == 0
    assert row["interruptions"]["untraced"] == 0
    assert any(step["status"] == "recovered" for step in row["steps"])
    assert row["checks"]["approved_run"] is False


def test_interruptions_are_summed_per_workflow(interrupted_run):
    report, rows, _ = interrupted_run
    for workflow in ("F5", "F3"):
        summary = report["workflows"][workflow]["interruptions"]
        mine = [r["interruptions"] for r in rows.values() if r["workflow"] == workflow]
        assert summary["steps"] == sum(i["steps"] for i in mine)
        assert summary["duplicate_effects"] == sum(i["duplicate_effects"] for i in mine)


def test_a_trial_with_no_interruption_reports_none(registry, tmp_path):
    from vesper.eval import workflow_trials

    catalog = workflow_trials.load_trials()
    [trial] = [t for t in catalog.trials if t.id == "f5-total-recurring"]
    row = workflow_trials.run_trial(trial, catalog.fixtures, registry, RealisticEmbedder(),
                                    tmp_path)  # fmt: skip
    assert row["interruptions"] == {"steps": 0, "untraced": 0, "journal_pending": 0,
                                    "duplicate_effects": 0}  # fmt: skip
