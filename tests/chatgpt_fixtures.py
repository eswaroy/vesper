"""A synthetic ChatGPT export covering every structural case. No real data."""

import json

SECRET = "custom-token-7f3k9q2m8x"
# Text that must never reach a parsed request: reasoning nodes are not the answer.
PRIVATE_MARKERS = ("PRIVATE-REASONING", "PRIVATE-RECAP")


def at(minute: int) -> float:
    return 1_767_225_600.0 + minute * 60  # 2026-01-01T00:00:00Z plus minutes


def node(node_id, parent, message):
    return {"id": node_id, "parent": parent, "message": message}


def message(node_id, role, minute, content, metadata=None, name=None):
    return {
        "id": node_id,
        "author": {"role": role, "name": name},
        "create_time": at(minute),
        "content": content,
        "metadata": metadata or {},
    }


def text(*parts):
    return {"content_type": "text", "parts": list(parts)}


def multimodal(*parts):
    return {"content_type": "multimodal_text", "parts": list(parts)}


def image_pointer(mime="image/png"):
    return {"content_type": "image_asset_pointer", "asset_pointer": "file-service://x",
            "mime_type": mime, "width": 10, "height": 10, "size_bytes": 1}  # fmt: skip


def attachment(name, mime, *, big_paste=False):
    return {"id": "file-x", "name": name, "mime_type": mime, "size": 10,
            "is_big_paste": big_paste}  # fmt: skip


def user(node_id, parent, minute, *parts, attachments=(), multimodal_parts=False):
    content = multimodal(*parts) if multimodal_parts else text(*parts)
    meta = {"attachments": list(attachments)} if attachments else None
    return node(node_id, parent, message(node_id, "user", minute, content, meta))


def assistant(node_id, parent, minute, *parts):
    return node(node_id, parent, message(node_id, "assistant", minute, text(*parts)))


def thoughts(node_id, parent, minute, body):
    content = {"content_type": "thoughts", "thoughts": [{"summary": body, "content": body}],
               "source_analysis_msg_id": parent}  # fmt: skip
    return node(node_id, parent, message(node_id, "assistant", minute, content))


def recap(node_id, parent, minute, body):
    content = {"content_type": "reasoning_recap", "content": body}
    return node(node_id, parent, message(node_id, "assistant", minute, content))


def tool(node_id, parent, minute, name):
    return node(node_id, parent, message(node_id, "tool", minute, text("PRIVATE-OUTPUT"),
                                         name=name))  # fmt: skip


def conversation(conversation_id, nodes, title="chat"):
    mapping = {"root": {"id": "root", "parent": None, "message": None}}
    for item in nodes:
        mapping[item["id"]] = item
    return {
        "conversation_id": conversation_id,
        "id": conversation_id,
        "title": title,
        "create_time": at(0),
        "update_time": at(99),
        "mapping": mapping,
        "current_node": nodes[-1]["id"] if nodes else "root",
    }


def conversation_one():
    """Every structural case in one tree.

    root -> u1 -> thoughts -> recap -> a1 -> u2 -> a2a, a2b   (regenerated)
                                                a2b -> u3 (edited), u3b -> a3
    root -> u1b                                  (an edit of the first question)
    a3 -> u4 (attachment only) -> a4 -> u5 (empty) , u6 (unanswered)
    """
    return conversation("conv-1", [
        user("u1", "root", 0, "convert report.pdf to word"),
        thoughts("th1", "u1", 1, "PRIVATE-REASONING"),
        recap("rc1", "th1", 1, "PRIVATE-RECAP"),
        assistant("a1", "rc1", 2, "Here is the converted file."),
        user("u1b", "root", 3, "convert report.pdf to word please"),  # edit of u1
        user("u2", "a1", 4, "now make it a pdf again"),
        assistant("a2a", "u2", 5, "First attempt."),
        assistant("a2b", "u2", 6, "Second attempt."),
        user("u3", "a2b", 7, "and rotate page two"),
        user("u3b", "a2b", 9, "and rotate page three"),  # edit of u3
        assistant("a3", "u3b", 10, "Rotated."),
        user("u4", "a3", 11, attachments=[attachment("model.py", "text/x-python")]),
        assistant("a4", "u4", 12, "That script looks fine."),
        user("u5", "a4", 13, "   "),  # empty: no words, no attachment
        user("u6", "a4", 14, "and one more thing"),  # unanswered
    ])  # fmt: skip


def conversation_two():
    """A tool call, an image, a multi-part answer, and a re-ask of an earlier question."""
    return conversation("conv-2", [
        user("v1", "root", 20, "what is in this screenshot", image_pointer(),
             multimodal_parts=True),
        assistant("v2", "v1", 21, "A chart."),
        user("v3", "v2", 22, f"my key is {SECRET}"),
        tool("v4", "v3", 23, "python"),
        assistant("v5", "v4", 24, "Part one.", "Part two."),
        user("v6", "v5", 25, "what is in this screenshot"),  # re-ask of v1's words? no: v1 had none
        assistant("v7", "v6", 26, "Still a chart."),
        user("v8", "v7", 27, "what is in this screenshot"),  # re-ask of v6
        assistant("v9", "v8", 28, "Yes, a chart."),
    ])  # fmt: skip


def conversation_branched(conversation_id="conv-3"):
    """A branched chat: ChatGPT copies node ids into the new conversation."""
    return conversation(conversation_id, [
        user("u1", "root", 40, "a different question entirely"),
        assistant("a1", "u1", 41, "A different answer."),
    ])  # fmt: skip


def export():
    return [conversation_one(), conversation_two(), conversation_branched()]


def write_export(directory, conversations=None, chunks=1):
    """Write conversations-000.json ... as the real export does."""
    data = export() if conversations is None else conversations
    directory.mkdir(parents=True, exist_ok=True)
    size = max(1, -(-len(data) // chunks))
    for index in range(chunks):
        part = data[index * size : (index + 1) * size]
        path = directory / f"conversations-{index:03d}.json"
        path.write_text(json.dumps(part), encoding="utf-8")
    return directory
