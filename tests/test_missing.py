"""Never a model's denial of a capability vesper has (core/missing.py, 2026-10-10).

Found live, three times in a row, spoken into the page: "Draft an email to ... at the rate
gmail.com", "Send an email to ... that I have worked today", "I mean like sending mail" were each
answered "I cannot send emails yet": gmail.draft/send were held back (no written address), and
the interpreter's model, shown only what was offered, denied them. The resolver now ranks what it
held back for a missing name, and a denial that names such a capability's subject is replaced,
by rule, with what it does and what to add. Models are fakes: nothing reaches the internet.
"""

from types import SimpleNamespace

import pytest

from vesper.capabilities.index import Match
from vesper.capabilities.registry import Registry
from vesper.capabilities.spec import NEEDS_SOURCES
from vesper.core import interpreter, mailwords, missing
from vesper.core.enums import ResolutionPath
from vesper.core.resolver import Resolution, Resolver, Verdict


@pytest.fixture(scope="module")
def registry():
    return Registry.load()


def held(registry, *scored):
    """A NO_CAPABILITY resolution whose held-back-for-a-name capabilities scored as given."""
    matches = tuple(Match(registry.get(i), s, s, 0.0, "") for i, s in scored)
    return Resolution(Verdict.NO_CAPABILITY, ResolutionPath.NONE, "nothing scored enough",
                      held_back_by_needs=tuple(i for i, _ in scored),
                      held_back_matches=matches)  # fmt: skip


def model_says(answer):
    """A runtime whose one model call returns ``answer`` (the interpreter's JSON)."""

    def complete(messages, check, max_tokens, **_constraints):
        checked = check(answer)
        result = SimpleNamespace(succeeded=checked.passed, value=checked.value, config=None,
                                 error=None)  # fmt: skip
        return SimpleNamespace(result=result, refused=None)

    return SimpleNamespace(complete=complete)


# ------------------------------------------------------------------ every source says what it reads
def test_every_needs_source_says_what_it_reads():
    assert set(missing.HINTS) == set(NEEDS_SOURCES)
    assert all(hint and not hint.endswith(".") for hint in missing.HINTS.values())


def test_every_gated_capability_has_a_subject_and_a_reply(registry):
    for spec in registry.specs:
        if not spec.intent.needs or spec.intent.step_only:
            continue
        assert spec.id.split(".")[0] in missing.SUBJECTS, spec.id
        text = missing.reply(spec)
        assert text.startswith("I can ") and "I need " in text and "cannot" not in text, spec.id
        assert "a little more detail" not in text, spec.id  # every needs source has a hint


# ------------------------------------------------------------------ the three live denials
@pytest.mark.parametrize(("request_words", "denial", "expected"), [
    ("I mean like sending mail", "I cannot send emails yet.", "gmail.send"),
    ("Draft an email to run the issue 890. Say", "I can't draft emails yet.", "gmail.draft"),
    ("add the dentist to my calendar", "Vesper cannot add calendar events yet.",
     "gcal.create_event"),
    ("look that up for me", "I'm not able to browse the web yet.", "web.search"),
])  # fmt: skip
def test_a_models_denial_of_a_held_back_capability_is_replaced(registry, request_words, denial,
                                                                expected):  # fmt: skip
    resolution = held(registry, (expected, 0.75), ("reminders.create", 0.71))
    answer = f'{{"kind": "wish", "reply": "{denial}"}}'
    found = interpreter.interpret(request_words, resolution, registry, model_says(answer))
    assert found.kind == "chat" and found.call is not None
    assert found.reply == missing.reply(registry.get(expected), registry)
    assert "cannot" not in found.reply.lower().replace("only a typed request can confirm", "")
    assert found.notes == (f"rule: missing {expected} (a model's denial replaced)",)


def test_the_send_reply_says_how_and_that_only_typing_confirms(registry):
    text = missing.reply(registry.get("gmail.send"))
    assert "email address" in text and "to myself" in text and "typed" in text


@pytest.mark.parametrize(("request_words", "reply", "scored"), [
    # Not a denial: kept as the model said it.
    ("okay thanks", "You're welcome.", [("gmail.send", 0.72)]),
    # A denial about something else: "forget my last request" is not app.forget.
    ("forget my last request", "I can't forget past requests yet.", [("app.forget", 0.76)]),
    # A denial with nothing held back for a missing name.
    ("fly me to the moon", "I cannot fly you to the moon.", []),
])  # fmt: skip
def test_anything_else_is_left_as_the_model_said_it(registry, request_words, reply, scored):
    answer = f'{{"kind": "chat", "reply": "{reply}"}}'
    found = interpreter.interpret(request_words, held(registry, *scored), registry,
                                  model_says(answer))  # fmt: skip
    assert found.reply == reply and not found.notes


