"""Sorting the inbox with the local model only, and keeping its action items as reminders
(2026-10-17, feature 9 of the engineer features): gmail.unread, model.triage_mail, gmail.triage
and reminders.from_mail, and the words they are read from (core/triagewords.py).

Nothing reaches Google or a hosted model: a fake mailbox answers like the Gmail API, the local
model is a fake server on 127.0.0.1 answered by the recorder, and every request is recorded, so a
test can say that no hosted provider was ever asked. Stores are scratch."""

import base64
import json
import time
from contextlib import contextmanager
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
from test_request_path import RealisticEmbedder
from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.models import triage
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools import gmail, mailtriage
from vesper.core import local_llm
from vesper.core import triagewords as tw
from vesper.core.cascade import TraceBreaker
from vesper.core.composite import CompositeRunner, CompositeStatus
from vesper.core.executor import Executor
from vesper.core.governor import Governor
from vesper.core.model_registry import ladder
from vesper.core.model_runtime import ModelRuntime
from vesper.memory.reminders import ReminderStore, reminder_ids_in
from vesper.memory.traces import TraceRecord, TraceStore, TraceWriter
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate
from vesper.verify.checks.mailtriage import reminders_from_mail_hold, triage_holds, unread_holds

LOCAL_HOST = "127.0.0.1"


def b64(text):
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


MAILS = [
    {"id": "m1", "headers": {"From": "Weekly AI <news@ai.example>", "Subject": "Issue 42",
                             "List-Unsubscribe": "<mailto:stop@ai.example>"},
     "text": "This week: a 3B model beats last year's 7B on reasoning; 1,200 people signed up."},
    {"id": "m2", "headers": {"From": "Sam <sam@example.com>", "Subject": "Venue"},
     "text": "Hi, could you confirm the venue for the offsite by Friday? Thanks, Sam"},
    {"id": "m3", "headers": {"From": "Priya <priya@example.com>", "Subject": "Thanks"},
     "text": "Thanks for the notes yesterday, they were great."},
    {"id": "m4", "headers": {"From": "Shop <orders@shop.example>", "Subject": "Your card",
                             "Precedence": "bulk"},
     "text": "Card 4111 1111 1111 1111 was charged. Our autumn sale starts on Monday."},
]  # fmt: skip


class Mailbox:
    """The owner's inbox, as the Gmail API answers for it; every call kept."""

    def __init__(self, messages):
        self.messages = messages
        self.calls = []

    def call(self, method, url, body=None, *, headers=None):
        self.calls.append((method, url))
        parts = urlsplit(url)
        if parts.path.endswith("/messages"):
            query = {k: v[0] for k, v in parse_qs(parts.query).items()}
            assert query["q"] == "is:unread in:inbox"
            limit = int(query["maxResults"])
            return {"messages": [{"id": m["id"]} for m in self.messages[:limit]]}
        found = next(m for m in self.messages if m["id"] == parts.path.rsplit("/", 1)[-1])
        return {"id": found["id"], "threadId": found["id"], "payload": {
            "mimeType": "text/plain", "body": {"data": b64(found["text"])},
            "headers": [{"name": k, "value": v} for k, v in found["headers"].items()]}}  # fmt: skip


class LocalModel:
    """The local model's server on 127.0.0.1, as local_llm.shared() hands it out."""

    def __init__(self):
        self.served = []

    @contextmanager
    def serving(self, model=None):
        self.served.append(model)
        yield SimpleNamespace(base_url=f"http://{LOCAL_HOST}:8399/v1", model_id="qwen",
                              choice=SimpleNamespace(label="Qwen3.5-2B on the GPU"))  # fmt: skip

    @staticmethod
    def status():
        return {}


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def mailbox(monkeypatch):
    box = Mailbox(MAILS)
    monkeypatch.setattr(gmail, "session_factory", lambda: box)
    return box


