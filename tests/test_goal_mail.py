"""W01: the goal of a mail request, beyond the operation's own checks.

W00's F4 trials had three false completions, each passing every step's checks:

- a draft that says the figures are attached, kept with nothing attached (a draft vesper keeps
  never carries one): ``draft_attachment_holds`` says it is not as asked;
- "read the latest email from X about Y" when two messages match: the newest was read, as the
  words say, but which one the person meant cannot be told from the words, so
  ``mail_read_is_the_one_meant`` says it cannot confirm it. ``gmail.read`` 1.2.0 says how many
  matched (``matched``), as a number rather than only in its sentence.
"""

import pytest

from test_gmail import FakeGmail
from vesper.capabilities.tools import gmail
from vesper.verify.goal import GoalContext, get_goal_check


@pytest.fixture
def mailbox(monkeypatch):
    fake = FakeGmail()
    monkeypatch.setattr(gmail, "session_factory", lambda: fake)
    return fake


def found(name, result, params):
    return list(get_goal_check(name)(result, params, GoalContext(spec=None)))


# ------------------------------------------------------------------ what a read says it found
def test_a_read_says_how_many_messages_matched(mailbox):
    mailbox.add("m1", "priya@example.com", "Atlas figures", "the atlas figures are ready")
    assert gmail.read("from:priya@example.com atlas")["matched"] == 1
    mailbox.add("m2", "priya@example.com", "Re: Atlas figures", "one more atlas figure")
    assert gmail.read("from:priya@example.com atlas")["matched"] == 2


def test_the_only_message_matching_is_the_one_meant():
    (finding,) = found("mail_read_is_the_one_meant", {"matched": 1}, {"query": "from:x"})
    assert finding.holds is True and finding.label == "the message you meant"


def test_the_newest_of_several_cannot_be_confirmed_as_the_one_meant():
    (finding,) = found("mail_read_is_the_one_meant", {"matched": 2}, {"query": "from:x"})
    assert finding.holds is None
    assert finding.reason == "2 messages matched and the newest was read: say more to read another"


def test_five_matching_is_said_as_five_or_more():
    (finding,) = found("mail_read_is_the_one_meant", {"matched": 5}, {"query": ""})
    assert finding.reason.startswith("5 or more messages matched")


def test_a_read_from_before_the_count_says_nothing():
    assert found("mail_read_is_the_one_meant", {"body": "x"}, {"query": ""}) == []


# ------------------------------------------------------------------ what a draft says it holds
@pytest.mark.parametrize("body", [
    "Hi Priya, the Atlas figures are attached.",
    "Please see the attachment for the numbers.",
    "I've attached the slides",
    "Enclosed is the signed form.",
    "PFA the report",
])  # fmt: skip
def test_a_draft_that_says_something_is_attached_has_nothing_attached(body):
    (finding,) = found("draft_attachment_holds", {"draft_id": 1}, {"body": body, "to": ["a@b.c"]})
    assert finding.holds is False
    assert finding.label == "the attachment the draft mentions"
    assert finding.reason == "the draft says something is attached; a draft vesper keeps has none"


@pytest.mark.parametrize("body", [
    "Thanks Priya, I will send the Atlas figures tomorrow.",
    "Can we meet at noon?",
    "",
])  # fmt: skip
def test_a_draft_that_mentions_no_attachment_is_not_judged_here(body):
    assert found("draft_attachment_holds", {"draft_id": 1}, {"body": body}) == []


def test_the_specs_name_their_goal_checks():
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry

    by_id = Registry.load(embedder=RealisticEmbedder()).by_id
    assert by_id["gmail.read"].goal_checks == ("mail_read_is_the_one_meant",)
    assert by_id["gmail.draft"].goal_checks == ("draft_attachment_holds",)
    assert "matched" in by_id["gmail.read"].output_schema["properties"]
