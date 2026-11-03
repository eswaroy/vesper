"""W06: review complete messages, bind attachments, never automatically duplicate a send."""

import email
from email import policy

import pytest

from test_gmail import mailbox as _mailbox
from vesper.capabilities.actions import gmail as sends
from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.tools import gmail
from vesper.memory.attachments import select
from vesper.verify.checks.gmail import mail_sent_as_confirmed

mailbox = _mailbox


def attached_draft(mailbox, tmp_path):
    path = tmp_path / "résumé report.txt"
    path.write_text("Reviewed experiment results", encoding="utf-8")
    item = select(str(path), "results for Rahul to review")
    with gmail.open_drafts() as store:
        number = store.add(
            ["rahul@example.com"], "Report", "Here is the report", attachments=[item]
        )
    return path, number


def test_gate_shows_complete_body_and_attachment_identity(mailbox, tmp_path):
    path, number = attached_draft(mailbox, tmp_path)
    with gmail.open_drafts() as store:
        store.revise(
            number, body="Paragraph one.\n" + "More detail. " * 30 + "FINAL IMPORTANT WORDS"
        )
    plan = sends.plan_send(draft=f"#{number}")
    shown = plan.message.describe()
    assert "FINAL IMPORTANT WORDS" in shown
    assert str(path) in shown and "results for Rahul to review" in shown
    assert plan.message.attachments[0]["sha256"] in shown


def test_apply_sends_the_selected_bytes_once_and_claim_survives_a_retry(mailbox, tmp_path):
    path, number = attached_draft(mailbox, tmp_path)
    plan = sends.plan_send(draft=f"#{number}")
    sends.send_email.apply(plan, journal=None, trace_id="send-1")
    [sent] = mailbox.sent
    parsed = email.message_from_bytes(sent.as_bytes(), policy=policy.default)
    [attachment] = parsed.iter_attachments()
    assert attachment.get_content_disposition() == "attachment"
    assert attachment.get_filename() == path.name
    assert attachment.get_payload(decode=True) == path.read_bytes()
    with pytest.raises(PreconditionError, match="already|started"):
        sends.send_email.apply(plan, journal=None, trace_id="send-1")
    assert len(mailbox.sent) == 1


def test_changed_attachment_after_confirmation_stops_before_post(mailbox, tmp_path):
    path, number = attached_draft(mailbox, tmp_path)
    plan = sends.plan_send(draft=f"#{number}")
    path.write_text("Different version", encoding="utf-8")
    with pytest.raises(PreconditionError, match="changed"):
        sends.send_email.apply(plan, journal=None, trace_id="send-2")
    assert mailbox.sent == []


def test_changed_draft_after_confirmation_is_not_sent(mailbox):
    gmail.draft(["rahul@example.com"], "Report", "Reviewed text")
    plan = sends.plan_send(draft="#1")
    with gmail.open_drafts() as store:
        store.revise(1, body="New text")
    with pytest.raises(PreconditionError, match="changed"):
        sends.send_email.apply(plan, journal=None, trace_id="send-3")
    assert mailbox.sent == []


def test_uncertain_post_is_not_automatically_repeated(mailbox, monkeypatch):
    gmail.draft(["rahul@example.com"], "Report", "Reviewed text")
    plan = sends.plan_send(draft="#1")
    original = mailbox.call

    def lost_reply(method, url, body=None, **kwargs):
        answer = original(method, url, body, **kwargs)
        if method == "POST":
            raise TimeoutError("network reply lost")
        return answer

    monkeypatch.setattr(mailbox, "call", lost_reply)
    with pytest.raises(Exception, match="uncertain|check.*Sent"):
        sends.send_email.apply(plan, journal=None, trace_id="send-4")
    with pytest.raises(PreconditionError, match="already|started|uncertain"):
        sends.send_email.apply(plan, journal=None, trace_id="send-5")
    assert len(mailbox.sent) == 1


def test_readback_never_accepts_a_substring_or_extra_recipient():
    result = {
        "sent": [
            {
                "message": "id",
                "to": ["bob@example.com"],
                "subject": "Hi",
                "confirmed": {
                    "labels": ["SENT"],
                    "subject": "Hi",
                    "to": "notbob@example.com, extra@example.com",
                },
            }
        ]
    }
    assert not mail_sent_as_confirmed(result, {}, None).passed


def test_readback_checks_the_body_and_attachment_hashes(mailbox, tmp_path, monkeypatch):
    path, number = attached_draft(mailbox, tmp_path)
    result = sends.send_email.apply(
        sends.plan_send(draft=f"#{number}"), journal=None, trace_id="readback"
    )
    sent = result["sent"][0]
    assert sent["confirmed"]["attachments"] == sent["attachments"]
    assert sent["confirmed"]["body_sha256"] == sent["body_sha256"]
    assert mail_sent_as_confirmed(result, {}, None).passed
    sent["confirmed"]["attachments"][0]["sha256"] = "different"
    assert not mail_sent_as_confirmed(result, {}, None).passed


def test_missing_body_evidence_is_not_a_success():
    result = {
        "sent": [
            {
                "message": "s1",
                "to": ["bob@example.com"],
                "subject": "Hi",
                "confirmed": {
                    "labels": ["SENT"],
                    "subject": "Hi",
                    "message": "s1",
                    "to": "bob@example.com",
                },
            }
        ]
    }
    assert not mail_sent_as_confirmed(result, {}, None).passed


def test_readback_is_also_held_to_the_requested_words(mailbox):
    from vesper.capabilities.actions.gmail import body_digest

    result = sends.send_email.apply(
        sends.plan_send(to=["rahul@example.com"], subject="Report", body="Please review"),
        journal=None,
        trace_id="word-check",
    )
    message = result["sent"][0]
    message["body_sha256"] = message["confirmed"]["body_sha256"] = body_digest("Different words")
    assert not mail_sent_as_confirmed(
        result, {"to": ["rahul@example.com"], "subject": "Report", "body": "Please review"}, None
    ).passed
