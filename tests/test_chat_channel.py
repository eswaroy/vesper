"""The adapter every chat channel shares (core/chatchannel.py, the Telegram plan's T0): one
message through the request path, its questions, and what may be sent back. The channel here is a
stand-in, so nothing in the adapter can lean on Signal."""

import json
from types import SimpleNamespace

import pytest

from vesper.core import chatchannel
from vesper.core.chatchannel import Choose, Confirm, Inbound, Question, Reply
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate


class StandIn:
    """A channel with its own entry points and length, answering from a script."""

    name = "standin"
    entry_point = "signal"
    heard_entry_point = None
    max_chars = 80

    def __init__(self, *answers):
        self.answers = list(answers)
        self.asked: list[Question] = []

    def ask(self, question):
        self.asked.append(question)
        return self.answers.pop(0) if self.answers else None


def gate(always=False):
    return SimpleNamespace(required=True, always=always, capability="fs.make_folder",
                           reasons=["it makes a folder in your files"], acts=(), opens=(),
                           reversible=True)  # fmt: skip


def match(cid):
    return SimpleNamespace(
        spec=SimpleNamespace(id=cid, intent=SimpleNamespace(description=f"does {cid}"))
    )


def outcome(text="CI is green."):
    completion = SimpleNamespace(text=text)
    return SimpleNamespace(
        status="answered", trace_id="abcdef1234", reply=None, execution=None,
        answer=SimpleNamespace(cascade=SimpleNamespace(completion=completion)),
    )  # fmt: skip


@pytest.fixture
def ran(monkeypatch):
    """The request path replaced: what ``handle`` handed it, and the outcome it gives back."""
    calls = SimpleNamespace(outcome=outcome(), seen=[])

    def run(session, text, **options):
        calls.seen.append((text, options))
        return calls.outcome

    monkeypatch.setattr("vesper.cli.request.run_in_session", run)
    monkeypatch.setattr("vesper.cli.session.model_answerer", lambda *a, **k: "the answerer")
    return calls


def session(row):
    return SimpleNamespace(gate=EgressGate(Redactor()), writer=SimpleNamespace(flush=lambda: None),
                           store=SimpleNamespace(get=lambda trace: row))  # fmt: skip


NORMAL = {"sensitivity": "NORMAL", "plan_json": "{}", "decision_detail": "{}"}


# ------------------------------------------------------------------ one message, start to end
def test_a_message_runs_at_the_channels_own_entry_point(ran):
    channel = StandIn()
    reply = chatchannel.handle(session(NORMAL), Inbound("is CI passing"), channel)
    assert reply == Reply("CI is green.", trace_id="abcdef1234")
    ((text, options),) = ran.seen
    assert (text, options["entry_point"]) == ("is CI passing", "signal")
    assert options["answerer"] == "the answerer"
    assert isinstance(options["confirm"], Confirm) and options["confirm"].ask == channel.ask
    assert isinstance(options["disambiguator"], Choose)


def test_the_adapter_never_pre_approves_or_picks_its_own_surface(ran):
    chatchannel.handle(session(NORMAL), Inbound("make a folder"), StandIn())
    ((_, options),) = ran.seen
    assert "pre_approved" not in options and "surface" not in options


def test_a_private_answer_is_withheld_and_says_where_it_is(ran):
    reply = chatchannel.handle(session({"sensitivity": "HIGH"}), Inbound("x"), StandIn())
    assert reply.withheld == "it was about a private matter"
    assert "CI is green" not in reply.words
    assert reply.words == ("The answer stays on the laptop: it was about a private matter "
                           "(vesper trace abcdef12).")  # fmt: skip


def test_a_reply_is_cut_at_the_channels_own_length(ran):
    ran.outcome = outcome("word " * 60)
    reply = chatchannel.handle(session(NORMAL), Inbound("x"), StandIn())
    assert reply.words.startswith("word word")
    assert reply.words.endswith("... (the rest: vesper trace abcdef12)")
    assert len(reply.words) < StandIn.max_chars + 60


# ------------------------------------------------------------------ what may be sent back
@pytest.mark.parametrize(("key", "why"), [
    ("corpus", "your own files"), ("past", "past conversations"), ("knowledge", "your library"),
])  # fmt: skip
def test_an_answer_from_the_owners_own_material_never_leaves(key, why):
    row = NORMAL | {"plan_json": json.dumps({key: {}})}
    assert why in chatchannel.share(row, "It says X.", EgressGate(Redactor()))


def test_a_reply_the_gate_cannot_read_never_leaves():
    def broken(words):
        raise RuntimeError

    assert chatchannel.share(NORMAL, "x", SimpleNamespace(classify=broken)) == (
        "it could not be checked"
    )


# ------------------------------------------------------------------ its questions
def test_the_gates_question_carries_its_choices_and_how_to_type_an_answer():
    channel = StandIn("yes")
    assert Confirm(channel.ask)(gate()) is True
    (question,) = channel.asked
    assert [c.answer for c in question.choices] == ["yes", "no"]
    assert [c.label for c in question.choices] == ["Go ahead", "No"]
    assert "Reply yes" not in question.words
    assert question.typed.startswith(question.words)
    assert question.typed.endswith("Reply yes to go ahead, or no.")


@pytest.mark.parametrize("answer", ["no", "maybe", "", None])
def test_anything_but_a_yes_is_a_no(answer):
    assert Confirm(StandIn(answer).ask)(gate()) is False


def test_what_always_asks_is_never_even_asked():
    channel = StandIn("yes")
    assert Confirm(channel.ask)(gate(always=True)) is None
    assert channel.asked == []


def test_a_close_call_offers_three_and_none_of_these():
    channel = StandIn("2")
    found = Choose(channel.ask).choose("x", [match("a.b"), match("c.d"), match("e.f"), match("g")])
    assert found.spec.id == "c.d"
    (question,) = channel.asked
    assert [(c.label, c.answer) for c in question.choices] == [
        ("does a.b", "1"), ("does c.d", "2"), ("does e.f", "3"), ("None of these", "no"),
    ]  # fmt: skip


@pytest.mark.parametrize("answer", ["no", "4", None])
def test_no_number_picks_nothing(answer):
    assert Choose(StandIn(answer).ask).choose("x", [match("a"), match("b"), match("c")]) is None
