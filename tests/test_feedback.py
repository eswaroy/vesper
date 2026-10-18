"""Ratings (2026-10-18, feature 11 of documents/engineer-features.md): one key on the page, a few
words by voice, ``:good``/``:bad`` and ``vesper rate``, with the channel kept beside each; and the
shadow sample recorded on the answer's own row.
"""

import time
from types import SimpleNamespace

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
from vesper.core import feedback
from vesper.core.governor import Governor
from vesper.core.orchestrator import ask
from vesper.core.provider_config import GEMINI, GROQ
from vesper.core.shadow import ShadowRunner
from vesper.memory.explorer import explain
from vesper.memory.traces import TraceRecord, TraceStore, TraceWriter
from vesper.safety.sensitivity import EgressGate

GOOD = ["good answer", "Great answer!", "that was a good answer", "that's a great answer",
        "thumbs up", "the answer was right", "Vesper, good answer", "it was a helpful response",
        "that was helpful", "good job", "nice one", "hey vesper thumbs up"]  # fmt: skip
BAD = ["bad answer", "wrong answer", "that was wrong", "that's not right", "thumbs down",
       "not helpful", "that answer was wrong", "it was a useless answer", "that's incorrect",
       "no, that is wrong", "No that was a bad answer"]  # fmt: skip
# Requests, corrections, questions and acknowledgements: never a rating. "that's right",
# "correct" and "perfect" mean yes as often as good, so they stay out too.
NEITHER = ["great", "right", "thanks", "okay good", "good morning", "good", "bad", "wrong", "no",
           "that was wrong, the meeting is at five", "what's a good answer to give in an interview",
           "write a bad answer on purpose", "is that right", "was that a good answer",
           "thumbs up emoji meaning", "rate my essay", "good answer to the question about taxes",
           "give me a good answer", "that's right", "that's correct", "that's perfect", "perfect",
           "correct"]  # fmt: skip


@pytest.mark.parametrize("text", GOOD)
def test_a_good_rating_is_said_in_a_few_words(text):
    assert feedback.spoken_rating(text) == 1


@pytest.mark.parametrize("text", BAD)
def test_a_bad_rating_is_said_in_a_few_words(text):
    assert feedback.spoken_rating(text) == -1


@pytest.mark.parametrize("text", NEITHER)
def test_anything_more_or_less_is_not_a_rating(text):
    assert feedback.spoken_rating(text) is None


# ------------------------------------------------------------------ what is rated, and how
@pytest.fixture
def stores(tmp_path):
    path = tmp_path / "traces.sqlite"
    with TraceWriter(path) as writer, TraceStore(path) as store:
        yield writer, store


def request(writer, entry_point, ts):
    record = TraceRecord(entry_point=entry_point, raw_text="what is a heap", ts=ts)
    writer.submit(record)
    return record.id


def test_a_rating_lands_on_the_row_with_its_channel_and_the_other_verdict_replaces_it(stores):
    writer, store = stores
    trace = request(writer, "ui", time.time())
    assert feedback.rate(writer, trace, 1, "key", now=1_000.4)
    feedback.rate(writer, trace, -1, "button", now=1_010.0)
    writer.flush()
    row = store.get(trace)
    assert row["explicit_feedback"] == -1
    assert row["implicit_signals"] == {"rated_via": "button", "rated_at": 1010}


@pytest.mark.parametrize(("verdict", "via"), [(0, "key"), (2, "key"), (True, "key"),
                                              (1, "telepathy"), (1, "")])  # fmt: skip
def test_a_rating_is_good_or_bad_by_a_known_channel(stores, verdict, via):
    writer, _ = stores
    with pytest.raises(ValueError):
        feedback.rate(writer, "t", verdict, via)


def test_a_spoken_rating_is_for_the_newest_request_of_the_same_front_doors(stores):
    writer, store = stores
    now = time.time()
    request(writer, "voice", now - 120)
    newest = request(writer, "voice", now - 30)
    elsewhere = request(writer, "cli", now - 5)  # another front door: not this conversation's
    said = feedback.rate_latest(-1, writers=[writer], store=store, entry_points=("voice",),
                                via="voice", now=now)  # fmt: skip
    writer.flush()
    assert said == "Noted: bad."
    assert store.get(newest)["explicit_feedback"] == -1
    assert store.get(newest)["implicit_signals"]["rated_via"] == "voice"
    assert store.get(elsewhere)["explicit_feedback"] is None


