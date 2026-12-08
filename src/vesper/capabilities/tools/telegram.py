"""Telegram's Bot API, for the owner's own bot (documents/telegram-channel-plan.md, T1).

Not a capability: the client ``core/telegramchannel.py`` and ``vesper telegram`` use. Every call is
one POST through ``web.request_json``: the address (with a placeholder where the token goes) and
every string in the body pass the egress gate at NORMAL, S2's canaries are watched for, and no
redirect is followed. The bot token comes from the vault and is put into the address only at the
send (``path_secret``). Telegram's own prose is never kept: it can echo what was sent.
"""

import re
from collections.abc import Callable, Sequence
from typing import Any

from vesper.capabilities.errors import CapabilityError, PreconditionError
from vesper.capabilities.tools import web

TOKEN_NAME = "telegram_bot_token"  # noqa: S105 - the secret's name in the vault, not its value
API = "https://api.telegram.org/bot{secret}"
FILES = "https://api.telegram.org/file/bot{secret}"
MAX_FILE_BYTES = 20_000_000  # Telegram hands a bot no more
_FILE_PATH = re.compile(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*(?:[.][A-Za-z0-9]+)?")
# A message, a button press, a draft's stop button, and the bot being added to or removed from a
# chat. Never an edited message (TG11).
UPDATES = ("message", "my_chat_member", "callback_query", "stopped_message_generation",
           "message_reaction")  # fmt: skip
SHORT_LABEL = 10
MAX_ANSWER_BYTES = 4 * 1024 * 1024
POLL_MARGIN_S = 15.0  # the connection outlives the long poll by this


class SlowDown(CapabilityError):
    """Telegram answered 429: ``retry_after`` seconds before the next call."""

    def __init__(self, retry_after: int) -> None:
        self.retry_after = max(1, retry_after)
        super().__init__(f"Telegram asked vesper to wait {self.retry_after} s")


def _vault() -> Any:
    from vesper.safety.secrets import SecretsVault

    return SecretsVault()


Buttons = tuple[tuple[str, str], ...]  # (what it says, what a press sends back)


def keyboard(buttons: Buttons, *, together: bool = False) -> dict[str, Any]:
    """A button a line; ``together``: up to three short ones share a line. A question's never do:
    a thumb must not take one answer for another."""
    rows: list[list[dict[str, str]]] = []
    room = 0
    for label, data in buttons:
        short = together and len(label) <= SHORT_LABEL
        if not (short and room):
            rows.append([])
            room = 3 if short else 1
        rows[-1].append({"text": label, "callback_data": data})
        room = room - 1 if short else 0
    return {"inline_keyboard": rows}


class Session:
    """The owner's bot. One per thread: a long poll holds its connection for ``wait_s``."""

    def __init__(self, vault: Any = None, *, client: Any = None, resolve: Any = None,
                 wait_s: float = 0.0) -> None:  # fmt: skip
        from vesper.safety.secrets import MissingSecretsError

        try:
            self._token = (vault or _vault()).require([TOKEN_NAME])[TOKEN_NAME]
        except MissingSecretsError:
            raise PreconditionError(
                "vesper has no Telegram bot token: make a bot with @BotFather in Telegram, then "
                f"`vesper secrets set {TOKEN_NAME}`"
            ) from None
        self._owned = client is None
        self._client = client or web.open_client(
            "application/json", timeout_s=wait_s + POLL_MARGIN_S if wait_s else None
        )
        self._resolve = resolve

    def close(self) -> None:
        if self._owned:
            self._client.close()

    def __enter__(self) -> "Session":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def call(self, method: str, body: dict[str, Any]) -> Any:
        """One method of the Bot API, its ``result``; a refusal in vesper's words."""
        return self._result(method, lambda: web.request_json(
            self._client, "POST", f"{API}/{method}", body=body, resolve=self._resolve,
            max_bytes=MAX_ANSWER_BYTES, what="Telegram Bot API", path_secret=self._token,
        ))  # fmt: skip

    def _result(self, method: str, ask: Callable[[], Any]) -> Any:
        try:
            answer = ask()
        except web.ServiceRefused as error:
            if error.status in (401, 404):  # 404 is what a token of the wrong shape gets
                raise PreconditionError(
                    f"Telegram refused the bot token: `vesper secrets set {TOKEN_NAME}`"
                ) from None
            if error.status == 409:
                raise PreconditionError(
                    "another program is reading this bot's messages (or a webhook is set): "
                    "`vesper telegram setup` removes a webhook"
                ) from None
            if error.status == 429:
                raise SlowDown(error.retry_after) from None
            raise
        if answer.get("ok") is not True or "result" not in answer:
            raise CapabilityError(f"Telegram did not do {method}")
        return answer["result"]

    def updates(self, *, offset: int | None, wait_s: int) -> list[dict[str, Any]]:
        """What came since ``offset`` (which acknowledges everything before it)."""
        body: dict[str, Any] = {"timeout": wait_s, "allowed_updates": list(UPDATES)}
        if offset is not None:
            body["offset"] = offset
        found = self.call("getUpdates", body)
        return [u for u in found if isinstance(u, dict)] if isinstance(found, list) else []

    def send(self, chat_id: int, words: str, buttons: Buttons = (),
             entities: Sequence[dict[str, Any]] = (), *,
             together: bool = False) -> int:  # fmt: skip
        """One message, no link preview, its buttons (``keyboard``); its message id. ``entities``
        say where the words are bold or code: no markup is ever sent."""
        body: dict[str, Any] = {"chat_id": chat_id, "text": words,
                                "link_preview_options": {"is_disabled": True}}  # fmt: skip
        if entities:
            body["entities"] = list(entities)
        if buttons:
            body["reply_markup"] = keyboard(buttons, together=together)
        sent = self.call("sendMessage", body)
        return int(sent["message_id"])

    def send_document(self, chat_id: int, name: str, data: bytes) -> int:
        """One file, its message id; refused when its words cannot be read or hold something
        private (``web.send_file``)."""
        sent = self._result("sendDocument", lambda: web.send_file(
            self._client, f"{API}/sendDocument", name, data, fields={"chat_id": chat_id},
            resolve=self._resolve, what="Telegram Bot API", path_secret=self._token,
        ))  # fmt: skip
        return int(sent["message_id"])

    def send_voice(self, chat_id: int, words: str, sound: bytes) -> int:
        """``words`` as the voice note made from them on the laptop, its message id."""
        sent = self._result("sendVoice", lambda: web.send_file(
            self._client, f"{API}/sendVoice", "answer.ogg", sound, fields={"chat_id": chat_id},
            resolve=self._resolve, what="Telegram Bot API", path_secret=self._token,
            part="voice", words=words,
        ))  # fmt: skip
        return int(sent["message_id"])

    def file(self, file_id: str) -> bytes:
        """The bytes of a file the owner sent, held in memory: nothing is opened."""
        found = self.call("getFile", {"file_id": file_id})
        where = found.get("file_path") if isinstance(found, dict) else None
        if not isinstance(where, str) or not _FILE_PATH.fullmatch(where):
            raise CapabilityError("Telegram did not say where the file is")
        return web.request_bytes(
            self._client, f"{FILES}/{where}", resolve=self._resolve, max_bytes=MAX_FILE_BYTES,
            path_secret=self._token,
        ).body  # fmt: skip
