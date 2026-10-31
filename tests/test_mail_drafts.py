"""mail.compose, mail.revise and mail.show_draft (2026-10-10, the owner's request: "if I say to
generate an email it should generate it, and when I say send it to X it should, or save it as a
draft; show a draft; make changes to it with local or API models").

Nothing reaches Google or a provider: the model is a MockTransport, Gmail is test_gmail's fake,
and drafts live in a scratch store."""

import json
import sqlite3

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
from test_gmail import SECRETS, FakeGmail
from test_request_path import RealisticEmbedder
from vesper.capabilities.actions import gmail as send_module
from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.models import mail
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools import gmail, maildrafts
from vesper.core import mailwords
from vesper.core.session import PastRequest, SessionState, draft_in_focus
from vesper.memory.drafts import DraftStore
from vesper.verify.checks import gmail as checks

EMAIL_TEXT = """Subject: Friday's team outing

Hi everyone,

We are going bowling on Friday at [to fill in: the time]. Reply if you can come.

Best,
[to fill in: your name]"""
SHORTER = """Subject: Bowling on Friday

Hi all, bowling on Friday at [to fill in: the time]; do reply. Best,
[to fill in: your name]"""
BRIEF = "write an email to the team about friday's outing"
LEAVE_TEXT = """Subject: Leave on Monday

Hello,

May I take leave on Monday? Thank you.

[to fill in: your name]"""


@pytest.fixture
def drafts(monkeypatch, tmp_path):
    fake = FakeGmail()
    path = tmp_path / "drafts.sqlite"
    monkeypatch.setattr(gmail, "session_factory", lambda: fake)
    monkeypatch.setattr(gmail, "drafts_factory", lambda: DraftStore(path))
    monkeypatch.setattr(checks, "open_drafts", lambda: DraftStore(path))
    fake.store = path
    return fake


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


# ------------------------------------------------------------------ the store
def test_a_change_keeps_the_earlier_words_and_revert_puts_them_back(tmp_path, monkeypatch):
    import itertools

    from vesper.memory import drafts as drafts_module

    ticks = itertools.count(1000)  # Windows' clock on 3.12 ticks every ~16 ms: two writes tie
    monkeypatch.setattr(drafts_module.time, "time", lambda: float(next(ticks)))
    with DraftStore(tmp_path / "d.sqlite") as store:
        first = store.add([], "Heater", "It is broken.")
        second = store.add(["sam@example.com"], "Lunch", "See you at noon.")
        assert store.latest().id == second
        changed = store.revise(first, body="It is broken; please fix it.", to=["a@example.com"])
        assert changed.body == "It is broken; please fix it." and changed.to == ("a@example.com",)
        assert store.latest().id == first  # "the draft" is the one changed last
        assert [v.body for v in store.versions(first)] == ["It is broken."]
        reverted = store.revert(first)
        assert reverted.body == "It is broken." and reverted.to == ()
        assert store.versions(first) == [] and store.revert(first) is None
        store.revise(first, subject="Heater!")
        store.remove([first])
        assert store.get(first) is None and store.versions(first) == []


def test_a_sent_draft_is_never_changed(tmp_path):
    with DraftStore(tmp_path / "d.sqlite") as store:
        number = store.add(["sam@example.com"], "", "hello")
        store.mark_sent(number, "m1")
        with pytest.raises(ValueError, match="not kept"):
            store.revise(number, body="changed")
        assert store.latest() is None


def test_a_store_from_before_gains_the_new_columns(tmp_path):
    path = tmp_path / "old.sqlite"
    with sqlite3.connect(path) as old:
        old.execute(
            "CREATE TABLE drafts (id INTEGER PRIMARY KEY, to_json TEXT NOT NULL, subject TEXT"
            " NOT NULL, body TEXT NOT NULL, created_at REAL NOT NULL, status TEXT NOT NULL"
            " DEFAULT 'kept' CHECK (status IN ('kept','sent')), sent_at REAL, message_id TEXT)"
        )
        old.execute("INSERT INTO drafts(to_json, subject, body, created_at) VALUES"
                    " ('[\"a@example.com\"]', 's', 'kept before', 1.0)")  # fmt: skip
    old.close()
    with DraftStore(path) as store:
        kept = store.get(1)
        assert kept.body == "kept before" and kept.updated_at == 0.0 and kept.touched_at == 1.0
        assert store.revise(1, body="now changed").body == "now changed"


