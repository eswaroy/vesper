"""A model's Markdown as a chat message (the Telegram plan's T3): the visible text, and the places
that are bold or code as Telegram's entities. No markup is sent, so nothing needs escaping and the
egress gate reads exactly the words the phone shows ("4111 **1111** ..." is one number there)."""

import re
from typing import Any

_FENCE = re.compile("[ ]{0,3}```")
_TITLE = re.compile("#{1,6} +(.+)")
_BULLET = re.compile("( *)[-*+] +(?=[^ ])")
_RULE = re.compile("[|:+ -]*-[|:+ -]*")  # a table's line under its headings
_INLINE = re.compile(
    r"`(?P<code>[^`]+)`|(?<![\w*])[*]{2}(?P<bold>[^ *](?:[^*]*[^ *])?)[*]{2}(?!\w)"
    r"|\[(?P<label>[^\]]+)\][(](?P<url>https?://[^ )]+)[)]"
)
_END = re.compile("[.!?](?=[ ])|(?=\n)|[.!?](?=\n)")
MOST_ENTITIES = 100  # Telegram reads no more in one message


def _units(text: str) -> int:
    """Telegram counts in UTF-16 units: an emoji is two."""
    return len(text.encode("utf-16-le")) // 2


def render(words: str) -> tuple[str, list[dict[str, Any]]]:
    """(the visible text, its entities)."""
    lines: list[str] = []
    entities: list[dict[str, Any]] = []
    at = 0

    def add(line: str, marks: list[tuple[str, int, int]]) -> None:
        nonlocal at
        for kind, start, length in marks:
            if length:
                entities.append({"type": kind, "offset": at + start, "length": length})
        lines.append(line)
        at += _units(line) + 1

    def block(body: list[str]) -> None:
        text = "\n".join(body)
        if text:
            add(text, [("pre", 0, _units(text))])

    source = words.strip().split("\n")
    n = 0
    while n < len(source):
        line = source[n].rstrip()
        n += 1
        if _FENCE.match(line):
            start = n
            while n < len(source) and not _FENCE.match(source[n]):
                n += 1
            block(source[start:n])
            n += 1
        elif line.startswith("|"):
            start = n - 1
            while n < len(source) and source[n].startswith("|"):
                n += 1
            block([row.rstrip() for row in source[start:n] if not _RULE.fullmatch(row.strip())])
        elif title := _TITLE.fullmatch(line):
            text = _inline(title[1])[0]
            add(text, [("bold", 0, _units(text))])
        else:
            bullet = _BULLET.match(line)
            lead = f"{bullet[1]}• " if bullet else ""
            text, marks = _inline(line[bullet.end() :] if bullet else line)
            add(lead + text, [(kind, _units(lead) + s, size) for kind, s, size in marks])
    return "\n".join(lines), entities[:MOST_ENTITIES]


def _inline(line: str) -> tuple[str, list[tuple[str, int, int]]]:
    text, marks, done = "", [], 0
    for found in _INLINE.finditer(line):
        text += line[done : found.start()]
        done = found.end()
        kind = found.lastgroup
        if kind == "url":
            text += f"{found['label']} ({found['url']})"
            continue
        marks.append((kind, _units(text), _units(found[kind])))
        text += found[kind]
    return text + line[done:], marks


def split(words: str, limit: int) -> list[str]:
    """``words`` in pieces of at most ``limit`` characters, cut between paragraphs, else lines,
    else anywhere; a code block cut in two is a code block in both."""
    pieces, rest = [], words.strip()
    while len(rest) > limit:
        room = limit - 8  # a fence to close and one to open
        cut = next((i for mark in ("\n\n", "\n", " ")
                    if (i := rest.rfind(mark, room // 2, room)) > 0), room)  # fmt: skip
        piece, rest = rest[:cut], rest[cut:].lstrip("\n")
        if sum(bool(_FENCE.match(line)) for line in piece.split("\n")) % 2:
            piece, rest = piece + "\n```", "```\n" + rest
        pieces.append(piece)
    return [*pieces, rest] if rest else pieces


def whole(words: str) -> str:
    """The whole sentences and lines of an answer still being written. The rest is held back:
    half an address or a card number would pass the gate that stops the whole one."""
    ends = [found.end() for found in _END.finditer(words)]
    return words[: ends[-1]].rstrip() if ends else ""
