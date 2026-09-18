"""Parsing a ChatGPT export: the tree, the signals, and what never leaves it."""

import pytest

import chatgpt_fixtures as fx
from vesper.memory.bootstrap import chatgpt


@pytest.fixture
def requests():
    return {r.message_id: r for r in chatgpt.parse_conversations(fx.export())}


def one(requests, node_id):
    return next(r for r in requests.values() if r.message_id.endswith(f"/{node_id}"))


# ------------------------------------------------------------------ the tree
def test_the_answer_is_found_through_the_reasoning_chain(requests):
    # user -> thoughts -> reasoning_recap -> text. Treating direct children as
    # replies marks 329 answered questions in the real export as unanswered.
    assert one(requests, "u1").answer == "Here is the converted file."


def test_reasoning_never_becomes_the_answer(requests):
    joined = "\n".join(r.answer or "" for r in requests.values())
    for marker in fx.PRIVATE_MARKERS:
        assert marker not in joined


def test_the_parts_of_one_message_are_joined(requests):
    assert one(requests, "v3").answer == "Part one.\nPart two."


def test_an_answer_continued_in_a_second_message_is_joined():
    # The real export has 80 assistant -> assistant edges: long answers arrive as a
    # chain of messages, and only the first would survive a naive parser.
    continued = fx.conversation("conv-c", [
        fx.user("c1", "root", 0, "explain it all"),
        fx.assistant("c2", "c1", 1, "First half."),
        fx.assistant("c3", "c2", 2, "Second half."),
    ])  # fmt: skip
    (parsed,) = chatgpt.parse_conversations([continued])
    assert parsed.answer == "First half.\n\nSecond half."
    assert "regenerated" not in parsed.signals  # a continuation is not a regeneration


def test_every_question_with_words_is_returned(requests):
    assert len(requests) == 12  # 13 user nodes in the fixture, minus the empty one


def test_an_empty_message_is_skipped_and_counted(requests):
    assert not any(r.message_id.endswith("/u5") for r in requests.values())
    assert chatgpt.count_empty_user_messages(fx.export()) == 1


def test_ids_carry_the_conversation_so_a_branched_chat_cannot_collide():
    # ChatGPT copies node ids into a branched conversation; a bare node id would
    # collapse two different questions into one trace.
    branched = [fx.conversation_one(), fx.conversation_branched("conv-3")]
    ids = [r.message_id for r in chatgpt.parse_conversations(branched)]
    assert len(ids) == len(set(ids))
    assert all("/" in identifier for identifier in ids)


def test_the_conversation_id_is_the_session():
    parsed = list(chatgpt.parse_conversations([fx.conversation_one()]))
    assert {r.conversation_id for r in parsed} == {"conv-1"}


# ------------------------------------------------------------------ signals
def test_a_regenerated_answer_is_counted(requests):
    assert one(requests, "u2").signals["regenerated"] == 1
    assert one(requests, "u2").answer == "Second attempt."  # the last one wins


def test_an_edited_question_is_marked_with_how_long_it_took(requests):
    edited = one(requests, "u3")
    assert edited.signals["edited"] is True
    assert edited.signals["edited_after_s"] == 120.0


def test_the_first_question_can_be_edited_too(requests):
    assert one(requests, "u1").signals["edited"] is True


def test_an_unanswered_question_is_marked(requests):
    unanswered = one(requests, "u6")
    assert unanswered.signals["unanswered"] is True
    assert unanswered.answer is None


def test_time_to_the_next_question_is_measured_from_the_reply_chain(requests):
    # u1's follow-up hangs off a1, which is three nodes down the reasoning chain.
    assert one(requests, "u1").signals["next_request_after_s"] == 240.0


def test_a_repeated_question_is_marked_as_re_asked(requests):
    assert one(requests, "v6").signals.get("re_asked") is True
    assert "re_asked" not in one(requests, "v8").signals  # the last one is not a re-ask


def test_an_edit_is_not_a_re_ask():
    # Two user messages under one parent with the same words are an edit, not a
    # second question.
    identical = fx.conversation("conv-e", [
        fx.user("e1", "root", 0, "same question"),
        fx.user("e2", "root", 1, "same question"),
        fx.assistant("e3", "e2", 2, "Answer."),
    ])  # fmt: skip
    parsed = {r.message_id[-2:]: r for r in chatgpt.parse_conversations([identical])}
    assert parsed["e1"].signals["edited"] is True
    assert "re_asked" not in parsed["e1"].signals


# ------------------------------------------------------------------ attachments
def test_an_attachment_becomes_a_type_note_and_never_a_name(requests):
    assert one(requests, "u4").text == "[attached: 1 file: py]"


def test_an_inline_image_is_counted_by_type(requests):
    assert one(requests, "v1").text.endswith("[attached: 1 file: png]")
    assert "what is in this screenshot" in one(requests, "v1").text


def test_a_big_paste_is_not_called_a_file():
    # ChatGPT turns a large pasted block into an attachment; it is not an upload.
    pasted = fx.conversation("conv-p", [
        fx.user("p1", "root", 0, "look at this",
                attachments=[fx.attachment("paste.txt", "text/plain", big_paste=True)]),
        fx.assistant("p2", "p1", 1, "Looks fine."),
    ])  # fmt: skip
    (parsed,) = chatgpt.parse_conversations([pasted])
    assert parsed.text == "look at this\n\n[attached: 1 file: paste]"


def test_several_attachments_are_grouped_by_type():
    many = fx.conversation("conv-m", [
        fx.user("m1", "root", 0, "review these", attachments=[
            fx.attachment("a.py", "text/x-python"),
            fx.attachment("b.py", "text/x-python"),
            fx.attachment("c.csv", "text/csv"),
        ]),
        fx.assistant("m2", "m1", 1, "Done."),
    ])  # fmt: skip
    (parsed,) = chatgpt.parse_conversations([many])
    assert parsed.text.endswith("[attached: 3 files: csv, 2 py]")


def test_a_file_without_an_extension_falls_back_to_its_mime_type():
    unnamed = fx.conversation("conv-u", [
        fx.user("n1", "root", 0, "what is this",
                attachments=[fx.attachment("noextension", "application/pdf")]),
        fx.assistant("n2", "n1", 1, "A pdf."),
    ])  # fmt: skip
    (parsed,) = chatgpt.parse_conversations([unnamed])
    assert parsed.text.endswith("[attached: 1 file: pdf]")


# ------------------------------------------------------------------ tools
def test_a_tool_node_becomes_a_tool_call_without_its_output(requests):
    (call,) = one(requests, "v3").tool_calls
    assert call.name == "python"
    assert "PRIVATE-OUTPUT" not in (one(requests, "v3").answer or "")


# ------------------------------------------------------------------ files on disk
def test_export_files_are_found_and_loaded_in_order(tmp_path):
    fx.write_export(tmp_path / "Chatgpt", chunks=3)
    files = chatgpt.find_export_files(tmp_path / "Chatgpt")
    assert [path.name for path in files] == [
        "conversations-000.json",
        "conversations-001.json",
        "conversations-002.json",
    ]
    assert len(chatgpt.load_conversations(files)) == 3


def test_a_file_that_is_not_a_list_is_refused(tmp_path):
    path = tmp_path / "conversations-000.json"
    path.write_text('{"mapping": {}}', encoding="utf-8")
    with pytest.raises(ValueError, match="expected a list"):
        chatgpt.load_conversations([path])


def test_an_empty_conversation_yields_nothing():
    assert list(chatgpt.parse_conversations([{"conversation_id": "x", "mapping": {}}])) == []
