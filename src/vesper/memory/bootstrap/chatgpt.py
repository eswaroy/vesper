"""Parse a ChatGPT data export into ImportedRequest objects.

Export shape (verified against a real export, 2026-09): ``conversations-*.json`` holds
a list of conversations, each with a ``mapping`` of node id to ``{id, message, parent}``.
Only ``parent`` is present, so the tree is rebuilt from it. The same three signals the
Claude parser reads are here too:

- several assistant replies to one question mean it was **regenerated**;
- several user messages sharing a parent are **edits**;
- a question whose subtree holds no answer was **unanswered**.

**Node ids repeat across conversations** when a chat is branched, so the request id
carries the conversation id too.

**The reply is a chain, not a block list.** This is the one structural difference from
the Claude export and it is easy to get wrong: reasoning lives in separate
``thoughts`` and ``reasoning_recap`` *nodes* between the question and its answer, so
the answer is often a grandchild rather than a child. Treating direct children as
replies marks 329 answered questions in this export as unanswered.

Reasoning nodes never become the answer. They are not what was said, and a model's
scratchpad is exactly the place stray private detail turns up. Attachments are
recorded by file type only — names and contents are never kept.

This module is pure: it reads JSON and returns objects. It never touches the database.
"""

import json
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path
from typing import Any

from vesper.memory.bootstrap import ImportedRequest, ImportedToolCall
from vesper.memory.traces import normalize_request

SOURCE = "chatgpt"
REASK_WINDOW_S = 10 * 60  # same as live `vesper ask`

# What counts as the assistant actually answering. Everything else an assistant node
# can hold — "thoughts", "reasoning_recap" — is reasoning, not the reply.
ANSWER_CONTENT_TYPES = frozenset({"text", "multimodal_text"})

# Roles that continue a reply. A tool node may open one or sit in the middle of it.
REPLY_ROLES = frozenset({"assistant", "tool"})

_Node = Mapping[str, Any]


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
        for node in (conversation.get("mapping") or {}).values()
        if _role(node) == "user" and not _user_text(node["message"])
    )


# ---------------------------------------------------------------------- internals
def _parse_conversation(conversation: Mapping[str, Any]) -> Iterator[ImportedRequest]:
    mapping: Mapping[str, _Node] = conversation.get("mapping") or {}
    if not mapping:
        return
    conversation_id = str(conversation.get("conversation_id") or conversation.get("id") or "")

    children: dict[str | None, list[str]] = defaultdict(list)
    for node_id, node in mapping.items():
        children[node.get("parent")].append(node_id)
    for siblings in children.values():
        siblings.sort(key=lambda node_id: (_ts(mapping[node_id]), node_id))

    user_ids = [node_id for node_id in mapping if _role(mapping[node_id]) == "user"]
    user_ids.sort(key=lambda node_id: (_ts(mapping[node_id]), node_id))
    # Re-asks compare the user's own words only: two different screenshots share the
    # same "[attached: 1 file: png]" note, which is not the same question.
    words = {node_id: _words(mapping[node_id]["message"]) for node_id in user_ids}
    re_asked = _re_asks(user_ids, mapping, words)

    for node_id in user_ids:
        node = mapping[node_id]
        text = _user_text(node["message"])
        if not text:
            continue
        ts = _ts(node)
        # A reply may open with a tool node, not an assistant one; starting only from
        # assistant children would report such a question as unanswered.
        attempts = [
            _follow_reply(child, mapping, children)
            for child in children[node_id]
            if _role(mapping[child]) in REPLY_ROLES
        ]
        answered = [attempt for attempt in attempts if attempt.text]
        final = answered[-1] if answered else None
        signals: dict[str, Any] = {}

        if not answered:
            signals["unanswered"] = True
        elif len(answered) > 1:
            signals["regenerated"] = len(answered) - 1

        later_siblings = [
            sibling
            for sibling in children[node.get("parent")]
            if _role(mapping[sibling]) == "user" and _ts(mapping[sibling]) > ts
        ]
        if later_siblings:
            signals["edited"] = True
            signals["edited_after_s"] = round(_ts(mapping[later_siblings[0]]) - ts, 1)

        follow_ups = [
            child
            for attempt in attempts
            for visited in attempt.nodes
            for child in children[visited]
            if _role(mapping[child]) == "user"
        ]
        if follow_ups:
            first = min(_ts(mapping[child]) for child in follow_ups)
            signals["next_request_after_s"] = round(first - ts, 1)

        if node_id in re_asked:
            signals["re_asked"] = True

        yield ImportedRequest(
            source=SOURCE,
            # Node ids are unique inside a conversation but not across them: branching a
            # chat copies its nodes into the new one. Measured on a real export, 5 ids
            # appear in two conversations, and a bare node id would collapse two
            # different questions into one trace.
            message_id=f"{conversation_id}/{node_id}",
            conversation_id=conversation_id,
            ts=ts,
            text=text,
            answer=final.text if final else None,
            tool_calls=final.tool_calls if final else (),
            signals=signals,
        )


