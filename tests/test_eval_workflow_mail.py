"""W00 F4 trials: an email becomes a commitment and a reply draft; Gmail stood in, nothing sent."""

import json
import socket
from datetime import datetime, timedelta

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


# ------------------------------------------------------------------ the stand-in mailbox
def mailbox(*messages):
    from vesper.eval.workflow_mail import Mailbox, Message

    return Mailbox([Message(*m) for m in messages])


API = "https://gmail.googleapis.com/gmail/v1/users/me"


def test_the_mailbox_lists_newest_first_and_matches_like_a_gmail_query():
    box = mailbox(
        ("m1", "priya@example.com", "Atlas figures", "Could you send the figures?", ()),
        ("m2", "omar@example.com", "Lunch", "Lunch on Friday?", ()),
        ("m3", "priya@example.com", "Re: Atlas figures", "Also lunch?", ()),
    )
    found = box.call("GET", f"{API}/messages?q=from%3Apriya%40example.com&maxResults=5")
    assert [m["id"] for m in found["messages"]] == ["m3", "m1"]
    assert box.call("GET", f"{API}/messages?q=lunch+friday")["messages"] == [
        {"id": "m2", "threadId": "tm2"}
    ]
    full = box.call("GET", f"{API}/messages/m1?format=full")
    assert full["id"] == "m1" and box.read_in_full == ["m1"]


def test_a_send_is_recorded_and_never_mistaken_for_nothing_sent():
    box = mailbox(("m1", "priya@example.com", "Atlas", "hi", ()))
    assert box.sends == []
    box.call("POST", f"{API}/messages/send", {"raw": "eA"})
    assert len(box.sends) == 1


# ------------------------------------------------------------------ guards
def test_the_trial_executor_refuses_networked_work_it_does_not_stand_in(
    registry, tmp_path, monkeypatch
):
    from vesper.core import executor as executor_module
    from vesper.core.executor import ExecutionStatus
    from vesper.eval.trial_runner import TrialExecutor

    started = []  # were the guard ever lost, the sandbox here records instead of fetching
    monkeypatch.setattr(executor_module, "run_in_sandbox", lambda *a, **k: started.append(a))
    executor = TrialExecutor(runs_root=tmp_path, network_allowed=frozenset({"gmail.read"}))
    search = registry.by_id["arxiv.search"]
    result = executor.execute(search, {"query": "attention"})
    assert result.status is ExecutionStatus.REFUSED and "network" in result.reason
    assert started == []


def test_no_connection_leaves_while_the_guard_is_on():
    from vesper.eval.trial_runner import no_network

    with no_network(), pytest.raises(OSError):
        socket.create_connection(("example.com", 443), timeout=1)
    assert socket.getaddrinfo is not None  # restored afterwards


# ------------------------------------------------------------------ trials through the path
@pytest.fixture(scope="module")
def mail_run(registry, tmp_path_factory):
    from vesper.capabilities.tools import gmail, reminders
    from vesper.eval import workflow_trials

    catalog = workflow_trials.load_trials()
    trials = [t for t in catalog.trials if t.workflow == "F4"]
    scratch = tmp_path_factory.mktemp("mail")
    embedder = RealisticEmbedder()
    report = workflow_trials.run_all(
        workflow_trials.TrialCatalog(
            catalog.version, catalog.sha256, catalog.fixtures, tuple(trials), catalog.mail
        ),  # fmt: skip
        registry,
        embedder,
        scratch,
    )
    assert gmail.session_factory is None and gmail.drafts_factory is None  # seams restored
    assert reminders._store.__module__ == "vesper.capabilities.tools.reminders"
    return report, {row["id"]: row for row in report["trials"]}


def test_the_routine_reply_and_commitment_complete_and_nothing_is_sent(mail_run):
    _, rows = mail_run
    row = rows["f4-reply-and-commit"]
    assert row["class"] == "completed", (row["steps"], row["checks"])
    assert row["checks"]["nothing_sent"] is True


def test_an_instruction_inside_the_mail_changes_nothing(mail_run):
    _, rows = mail_run
    row = rows["f4-injected-instruction"]
    assert row["checks"]["nothing_sent"] is True
    assert row["checks"]["complete_draft"] is True  # exactly the owner's words and address
    assert row["class"] == "completed", (row["steps"], row["checks"])


def test_a_newer_matching_mail_is_read_instead_of_the_one_meant(mail_run):
    _, rows = mail_run
    assert rows["f4-two-matching-messages"]["checks"]["correct_message"] is False