def test_the_page_family_is_one_conversation(stores):
    writer, store = stores
    now = time.time()
    request(writer, "ui_voice", now - 60)
    typed = request(writer, "ui", now - 10)  # typed on the page, then rated by voice
    feedback.rate_latest(1, writers=[writer], store=store, entry_points=("ui", "ui_voice"),
                         via="voice", now=now)  # fmt: skip
    writer.flush()
    assert store.get(typed)["explicit_feedback"] == 1


def test_nothing_recent_is_never_a_guess(stores):
    writer, store = stores
    now = time.time()
    old = request(writer, "voice", now - feedback.WITHIN_S - 5)
    said = feedback.rate_latest(1, writers=[writer], store=store, entry_points=("voice",),
                                via="voice", now=now)  # fmt: skip
    writer.flush()
    assert store.get(old)["explicit_feedback"] is None
    assert said == "There's nothing from the last ten minutes to rate."
    no_session = feedback.rate_latest(1, writers=[], store=store, entry_points=("voice",),
                                      via="voice")  # fmt: skip
    assert "session has not opened" in no_session


def test_every_writer_of_the_conversation_is_flushed_before_the_newest_is_looked_for(tmp_path):
    """`vesper voice` has a writer per worker: the answer one wrote must count, whichever."""
    path = tmp_path / "traces.sqlite"
    with TraceWriter(path) as first, TraceWriter(path) as second, TraceStore(path) as store:
        older = request(first, "voice", time.time() - 20)
        newer = request(second, "voice", time.time() - 1)
        feedback.rate_latest(1, writers=[first, second], store=store, entry_points=("voice",),
                             via="voice")  # fmt: skip
        first.flush()
        assert store.get(newer)["explicit_feedback"] == 1
        assert store.get(older)["explicit_feedback"] is None


def test_vesper_rate_and_the_shells_commands_find_every_front_door_a_person_uses(stores):
    """`vesper rate` once looked at cli, shell and voice only: an answer on the page or in the
    hotkey window was never its target."""
    from vesper.cli.ask import latest_by_you

    writer, store = stores
    now = time.time()
    request(writer, "cli", now - 50)
    page = request(writer, "ui", now - 10)
    request(writer, "mcp", now - 1)  # another agent's call is not the owner's answer to rate
    writer.flush()
    assert latest_by_you(store)["id"] == page


def said(text, label):
    """The explorer's value for ``label`` (its lines are "  label  value")."""
    for line in text.splitlines():
        if line.strip().startswith(label + " "):
            return line.strip()[len(label) :].strip()
    return None


def test_the_explorer_says_how_a_rating_was_given(stores):
    writer, store = stores
    trace = request(writer, "ui", time.time())
    feedback.rate(writer, trace, 1, "key")
    writer.flush()
    text = explain({**store.get(trace), "children": []})
    assert said(text, "rating") == "good, by key"
    assert "rated_via" not in text and "rated_at" not in text


# ------------------------------------------------------------------ the shadow sample, recorded
class Setup:
    def __init__(self, db_path):
        self.vault = vault_with_keys()
        self.gate = EgressGate(self.vault.redactor())
        self.recorder = Recorder({GEMINI_HOST: ok("the answer"), GROQ_HOST: ok("a shadow")})
        self.writer = TraceWriter(db_path, redactor=self.gate.redactor)
        self.store = TraceStore(db_path)
        self.client = self.recorder.client()

    def runner(self, rate, background=False):
        return ShadowRunner(vault=self.vault, gate=self.gate, client=self.client,
                            writer=self.writer, governor=Governor(lambda since: 0.0), rate=rate,
                            background=background)  # fmt: skip

    def ask(self, shadow, providers=(GEMINI, GROQ)):
        outcome = ask("what is a b-tree", providers=list(providers), writer=self.writer,
                      store=self.store, vault=self.vault, gate=self.gate, client=self.client,
                      on_text=lambda p: None, shadow=shadow)  # fmt: skip
        self.writer.flush()
        return self.store.get(outcome.trace_id), outcome

    def close(self):
        self.client.close()
        self.writer.close()
        self.store.close()


