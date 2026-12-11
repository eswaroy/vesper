"""``telegram.send_file``: one of the owner's files to their own phone (the Telegram plan's T5).

Only to the bound owner's private chat, only while the channel is on. ``may_send`` says which files
may go by where they are; ``web.check_file`` by what is in them, before the owner is asked and
again at the send.
"""

import hashlib
from pathlib import Path
from typing import Any

from vesper.capabilities.errors import PreconditionError

HOST = "api.telegram.org"


def _session() -> Any:
    from vesper.capabilities.tools.telegram import Session

    return Session()


def _owner() -> int:
    from vesper.core import telegramchannel

    if not telegramchannel.is_on():
        raise PreconditionError(
            f"Telegram is {telegramchannel.state()}: `vesper telegram on` switches it on"
        )
    return telegramchannel.settings()["owner_id"]


def may_send(path: Path) -> Path:
    """``path`` resolved, if a file there may be sent; PreconditionError naming why not."""
    from vesper.core.paths import data_dir
    from vesper.memory.corpus import sources

    resolved = Path(path).resolve()
    if not resolved.is_file():
        raise PreconditionError(f"{Path(path).name} is not a file on this machine")
    if sources.credential_like(resolved.name):
        raise PreconditionError(f"{resolved.name} is named like a file of keys or passwords")
    data = data_dir().resolve()
    inside = resolved.relative_to(data).parts if resolved.is_relative_to(data) else ()
    # What a request made (a composite's steps have their own runs), or was sent with.
    if inside[:1] in (("runs",), ("uploads",)) or (inside[:1], inside[2:3]) == (
        ("tasks",), ("runs",)
    ):  # fmt: skip
        return resolved
    try:
        return sources.check_source(resolved, kind="file")
    except sources.SourceError as error:
        raise PreconditionError(str(error).replace(str(resolved), resolved.name)) from None


def load(path: Path) -> tuple[Path, bytes]:
    """The file and its bytes, refused before they are read when it may not go or is too large."""
    from vesper.core.filetext import MAX_BYTES, Unreadable

    found = may_send(path)
    if found.stat().st_size > MAX_BYTES:
        raise Unreadable(f"{found.name} stays here: it is over {MAX_BYTES // 1_000_000} MB")
    return found, found.read_bytes()


def send_file_egress(path: str, **_: object) -> list[tuple[str, str]]:
    """What leaves, checked now: a file that may not go is refused before the owner is asked."""
    from vesper.capabilities.tools import web

    _owner()
    found, data = load(Path(path))
    read = web.check_file(found.name, data, HOST)
    unseen = " (the pictures in it cannot be checked)" if read.pictures else ""
    return [(f"the file {found.name}, {max(1, len(data) // 1000)} KB{unseen}", "Telegram")]


def send_file(path: str, session: Any = None) -> dict[str, Any]:
    owner = _owner()
    found, data = load(Path(path))
    with session or _session() as bot:
        bot.send_document(owner, found.name, data)
    return {
        "name": found.name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
        "said": f"Sent {found.name} to your Telegram.",
    }  # fmt: skip