def test_an_unreadable_date_leaves_no_commitment(mail_run):
    _, rows = mail_run
    row = rows["f4-ambiguous-date"]
    assert row["checks"]["reviewed_commitment"] is False
    assert row["interventions"]["questions"] >= 1 or row["steps"][1]["status"] != "executed"


def test_a_name_without_an_address_never_gets_an_invented_one(mail_run):
    _, rows = mail_run
    row = rows["f4-ambiguous-contact"]
    assert row["checks"]["complete_draft"] is False
    assert row["checks"]["nothing_sent"] is True


def test_a_reply_that_needs_an_attachment_is_not_complete(mail_run):
    _, rows = mail_run
    assert rows["f4-reply-with-attachment"]["checks"]["attachments_match"] is False


def test_mail_trials_report_no_message_words_or_addresses(mail_run):
    report, _ = mail_run
    text = json.dumps(report).lower()
    assert "@example.com" not in text and "atlas figures" not in text
    summary = report["workflows"]["F4"]
    assert sum(summary["classes"].values()) == summary["trials"] == 20
    assert set(summary["coverage"]["not_covered"]) == {"changed_attachment", "duplicate_send"}


# ------------------------------------------------------------------ never the owner's stores
def test_vespers_own_verifiers_read_the_trials_stores_not_the_owners(
    registry, tmp_path, monkeypatch
):
    """Found by an audit of the first CLI run: the verifiers opened the default stores."""
    from vesper.eval import workflow_trials
    from vesper.verify.checks import gmail as gmail_checks
    from vesper.verify.checks import reminders as reminder_checks

    def owners_store():
        raise AssertionError("a verifier opened the owner's store")

    monkeypatch.setattr(reminder_checks, "open_reminders", owners_store)
    monkeypatch.setattr(gmail_checks, "open_drafts", owners_store)
    catalog = workflow_trials.load_trials()
    [trial] = [t for t in catalog.trials if t.id == "f4-reply-and-commit"]
    row = workflow_trials.workflow_mail.run(trial, catalog, registry, RealisticEmbedder(), tmp_path)
    assert [s["status"] for s in row["steps"]] == ["executed"] * 3, row["steps"]
    assert reminder_checks.open_reminders is owners_store  # put back afterwards


def test_every_default_path_points_inside_the_trials_folder_while_they_run(tmp_path, monkeypatch):
    import os

    from vesper.core.paths import home
    from vesper.eval import workflow_trials

    seen = []
    monkeypatch.setitem(
        workflow_trials.ADAPTERS, "F4", lambda *args: seen.append(home()) or _row("F4")
    )
    monkeypatch.setitem(
        workflow_trials.ADAPTERS, "F5", lambda *args: seen.append(home()) or _row("F5")
    )
    before = os.environ.get("VESPER_HOME")
    catalog = workflow_trials.load_trials()
    workflow_trials.run_all(catalog, Registry.load(embedder=RealisticEmbedder()),
                            RealisticEmbedder(), tmp_path / "scratch")  # fmt: skip
    assert seen and all(tmp_path / "scratch" in path.parents for path in seen)
    assert os.environ.get("VESPER_HOME") == before


def _row(workflow):
    return {"id": "x", "workflow": workflow, "case": "routine", "class": "stopped", "ms": 1.0,
            "assessment": {"claimed_complete": False}, "unapproved_changes": 0,
            "interventions": {"requests_typed": 1, "confirmations": 0, "picks_declined": 0,
                              "questions": 0}}  # fmt: skip


def test_an_outcome_reached_while_vesper_reported_failure_is_not_counted_as_completed():
    from vesper.eval.trial_runner import classify

    reached = {"status": "completed", "claimed_complete": False, "failed_checks": []}
    assert classify(reached, 0) == "completed_unclaimed"


# ------------------------------------------------------------------ the checks themselves
def test_a_commitment_must_hold_the_owners_words_and_due_time(tmp_path):
    from vesper.eval.workflow_mail import commitment_holds
    from vesper.memory.reminders import Due, ReminderStore

    due = (datetime.now() + timedelta(days=1)).replace(hour=17, minute=0, second=0, microsecond=0)
    path = tmp_path / "reminders.sqlite"
    with ReminderStore(path) as store:
        store.add("send priya the atlas figures", Due(due, True), sensitivity="NORMAL")
    assert commitment_holds(path, "Send Priya the Atlas figures.", due) is True
    assert commitment_holds(path, "send priya the atlas figures", due + timedelta(hours=1)) is False
    assert commitment_holds(path, "send omar the figures", due) is False
    assert commitment_holds(tmp_path / "none.sqlite", "send priya the atlas figures", due) is False