# ------------------------------------------------------------------ which draft, by rules
@pytest.mark.parametrize(("words", "focus", "which"), [
    ("show draft 3", None, "#3"),
    ("make draft no. 2 shorter", 7, "#2"),  # a number said wins over the one in focus
    ("show me the draft", None, ""),  # the newest
    ("show me the draft", 7, "#7"),
    ("make my last draft friendlier", None, ""),
    ("make it shorter", 7, "#7"),
    ("make the email more formal", 7, "#7"),
    ("change the greeting to dear sir", 7, "#7"),  # an edit opening the request, in focus
    ("add that the report is attached", 7, "#7"),  # "the report" is what the email says
    ("mention I'll be late", 7, "#7"),
    ("make it shorter", None, None),  # nothing in focus: never a guess
    ("rewrite this paragraph in the report to sound formal", 7, None),  # names the report
    ("email this report to my manager", 7, None),
    ("convert it to pdf", 7, None),
    ("put it in my documents folder", 7, None),
    ("what is the capital of france", 7, None),
])  # fmt: skip
def test_which_draft_the_words_mean(words, focus, which):
    assert mailwords.draft_ref(words, focus) == which


@pytest.mark.parametrize(("words", "focus", "which"), [
    ("send draft 2", None, "#2"),
    ("send the draft", None, ""),
    ("send the draft", 4, "#4"),
    ("send my latest draft to bob@example.com", None, ""),
    ("send it to bob@example.com", 4, "#4"),
    ("send this email to bob at gmail dot com", 4, "#4"),
    ("send it", 4, "#4"),
    ("send it", None, None),  # "it" with no draft in focus sends nothing
    ("send it to bob@example.com", None, None),
    ("send an email to bob@example.com saying hi", 4, None),  # new words: not a draft
])  # fmt: skip
def test_which_draft_a_send_means(words, focus, which):
    assert mailwords.send_draft_asked(words, focus) == which


def test_who_an_email_is_for_and_what_opens_an_edit():
    assert mailwords.recipients("write an email to hr@example.com and Sam@Example.com") == (
        "hr@example.com", "sam@example.com")  # fmt: skip
    assert mailwords.recipients("send it to ravi at gmail dot com") == ("ravi@gmail.com",)
    assert mailwords.recipients("write an email to myself about the keys") == (mailwords.SELF,)
    assert mailwords.recipients("write an email to my landlord") == ()
    assert mailwords.points_at_draft("please mention I'll be late")
    assert mailwords.points_at_draft("show me what you just wrote")
    assert not mailwords.points_at_draft("I'll be late, mention it")


# ------------------------------------------------------------------ the model's part
def test_what_the_model_is_given_holds_no_address():
    sent = mail.compose_email.messages({"brief": "write a mail to hr@example.com asking for leave"})
    assert sent[0]["role"] == "system" and "Never write an email address" in sent[0]["content"]
    assert sent[-1]["content"] == "The email: write a mail to the recipient asking for leave"
    spoken = mail.without_addresses("an email to ravi at gmail dot com about lunch")
    assert spoken == "an email to the recipient about lunch"
    revise = mail.revise_email.messages(
        {"subject": "Hi", "body": "Reply to sam@example.com", "change": "make it shorter"}
    )
    assert "sam@example.com" not in revise[-1]["content"]
    assert revise[-1]["content"].endswith("The change: make it shorter")