def runner(registry, store, tmp_path, recorder):
    vault = vault_with_keys()
    models = ModelRuntime(
        ladder(), vault, EgressGate(vault.redactor()), recorder.client(),
        Governor(store.spend_since), TraceBreaker(store.recent_provider_attempts),
    )  # fmt: skip
    google = frozenset({"google_client_id", "google_client_secret", "google_refresh_token"})
    executor = Executor(runs_root=tmp_path / "runs", models=models, secrets_present=google)
    return CompositeRunner(executor, registry, tasks_root=tmp_path / "tasks")


# ------------------------------------------------------------------ the words
@pytest.mark.parametrize(("words", "asked"), [
    ("sort my inbox", True), ("triage my email", True), ("go through my unread mail", True),
    ("summarize my newsletters", True), ("any action items in my inbox", True),
    ("check my email for action items", True),
    ("sort my downloads folder", False), ("summarize this article", False),
    ("search my email for the invoice", False), ("sort my emails by date", False),
    ("summarize this email", False), ("read my latest email from sam", False),
])  # fmt: skip
def test_sorting_the_inbox_is_asked_for(words, asked):
    assert (tw.triage_asked(words) is not None) is asked


@pytest.mark.parametrize(("words", "asked", "items"), [
    ("make reminders from the action items", True, None),
    ("turn action items 1 and 3 into reminders", True, "1,3"),
    ("add the email action items to my reminders", True, None),
    ("add action item 2 as a reminder", True, "2"),
    ("remind me to call sam tomorrow at 5pm", False, None),
    ("what are my reminders", False, None),
    ("list the action items", False, None),
])  # fmt: skip
def test_keeping_action_items_is_asked_for(words, asked, items):
    assert (tw.from_mail_asked(words) is not None) is asked
    if asked:
        assert tw.items(words) == items


def test_newsletters_are_told_by_their_headers_never_a_model():
    assert mailtriage.newsletter({"list-unsubscribe": "<mailto:x@y.example>"})
    assert mailtriage.newsletter({"list-id": "<news.example>"})
    assert mailtriage.newsletter({"precedence": "bulk"})
    assert not mailtriage.newsletter({"from": "sam@example.com", "precedence": "first-class"})


# ------------------------------------------------------------------ fetching
def test_the_newest_unread_mail_fetched_numbered_masked_and_cut(mailbox, monkeypatch):
    monkeypatch.setattr(mailtriage, "MAIL_CHARS", 40)
    found = mailtriage.unread(max_messages=3)
    kinds = [m["kind"] for m in found["messages"]]
    assert [m["n"] for m in found["messages"]] == [1, 2, 3] and found["more"] is True
    assert kinds == ["newsletter", "mail", "mail"]
    assert len(found["messages"][1]["text"]) <= 40
    assert all(method == "GET" for method, _ in mailbox.calls)  # nothing is ever changed
    assert unread_holds(found, {}, None).passed
    every = mailtriage.unread()
    assert every["more"] is False and every["messages"][3]["kind"] == "newsletter"
    assert "4111" not in json.dumps(every)  # a card number masked before anything reads it


def test_an_empty_inbox_is_said(monkeypatch):
    monkeypatch.setattr(gmail, "session_factory", lambda: Mailbox([]))
    with pytest.raises(PreconditionError, match="no unread mail"):
        mailtriage.unread()


# ------------------------------------------------------------------ the local model's reading
MESSAGES = [
    {"n": 1, "kind": "newsletter", "from": "Weekly AI <news@ai.example>", "subject": "Issue 42",
     "text": "This week: a 3B model beats last year's 7B on reasoning; 1,200 people signed up.",
     "link": "l1"},
    {"n": 2, "kind": "mail", "from": "Sam <sam@example.com>", "subject": "Venue",
     "text": "Hi, could you confirm the venue for the offsite by Friday? Thanks, Sam",
     "link": "l2"},
    {"n": 3, "kind": "mail", "from": "Priya <priya@example.com>", "subject": "Thanks",
     "text": "Thanks for the notes yesterday, they were great.", "link": "l3"},
]  # fmt: skip