def test_the_denials_own_subject_wins_over_the_requests(registry):
    """'remember the milk': the model said reminders, so a reminder, not a fact."""
    resolution = held(registry, ("memory.remember", 0.80), ("reminders.create", 0.76))
    spec = missing.denial_replaced("I can't set reminders yet.", "remember the milk", resolution)
    assert spec.id == "reminders.create"


# ------------------------------------------------------------------ the resolver ranks what it held
def test_the_resolver_ranks_what_it_held_back_for_a_missing_name_only():
    from test_request_path import RealisticEmbedder

    embedder = RealisticEmbedder()
    resolver = Resolver(Registry.load(embedder=embedder))
    # W06 accepts an exact local name/alias too. This case supplies no recipient at all.
    text = "send an email saying I will be late"
    found = resolver.resolve(text, embedder.embed([text])[0])
    held_ids = [m.spec.id for m in found.held_back_matches]
    assert "gmail.send" in held_ids and set(held_ids) <= set(found.held_back_by_needs)
    assert not set(held_ids) & (set(found.held_back_by_mood) | set(found.held_back_by_rule))
    detail = found.as_decision_detail(resolver.thresholds)["held_back"]
    assert [i for i, _ in detail["closest"]] == held_ids[:3]  # ids and scores, never words


def test_a_typed_request_near_a_held_back_capability_is_read(registry):
    """'can you send emails?' must not go to a model's answer blind (it would deny)."""
    from vesper.core.orchestrator import _worth_reading
    from vesper.core.router import Route, RouteDecision

    route = RouteDecision(Route.MODEL, "a question")
    assert _worth_reading(route, held(registry, ("gmail.send", 0.74)), "cli")
    assert not _worth_reading(route, held(registry, ("gmail.send", 0.60)), "cli")


# ------------------------------------------------------------------ addresses said aloud, and "me"
@pytest.mark.parametrize(("words", "to", "body"), [
    # The two live sentences, as speech-to-text wrote them:
    ("Send an email to Rangayishwar890 at thereatgmail.com that I have worked today",
     ("rangayishwar890@gmail.com",), "I have worked today"),
    ("Draft an email to run the issue 890 at the rate gmail.com. Say", ("890@gmail.com",), ""),
    ("send an email to ravi at gmail dot com saying hi", ("ravi@gmail.com",), "hi"),
    ("send an email to ravi at the rate company dot co dot in saying hi",
     ("ravi@company.co.in",), "hi"),
    ("send an email to bob at company.com saying hi", ("bob@company.com",), "hi"),
    ("send an email to bob@example.com that I am late", ("bob@example.com",), "I am late"),
    ("send an email to myself saying I worked today", (mailwords.SELF,), "I worked today"),
    ("email me saying buy milk", (mailwords.SELF,), "buy milk"),
    ("send me an email that the build passed", (mailwords.SELF,), "the build passed"),
])  # fmt: skip
def test_a_recipient_said_aloud_or_myself_is_read(words, to, body):
    found = mailwords.compose_asked(words)
    assert found is not None and found.to == to and found.body == body


@pytest.mark.parametrize("words", [
    "write me a poem",  # "me" only in words about mail
    "send me the report",
    "email this report to my manager",  # no address and not me: asked, never guessed
])  # fmt: skip
def test_no_recipient_is_made_up(words):
    assert mailwords.compose_asked(words) is None


def test_written_changes_only_an_address_said_aloud():
    assert mailwords.written("meet me at the station at 5") == "meet me at the station at 5"
    assert mailwords.written("lunch at olive.com") == "lunch at olive.com"  # no to/from before it
    assert mailwords.written("from ravi at gmail dot com") == "from ravi@gmail.com"


def test_a_draft_to_myself_is_kept_and_sent_to_the_address_gmail_names(monkeypatch, tmp_path):
    from vesper.capabilities.actions import gmail as send
    from vesper.capabilities.tools import gmail

    monkeypatch.setattr(gmail, "default_drafts_path", lambda: tmp_path / "drafts.sqlite",
                        raising=False)  # fmt: skip
    people, _, _ = gmail.check_message([mailwords.SELF], "", "hi")
    assert people == [mailwords.SELF]

    class Session:
        def call(self, method, address):
            return {"emailAddress": "Owner@Example.com"}

    monkeypatch.setattr(gmail, "open_session", lambda: Session())
    plan = send.plan_send(to=[mailwords.SELF], body="I worked today")
    assert plan.message.to == ("owner@example.com",) and plan.message.notifies == 0
    assert "to owner@example.com" in plan.message.describe()
    assert send.send_egress(to=[mailwords.SELF])[0][0].startswith("the email for your own address")