def test_an_email_is_read_back_as_subject_and_body():
    parsed = mail.parse_email(f"```\n{EMAIL_TEXT}\n```")
    assert parsed["subject"] == "Friday's team outing" and parsed["placeholders"] == 2
    assert parsed["body"].startswith("Hi everyone,")
    with pytest.raises(ValueError, match="Subject"):
        mail.parse_email("Dear landlord, the heater is broken.")
    with pytest.raises(ValueError, match="no body"):
        mail.parse_email("Subject: hello\n\n")
    with pytest.raises(ValueError, match="no email"):
        mail.parse_email("   ")


@pytest.mark.parametrize(("subject", "body", "passes", "why"), [
    ("Heater", "The heater is broken, please fix it.", True, "one-line subject"),
    ("Heater", "Write to sam@example.com about it.", False, "address"),
    ("Heater", "Thanks.", False, "no body"),
    ("Heater\nrepair", "The heater is broken, please fix it.", False, "one line"),
    ("Heater", "Subject: Heater\n\nThe heater is broken.", False, "repeats"),
])  # fmt: skip
def test_the_email_check(subject, body, passes, why):
    verdict = checks.email_text_is_usable({"subject": subject, "body": body}, {}, None)
    assert verdict.passed is passes and why in verdict.reason
    assert passes or verdict.repairable  # told why, a model can fix each


# ------------------------------------------------------------------ the draft tools
def test_show_read_and_change_a_draft(drafts):
    first = gmail.draft([], "Heater", "The heater is broken.")["draft_id"]
    gmail.draft(["sam@example.com"], "Lunch", "See you at noon.")
    shown = maildrafts.show_draft(f"#{first}")
    assert shown["draft_number"] == first and "The heater is broken." in shown["done"]
    assert "to nobody yet" in shown["done"]
    assert checks.draft_is_as_shown(shown, {}, None).passed
    assert maildrafts.show_draft("")["draft_number"] == 2  # the newest
    read = maildrafts.read_draft(f"#{first}")
    assert read == {"draft_number": first, "subject": "Heater", "body": "The heater is broken."}
    params = {"draft_number": first, "subject": "Heater repair", "body": "Please fix the heater."}
    changed = maildrafts.update_draft(**params)
    assert "Changed." in changed["done"] and f"vesper drafts revert {first}" in changed["done"]
    assert checks.draft_change_is_kept(changed, params, None).passed
    assert maildrafts.read_draft("")["draft_number"] == first  # changed last: now "the draft"


def test_the_draft_tools_refuse_honestly(drafts):
    with pytest.raises(PreconditionError, match="no draft is kept"):
        maildrafts.show_draft("")
    with pytest.raises(PreconditionError, match="there is no draft 9"):
        maildrafts.read_draft("#9")
    number = gmail.draft(["sam@example.com"], "", "hello there")["draft_id"]
    with DraftStore(drafts.store) as store:
        store.mark_sent(number, "m1")
    with pytest.raises(PreconditionError, match="sent already"):
        maildrafts.read_draft(f"#{number}")
    assert "has been sent" in maildrafts.show_draft(f"#{number}")["done"]  # shown, not changed


def test_a_draft_goes_to_whoever_is_named_when_it_is_sent(drafts):
    number = gmail.draft(["old@example.com"], "Hi", "hello there")["draft_id"]
    plan = send_module.plan_send(draft=f"#{number}", to=["new@example.com"])
    assert plan.message.to == ("new@example.com",) and plan.message.draft == number
    assert send_module.plan_send(draft=f"#{number}").message.to == ("old@example.com",)


# ------------------------------------------------------------------ the session
def past(trace_id, capability, *, draft=None, outcome="executed"):
    return PastRequest(trace_id, capability, {}, 0.0, (), outcome, draft)


def test_only_the_newest_request_puts_a_draft_in_focus():
    assert draft_in_focus(SessionState("s", ())) is None
    newest_wrote = SessionState(
        "s", (past("t2", "mail.compose", draft=3), past("t1", "doc.convert"))
    )
    assert draft_in_focus(newest_wrote) == (3, "t2")
    newer_other = SessionState(
        "s", (past("t2", "doc.convert"), past("t1", "mail.compose", draft=3))
    )
    assert draft_in_focus(newer_other) is None  # "make it shorter" after a conversion: no email
    failed = SessionState("s", (past("t2", "mail.revise", draft=3, outcome="failed"),))
    assert draft_in_focus(failed) is None