def answer(*items):
    return json.dumps({"items": list(items)})


GOOD = answer(
    {"n": 1, "summary": "A 3B model beats last year's 7B on reasoning; 1,200 people signed up."},
    {"n": 2, "action": "Confirm the venue for the offsite", "due": "by Friday"},
    {"n": 3, "action": None, "due": None},
)


def test_grounded_items_are_kept_and_numbered():
    found = triage.read_answer(GOOD, MESSAGES)
    assert found["action_items"] == [
        "1. Confirm the venue for the offsite (by Friday) - Sam <sam@example.com>: Venue"
    ]
    assert len(found["newsletters"]) == 1 and found["dropped"] == 0 and found["others"] == 1
    assert triage_holds(found, {"messages": MESSAGES}, None).passed


def test_what_the_model_made_up_is_dropped_and_counted():
    found = triage.read_answer(answer(
        {"n": 1, "summary": "A 5B model beats everything; 9,999 people signed up."},
        {"n": 2, "action": "Book the flight to Berlin with Dr. Smith", "due": "Monday"},
        {"n": 3, "action": "Send Priya the slides", "due": None},
        {"n": 9, "action": "A message that does not exist", "due": None},
    ), MESSAGES)  # fmt: skip
    assert found["action_items"] == [] and found["newsletters"] == [] and found["dropped"] == 3


def test_a_deadline_not_written_in_the_message_is_left_off():
    found = triage.read_answer(answer({"n": 2, "action": "Confirm the venue", "due": "Monday"}),
                               MESSAGES)  # fmt: skip
    assert found["items"][0]["due"] == ""


def test_an_answer_that_is_not_json_is_unusable():
    with pytest.raises(ValueError):
        triage.read_answer("I sorted them for you!", MESSAGES)


def test_the_check_catches_a_deadline_from_elsewhere():
    found = triage.read_answer(GOOD, MESSAGES)
    tampered = dict(found, items=[dict(found["items"][0], due="by Monday")])
    assert not triage_holds(tampered, {"messages": MESSAGES}, None).passed


# ------------------------------------------------------------------ the whole sort
def test_the_inbox_is_sorted_by_the_local_model_and_no_hosted_one(
    registry, store, tmp_path, mailbox, monkeypatch
):
    local = LocalModel()
    monkeypatch.setattr(local_llm, "shared", lambda: local)
    reply = answer(
        {"n": 1, "summary": "A 3B model beats last year's 7B on reasoning; 1,200 signed up."},
        {"n": 2, "action": "Confirm the venue for the offsite", "due": "by Friday"},
        {"n": 3, "action": None, "due": None},
        {"n": 4, "summary": "An autumn sale starts on Monday."},
    )  # fmt: skip
    recorder = Recorder({LOCAL_HOST: ok(reply), GEMINI_HOST: ok("never"), GROQ_HOST: ok("never")})
    run = runner(registry, store, tmp_path, recorder).run(
        registry.get("gmail.triage"), {"asked": "sort my inbox"}
    )
    assert run.status is CompositeStatus.SUCCEEDED, run.reason
    assert set(recorder.hosts()) == {LOCAL_HOST}  # the mail never reached Gemini or Groq
    assert local.served and run.result["items"][0]["action"] == "Confirm the venue for the offsite"
    assert len(run.result["newsletters"]) == 2
    body = json.loads(recorder.requests[0].content)
    held = body["response_format"]["json_schema"]  # B4: the local server's grammar
    assert held["name"] == "sorted_mail" and held["schema"]["properties"]["items"]["maxItems"] == 4
    sent = body["messages"][-1]["content"]
    assert "4111" not in sent and "[PII:payment_card]" in sent  # masked before the model reads
    assert "could you confirm the venue" in sent


