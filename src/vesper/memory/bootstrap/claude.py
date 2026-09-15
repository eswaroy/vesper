"""Parse a claude.ai data export into ImportedRequest objects.

Export shape (verified against a real export, 2026-09): ``conversations*.json`` holds a
list of conversations, each with ``chat_messages``. Every message has
``parent_message_uuid``, so a conversation is a tree:

- a user message with several assistant children was **regenerated** (the earlier
  answers were rejected);
- several user messages with the same parent are **edits** (the earlier wording
  was replaced);
- a user message with no assistant child was **unanswered** (cancelled or failed).

Only the final reply's text blocks become the answer. ``thinking``, ``tool_use`` and
``tool_result`` blocks are excluded: they are not the answer and may hold private data.
Attachments are recorded by file type only — names and contents are never kept.

This module is pure: it reads JSON and returns objects. It never touches the database.
"""

import json
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from vesper.memory.bootstrap import ImportedRequest, ImportedToolCall
from vesper.memory.traces import normalize_request

SOURCE = "claude"
REASK_WINDOW_S = 10 * 60  # same as live `vesper ask`


def find_export_files(directory: Path) -> list[Path]:
    return sorted(directory.rglob("conversations*.json"))


def load_conversations(files: Iterable[Path]) -> list[Mapping[str, Any]]:
    conversations: list[Mapping[str, Any]] = []
    for path in files:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError(f"{path.name}: expected a list of conversations")
        conversations.extend(data)
    return conversations


def parse_conversations(conversations: Iterable[Mapping[str, Any]]) -> Iterator[ImportedRequest]:
    for conversation in conversations:
        yield from _parse_conversation(conversation)


def count_empty_user_messages(conversations: Iterable[Mapping[str, Any]]) -> int:
    return sum(
        1
        for conversation in conversations
        for message in conversation.get("chat_messages") or ()
        if message.get("sender") == "human" and not _user_text(message)
    )


# ---------------------------------------------------------------------- internals
def _parse_conversation(conversation: Mapping[str, Any]) -> Iterator[ImportedRequest]:
    messages = sorted(conversation.get("chat_messages") or (), key=lambda m: m["created_at"])
    if not messages:
        return
    children: dict[str | None, list[Mapping[str, Any]]] = defaultdict(list)
    for message in messages:
        children[message.get("parent_message_uuid")].append(message)  # already time-ordered

    user_messages = [m for m in messages if m.get("sender") == "human"]
    texts = {m["uuid"]: _user_text(m) for m in user_messages}
    # Re-asks compare the user's own words only: two different screenshots share the
    # same "[attached: 1 file: png]" note, which is not the same question.
    words = {m["uuid"]: (m.get("text") or "").strip() for m in user_messages}
    later_same_text = _re_asks(user_messages, words)

    for message in user_messages:
        text = texts[message["uuid"]]
        if not text:
            continue
        ts = _epoch(message["created_at"])
        replies = [c for c in children[message["uuid"]] if c.get("sender") == "assistant"]
        final_reply = replies[-1] if replies else None
        signals: dict[str, Any] = {}

        if not replies:
            signals["unanswered"] = True
        elif len(replies) > 1:
            signals["regenerated"] = len(replies) - 1

        siblings = [
            s for s in children[message.get("parent_message_uuid")] if s.get("sender") == "human"
        ]
        later_siblings = [s for s in siblings if s["created_at"] > message["created_at"]]
        if later_siblings:
            signals["edited"] = True
            signals["edited_after_s"] = round(_epoch(later_siblings[0]["created_at"]) - ts, 1)

        follow_ups = [
            c for reply in replies for c in children[reply["uuid"]] if c.get("sender") == "human"
        ]
        if follow_ups:
            first = min(follow_ups, key=lambda c: c["created_at"])
            signals["next_request_after_s"] = round(_epoch(first["created_at"]) - ts, 1)

        if message["uuid"] in later_same_text:
            signals["re_asked"] = True

        yield ImportedRequest(
            source=SOURCE,
            message_id=message["uuid"],
            conversation_id=conversation["uuid"],
            ts=ts,
            text=text,
            answer=_reply_text(final_reply) if final_reply else None,
            tool_calls=_tool_calls(final_reply) if final_reply else (),
            signals=signals,
        )


def _user_text(message: Mapping[str, Any]) -> str:
    words = (message.get("text") or "").strip()
    note = _attachment_note(message)
    if words and note:
        return f"{words}\n\n{note}"
    return words or note


def _attachment_note(message: Mapping[str, Any]) -> str:
    kinds: Counter[str] = Counter()
    for attachment in message.get("attachments") or ():
        kinds[_file_kind(attachment.get("file_type"), attachment.get("file_name"))] += 1
    for item in message.get("files") or ():
        kinds[_file_kind(None, item.get("file_name"))] += 1
    if not kinds:
        return ""
    total = sum(kinds.values())
    listing = ", ".join(f"{kind}" if n == 1 else f"{n} {kind}" for kind, n in sorted(kinds.items()))
    return f"[attached: {total} file{'s' if total != 1 else ''}: {listing}]"


def _file_kind(file_type: str | None, file_name: str | None) -> str:
    """Type only, e.g. "pdf" or "py". Names can be private and are never returned."""
    if file_name and "." in file_name:
        return file_name.rsplit(".", 1)[-1].lower()[:10]
    if file_type:
        return file_type.rsplit("/", 1)[-1].removeprefix("x-").lower()[:10]
    return "file"


def _reply_text(reply: Mapping[str, Any]) -> str | None:
    pieces = [
        block.get("text") or ""
        for block in reply.get("content") or ()
        if block.get("type") == "text"
    ]
    text = "".join(pieces).strip() or (reply.get("text") or "").strip()
    return text or None


def _tool_calls(reply: Mapping[str, Any]) -> tuple[ImportedToolCall, ...]:
    blocks = reply.get("content") or ()
    errors = {
        block.get("tool_use_id"): bool(block.get("is_error"))
        for block in blocks
        if block.get("type") == "tool_result"
    }
    reply_ts = _epoch(reply["created_at"])
    calls = []
    for index, block in enumerate(blocks):
        if block.get("type") != "tool_use":
            continue
        call_id = str(block.get("id") or f"{reply['uuid']}:{index}")
        started = block.get("start_timestamp")
        calls.append(
            ImportedToolCall(
                name=str(block.get("name") or "unknown"),
                is_error=errors.get(block.get("id"), False),
                ts=_epoch(started) if started else reply_ts,
                call_id=call_id,
            )
        )
    return tuple(calls)


def _re_asks(user_messages: list[Mapping[str, Any]], texts: Mapping[str, str]) -> set[str]:
    """Ids of messages whose normalized words are asked again within the re-ask window."""
    marked: set[str] = set()
    for i, message in enumerate(user_messages):
        key = normalize_request(texts[message["uuid"]])
        if not key:
            continue
        ts = _epoch(message["created_at"])
        for later in user_messages[i + 1 :]:
            gap = _epoch(later["created_at"]) - ts
            if gap > REASK_WINDOW_S:
                break
            same_parent = later.get("parent_message_uuid") == message.get("parent_message_uuid")
            if not same_parent and normalize_request(texts[later["uuid"]]) == key:
                marked.add(message["uuid"])  # an identical edit is an "edit", not a re-ask
                break
    return marked


def _epoch(timestamp: str) -> float:
    return datetime.fromisoformat(timestamp).timestamp()