# ------------------------------------------------------------------ the request path
def replies(*texts):
    queue = [ok(text) for text in texts]
    return lambda request: queue.pop(0)(request)


def ask(text, registry, tmp_path, recorder, *, confirm=lambda gate: True, **kw):
    from vesper.core.executor import Executor
    from vesper.core.model_registry import ladder
    from vesper.core.orchestrator import ModelAnswerer, run_request
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate
    from vesper.safety.undo import UndoJournal

    # Sensitive composite inputs (including recipient addresses) require protected checkpoints.
    # Model and Gmail responses are still the recorded stand-ins; this key is synthetic.
    key = "77" * 32
    with (
        TraceWriter(tmp_path / "t.sqlite", key=key) as writer,
        TraceStore(writer.db_path, key=key) as store,
    ):
        outcome = run_request(
            text, registry=registry, embedder=RealisticEmbedder(),
            executor=Executor(runs_root=tmp_path / "runs", secrets_present=SECRETS),
            writer=writer, store=store, gate=EgressGate(Redactor()), cwd=tmp_path,
            confirm=confirm, journal=UndoJournal(tmp_path / "undo", trash=lambda p: None),
            answerer=ModelAnswerer(ladder(), vault_with_keys(), recorder.client(), lambda p: None),
            **kw,
        )  # fmt: skip
        writer.flush()
        return outcome, store.get(outcome.trace_id)


def test_write_then_send_it_to_someone(drafts, registry, tmp_path):
    recorder = Recorder({GEMINI_HOST: ok(EMAIL_TEXT), GROQ_HOST: ok("unused")})
    never = lambda gate: pytest.fail("a draft must not ask")  # noqa: E731 - nothing is sent
    outcome, row = ask(BRIEF, registry, tmp_path, recorder, confirm=never)
    assert outcome.status == "executed", (row["outcome_reason"], row["error"])
    assert row["executed"].startswith("mail.compose@")
    assert recorder.hosts() == [GEMINI_HOST] and drafts.sent == []  # written, not sent
    with DraftStore(drafts.store) as store:
        kept = store.get(1)
    assert kept.to == () and kept.subject == "Friday's team outing"
    assert "Draft 1 kept on this machine" in json.loads(row["output_text"])["done"]

    asked = []
    outcome, row = ask("send it to team@example.com", registry, tmp_path, recorder,
                       confirm=lambda gate: asked.append(gate) or True)  # fmt: skip
    assert outcome.status == "executed", (row["outcome_reason"], row["error"])
    assert row["executed"].startswith("gmail.send@")
    assert len(asked) == 1 and asked[0].always  # a send always asks, whatever came before
    shown = " ".join((*asked[0].sends, *asked[0].writes, *asked[0].reasons))
    assert "draft 1" in shown and "team@example.com" in shown
    assert [m["To"] for m in drafts.sent] == ["team@example.com"]
    assert drafts.sent[0]["Subject"] == "Friday's team outing"
    references = row["decision_detail"]["references"]
    assert [r["kind"] for r in references] == ["draft"]


def test_a_personal_brief_is_never_sent_to_a_hosted_model(drafts, registry, tmp_path):
    """ "my landlord" is a personal matter (HIGH): only the model on this machine may write it,
    and tests never start that model, so nothing is sent and nothing is kept."""
    recorder = Recorder({GEMINI_HOST: ok(EMAIL_TEXT), GROQ_HOST: ok(EMAIL_TEXT)})
    outcome, row = ask("write an email to my landlord asking him to fix the heater", registry,
                       tmp_path, recorder)  # fmt: skip
    assert row["matched_capability"] == "mail.compose" and outcome.status != "executed"
    assert recorder.requests == [] and "local" in (row["error"] or "")
    with DraftStore(drafts.store) as store:
        assert store.all() == []