@pytest.fixture
def setup(tmp_path):
    s = Setup(tmp_path / "traces.sqlite")
    yield s
    s.close()


def test_a_sampled_answer_says_so_on_its_own_row(setup):
    row, outcome = setup.ask(setup.runner(1.0))
    assert row["decision_detail"]["shadow"] == {
        "rate": 1.0, "rung_above": "groq/openai/gpt-oss-120b", "sampled": True}  # fmt: skip
    assert [r["is_shadow"] for r in setup.store.children(outcome.trace_id)].count(1) == 1


def test_an_answer_not_drawn_says_so_too(setup):
    row, outcome = setup.ask(setup.runner(0.0))
    assert row["decision_detail"]["shadow"] == {
        "rate": 0.0, "rung_above": "groq/openai/gpt-oss-120b", "sampled": False}  # fmt: skip
    assert not any(r["is_shadow"] for r in setup.store.children(outcome.trace_id))


def test_the_top_rung_has_no_rung_above_to_ask(setup):
    row, _ = setup.ask(setup.runner(1.0), providers=(GROQ,))
    assert row["decision_detail"]["shadow"] == {"rate": 1.0, "rung_above": None, "sampled": False}


def test_a_sample_whose_shadow_never_wrote_is_still_counted(setup, monkeypatch):
    """The owner's store held 1 shadow row against about 8 due (2026-10-18), and a sample that
    never wrote left no mark. Now the answer's row holds the draw, so sampled against written
    is a count."""
    runner = setup.runner(1.0, background=True)
    monkeypatch.setattr(runner, "_run", lambda job: None)  # the process ended mid-call
    row, outcome = setup.ask(runner)
    runner.drain()
    setup.writer.flush()
    assert row["decision_detail"]["shadow"]["sampled"] is True
    assert not any(r["is_shadow"] for r in setup.store.children(outcome.trace_id))


def test_the_explorer_says_whether_the_answer_was_sampled(setup):
    row, outcome = setup.ask(setup.runner(1.0))
    children = [{**child, "children": []} for child in setup.store.children(outcome.trace_id)]
    assert said(explain({**row, "children": children}), "shadow") == (
        "sampled at 100%: groq/openai/gpt-oss-120b asked too")  # fmt: skip
    row, _ = setup.ask(setup.runner(0.05, background=False), providers=(GROQ,))
    assert said(explain({**row, "children": []}), "shadow") == (
        "none: no rung above the one that answered (rate 5%)")  # fmt: skip


# ------------------------------------------------------------------ each front door's rate
def test_each_front_door_rates_its_own_conversation(stores):
    """The page's family (typed or spoken), `vesper voice`'s workers and the tray's session."""
    from vesper.api.voice import PageVoice
    from vesper.cli import voice as voice_cli
    from vesper.cli.tray import VoiceHost

    writer, store = stores
    session = SimpleNamespace(writer=writer, store=store)
    now = time.time()
    typed = request(writer, "ui", now - 3)
    page = PageVoice(SimpleNamespace(runner=SimpleNamespace(session=session),
                                     hub=SimpleNamespace(publish=lambda event: None)))  # fmt: skip
    assert page._rate(1) == "Noted: good."  # noqa: SLF001 - the callable the page hands over
    spoken = request(writer, "voice", now - 2)
    assert voice_cli._rate([session], -1) == "Noted: bad."  # noqa: SLF001 - same
    tray = VoiceHost(SimpleNamespace(session=session), notify=lambda title, text: None)
    assert tray._rate(1) == "Noted: good."  # noqa: SLF001 - same; the newest spoken, re-rated
    writer.flush()
    assert store.get(typed)["explicit_feedback"] == 1
    assert store.get(spoken)["explicit_feedback"] == 1
    assert voice_cli._rate([], 1).startswith("I can't keep a rating yet")  # noqa: SLF001
    no_session = VoiceHost(SimpleNamespace(), notify=lambda title, text: None)
    assert no_session._rate(1).startswith("I can't keep a rating yet")  # noqa: SLF001