def test_without_the_local_model_nothing_is_read_and_nothing_goes_elsewhere(
    registry, store, tmp_path, mailbox
):
    recorder = Recorder({LOCAL_HOST: ok("{}"), GEMINI_HOST: ok("{}"), GROQ_HOST: ok("{}")})
    run = runner(registry, store, tmp_path, recorder).run(
        registry.get("gmail.triage"), {"asked": "sort my inbox"}
    )  # conftest refuses the real local model in every test
    assert run.status is not CompositeStatus.SUCCEEDED
    assert recorder.requests == []  # never a hosted rung instead


def test_a_ladder_with_no_local_rung_refuses(registry, store, tmp_path):
    from vesper.core.provider_config import Tier

    recorder = Recorder({GEMINI_HOST: ok("{}"), GROQ_HOST: ok("{}")})
    vault = vault_with_keys()
    hosted = [p for p in ladder() if p.tier is not Tier.LOCAL]
    models = ModelRuntime(hosted, vault, EgressGate(vault.redactor()), recorder.client(),
                          Governor(store.spend_since))  # fmt: skip
    execution = Executor(runs_root=tmp_path / "runs", models=models).execute(
        registry.get("model.triage_mail"), {"messages": MESSAGES}
    )
    assert execution.status.value == "refused" and "this machine" in execution.reason
    assert recorder.requests == []


# ------------------------------------------------------------------ keeping the action items
class Traces:
    """The trace store as reminders.from_mail reads it: the newest triage's result."""

    def __init__(self, row):
        self.row = row
        self.asked = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None

    def latest_result(self, capability, since=0.0):
        self.asked.append((capability, since))
        return self.row


ITEMS = [
    {"item": 1, "n": 2, "action": "Confirm the venue for the offsite", "due": "by Friday"},
    {"item": 2, "n": 5, "action": "Send the signed form to HR", "due": ""},
]


@pytest.fixture
def kept(tmp_path, monkeypatch):
    path = tmp_path / "reminders.sqlite"
    monkeypatch.setattr(mailtriage, "reminders_factory", lambda: ReminderStore(path))
    row = {"id": "t1", "ts": time.time(), "output_text": json.dumps({"items": ITEMS}),
           "sensitivity": "HIGH"}  # fmt: skip
    traces = Traces(row)
    monkeypatch.setattr(mailtriage, "store_factory", lambda: traces)
    return SimpleNamespace(path=path, traces=traces)


def test_every_action_item_kept_once(kept):
    found = mailtriage.from_mail(asked="make reminders from the action items")
    assert [r["text"] for r in found["reminders"]] == [i["action"] for i in ITEMS]
    assert found["reminders"][0]["due"]  # "by Friday", read by the reminders' own rules
    assert found["reminders"][1]["due"] == ""  # no deadline: never a guessed day
    assert reminders_from_mail_hold(found, {}, None).passed
    assert reminder_ids_in([json.dumps(found)]) == found["reminder_ids"]  # forget reaches them
    again = mailtriage.from_mail(asked="make reminders from the action items")
    assert again["reminders"] == [] and again["already"] == 2
    assert kept.traces.asked[0][0] == "gmail.triage"


def test_only_the_numbers_said(kept):
    found = mailtriage.from_mail(asked="keep it", items="2")
    assert [r["text"] for r in found["reminders"]] == ["Send the signed form to HR"]
    with pytest.raises(PreconditionError, match="no action item 7"):
        mailtriage.from_mail(asked="keep it", items="7")


def test_no_recent_triage_says_what_to_do_first(kept):
    kept.traces.row = None
    with pytest.raises(PreconditionError, match="sort your inbox first"):
        mailtriage.from_mail(asked="make reminders from the action items")