def test_the_address_asked_for_is_kept_and_never_reaches_the_model(drafts, registry, tmp_path):
    recorder = Recorder({GEMINI_HOST: ok(LEAVE_TEXT), GROQ_HOST: ok("unused")})
    outcome, row = ask("write a mail to hr@example.com asking for leave on monday", registry,
                       tmp_path, recorder)  # fmt: skip
    assert outcome.status == "executed", (row["outcome_reason"], row["error"])
    sent = json.loads(recorder.requests[0].content)["messages"][-1]["content"]
    assert sent == "The email: write a mail to the recipient asking for leave on monday"
    with DraftStore(drafts.store) as store:
        assert store.get(1).to == ("hr@example.com",)


def test_make_it_shorter_changes_the_draft_and_keeps_the_old_one(drafts, registry, tmp_path):
    recorder = Recorder({GEMINI_HOST: replies(EMAIL_TEXT, SHORTER), GROQ_HOST: ok("unused")})
    ask(BRIEF, registry, tmp_path, recorder)
    outcome, row = ask("make it shorter", registry, tmp_path, recorder)
    assert outcome.status == "executed", (row["outcome_reason"], row["error"])
    assert row["executed"].startswith("mail.revise@")
    sent = json.loads(recorder.requests[-1].content)["messages"][-1]["content"]
    assert sent.startswith("The email now:\nSubject: Friday's team outing")
    assert sent.endswith("The change: make it shorter")
    with DraftStore(drafts.store) as store:
        assert store.get(1).subject == "Bowling on Friday" and len(store.versions(1)) == 1
    assert drafts.sent == []


def test_it_after_anything_else_is_never_a_draft(drafts, registry, tmp_path):
    gmail.draft([], "Heater", "The heater is broken.")  # kept, but not by this conversation
    recorder = Recorder({GEMINI_HOST: ok("Shorter, how?"), GROQ_HOST: ok("unused")})
    outcome, row = ask("make it shorter", registry, tmp_path, recorder)
    assert not (row["executed"] or "").startswith("mail.revise@")
    with DraftStore(drafts.store) as store:
        assert store.versions(1) == []  # untouched


def test_show_me_the_draft_runs_with_no_model(drafts, registry, tmp_path):
    gmail.draft(["sam@example.com"], "Lunch", "See you at noon.")
    recorder = Recorder({})
    outcome, row = ask("show me the draft", registry, tmp_path, recorder)
    assert outcome.status == "executed" and row["executed"].startswith("mail.show_draft@")
    assert "See you at noon." in json.loads(row["output_text"])["done"]
    assert recorder.requests == []


# ------------------------------------------------------------------ vesper drafts
def test_vesper_drafts_revert_puts_back_the_words_before_a_change(drafts, monkeypatch, capsys):
    from vesper.cli import drafts as drafts_cli
    from vesper.cli.main import main

    monkeypatch.setattr(drafts_cli, "open_drafts", lambda: DraftStore(drafts.store))
    number = gmail.draft([], "Outing", "Bowling on friday.")["draft_id"]
    assert main(["drafts"]) == 0 and "to nobody yet: 'Outing'" in capsys.readouterr().out
    assert main(["drafts", "revert", str(number)]) == 0
    assert "nothing to put back" in capsys.readouterr().out
    maildrafts.update_draft(number, "Outing", "Bowling on friday at six.")
    assert main(["drafts", "revert", str(number)]) == 0
    assert "Bowling on friday." in capsys.readouterr().out
    with DraftStore(drafts.store) as store:
        assert store.get(number).body == "Bowling on friday."
    assert main(["drafts", "revert", "9"]) == 1


