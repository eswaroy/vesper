"""What is handed to a chat channel besides words (the Telegram plan's T4): a file, a photo, a link
on its own, a forwarded message. Nothing here fetches, opens or runs anything.

A file is kept as the page keeps one (``memory/uploads.py``: types vesper reads, their bytes
checked, never a program or an archive) and named in the owner's words by the page's own rule
(``core/attachwords.py``). Its name is someone else's words as often as not, so ``plain_name`` makes
it one token: no name can read as a second instruction.

Every button stands for words a slice measures: a link's are the browser extension's
(``golden/phase-1.yaml``), a file's are ``golden/attachments.yaml``'s.
"""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from vesper.core import attachwords
from vesper.core.chatchannel import Choice, Reply

NAME_CHARS = 60
KEPT_FORWARD = "Kept in your inbox. Reply to it with what to do."
_LINK = re.compile(r"https://[^\s<>\"']{4,2000}", re.IGNORECASE)
_ARXIV = re.compile(r"/(?:abs|pdf|html)/(\d{4}\.\d{4,5})(?:v\d+)?(?:\.pdf)?/?")
_REPO = re.compile(r"/([\w-][\w.-]{0,99})/([\w-][\w.-]{0,99})/?")
_NOT_OWNERS = frozenset({
    "settings", "orgs", "marketplace", "explore", "topics", "trending", "features", "login",
    "notifications", "pulls", "issues", "sponsors", "collections", "search", "apps", "about",
})  # fmt: skip


@dataclass(frozen=True, slots=True)
class Handed:
    """A file Telegram holds: nothing of it is on the laptop until it is fetched."""

    file_id: str
    name: str
    size: int = 0


def file_in(message: Any) -> Handed | None:
    """The document or photo of a Bot API message; None for anything else (a sticker, a video)."""
    if not isinstance(message, dict):
        return None
    photos = message.get("photo")
    if isinstance(photos, list) and photos:
        found, name = photos[-1], "photo.jpg"  # the largest is last
    else:
        found, name = message.get("document"), ""
    if not isinstance(found, dict) or not isinstance(found.get("file_id"), str):
        return None
    size = found.get("file_size")
    return Handed(found["file_id"], plain_name(name or str(found.get("file_name") or "")),
                  size if isinstance(size, int) else 0)  # fmt: skip


def plain_name(name: str) -> str:
    """``name`` as one token of letters, digits, "_" and "-", with its type."""
    path = Path(name.replace("\\", "/")).name
    stem, dot, suffix = path.rpartition(".")
    if not dot:
        stem, suffix = path, ""
    stem = re.sub(r"[^\w-]+", "_", stem).strip("_")[:NAME_CHARS] or "file"
    suffix = re.sub(r"[^A-Za-z0-9]", "", suffix)[:10]
    return f"{stem}.{suffix}" if suffix else stem


def points_at(words: str, names: tuple[str, ...]) -> bool:
    """Whether ``words`` are about the files just handed over: "it", "this pdf", "these", a name."""
    changed = attachwords.name_files(words, names)
    return any(name.lower() in words.lower() for name in names) or (
        changed != words.strip() and not changed.startswith(words.strip())
    )


def file_choices(name: str, kind: str) -> tuple[Choice, ...]:
    """What can be done with a file that came without words."""
    suffix = Path(name).suffix.lower()
    offers = []
    if suffix in (".pdf", ".docx", ".md", ".txt"):
        offers.append(Choice("Summarise", f"summarize {name}"))
    if suffix == ".pdf":
        offers += [Choice("Convert to Word", f"convert {name} to word"),
                   Choice("Extract the text", f"extract the text from {name}")]  # fmt: skip
    elif suffix in (".docx", ".pptx", ".xlsx"):
        offers.append(Choice("Convert to PDF", f"convert {name} to pdf"))
    if suffix == ".xlsx":
        offers.append(Choice("Show the first rows", f"read the first rows of {name}"))
    elif kind == "data":
        offers.append(Choice("What is in it", f"what columns does {name} have"))
    elif kind == "image":
        offers.append(Choice("What does it show", f"what does {name} show"))
    return tuple(offers)


def link_choices(words: str) -> tuple[Choice, ...]:
    """What can be done with a message that is one https address; () for any other message."""
    if not _LINK.fullmatch(words):
        return ()
    try:
        parts = urlsplit(words)
        host = (parts.hostname or "").lower()
    except ValueError:
        return ()
    if "." not in host or parts.username or parts.password:
        return ()
    paper, repo = _ARXIV.fullmatch(parts.path), _REPO.fullmatch(parts.path)
    if host in ("arxiv.org", "www.arxiv.org") and paper:
        return (Choice("Study notes", f"make study notes from arXiv {paper[1]}"),
                Choice("Save the paper",
                       f"download arXiv {paper[1]} and save it to my downloads"))  # fmt: skip
    if host == "github.com" and repo and repo[1].lower() not in _NOT_OWNERS:
        name = f"{repo[1]}/{repo[2].removesuffix('.git')}"
        return (Choice("About it", f"tell me about the github repository {name}"),
                Choice("Is CI passing", f"is ci passing on {name}"),
                Choice("Release notes", f"release notes for {name}"))  # fmt: skip
    return (Choice("Read the page", f"get the text of {words}"),
            Choice("Watch it for changes", f"watch {words} for changes"),
            Choice("Remind me to read it", f"add a task: read {words}"))  # fmt: skip


# ------------------------------------------------------------------ kept, with its own row
def _kept_row(kind: str) -> Any:
    """One content-free row for what was handed in: how forget reaches it (as the phone's)."""
    from vesper.core.enums import Outcome, ResolutionPath
    from vesper.memory.traces import TraceRecord

    return TraceRecord(
        entry_point="telegram", raw_text="kept something sent on Telegram",
        resolution_path=ResolutionPath.NONE, propensity=1.0, executed="inbox.capture",
        outcome=Outcome.EXECUTED,
        decision_detail={"route_reason": "the owner's Telegram", "inbox": {"kind": kind}},
    )  # fmt: skip


def keep_forward(session: Any, text: str, message_id: int) -> Reply:
    """A forwarded message goes to the inbox as someone else's words: nothing runs (TG12)."""
    from vesper.core.capture import _masked
    from vesper.memory import inbox

    words, sensitivity = _masked(text)
    row = _kept_row("text")
    try:
        with inbox.InboxStore(key=inbox.store_key()) as store:
            _, made = store.add(f"telegram-{message_id}", "text", "", shared=words,
                                device="telegram", sensitivity=sensitivity,
                                trace_id=row.id)  # fmt: skip
    except inbox.InboxFull as error:
        return Reply(f"Not kept: {error}.")
    if made:
        session.writer.submit(row)
    return Reply(KEPT_FORWARD)


def keep_file(session: Any, batch: str, name: str, kind: str) -> Reply:
    """A file that came without words: what can be done with it, as buttons."""
    from vesper.memory import uploads

    row = _kept_row("file")
    session.writer.submit(row)
    uploads.link(batch, row.id)
    return Reply(f"I have {name}. Say what to do with it.", offers=file_choices(name, kind))