def test_the_newest_executed_triage_is_read_live_rows_only(db_path):
    def row(capability, outcome, *, bootstrap=False, ago=0.0, items=()):
        return TraceRecord(entry_point="cli", raw_text="sort my inbox", ts=time.time() - ago,
                           matched_capability=capability, executed=capability,
                           outcome=outcome, is_bootstrap=bootstrap,
                           output_text=json.dumps({"items": list(items)}))  # fmt: skip

    with TraceWriter(db_path, redactor=Redactor()) as writer:
        writer.submit(row("gmail.triage", "executed", ago=600, items=[{"action": "old"}]))
        writer.submit(row("gmail.triage", "executed", ago=60, items=[{"action": "new"}]))
        writer.submit(row("gmail.triage", "failed", ago=1))
        writer.submit(row("gmail.triage", "executed", bootstrap=True, ago=0))
        writer.submit(row("gmail.search", "executed", ago=0))
    with TraceStore(db_path) as store:
        found = store.latest_result("gmail.triage")
        assert json.loads(found["output_text"])["items"] == [{"action": "new"}]
        assert store.latest_result("gmail.triage", since=time.time()) is None


def test_the_words_fill_the_parameters(registry):
    from vesper.core.parameters import extract

    items = extract(registry.get("reminders.from_mail"),
                    "turn action items 1 and 3 into reminders", cwd=None)  # fmt: skip
    assert items.complete and items.params["items"] == "1,3"
    every = extract(registry.get("reminders.from_mail"), "make reminders from the action items",
                    cwd=None)  # fmt: skip
    assert every.complete and "items" not in every.params  # the default: all of them


def test_the_sender_vouches_for_a_name_never_for_what_is_asked():
    sender = "Landlord <owner@flats.example>"
    text = ("Plumber visit The plumber can come on Saturday morning. "
            "Please let me know if 9 am works.")  # fmt: skip
    assert triage.grounded_action("Reply to the landlord about the plumber's visit", text, sender)
    assert not triage.grounded_action("Reply to Landlord", text, sender)  # nothing to do in it
    assert not triage.grounded_action("Send Priya the slides", "Thanks for the notes yesterday.",
                                      "Priya Nair <priya@example.com>")  # fmt: skip


def test_a_bare_list_of_items_in_a_code_fence_is_read():
    fenced = "```json\n" + json.dumps(json.loads(GOOD)["items"]) + "\n```"
    found = triage.read_answer(fenced, MESSAGES)
    assert found["items"][0]["action"] == "Confirm the venue for the offsite"
    with pytest.raises(ValueError, match="not closed"):
        triage.read_answer('[{"n": 1, "summary": "cut', MESSAGES)


# Fresh mails, written apart from golden/mail_triage.yaml to check the ask rule beyond the slice
# it was written after; the rule is a floor for dropping clear non-asks, so asks matter most.
@pytest.mark.parametrize(("text", "asks"), [
    ("I'd appreciate your feedback on the attached plan.", True),
    ("Your password expires in 3 days; change it from your account settings.", True),
    ("Send the invoice to accounts when you get a chance.", True),
    ("We need your signature on the lease before the 15th.", True),
    ("Action required: verify your email address.", True),
    ("RSVP for the team dinner by Thursday.", True),
    ("FYI, the build server reboots at 2 am tonight.", False),
    ("The office is closed on Monday for the holiday.", False),
    ("Great to see you yesterday. Talk soon!", False),
    ("Your parcel was delivered at 3:40 pm.", False),
    ("No need to reply, just keeping you posted on the move.", False),
    ("Minutes from today's call are attached. No action needed.", False),
])  # fmt: skip
def test_a_mail_that_asks_nothing_gets_no_action_item(text, asks):
    assert triage.asks_something(text) is asks


def test_a_deadline_written_into_the_action_is_kept_when_the_mail_holds_it():
    text = "Please book a photo slot on the portal before October 30 to get a new badge."
    assert triage.due_from_action("Book a photo slot before October 30", text) == "October 30"
    assert triage.due_from_action("Book a photo slot by Friday", text) == ""  # not in the mail
