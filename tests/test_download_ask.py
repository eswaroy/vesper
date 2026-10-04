"""A download the rules could not place is answered with what is missing, never a denial.

Measured failure (the owner's voice session): "download attention is all you need paper" was
answered "I cannot download papers yet", and "download the first one" "I cannot download files
yet". Both capabilities exist; the words named no arXiv number, repository or folder.
"""

import pytest

from vesper.core import interpreter


@pytest.mark.parametrize(
    "text",
    [
        "download attention is all you need paper",
        "download arxiv paper with the title attention is all you need",
        "please download this paper",
    ],
)
def test_a_paper_request_says_what_is_missing(text):
    reply = interpreter.download_reply(text)
    assert reply and "arXiv number" in reply and "folder" in reply
    assert "cannot download" not in reply.lower()


@pytest.mark.parametrize(
    "text",
    ["download the github repo tensorflow", "clone the repository of pallets flask for me"],
)
def test_a_repository_request_says_what_is_missing(text):
    reply = interpreter.download_reply(text)
    assert reply and "owner and name" in reply and "folder" in reply


def test_an_unnamed_download_asks_which_one():
    reply = interpreter.download_reply("download the first one")
    assert reply and "Tell me which one" in reply


@pytest.mark.parametrize(
    "text",
    [
        "save this spreadsheet as a pdf",
        "convert this report to word and save it",
        "how do I download a paper from arxiv",
        "what is the weather today",
    ],
)
def test_a_conversion_or_a_question_is_never_this_reply(text):
    assert interpreter.download_reply(text) is None


def test_the_download_rule_never_calls_a_model():
    class ExplodingRuntime:
        def complete(self, *args, **kwargs):
            raise AssertionError("a model must not be asked for a download the rules answer")

    found = interpreter.interpret(
        "download attention is all you need paper", None, None, ExplodingRuntime()
    )
    assert found.kind == "chat" and found.call is None
    assert found.as_trace_detail()["notes"] == ["rule: download_ask"]
    assert "arXiv number" in found.reply
