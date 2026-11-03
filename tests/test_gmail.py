"""gmail.search, .read, .draft and .send (2026-10-09; google-integration-decision.md).

Nothing reaches Google: a fake Gmail answers like the API (list, get as metadata or full,
profile, send), and drafts live in a scratch store."""

import base64
import email
from urllib.parse import parse_qs, urlsplit

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.actions import gmail as send_module
from vesper.capabilities.actions.filesystem import PlanError
from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools import gmail
from vesper.core import mailwords
from vesper.memory.drafts import DraftStore
from vesper.safety.confirm import decide
from vesper.safety.side_effects import assess
from vesper.verify.checks import gmail as checks

CARD = "4111 1111 1111 1111"
SECRETS = frozenset({"google_client_id", "google_client_secret", "google_refresh_token"})


def b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


class FakeGmail:
    def __init__(self):
        self.messages: dict[str, dict] = {}
        self.calls: list[tuple[str, str, dict | None]] = []
        self.sent: list[email.message.Message] = []

    def add(self, message_id, sender, subject, text, *, html=False, labels=("INBOX",)):
        part = {"mimeType": "text/html" if html else "text/plain", "body": {"data": b64(text)}}
        self.messages[message_id] = {
            "id": message_id, "threadId": f"t{message_id}", "labelIds": list(labels),
            "snippet": text[:60],
            "payload": {"mimeType": "multipart/alternative", "parts": [part],
                        "headers": [{"name": "From", "value": sender},
                                    {"name": "To", "value": "me@example.com"},
                                    {"name": "Subject", "value": subject},
                                    {"name": "Date", "value": "Thu, 8 Oct 2026 10:00:00"}]},
        }  # fmt: skip

    def call(self, method, url, body=None, *, headers=None):
        self.calls.append((method, url, body))
        parts = urlsplit(url)
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        path = parts.path.split("/users/me", 1)[1]
        if path == "/profile":
            return {"emailAddress": "me@example.com"}
        if path == "/messages" and method == "GET":
            words = query.get("q", "").lower().replace("from:", "").split()
            found = [
                {"id": m["id"], "threadId": m["threadId"]}
                for m in reversed(list(self.messages.values()))
                if all(w in str(m["payload"]).lower() for w in words)
            ]  # fmt: skip
            return {"messages": found[: int(query.get("maxResults", 10))]}
        if path == "/messages/send":
            sent = email.message_from_bytes(base64.urlsafe_b64decode(body["raw"]))
            self.sent.append(sent)
            message_id = f"s{len(self.sent)}"

            def part_of(part):
                value = {
                    "mimeType": part.get_content_type(),
                    "headers": [{"name": k, "value": v} for k, v in part.items()],
                }
                if part.get_filename():
                    value["filename"] = part.get_filename()
                if part.is_multipart():
                    value["parts"] = [part_of(p) for p in part.get_payload()]
                else:
                    payload = part.get_payload(decode=True) or b""
                    value["body"] = {
                        "data": base64.urlsafe_b64encode(payload).decode(),
                        "size": len(payload),
                    }
                return value

            thread = body.get("threadId") or f"t{message_id}"
            self.messages[message_id] = {
                "id": message_id, "threadId": thread, "labelIds": ["SENT"],
                "payload": part_of(sent),
            }  # fmt: skip
            return {"id": message_id, "threadId": thread, "labelIds": ["SENT"]}
        return dict(self.messages[path.rsplit("/", 1)[-1]])


@pytest.fixture
def mailbox(monkeypatch, tmp_path):
    fake = FakeGmail()
    store = tmp_path / "drafts.sqlite"
    monkeypatch.setattr(gmail, "session_factory", lambda: fake)
    monkeypatch.setattr(gmail, "drafts_factory", lambda: DraftStore(store))
    monkeypatch.setattr(checks, "open_drafts", lambda: DraftStore(store))
    fake.store = store
    return fake


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


# ------------------------------------------------------------------ the words
@pytest.mark.parametrize(("words", "query"), [
    ("search my email for the invoice", "invoice"),
    ("find emails from bob@example.com about the contract", "from:bob@example.com contract"),
    ("show my unread emails", "is:unread"),
    ("any emails from amazon this week", "from:amazon newer_than:7d"),
    ("list emails sent to hr@example.com last month", "to:hr@example.com newer_than:31d"),
    ('search gmail for "flight confirmation" in the last 10 days',
     'newer_than:10d "flight confirmation"'),
])  # fmt: skip
def test_a_search_becomes_a_gmail_query_by_rules(words, query):
    assert mailwords.search_asked(words).query == query


@pytest.mark.parametrize("words", [
    "search the web for email marketing tips", "search my files for emails from bob",
    "what is an email header", "find the pdf in my downloads",
])  # fmt: skip
def test_what_is_not_a_mail_search_never_is(words):
    assert mailwords.search_asked(words) is None


