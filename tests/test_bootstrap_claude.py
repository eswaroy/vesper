"""Parsing a claude.ai export: the tree becomes requests, answers and honest signals."""

from datetime import datetime

import pytest

from bootstrap_fixtures import PRIVATE_MARKERS, export
from vesper.memory.bootstrap import claude


@pytest.fixture
def requests():
    return {r.message_id: r for r in claude.parse_conversations(export())}


def test_every_non_empty_user_message_becomes_a_request(requests):
    assert set(requests) == {"h1", "h2", "h3", "h3b", "h4", "h6", "c2h1"}
    assert claude.count_empty_user_messages(export()) == 1  # h5


def test_answer_is_only_the_final_reply_text(requests):
    assert requests["h1"].answer == "Here is your file."
    assert requests["h2"].answer == "second attempt"  # the regenerated reply wins
    assert requests["h3"].answer is None


def test_thinking_tool_io_titles_and_file_names_are_never_kept(requests):
    rendered = repr(list(requests.values()))
    for marker in PRIVATE_MARKERS:
        assert marker not in rendered


def test_tool_calls_keep_name_and_error_only(requests):
    calls = requests["h1"].tool_calls
    assert [(c.name, c.is_error) for c in calls] == [("bash_tool", False), ("web_search", True)]
    assert requests["h2"].tool_calls == ()


def test_regeneration_is_a_signal(requests):
    assert requests["h2"].signals["regenerated"] == 1


def test_edit_is_a_signal_on_the_replaced_version(requests):
    assert requests["h3"].signals["edited"] is True
    assert requests["h3"].signals["edited_after_s"] == 60.0
    assert "edited" not in requests["h3b"].signals


def test_unanswered_is_a_signal(requests):
    assert requests["h3"].signals["unanswered"] is True
    assert requests["h6"].signals["unanswered"] is True
    assert "unanswered" not in requests["h1"].signals
    assert requests["h4"].answer == "Looks like notes."


def test_follow_up_gap_is_measured_from_the_question(requests):
    assert requests["h1"].signals["next_request_after_s"] == 180.0  # h1 -> h2
    assert requests["h2"].signals["next_request_after_s"] == 300.0  # h2 (10:03) -> h3 (10:08)


def test_same_words_later_in_the_conversation_is_a_re_ask(requests):
    assert requests["h3b"].signals["re_asked"] is True  # h6 repeats it, different parent
    assert "re_asked" not in requests["h3"].signals  # h3b is an edit of h3, not a re-ask


def test_file_only_messages_record_types_not_names(requests):
    assert requests["h4"].text == "[attached: 2 files: file, txt]"
    assert "re_asked" not in requests["h4"].signals


def test_conversation_and_timestamps(requests):
    assert requests["h1"].conversation_id == "conv-1"
    assert requests["h1"].source == "claude"
    assert requests["h1"].ts == datetime.fromisoformat("2026-01-01T10:00:00Z").timestamp()


def test_find_and_load_export_files(tmp_path):
    from bootstrap_fixtures import write_export

    write_export(tmp_path)
    files = claude.find_export_files(tmp_path)
    assert [f.name for f in files] == ["conversations.json"]
    assert len(claude.load_conversations(files)) == 3


def test_unexpected_file_shape_is_rejected(tmp_path):
    bad = tmp_path / "conversations.json"
    bad.write_text('{"not": "a list"}', encoding="utf-8")
    with pytest.raises(ValueError, match="expected a list"):
        claude.load_conversations([bad])