@pytest.mark.parametrize(("words", "written_by_vesper"), [
    ("write an email to my landlord asking him to fix the heater", True),
    ("send an email to the plumber asking when he can come", True),
    ("write an email to myself about the keys", True),
    ("send an email to priya at the rate outlook.com that the invoice is attached", False),
    ("draft an email to sam@example.com saying the slides are attached", False),
    ('email bob@example.com "running late"', False),
    ("draft a polite reply declining a meeting invitation", False),  # no email named: a model
    ("write a letter to my landlord", False),
    ("draft an email", False),  # says about nothing: vesper asks what about
    ("can you send a mail to bob@example.com", False),
])  # fmt: skip
def test_an_email_is_written_by_vesper_only_when_the_words_give_none_of_it(
    words, written_by_vesper
):
    """mail.compose's need, read by the same rule as gmail.draft's and gmail.send's."""
    assert mailwords.asks_for_written_email(words) is written_by_vesper


# ------------------------------------------------------------------ never their facts invented
INVENTED = """Dear Dr. Smith,

I would like to move my appointment from tomorrow at 10:00 AM to Wednesday, as I owe 250 rupees.

Best regards,
Alex Johnson"""


def test_what_the_person_did_not_say_is_found():
    """Found live 2026-10-10: the local 2B model wrote these for 'write an email to my doctor
    asking to move my appointment'."""
    brief = "write an email to my doctor asking to move my appointment"
    assert mail.ungrounded("Appointment", INVENTED, brief) == [
        "10:00 AM", "tomorrow", "Wednesday", "250", "Dr. Smith", "Alex Johnson"]  # fmt: skip
    said = (
        "email dr smith: move my appointment from tomorrow 10am to wednesday, I owe 250. "
        "alex johnson"
    )
    assert mail.ungrounded("Appointment", INVENTED, said) == []
    marked = (
        "Dear [to fill in: doctor's name],\n\nMove it to [to fill in: a day].\n\n"
        "Thanks,\n[to fill in: your name]"
    )
    assert mail.ungrounded("Appointment", marked, brief) == []
    friendly = "Hi everyone,\n\nBowling on Friday at 7pm.\n\nCheers,\nThe Team"
    assert mail.ungrounded("Bowling", friendly, "email the team: bowling friday 7:00 pm") == []


def test_the_check_tells_the_model_what_to_mark():
    verdict = checks.email_is_grounded(
        {"subject": "Appointment", "body": INVENTED},
        {"brief": "write an email to my doctor asking to move my appointment"}, None,
    )  # fmt: skip
    assert not verdict.passed and verdict.repairable and '"Dr. Smith"' in verdict.reason
    revised = checks.email_is_grounded(  # a change keeps what the draft already said
        {"subject": "Appointment", "body": INVENTED.replace("Best regards", "Sincerely")},
        {"subject": "Appointment", "body": INVENTED, "change": "sign off with sincerely"}, None,
    )  # fmt: skip
    assert revised.passed


def test_a_models_own_marks_are_written_the_agreed_way_and_counted():
    parsed = mail.parse_email(
        "Subject: Heater\n\nHi [Landlord Name],\n\nIt is broken.\n\n[Your Name]"
    )
    assert "[to fill in: landlord name]" in parsed["body"] and parsed["placeholders"] == 2


def test_an_email_that_invents_is_sent_back_once_with_what_to_mark(drafts, registry, tmp_path):
    invented = EMAIL_TEXT.replace(
        "[to fill in: the time]", "7pm sharp at Strike Lanes, booked by Priya"
    )
    recorder = Recorder({GEMINI_HOST: replies(f"{invented}", EMAIL_TEXT), GROQ_HOST: ok("unused")})
    outcome, row = ask(BRIEF, registry, tmp_path, recorder)
    assert outcome.status == "executed", (row["outcome_reason"], row["error"])
    assert recorder.hosts() == [GEMINI_HOST, GEMINI_HOST]  # repaired on the same rung
    repair = json.loads(recorder.requests[1].content)["messages"][-1]["content"]
    assert '"7pm"' in repair and "[to fill in: ...]" in repair
    with DraftStore(drafts.store) as store:
        assert "7pm" not in store.get(1).body
