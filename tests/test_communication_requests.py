"""Normal request front door: named recipients and existing mail gates."""

import pytest

from test_gmail import ask
from test_gmail import mailbox as _mailbox
from test_gmail import registry as _registry
from vesper.capabilities.actions import gmail as sends
from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.tools import gmail
from vesper.memory.contacts import ContactStore

mailbox = _mailbox
registry = _registry


def test_named_draft_resolves_once_and_later_contact_changes_cannot_redirect_it(
    mailbox, registry, tmp_path
):
    with ContactStore() as contacts:
        number = contacts.add("Rahul", ["rahul@example.com"], aliases=["research lead"])
    result, row, model = ask(
        "draft an email to research lead about results saying Ready for review", registry, tmp_path
    )
    assert result.status == "executed", result
    assert row["executed"].startswith("gmail.draft@")
    assert model.requests == []
    with ContactStore() as contacts:
        contacts.remove(number)
        contacts.add("Rahul", ["different@example.com"], aliases=["research lead"])
    assert sends.plan_send(draft="#1").message.to == ("rahul@example.com",)
    assert mailbox.sent == []


def test_ambiguous_contact_never_creates_a_draft_or_calls_a_model(mailbox, registry, tmp_path):
    with ContactStore() as contacts:
        contacts.add("Rahul", ["one@example.com"])
        contacts.add("Rahul", ["two@example.com"])
    outcome, row, model = ask("draft an email to Rahul saying Ready for review", registry, tmp_path)
    assert outcome.status != "executed"
    assert "Which address" in str(outcome)
    with gmail.open_drafts() as store:
        assert store.all() == []
    assert mailbox.sent == [] and model.requests == []


def test_named_send_keeps_the_existing_always_confirm_gate(mailbox, registry, tmp_path):
    with ContactStore() as contacts:
        contacts.add("Rahul", ["rahul@example.com"])
    asked = []
    outcome, row, model = ask(
        "send an email to Rahul saying Ready for review",
        registry,
        tmp_path,
        confirm=lambda gate: asked.append(gate) or False,
    )
    assert outcome.status == "declined"
    assert len(asked) == 1 and asked[0].always
    assert "rahul@example.com" in str(asked[0])
    assert mailbox.sent == [] and model.requests == []


def test_send_does_not_accept_unresolved_arbitrary_strings(mailbox):
    with pytest.raises(PreconditionError, match="not an email address"):
        gmail.draft(["made-up-person"], "hi", "Ready for review")


def test_contact_lookup_and_attachment_use_the_traced_request_path(mailbox, registry, tmp_path):
    with ContactStore() as contacts:
        contacts.add("Rahul", ["rahul@example.com"])
    outcome, row, _ = ask("find contact Rahul", registry, tmp_path / "lookup")
    assert outcome.status == "executed" and row["verifier_score"] == 1
    assert row["sensitivity"] == "HIGH"
    gmail.draft(["rahul@example.com"], "Report", "Please see the attached report")
    path = tmp_path / "report.txt"
    path.write_text("Reviewed results", encoding="utf-8")
    outcome, row, _ = ask(
        f'attach "{path}" to draft 1 for reviewing the report', registry, tmp_path / "attach"
    )
    assert outcome.status == "executed" and row["verifier_score"] == 1
    assert row["executed"].startswith("mail.attach@")


def test_attachment_checker_does_not_pass_a_missing_or_wrong_selection(mailbox):
    from vesper.verify.contract import get_check

    gmail.draft(["rahul@example.com"], "Report", "Please see the attached report")
    check = get_check("communication_draft_holds")
    assert not check(
        {"draft_number": 1, "attachments": 1},
        {"draft_number": 1, "source_path": "missing", "purpose": "review"},
        None,
    ).passed


def test_communication_tools_are_not_offered_for_unrelated_requests(registry):
    from vesper.core.parameters import named_in_request

    for capability, parameter in (
        ("contacts.lookup", "query"),
        ("mail.attach", "draft_number"),
        ("mail.reply", "message_id"),
    ):
        assert not named_in_request(
            registry.get(capability), parameter, "explain how email attachments work"
        )


def test_stopping_reply_tracking_works_offline_without_google_access(mailbox, registry, tmp_path):
    with gmail.open_drafts() as store:
        number = store.add(["rahul@example.com"], "Report", "Please review")
        store.mark_sent(number, "sent1")
        store.track(number, "thread1", "sent1", ["rahul@example.com"], 1000)
    outcome, row, _ = ask("stop tracking replies to draft 1", registry, tmp_path, offline=True)
    assert outcome.status == "executed", row
    assert mailbox.calls == []
    with gmail.open_drafts() as store:
        assert store.waiting(1)["state"] == "stopped"


def test_ambiguous_contact_is_resolved_before_a_model_writes_the_email(mailbox, registry, tmp_path):
    with ContactStore() as contacts:
        contacts.add("Rahul", ["one@example.com"])
        contacts.add("Rahul", ["two@example.com"])
    outcome, row, model = ask(
        "write an email to Rahul about the experiment report", registry, tmp_path
    )
    assert outcome.status == "needs_input"
    assert "Which address" in str(outcome)
    assert model.requests == [] and mailbox.sent == []
    assert row["sensitivity"] == "HIGH"


def test_model_written_draft_keeps_the_address_bound_before_the_model_call(
    mailbox, registry, tmp_path
):
    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok
    from test_mail_drafts import EMAIL_TEXT
    from test_mail_drafts import ask as compose

    with ContactStore() as contacts:
        contacts.add("Rahul", ["original@example.com"])

    def changed_book(request):
        with ContactStore() as contacts:
            contacts.remove(1)
            contacts.add("Rahul", ["different@example.com"])
        assert b"original@example.com" not in request.content
        return ok(EMAIL_TEXT)(request)

    recorder = Recorder({GEMINI_HOST: changed_book, GROQ_HOST: ok("unused")})
    outcome, row = compose(
        "write an email to Rahul about Friday's team outing", registry, tmp_path, recorder
    )
    assert outcome.status == "executed", row["error"]
    with gmail.open_drafts() as store:
        assert store.get(1).to == ("original@example.com",)
    assert row["sensitivity"] == "HIGH" and mailbox.sent == []
