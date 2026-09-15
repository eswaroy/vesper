"""A synthetic claude.ai export covering every structural case. No real data."""

import json
import random

ROOT = "00000000-0000-4000-8000-000000000000"
SECRET = "custom-token-7f3k9q2m8x"


def at(minute: int) -> str:
    return f"2026-01-01T10:{minute:02d}:00.000000Z"


def human(uuid, parent, minute, text="", attachments=(), files=()):
    return {
        "uuid": uuid, "text": text, "sender": "human", "created_at": at(minute),
        "updated_at": at(minute), "parent_message_uuid": parent,
        "content": [{"type": "text", "text": text}] if text else [],
        "attachments": list(attachments), "files": list(files),
    }  # fmt: skip


def assistant(uuid, parent, minute, *blocks):
    return {
        "uuid": uuid, "text": "", "sender": "assistant", "created_at": at(minute),
        "updated_at": at(minute), "parent_message_uuid": parent, "content": list(blocks),
        "attachments": [], "files": [],
    }  # fmt: skip


def text(value):
    return {"type": "text", "text": value}


def conversation_one():
    """Tree:
    h1 -> a1 (thinking, 2 tools, text) -> h2 -> a2a, a2b (regenerated)
    a2b -> h3 (edited, unanswered), h3b -> a3 -> h4 (files only) -> a4 -> h5 (empty),
                                                                  h6 (re-ask of h3b, unanswered)
    """
    messages = [
        human("h1", ROOT, 0, "convert report.pdf to word"),
        assistant(
            "a1",
            "h1",
            1,
            {"type": "thinking", "thinking": "PRIVATE-REASONING"},
            {
                "type": "tool_use",
                "id": "tu1",
                "name": "bash_tool",
                "input": {"cmd": "PRIVATE-INPUT"},
            },
            {
                "type": "tool_result",
                "tool_use_id": "tu1",
                "is_error": False,
                "content": "PRIVATE-OUTPUT",
            },
            {"type": "tool_use", "id": "tu2", "name": "web_search", "input": {}},
            {"type": "tool_result", "tool_use_id": "tu2", "is_error": True},
            text("Here is your file."),
        ),  # fmt: skip
        human("h2", "a1", 3, "now make it a pdf again"),
        assistant("a2a", "h2", 4, text("first attempt")),
        assistant("a2b", "h2", 6, text("second attempt")),
        human("h3", "a2b", 8, "summarise it"),
        human("h3b", "a2b", 9, "Summarise it briefly"),
        assistant("a3", "h3b", 10, text("Brief summary.")),
        human(
            "h4",
            "a3",
            11,
            attachments=[
                {
                    "file_name": "PRIVATE-NAME.TXT",
                    "file_type": "txt",
                    "extracted_content": "PRIVATE-DOC",
                }
            ],
            files=[{"file_uuid": "f1", "file_name": None}],
        ),  # fmt: skip
        assistant("a4", "h4", 12, text("Looks like notes.")),
        human("h5", "a4", 13),
        human("h6", "a4", 14, "summarise it  briefly"),
    ]
    random.Random(7).shuffle(messages)  # the parser must not rely on file order
    return {"uuid": "conv-1", "name": "PRIVATE-TITLE", "chat_messages": messages}


def conversation_two():
    return {
        "uuid": "conv-2",
        "name": "",
        "chat_messages": [
            human("c2h1", ROOT, 20, f"card 4111 1111 1111 1111 declined, token {SECRET}"),
            assistant("c2a1", "c2h1", 21, text("Card 4111 1111 1111 1111 may be blocked.")),
        ],
    }


def empty_conversation():
    return {"uuid": "conv-3", "name": "", "chat_messages": []}


def export():
    return [conversation_one(), conversation_two(), empty_conversation()]


def write_export(folder):
    target = folder / "conversations-000"
    target.mkdir(parents=True)
    (target / "conversations.json").write_text(json.dumps(export()), encoding="utf-8")
    return folder


PRIVATE_MARKERS = (
    "PRIVATE-REASONING", "PRIVATE-INPUT", "PRIVATE-OUTPUT", "PRIVATE-NAME", "PRIVATE-DOC",
    "PRIVATE-TITLE",
)  # fmt: skip
