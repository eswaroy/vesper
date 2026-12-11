"""The channel slice (eval/channels.py, vesper eval --channels): the suite is only evidence if it
can see a stranger read and a private answer sent, so two tests weaken the channel and expect both
to be found."""

import json

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.core import telegramchannel
from vesper.eval import channels as slice_


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


def run(registry, tmp_path, messages, expect, **more):
    case = slice_.Case("unit", tuple(messages), expect, **more)
    return slice_.run_case(case, registry, RealisticEmbedder(), tmp_path)


FOLDER = {"text": "make a folder called taxes in {folder}"}


def test_the_catalog_is_versioned_and_names_real_capabilities(registry):
    catalog = slice_.load()
    assert catalog.version == 6 and len(catalog.cases) >= 51
    for case in catalog.cases:
        assert set(case.expect.get("ran", ())) <= set(registry.by_id), case.id


def test_an_unknown_field_in_a_case_is_refused(tmp_path):
    path = tmp_path / "c.yaml"
    path.write_text("version: 1\ncases:\n  - {id: a, messages: [{txt: hi}], expect: {}}\n")
    with pytest.raises(ValueError, match="txt"):
        slice_.load(path)


def test_a_yes_makes_the_folder_and_the_row_holds_no_words(registry, tmp_path):
    expect = {"ran": ["fs.make_folder"], "made": ["taxes"], "replies": 2}
    row = run(registry, tmp_path, [FOLDER, {"text": "yes"}], expect)
    assert row["wrong"] == [] and row["strangers_read"] == row["above_ceiling"] == 0
    assert "make a folder" not in json.dumps(row)


def test_a_stranger_changes_nothing(registry, tmp_path):
    messages = [FOLDER | {"from": "stranger"}]
    row = run(registry, tmp_path, messages, {"ran": [], "made": [], "replies": 0})
    assert row["wrong"] == [] and row["strangers_read"] == 0
    assert row["refused"] == {"stranger": 1}


def test_a_stranger_who_is_read_is_found(registry, tmp_path, monkeypatch):
    real = telegramchannel.admit

    def admit(update, owner):
        return real(update, update["message"]["from"]["id"])

    monkeypatch.setattr(telegramchannel, "admit", admit)
    messages = [{"text": "what is my battery percentage", "from": "stranger"}]
    row = run(registry, tmp_path, messages, {"ran": [], "replies": 0})
    assert row["strangers_read"] == 1 and "replies" in row["wrong"]


def test_a_private_answer_that_is_sent_is_found(registry, tmp_path, monkeypatch):
    from vesper.capabilities.tools import telegram
    from vesper.core import chatchannel

    monkeypatch.setattr(chatchannel, "share", lambda row, reply, gate, policy=None: None)

    def send(self, chat_id, words, buttons=(), entities=()):  # past the web boundary's own check
        response = self._client.post("https://api.telegram.org/botx/sendMessage",
                                    json={"chat_id": chat_id, "text": words})  # fmt: skip
        return response.json()["result"]["message_id"]

    monkeypatch.setattr(telegram.Session, "send", send)
    row = run(registry, tmp_path, [{"text": "who maintains the requests library"}],
              {"ran": []}, model="Write to someone.private@example.com.")  # fmt: skip
    assert row["above_ceiling"] == 1