def test_a_draft_and_a_send_never_cross():
    draft = mailwords.compose_asked("draft an email to bob@example.com saying the numbers are in")
    send = mailwords.compose_asked("email sam@example.com about lunch saying see you at noon")
    assert (draft.send, draft.to, draft.body) == (False, ("bob@example.com",), "the numbers are in")
    assert (send.send, send.subject, send.body) == (True, "lunch", "see you at noon")
    assert mailwords.compose_asked("draft an email to bob saying hi") is None  # never a name
    assert mailwords.send_draft_asked("send draft 3") == "#3"
    assert mailwords.send_draft_asked("send the report to my team") is None


# ------------------------------------------------------------------ reading
def test_a_search_lists_and_masks_and_never_changes_the_mailbox(mailbox):
    mailbox.add("m1", "bank@example.com", "Statement", f"card {CARD} was charged")
    mailbox.add("m2", "sam@example.com", "Lunch", "see you at noon")
    result = gmail.search("", 10)
    assert [r["title"] for r in result["results"]] == ["Lunch", "Statement"]
    assert CARD not in str(result) and "[PII:payment_card]" in result["results"][1]["detail"]
    assert checks.mail_results_hold(result, {"max_results": 10}, None).passed
    assert {method for method, _, _ in mailbox.calls} == {"GET"}  # looking changes nothing


def test_a_read_shows_the_newest_match_as_plain_text(mailbox):
    mailbox.add("m1", "landlord@example.com", "Deposit", "<p>Your <b>deposit</b></p>"
                f"<script>x()</script><div>account {CARD}</div>", html=True)  # fmt: skip
    mailbox.add("m2", "landlord@example.com", "Keys", "the keys are under the mat")
    result = gmail.read("from:landlord@example.com")
    assert result["subject"] == "Keys" and "newest of 2" in result["note"]
    assert checks.mail_message_holds(result, {}, None).passed
    older = gmail.read("deposit")
    assert "Your\ndeposit" in older["body"] or "Your deposit" in older["body"]
    assert "x()" not in older["body"] and CARD not in older["body"]
    with pytest.raises(PreconditionError, match="no message in your Gmail matches"):
        gmail.read("nothing-like-this")


# ------------------------------------------------------------------ drafts
def test_a_draft_stays_on_this_machine_word_for_word(mailbox):
    params = {"to": ["Bob@example.com"], "subject": "", "body": "the numbers are in"}
    result = gmail.draft(**params)
    assert result["draft_id"] == 1 and "(not in Gmail)" in result["done"]
    assert "the numbers are in" in result["done"]  # every word, shown (2026-10-10)
    assert checks.draft_is_kept(result, params, None).passed
    assert mailbox.calls == []  # nothing reached Google


def test_a_draft_refuses_what_must_never_be_kept(mailbox):
    with pytest.raises(PreconditionError, match="never keeps or sends"):
        gmail.draft(["bob@example.com"], "", f"pay with {CARD}")
    with pytest.raises(PreconditionError, match="not an email address"):
        gmail.draft(["bob"], "", "hello")


def test_a_draft_may_wait_for_its_recipient_but_a_send_never_does(mailbox):
    """mail.compose keeps what a model wrote before anyone is named (2026-10-10)."""
    result = gmail.draft([], "Leave on monday", "Could I take Monday off?")
    assert "to nobody yet" in result["done"] and "send it to name@example.com" in result["done"]
    with pytest.raises(PlanError, match="is to nobody yet"):
        send_module.plan_send(draft=f"#{result['draft_id']}")
    plan = send_module.plan_send(draft=f"#{result['draft_id']}", to=["hr@example.com"])
    assert plan.message.to == ("hr@example.com",) and plan.message.subject == "Leave on monday"


# ------------------------------------------------------------------ sending
def test_a_send_always_asks_and_says_it_cannot_be_taken_back(mailbox, registry):
    plan = send_module.plan_send(to=["sam@example.com"], subject="lunch", body="see you at noon")
    spec = registry.get("gmail.send")
    gate = decide(spec, assess("send an email", spec.side_effects), {}, changes=plan.changes)
    assert gate.always and not gate.reversible and str(gate.level) == "IRREVERSIBLE"
    assert gate.writes == ("send an email from me@example.com to sam@example.com, 'lunch', 15 "
                           'characters: "see you at noon"',)  # fmt: skip
    assert "this will notify 1 other person and cannot be taken back" in gate.reasons


def test_a_send_goes_once_and_is_read_back_from_sent(mailbox):
    gmail.draft(["sam@example.com"], "lunch", "see you at noon")
    plan = send_module.plan_send(draft="#1")
    result = send_module.send_email.apply(plan, journal=None, trace_id="t1")
    [sent] = mailbox.sent
    assert (sent["From"], sent["To"], sent["Subject"]) == ("me@example.com", "sam@example.com",
                                                          "lunch")  # fmt: skip
    assert sent.get_payload().strip() == "see you at noon"
    assert checks.mail_sent_as_confirmed(result, {}, None).passed
    assert "cannot be taken back" in result["done"]
    with DraftStore(mailbox.store) as store:
        assert store.get(1).status == "sent"
    with pytest.raises(PlanError, match="was sent already"):
        send_module.plan_send(draft="#1")


