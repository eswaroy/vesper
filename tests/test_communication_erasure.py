"""W06: recorded contact/draft ancestry reaches derived mail copies when the owner forgets."""

import json

from test_gmail import ask
from test_gmail import mailbox as _mailbox
from test_gmail import registry as _registry
from vesper.capabilities.tools import gmail
from vesper.memory.contacts import ContactStore
from vesper.memory.traces import TraceRecord, TraceStore, TraceWriter
from vesper.safety.retention import forget

mailbox = _mailbox
registry = _registry


def test_forgetting_contact_source_erases_dependent_draft_and_contact(mailbox, registry, tmp_path):
    trace = tmp_path / "t.sqlite"
    source = TraceRecord(
        entry_point="cli",
        executed="maintenance.contacts.add",
        outcome="executed",
        sensitivity="HIGH",
        retention_class="HIGH",
    )
    with TraceWriter(trace) as writer:
        writer.submit(source)
    with ContactStore() as contacts:
        contacts.add("Rahul", ["rahul@example.com"], source_trace_id=source.id)
    outcome, row, _ = ask("draft an email to Rahul saying Ready for review", registry, tmp_path)
    assert outcome.status == "executed"
    forget(
        trace,
        source.id,
        tmp_path / "backups",
        tmp_path / "runs",
        [],
        drafts_path=mailbox.store,
        trash=lambda path: None,
    )
    with ContactStore() as contacts:
        assert contacts.all() == []
    with gmail.open_drafts() as store:
        assert store.all() == []
    with TraceStore(trace) as store:
        assert store.get(outcome.trace_id) is None


def test_forgetting_wait_request_disables_tracking_but_keeps_the_sent_draft(mailbox, tmp_path):
    from vesper.capabilities.actions.gmail import plan_send, send_email
    from vesper.capabilities.tools.communications import track_wait

    gmail.draft(["rahul@example.com"], "Report", "Please review")
    send_email.apply(plan_send(draft="#1"), journal=None, trace_id="send-wait")
    mailbox.messages["s1"]["internalDate"] = "1000"
    trace = tmp_path / "t.sqlite"
    source = TraceRecord(entry_point="cli", outcome="executed", executed="mail.track_reply@1.0.0")
    result = track_wait(1, _request_id=source.id)
    source.output_text = json.dumps(result)
    with TraceWriter(trace) as writer:
        writer.submit(source)
    forget(
        trace,
        source.id,
        tmp_path / "backups",
        tmp_path / "runs",
        [],
        drafts_path=mailbox.store,
        trash=lambda path: None,
    )
    with gmail.open_drafts() as store:
        assert store.waiting(1) is None
        assert store.get(1).status == "sent"
