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
    policy = chatchannel.SharePolicy()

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
    assert reply == Reply("CI is green.", trace_id="abcdef1234", offers=reply.offers)
    assert [choice.answer for choice in reply.offers] == [
        "why:abcdef1234", "rate:good:abcdef1234", "rate:bad:abcdef1234"]  # fmt: skip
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


def test_a_follow_up_to_a_personal_answer_is_as_private_as_the_answer():
    """Its own words ("make it shorter") are NORMAL, so only the follow-up's mark says so."""
    row = NORMAL | {"decision_detail": json.dumps({"follow_up": {"local_only": True}})}
    assert chatchannel.share(row, "Two visits.", EgressGate(Redactor())) == (
        "it was about a private matter"
    )


def test_a_policy_may_insist_on_the_requests_own_row(ran):
    strict = StandIn()
    strict.policy = chatchannel.SharePolicy(needs_row=True)
    reply = chatchannel.handle(session(None), Inbound("x"), strict)
    assert reply.withheld == "it could not be checked"
    ran.outcome = SimpleNamespace(status="queued", trace_id="abcdef1234", reply=None, answer=None,
                                  execution=None, gate=None)  # fmt: skip
    assert chatchannel.handle(session(None), Inbound("x"), strict).withheld == ""  # no row yet


YES_NO = chatchannel.Question("Go?", "Go?", (chatchannel.Choice("Go ahead", "yes"),
                                             chatchannel.Choice("No", "no")))  # fmt: skip
THREE = chatchannel.Question("Which?", "Which?", tuple(
    chatchannel.Choice(a, a) for a in ("1", "2", "3", "no")))  # fmt: skip


@pytest.mark.parametrize(("question", "words", "answer"), [
    (YES_NO, "Yes.", "yes"), (YES_NO, "yes please", "yes"), (YES_NO, "ok go ahead", "yes"),
    (YES_NO, "y", "yes"), (YES_NO, "do it!", "yes"), (YES_NO, "no", "no"),
    (YES_NO, "No thanks", "no"), (YES_NO, "don't do it", "no"), (YES_NO, "cancel it", "no"),
    (YES_NO, "yes delete the backup", None), (YES_NO, "ok make a folder", None),
    (YES_NO, "sure open chrome", None), (YES_NO, "no, call it taxes", None),
    (YES_NO, "yes no", None), (YES_NO, "2", None), (YES_NO, "", None),
    (THREE, "2", "2"), (THREE, "the second one", "2"), (THREE, "number 3", "3"),
    (THREE, "none of these", "no"), (THREE, "no", "no"), (THREE, "4", None),
    (THREE, "two more minutes", None), (THREE, "yes", None),
])  # fmt: skip
def test_an_answer_is_the_whole_message(question, words, answer):
    """ "yes delete the backup" asks for something else; it never approves an open question."""
    assert chatchannel.answered(question, words) == answer


def test_a_yes_with_another_request_in_it_confirms_nothing():
    assert Confirm(StandIn("ok make a folder").ask)(gate()) is False


def test_a_question_names_what_fed_it():
    asked = gate()
    asked.untrusted = (("words", ("gmail.read",)),)
    channel = StandIn("no")
    Confirm(channel.ask)(asked)
    assert channel.asked[0].capabilities == ("fs.make_folder", "gmail.read")


# ------------------------------------------------------------------ the files a request made (T5)
def made_by(capability, params, result, outputs, **more):
    from types import SimpleNamespace as N

    spec = N(id=capability, output_schema={"properties": outputs})
    return N(status=more.get("status", "executed"), resolution=N(capability=spec),
             extraction=N(params=params), execution=N(result=result))  # fmt: skip


FILE = {"artifact": {"type": "file"}}


def test_what_vesper_made_from_the_words_is_sent_back(tmp_path):
    deck = tmp_path / "deck.pptx"
    deck.write_bytes(b"x")
    outcome = made_by("deck.compose", {"topic": "b-trees"}, {"artifact": str(deck)}, FILE)
    assert chatchannel.made_files(outcome, None) == ((deck,), ())


def test_a_file_made_from_what_was_sent_here_goes_back(tmp_path):
    batch = tmp_path / "batch"
    batch.mkdir()
    (batch / "a.pdf").write_bytes(b"x")
    made = tmp_path / "a.docx"
    made.write_bytes(b"x")
    outcome = made_by(
        "doc.convert", {"source": str(batch / "a.pdf")}, {"artifact": str(made)}, FILE
    )
    assert chatchannel.made_files(outcome, batch) == ((made,), ())
    assert chatchannel.made_files(outcome, None) == ((), (made,))  # a file of the laptop's: asked


def test_a_capability_not_reviewed_for_it_is_a_button(tmp_path):
    brief = tmp_path / "brief.docx"  # it may compare the owner's own project
    brief.write_bytes(b"x")
    outcome = made_by("research.brief", {"topic": "rag"}, {"artifact": str(brief)}, FILE)
    assert chatchannel.made_files(outcome, None) == ((), (brief,))


def test_charts_of_an_analysis_are_files_too(tmp_path):
    (tmp_path / "chart.png").write_bytes(b"x")
    outcome = made_by("data.analyze", {}, {"files": [str(tmp_path / "chart.png")]},
                      {"files": {"type": "array", "display": "files"}})  # fmt: skip
    assert chatchannel.made_files(outcome, None) == ((tmp_path / "chart.png",), ())


def test_nothing_that_did_not_finish_and_nothing_missing_is_sent(tmp_path):
    made = tmp_path / "a.docx"
    outcome = made_by("doc.compose", {}, {"artifact": str(made)}, FILE)
    assert chatchannel.made_files(outcome, None) == ((), ())
    made.write_bytes(b"x")
    failed = made_by("doc.compose", {}, {"artifact": str(made)}, FILE, status="failed")
    assert chatchannel.made_files(failed, None) == ((), ())


def stopped(status, **more):
    return SimpleNamespace(status=status, reply=None, execution=None, answer=None, question=None,
                           **more)  # fmt: skip


def test_what_is_missing_or_unclear_is_said(monkeypatch):
    views = iter([{"problems": ["which file? two are called a.pdf"]},
                  {"candidates": [{"description": "Convert a file"},
                                 {"description": "Open it"}]}])  # fmt: skip
    monkeypatch.setattr("vesper.api.present.present", lambda outcome: next(views))
    asked = chatchannel.reply_text(stopped("needs_input"), 500)
    assert asked == "I need more: which file? two are called a.pdf."
    unclear = chatchannel.reply_text(stopped("ambiguous"), 500)
    assert "- Convert a file\n- Open it" in unclear


def test_a_blocked_send_says_the_kind_and_never_the_words():
    reason = "not sent to api.telegram.org: it holds payment_card"
    said = chatchannel.reply_text(stopped("blocked", reason=reason, gate=gate()), 500)
    assert said == "Nothing was sent: it holds payment_card."