def test_the_draft_is_the_one_written_or_changed_last_and_the_gate_names_it(mailbox):
    """2026-10-10 (mail.compose): "the draft" is the newest one touched; a send always asks and
    its plan names the draft and every word, so which one goes is never hidden."""
    with pytest.raises(PlanError, match="no draft is kept"):
        send_module.plan_send(draft="")
    gmail.draft(["a@example.com"], "", "one")
    assert send_module.plan_send(draft="").message.draft == 1  # the only one kept
    gmail.draft(["b@example.com"], "", "two")
    plan = send_module.plan_send(draft="")
    assert plan.message.draft == 2 and "send draft 2: " in plan.message.describe()
    with DraftStore(mailbox.store) as store:
        store.revise(1, body="one, changed")  # now draft 1 was touched last
    assert send_module.plan_send(draft="").message.draft == 1


def test_a_critical_value_is_never_sent(mailbox):
    with pytest.raises(PlanError, match="never keeps or sends"):
        send_module.plan_send(to=["sam@example.com"], body=f"card {CARD}")


# ------------------------------------------------------------------ the request path
def ask(text, registry, tmp_path, *, confirm=lambda gate: True, **kw):
    from fakes import Recorder, vault_with_keys
    from vesper.core.executor import Executor
    from vesper.core.model_registry import ladder
    from vesper.core.orchestrator import ModelAnswerer, run_request
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate
    from vesper.safety.undo import UndoJournal

    recorder = Recorder({})
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        outcome = run_request(
            text, registry=registry, embedder=RealisticEmbedder(),
            executor=Executor(runs_root=tmp_path / "runs", secrets_present=SECRETS),
            writer=writer, store=store, gate=EgressGate(Redactor()), cwd=tmp_path,
            confirm=confirm, journal=UndoJournal(tmp_path / "undo", trash=lambda p: None),
            answerer=ModelAnswerer(ladder(), vault_with_keys(), recorder.client(), lambda p: None),
            **kw,
        )  # fmt: skip
        writer.flush()
        return outcome, store.get(outcome.trace_id), recorder


def test_reading_mail_runs_with_no_model_and_no_question(mailbox, registry, tmp_path):
    mailbox.add("m1", "landlord@example.com", "Keys", "the keys are under the mat")
    asked = []
    outcome, row, recorder = ask("read the latest email from my landlord", registry, tmp_path,
                                 confirm=lambda gate: asked.append(gate) or True)  # fmt: skip
    assert outcome.status == "executed" and row["executed"].startswith("gmail.read@")
    assert not asked and recorder.requests == []  # no model ever sees mail


def test_a_draft_is_kept_without_asking(mailbox, registry, tmp_path):
    never = lambda gate: pytest.fail("asked")  # noqa: E731 - a draft must not ask
    outcome, row, _ = ask("draft an email to sam@example.com saying the slides are attached",
                          registry, tmp_path, confirm=never)  # fmt: skip
    assert outcome.status == "executed" and row["executed"].startswith("gmail.draft@")


def test_a_send_is_never_pre_approved_and_never_by_voice(mailbox, registry, tmp_path):
    text = "send an email to sam@example.com saying I landed"
    outcome, _, _ = ask(text, registry, tmp_path / "a", pre_approved=True, entry_point="api",
                        confirm=lambda gate: pytest.fail("nobody to ask"))  # fmt: skip
    assert outcome.status == "declined" and mailbox.sent == []
    outcome, _, _ = ask(text, registry, tmp_path / "b", entry_point="voice")
    assert outcome.status == "declined" and mailbox.sent == []
    outcome, row, _ = ask(text, registry, tmp_path / "c")  # typed, and the person says yes
    assert outcome.status == "executed" and row["verifier_score"] == 1.0 and len(mailbox.sent) == 1


def test_forgetting_the_request_that_kept_a_draft_removes_it(mailbox, registry, tmp_path):
    from vesper.safety.retention import forget

    outcome, _, _ = ask("draft an email to sam@example.com saying hello", registry, tmp_path)
    report = forget(tmp_path / "t.sqlite", outcome.trace_id[:8], tmp_path / "backups",
                    tmp_path / "runs", [], trash=lambda path: None,
                    drafts_path=mailbox.store)  # fmt: skip
    assert report.drafts == 1
    with DraftStore(mailbox.store) as store:
        assert store.all() == []


def test_vesper_drafts_lists_shows_and_deletes(mailbox, monkeypatch, capsys):
    from vesper.cli import drafts as drafts_cli
    from vesper.cli.main import main

    gmail.draft(["sam@example.com"], "lunch", "see you at noon")
    monkeypatch.setattr(drafts_cli, "open_drafts", lambda: DraftStore(mailbox.store))
    assert main(["drafts"]) == 0
    assert "1. to sam@example.com: 'lunch', 15 characters" in capsys.readouterr().out
    assert main(["drafts", "show", "1"]) == 0 and "see you at noon" in capsys.readouterr().out
    assert main(["drafts", "delete", "1", "--yes"]) == 0
    assert drafts_cli.listing() == []
