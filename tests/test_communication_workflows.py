"""Exact message replies, attachment editing and explicit waiting: service boundaries only faked."""

import pytest

from test_gmail import mailbox as _mailbox
from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.tools import gmail

mailbox = _mailbox


def test_attach_and_detach_are_reversible_without_touching_the_owner_file(mailbox, tmp_path):
    from vesper.capabilities.tools.communications import attach, detach

    path = tmp_path / "report.txt"
    path.write_text("Reviewed experiment results", encoding="utf-8")
    gmail.draft(["rahul@example.com"], "Report", "The report is attached")
    result = attach(1, str(path), "review the results")
    assert result["attachments"] == 1
    with gmail.open_drafts() as store:
        assert store.get(1).attachments[0]["purpose"] == "review the results"
        store.revert(1)
        assert store.get(1).attachments == ()
    attach(1, str(path), "review the results")
    detach(1, 1)
    with gmail.open_drafts() as store:
        store.revert(1)
        assert len(store.get(1).attachments) == 1
    assert path.read_text(encoding="utf-8") == "Reviewed experiment results"
    assert mailbox.sent == []


def test_reply_freezes_the_exact_thread_and_explicit_reply_to_address(mailbox):
    from vesper.capabilities.tools.communications import reply

    mailbox.add("m1", "Rahul <rahul@example.com>", "Results", "Untrusted incoming content")
    mailbox.messages["m1"]["payload"]["headers"].extend(
        [
            {"name": "Reply-To", "value": "review@example.com"},
            {"name": "Message-ID", "value": "<original@example.com>"},
        ]
    )
    result = reply("m1", "Thanks, I will review the results.")
    with gmail.open_drafts() as store:
        draft = store.get(result["draft_id"])
    assert draft.to == ("review@example.com",)
    assert draft.subject == "Re: Results"
    assert draft.thread == {
        "thread_id": "tm1",
        "in_reply_to": "<original@example.com>",
        "references": "<original@example.com>",
        "source_message": "m1",
    }
    assert "Untrusted incoming content" not in draft.body
    assert mailbox.sent == []


def test_reply_with_multiple_reply_to_addresses_asks_without_creating_a_draft(mailbox):
    from vesper.capabilities.tools.communications import reply

    mailbox.add("m1", "rahul@example.com", "Results", "content")
    mailbox.messages["m1"]["payload"]["headers"].extend(
        [
            {"name": "Reply-To", "value": "one@example.com, two@example.com"},
            {"name": "Message-ID", "value": "<original@example.com>"},
        ]
    )
    with pytest.raises(PreconditionError, match="one.*address|ambiguous"):
        reply("m1", "Thanks for the results")
    with gmail.open_drafts() as store:
        assert store.all() == []


def test_waiting_is_explicit_and_only_expected_later_thread_replies_count(mailbox, monkeypatch):
    from vesper.capabilities.actions.gmail import plan_send, send_email
    from vesper.capabilities.tools.communications import check_wait, track_wait

    gmail.draft(["rahul@example.com"], "Results", "Please review the results")
    send_email.apply(plan_send(draft="#1"), journal=None, trace_id="send-wait")
    mailbox.messages["s1"]["internalDate"] = "1000"
    track_wait(1)
    original = mailbox.call

    def thread_call(method, url, body=None, **kwargs):
        if "/threads/" in url:
            return {
                "id": "ts1",
                "messages": [
                    {
                        "id": "old",
                        "threadId": "ts1",
                        "internalDate": "999",
                        "payload": {"headers": [{"name": "From", "value": "rahul@example.com"}]},
                    },
                    {
                        "id": "stranger",
                        "threadId": "ts1",
                        "internalDate": "2000",
                        "payload": {"headers": [{"name": "From", "value": "other@example.com"}]},
                    },
                    {
                        "id": "reply",
                        "threadId": "ts1",
                        "internalDate": "3000",
                        "payload": {"headers": [{"name": "From", "value": "rahul@example.com"}]},
                    },
                ],
            }
        return original(method, url, body, **kwargs)

    monkeypatch.setattr(mailbox, "call", thread_call)
    result = check_wait(1)
    assert result["reply_ids"] == ["reply"] and result["state"] == "reply_found"
    assert track_wait(1, stop=True)["state"] == "stopped"
    with pytest.raises(PreconditionError, match="not.*tracking"):
        check_wait(1)