class _Reply:
    """One assistant attempt: its answer text, the nodes it spanned, its tool calls."""

    __slots__ = ("nodes", "text", "tool_calls")

    def __init__(
        self, text: str | None, nodes: tuple[str, ...], tool_calls: tuple[ImportedToolCall, ...]
    ) -> None:
        self.text = text
        self.nodes = nodes
        self.tool_calls = tool_calls


def _follow_reply(
    start: str, mapping: Mapping[str, _Node], children: Mapping[str | None, list[str]]
) -> _Reply:
    """Walk one assistant chain down through its reasoning nodes to the answer.

    A regeneration deeper in the chain takes the most recent branch, matching the
    "last reply wins" rule used for the top-level attempts.
    """
    pieces: list[str] = []
    visited: list[str] = []
    calls: list[ImportedToolCall] = []
    current: str | None = start

    while current is not None and _role(mapping[current]) in REPLY_ROLES:
        node = mapping[current]
        message = node["message"]
        visited.append(current)
        if _role(node) == "tool":
            calls.append(
                ImportedToolCall(
                    name=str((message.get("author") or {}).get("name") or "unknown"),
                    is_error=False,
                    ts=_ts(node),
                    call_id=current,
                )
            )
        elif _content_type(message) in ANSWER_CONTENT_TYPES and (piece := _text_parts(message)):
            pieces.append(piece)

        onward = [child for child in children[current] if _role(mapping[child]) in REPLY_ROLES]
        current = onward[-1] if onward else None

    return _Reply("\n\n".join(pieces).strip() or None, tuple(visited), tuple(calls))


def _role(node: _Node) -> str | None:
    message = node.get("message")
    if not message:
        return None
    return ((message.get("author") or {}).get("role")) or None


def _content_type(message: Mapping[str, Any]) -> str | None:
    return (message.get("content") or {}).get("content_type")


def _ts(node: _Node) -> float:
    """Epoch seconds. An empty root node has no time; it sorts first."""
    message = node.get("message") or {}
    return float(message.get("create_time") or 0.0)


def _text_parts(message: Mapping[str, Any]) -> str:
    """The string parts of a message. Image pointers are dicts and are not text."""
    parts = (message.get("content") or {}).get("parts") or ()
    return "\n".join(part for part in parts if isinstance(part, str) and part.strip()).strip()


def _words(message: Mapping[str, Any]) -> str:
    return _text_parts(message)


def _user_text(message: Mapping[str, Any]) -> str:
    words = _text_parts(message)
    note = _attachment_note(message)
    if words and note:
        return f"{words}\n\n{note}"
    return words or note


def _attachment_note(message: Mapping[str, Any]) -> str:
    """Mirror the Claude parser's note exactly, so analysis reads one format."""
    kinds: Counter[str] = Counter()
    for attachment in (message.get("metadata") or {}).get("attachments") or ():
        if attachment.get("is_big_paste"):
            kinds["paste"] += 1  # pasted text ChatGPT turned into a file, not an upload
            continue
        kinds[_file_kind(attachment.get("mime_type"), attachment.get("name"))] += 1
    for part in (message.get("content") or {}).get("parts") or ():
        if isinstance(part, dict) and part.get("content_type", "").endswith("asset_pointer"):
            kinds[_file_kind(part.get("mime_type"), None)] += 1
    if not kinds:
        return ""
    total = sum(kinds.values())
    listing = ", ".join(f"{kind}" if n == 1 else f"{n} {kind}" for kind, n in sorted(kinds.items()))
    return f"[attached: {total} file{'s' if total != 1 else ''}: {listing}]"


def _file_kind(mime_type: str | None, file_name: str | None) -> str:
    """Type only, e.g. "pdf" or "py". Names can be private and are never returned."""
    if file_name and "." in file_name:
        return file_name.rsplit(".", 1)[-1].lower()[:10]
    if mime_type:
        subtype = mime_type.rsplit("/", 1)[-1].removeprefix("x-")
        return subtype.lower()[:10]
    return "image" if file_name is None else "file"


def _re_asks(
    user_ids: list[str], mapping: Mapping[str, _Node], words: Mapping[str, str]
) -> set[str]:
    """Ids of messages whose normalized words are asked again within the re-ask window."""
    marked: set[str] = set()
    for index, node_id in enumerate(user_ids):
        key = normalize_request(words[node_id])
        if not key:
            continue
        ts = _ts(mapping[node_id])
        for later in user_ids[index + 1 :]:
            if _ts(mapping[later]) - ts > REASK_WINDOW_S:
                break
            same_parent = mapping[later].get("parent") == mapping[node_id].get("parent")
            if not same_parent and normalize_request(words[later]) == key:
                marked.add(node_id)  # an identical edit is an "edit", not a re-ask
                break
    return marked
