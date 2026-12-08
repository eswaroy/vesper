"""Telegram: vesper from the owner's phone, through the owner's own bot
(documents/telegram-channel-plan.md, T1, 2026-12-07).

**One owner, one private chat** (TG1). The owner is a numeric Telegram user id, bound on the
laptop by a code sent from the phone (``bind``, TG2): a name or a username is never compared, since
both can be copied. Anyone else, a group or another bot is never read and never answered, only
counted by a fixed reason (``core/channels.refused``); a group the bot is added to is left.

**At most once** (TG11). An update is acknowledged on disk before it runs, so a crash never runs it
twice; a message more than ``STALE_S`` old, or sent before the channel was switched on, is not run
and the reply says so. Edited messages are never asked for.

A forwarded message is never a request (TG12): it is kept in the inbox, and a reply to it runs the
reply's own words with it as pasted material. A file is fetched into ``memory/uploads.py`` only once
the owner sent it, never opened by the channel; its caption is the request (``core/chathanded.py``).

Each message is one request through ``core/chatchannel.handle`` at entry point ``telegram``
(surface TELEGRAM: it may confirm what asks first, never what always asks). Telegram is not
end-to-end encrypted, so ``Policy`` adds to the shared rule: mail, contacts and what is on the
screen never leave, the owner may keep more families off (``share_off``), the home folder is
written ``~``, and a request whose row cannot be read back says nothing of its answer. The words
then pass the egress gate at NORMAL once more inside ``web.request_json``.

Buttons (T2): a press carries a random token held in memory, never words; it works once, only from
the owner, only while its question is open and not from before the channel was switched on. The
words that are commands are ``core/chatcommands.py``'s.

Notices (T7) come only from the one notification policy, once the owner adds ``telegram`` to
``vesper attention channels`` (``core/chatnotices.py``). A rating, or a button under a notice, acts
at once and never answers an open question.

Long polling only (TG3): nothing on the laptop is reachable from the internet. Off until the owner
types ``vesper telegram on``; it runs in vesper core.
"""

import contextlib
import hmac
import json
import queue
import re
import secrets
import string
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from vesper.capabilities.errors import PreconditionError
from vesper.core import (
    channels,
    chatchannel,
    chatcommands,
    chathanded,
    chatnotices,
    chattext,
    voicenote,
)
from vesper.core.paths import data_dir
from vesper.core.telegramlive import Live
from vesper.safety.sensitivity import EgressBlockedError, EgressGate

ENTRY_POINT = "telegram"
HEARD_ENTRY_POINT = "telegram_voice"  # a voice note: every dispatch asks
REPLY_CHARS = 3500  # a message; Telegram takes 4,096
REPLY_PARTS = 3  # a long answer's messages; the rest is on the laptop
QUESTION_S = 300.0  # a question not answered within this is a no
STALE_S = 600.0  # a message older than this when it arrives is not run
RATE = (20, 600.0)  # at most 20 messages read in 10 minutes
POLL_S = 50
BACKOFF_S = (5.0, 300.0)  # Telegram unreachable: asked again after 5 s, then up to 5 min apart
REQUEST_S = 900.0
BIND_S = 120.0
BIND_TRIES = 5
_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L: read off a screen, typed on a phone

KEPT = "The answer stays on the laptop: it holds something private."
ASK_THERE = "That needs your yes, and what it would show is private: ask for it on the laptop."
CLOSED = "That has closed; nothing was done."
LOCKED = "Locked: I read nothing more here until you type `vesper telegram on` at the laptop."
BUTTONS_KEPT = 200  # the newest; an older button says it has closed
THUMBS = {"👍": 1, "👎": -1}  # the only reactions that rate an answer
LABEL_CHARS = 60
HELD_S = 600.0  # "it" is the file sent without words for this long, until another request
ATTACHMENT = (
    "I can take voice notes, documents, photos and data files here. Type what you want done."
)
LINK = "What should I do with this link? I have not opened it."
TOO_LARGE = "That file is over 20 MB, the most Telegram hands to a bot. Use the phone page."

# What never leaves for Telegram, however the gate rates its words (section 5, TG9): an id, or a
# family ending in a dot.
WITHHELD: dict[str, tuple[str, ...]] = {
    "it came from your mail": ("gmail.", "mail.", "reminders.from_mail", "commitments.capture",
                               "meeting.prepare"),
    "it came from your contacts": ("contacts.",),
    "it is what was on your screen": ("ui.act", "browser.read_page", "browser.summarize",
                                      "browser.recall", "browser.tabs_save"),
    "it says where your risky files are": ("repo.secrets_scan",),
}  # fmt: skip
# What leaves unless the owner types `vesper telegram share FAMILY off`.
SHAREABLE: dict[str, tuple[str, ...]] = {
    "calendar": ("gcal.", "calendar."),
    "reminders": ("reminders.", "commitments.", "tasks.", "inbox."),
    "projects": ("project.", "build."),
}


# ------------------------------------------------------------------ settings
def folder() -> Path:
    return data_dir() / "telegram"


_FILES = threading.RLock()  # one reading or writing at a time in this process


def _patiently(do: Callable[[], Any]) -> Any:
    """Windows refuses a file another process has open for a moment (the command line's reading
    beside vesper core's): tried again for a second. A lock that is not kept is no lock."""
    for _ in range(100):
        try:
            return do()
        except PermissionError:
            time.sleep(0.01)
    return do()


def _read(name: str) -> dict[str, Any]:
    path = folder() / name
    try:
        with _FILES:
            data = json.loads(_patiently(lambda: path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(name: str, data: dict[str, Any]) -> None:
    path = folder() / name
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    with _FILES:
        _patiently(lambda: temporary.write_text(json.dumps(data, sort_keys=True), encoding="utf-8"))
        _patiently(lambda: temporary.replace(path))


def settings() -> dict[str, Any]:
    """Ids and switches, never words and never the token."""
    data = _read("settings.json")
    if not _is_id(data.get("owner_id")):
        data.pop("owner_id", None)  # a file vesper did not write is not trusted
    return data


def save(**changes: Any) -> dict[str, Any]:
    with _FILES:
        data = settings() | changes
        _write("settings.json", data)
    return data


def offset() -> int | None:
    """The first update not yet acknowledged."""
    number = _read("state.json").get("offset")
    return number if _is_id(number) else None


def keep_offset(number: int) -> None:
    _write("state.json", {"offset": number})


def _is_id(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def is_on() -> bool:
    found = settings()
    return found.get("on") is True and "owner_id" in found


def writable() -> int:
    """Who vesper may write to now: the owner while the channel is on, else 0. One reading: the
    switch can change between two."""
    found = settings()
    return found.get("owner_id", 0) if found.get("on") is True else 0


def state() -> str:
    if "owner_id" not in settings():
        return "not bound (vesper telegram setup, then bind)"
    return "on" if is_on() else "off"


# ------------------------------------------------------------------ who is read
@dataclass(frozen=True, slots=True)
class Admitted:
    words: str = ""
    why: str = ""  # a channels.REASONS key; "" with no words: nothing to read, nothing to count
    message_id: int = 0
    date: float = 0.0
    chat_id: int = 0
    sender: int = 0
    press: str = ""  # a button's token
    press_id: str = ""
    stopped: int = 0  # the draft whose stop button was pressed
    file: chathanded.Handed | None = None  # sent with the words, or what they reply to
    material: str = ""  # forwarded words: the message itself, or the one this replies to
    voice: voicenote.Note | None = None
    thumb: int = 0  # a reaction to the message: 1 good, -1 bad


def admit(update: Any, owner: int | None) -> Admitted:
    """The owner's own words, typed in their private chat with the bot; else why not. With no
    owner bound everyone is a stranger."""
    found = _private_message(update)
    if found.sender and found.sender != owner:  # who, before what: a stranger is never answered
        return replace(found, words="", why="stranger")
    return found


def _private_message(update: Any) -> Admitted:
    if not isinstance(update, dict):
        return Admitted()
    member = update.get("my_chat_member")
    if isinstance(member, dict):
        chat = member.get("chat")
        return _group(chat) if isinstance(chat, dict) else Admitted()
    if isinstance(update.get("callback_query"), dict):
        return _press(update["callback_query"])
    if isinstance(update.get("message_reaction"), dict):
        return _reaction(update["message_reaction"])
    if isinstance(update.get("stopped_message_generation"), dict):
        stopped = update["stopped_message_generation"]
        chat, draft = stopped.get("chat"), stopped.get("draft_id")
        who = chat.get("id") if isinstance(chat, dict) and chat.get("type") == "private" else None
        return Admitted(sender=who, stopped=draft) if _is_id(who) and _is_id(draft) else Admitted()
    message = update.get("message")  # never `edited_message`: an edit after a yes changes nothing
    if not isinstance(message, dict):
        return Admitted()
    chat, sender = message.get("chat"), message.get("from")
    if not isinstance(chat, dict) or not isinstance(sender, dict):
        return Admitted()
    if chat.get("type") != "private":
        return _group(chat)
    who = sender.get("id")
    if sender.get("is_bot") is not False:
        return Admitted()
    if not _is_id(who) or chat.get("id") != who:
        return Admitted(why="stranger")
    text, file = _words(message), chathanded.file_in(message)
    number, date = message.get("message_id"), message.get("date")
    base = Admitted(message_id=number if _is_id(number) else 0,
                    date=float(date) if _is_id(date) else 0.0, chat_id=who, sender=who)  # fmt: skip
    if _forwarded(message):  # someone else's words and file, whatever the caption says
        return replace(base, why="forwarded", material=text, file=file)
    voice = voicenote.note_in(message)
    if not text and file is None and voice is None:
        return replace(base, why="attachment")
    about = message.get("reply_to_message")
    if isinstance(about, dict) and (text or voice):
        file = file or chathanded.file_in(about)
        base = replace(base, material=_words(about) if _forwarded(about) else "")
    if voice is not None:  # what was said is the request, never a caption beside it
        return replace(base, file=file, voice=voice)
    return replace(base, words=text, file=file)


def _words(message: dict[str, Any]) -> str:
    text = message.get("text") or message.get("caption")
    return text.strip() if isinstance(text, str) else ""


def _forwarded(message: dict[str, Any]) -> bool:
    return any(k in message for k in ("forward_origin", "forward_from", "forward_date", "via_bot"))


def _press(query: dict[str, Any]) -> Admitted:
    sender, message = query.get("from"), query.get("message")
    chat = message.get("chat") if isinstance(message, dict) else None
    if not isinstance(sender, dict) or not isinstance(chat, dict):
        return Admitted()
    who, number = sender.get("id"), message.get("message_id")
    if not _is_id(who) or chat.get("type") != "private" or chat.get("id") != who:
        return Admitted(why="stranger")
    return Admitted(
        message_id=number if _is_id(number) else 0, chat_id=who, sender=who,
        press=str(query.get("data") or "-"), press_id=str(query.get("id") or ""),
    )  # fmt: skip


def _reaction(update: dict[str, Any]) -> Admitted:
    chat, user, new = update.get("chat"), update.get("user"), update.get("new_reaction")
    if not isinstance(chat, dict) or not isinstance(user, dict) or not isinstance(new, list):
        return Admitted()
    who, number, date = user.get("id"), update.get("message_id"), update.get("date")
    if not _is_id(who) or chat.get("id") != who or chat.get("type") != "private":
        return Admitted()
    given = [THUMBS[r["emoji"]] for r in new if isinstance(r, dict) and r.get("emoji") in THUMBS]
    return Admitted(sender=who, thumb=given[0] if len(given) == 1 and _is_id(number) else 0,
                    message_id=number if _is_id(number) else 0,
                    date=float(date) if _is_id(date) else 0.0)  # fmt: skip


def _group(chat: dict[str, Any]) -> Admitted:
    if chat.get("type") == "private":
        return Admitted()  # the owner blocked or started the bot: nothing to read
    number = chat.get("id")
    return Admitted(why="group", chat_id=number if isinstance(number, int) else 0)


# ------------------------------------------------------------------ what may leave
def matches(capability: str, rule: str) -> bool:
    return capability.startswith(rule) if rule.endswith(".") else capability == rule


class Policy(chatchannel.SharePolicy):
    """Section 5 of the plan: Telegram's servers see what is sent."""

    def __init__(self) -> None:
        super().__init__(needs_row=True, sends_files=True)

    def withheld(self, row: dict[str, Any], detail: dict[str, Any]) -> str:
        if str(row.get("outcome") or "") == "declined":
            return ""  # nothing ran: the reply is vesper's own sentence
        if "screen" in detail:
            return "it is what was on your screen"
        ran = {str(row.get("executed") or "").split("@")[0], *_strings(detail.get("plan"))}
        return next((why for capability in sorted(ran) if (why := self.family(capability))), "")

    def family(self, capability: str) -> str:
        """Why ``capability``'s words are never sent to Telegram, or ""."""
        for why, rules in WITHHELD.items():
            if any(matches(capability, rule) for rule in rules):
                return why
        for name in settings().get("share_off") or ():
            if any(matches(capability, rule) for rule in SHAREABLE.get(name, ())):
                return f"you keep {name} off Telegram"
        return ""

    def tidy(self, words: str) -> str:
        from vesper.memory import uploads

        # a file sent here is known by its name, not by the folder it is kept in
        kept = re.escape(str(uploads.default_dir())).replace(r"\\", r"[\\/]")
        words = re.sub(rf"{kept}[\\/][0-9a-f]{{16}}[\\/]", "", words, flags=re.IGNORECASE)
        home = re.escape(str(Path.home())).replace(r"\\", r"[\\/]")
        return re.sub(rf"{home}(?![\w-])", "~", words, flags=re.IGNORECASE)


def _strings(value: Any) -> set[str]:
    """Every string in a plan's trace detail: its steps' capability ids are among them."""
    if isinstance(value, str):
        return {value}
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list | tuple):
        return set().union(*(_strings(item) for item in value))
    return set()


# ------------------------------------------------------------------ binding
def new_code() -> str:
    return "".join(secrets.choice(_ALPHABET) for _ in range(8))


def bind(api: Any, show: Callable[[str], None], *, clock: Callable[[], float] = time.time,
         code: str | None = None) -> bool:  # fmt: skip
    """Show a code on the laptop; whoever sends it to the bot from a private chat is the owner.
    Two minutes, one use, five tries; a wrong one is never answered. Leaves the channel off."""
    code = code or new_code()
    started, tries = clock(), 0
    show(code)
    position = offset()
    while clock() - started < BIND_S:
        for update in api.updates(offset=position, wait_s=5):
            position = int(update["update_id"]) + 1
            keep_offset(position)
            found = _private_message(update)
            if found.why or not found.words or found.date < int(started):
                continue
            said = re.sub(r"[\s-]", "", found.words).upper()
            if hmac.compare_digest(said.encode(), code.encode()):
                save(owner_id=found.sender, on=False)
                api.send(found.chat_id, "Bound to you. Nothing runs until you type "
                         "`vesper telegram on` at the laptop.")  # fmt: skip
                return True
            tries += 1
            if tries >= BIND_TRIES:
                return False
    return False


# ------------------------------------------------------------------ the channel
@dataclass(slots=True)
class _Open:
    """The question now waiting: only a message sent after it may answer it."""

    question: chatchannel.Question
    asked_at: float
    box: "queue.Queue[str]"
    message_id: int = 0  # 0 until Telegram has taken it


@dataclass(frozen=True, slots=True)
class _Act:
    """What a command or a button does: a name and what it is about ("undo", a trace id)."""

    name: str
    value: str = ""
    batch: str = ""  # the kept files its words name


@dataclass(frozen=True, slots=True)
class _Ask:
    """A request about something handed over: forwarded words, or files (memory/uploads.py)."""

    words: str
    material: str = ""
    file: chathanded.Handed | None = None  # still with Telegram
    batch: str = ""
    names: tuple[str, ...] = ()
    kind: str = ""
    voice: voicenote.Note | None = None  # its words are still to be heard
    heard: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class _Button:
    act: _Act
    made: float
    question: _Open | None  # the question it answers; None under a result


def _bot(wait_s: float) -> Any:
    from vesper.capabilities.tools.telegram import Session

    return Session(wait_s=wait_s)


class TelegramChannel:
    """vesper core's service: messages read, run one at a time on the session thread, answered."""

    entry_point = ENTRY_POINT
    heard_entry_point: str | None = HEARD_ENTRY_POINT
    max_chars = REPLY_CHARS * REPLY_PARTS

    def __init__(self, runner: Any, *, api: Callable[[float], Any] = _bot,
                 handle: Callable[[Any, chatchannel.Inbound, "TelegramChannel"],
                                  chatchannel.Reply] = chatchannel.handle,
                 clock: Callable[[], float] = time.time, question_s: float = QUESTION_S,
                 tick_s: float = 1.0, ears: Callable[[], Any] | None = None,
                 voice: Callable[[], Any] | None = None) -> None:  # fmt: skip
        self._open_voice = voice
        self._open_ears, self._ears = ears, None  # the speech model, loaded by the first note
        self.runner, self.api, self.handle, self.clock = runner, api, handle, clock
        self.question_s, self.tick_s = question_s, tick_s
        self.policy = Policy()
        self.requests: queue.Queue[str | _Ask | _Act | None] = queue.Queue()
        self._held: tuple[str, tuple[str, ...], float] | None = None  # batch, names, when
        self._buttons: OrderedDict[str, _Button] = OrderedDict()
        self._tokens = threading.Lock()
        self._answers: OrderedDict[int, str] = OrderedDict()  # message id: the request it answers
        self._running: threading.Event | None = None  # set to stop the request now running
        self._live: Live | None = None  # what the phone shows of it
        self._open: _Open | None = None
        self._lock = threading.Lock()
        self._read_at: list[float] = []
        self._rate_said = 0.0
        self._stop = threading.Event()
        self._sender: Any = None  # the sends' own connection: a long poll holds the other
        self._reader: Any = None
        self.counts = {"read": 0, "answered": 0, "withheld": 0}
        self.problem = ""

    # -------------------------------------------------- running
    def start(self) -> "TelegramChannel":
        for target, name in ((self._poll, "telegram-poll"), (self._work, "telegram-work")):
            threading.Thread(target=target, name=name, daemon=True).start()
        return self

    def stop(self) -> None:
        self._stop.set()
        self.requests.put(None)
        with self._lock:
            if self._open is not None:
                self._open.box.put("")
        self._close()
        channels.flush()

    def status(self) -> dict[str, Any]:
        return {"running": is_on() and not self.problem, **self.counts, "problem": self.problem}

    def _close(self) -> None:
        for session in (self._reader, self._sender):
            if session is not None:
                with contextlib.suppress(Exception):
                    session.close()
        self._reader = self._sender = None

    def _poll(self) -> None:
        wait = BACKOFF_S[0]
        while not self._stop.wait(0):
            if not is_on():
                if self._reader is not None:
                    self._close()  # the token is let go of with the switch
                self.problem, wait = "", BACKOFF_S[0]
                self._stop.wait(self.tick_s)
                continue
            try:
                if self._reader is None:
                    self._reader = self.api(POLL_S)
                updates = self._reader.updates(offset=offset(), wait_s=POLL_S)
                for update in updates:
                    if self._stop.is_set() or not is_on():
                        break  # switched off while it was arriving: never run
                    keep_offset(int(update["update_id"]) + 1)  # before it runs: at most once
                    self._take(update)
                self.problem, wait = "", BACKOFF_S[0]
            except Exception as error:  # noqa: BLE001 - said in status; asked again, further apart
                told = getattr(error, "retry_after", 0)
                self.problem = str(error) or type(error).__name__
                self._stop.wait(max(told, wait))
                wait = min(wait * 2, BACKOFF_S[1])

    # -------------------------------------------------- reading
    def _take(self, update: dict[str, Any]) -> None:
        found = settings()
        message = admit(update, found.get("owner_id"))
        if message.why:
            channels.refused("telegram", message.why)
            if message.why == "group" and message.chat_id:
                with contextlib.suppress(Exception):  # already gone, or never a member
                    self._api().call("leaveChat", {"chat_id": message.chat_id})
            elif message.why == "attachment":
                self.send(ATTACHMENT)
            elif message.why == "forwarded":
                self._take_forward(message, self.clock(), int(found.get("since") or 0))
            return
        now, since = self.clock(), int(found.get("since") or 0)
        if message.press:
            self._pressed(message, now, since)
            return
        if message.stopped:
            self._stop_this(message.stopped)
            return
        if message.thumb:
            if trace_id := self._answers.get(message.message_id):
                self._rate(message.thumb, trace_id, "reaction")
            return
        if not message.words and message.file is None and message.voice is None:
            return
        command = chatcommands.parse(message.words)
        if command == "lock" and message.date >= since:  # also when it comes late
            self._lock_channel()
            return
        if now - message.date > STALE_S or message.date < since:
            channels.refused("telegram", "stale")
            self.send("That came too late, or while I was switched off, so it was not run. "
                      "Send it again if you still want it.")  # fmt: skip
            return
        with self._lock:
            waiting = self._open
        if message.voice is not None:
            self._take_note(message, waiting, now)
            return
        if waiting is not None and message.message_id > waiting.message_id:
            answer = None
            if now - waiting.asked_at <= self.question_s:
                answer = chatchannel.answered(waiting.question, message.words)
            self._answer(waiting, answer or "no")  # something else was asked: it is a no
            if answer:
                return
        if message.words.lower() in ("/start", "start"):
            command = "help"
        if self._at_once(command):
            return
        if not self._within_rate(now):
            channels.refused("telegram", "rate")
        else:
            self.counts["read"] += 1
            say = chatcommands.NEW if command == "new" else message.words
            if command and command != "new":
                self.requests.put(_Act(command))
            elif message.file or message.material:
                self.requests.put(_Ask(say, message.material, message.file))
            elif links := chathanded.link_choices(say):
                self.send(LINK, [(c.label, _Act("say", c.answer)) for c in links])
            else:
                self.requests.put(say)

    def _at_once(self, command: str | None) -> bool:
        """The commands that need no request and no session."""
        if command == "help":
            self.send(chatcommands.HELP)
        elif command == "status":
            self.send(self._status_words())
        elif command == "stop":
            self._stop_running()
        else:
            return False
        return True

    def _take_note(self, message: Admitted, waiting: _Open | None, now: float) -> None:
        """A voice note waits its turn; the question now open stays open, and is not answered."""
        if message.voice.seconds > voicenote.MAX_S:
            self.send(voicenote.TOO_LONG)
        elif waiting is not None and now - waiting.asked_at <= self.question_s:
            self.send(voicenote.ANSWER_FIRST)
        elif not self._within_rate(now):
            channels.refused("telegram", "rate")
        else:
            self.counts["read"] += 1
            self.requests.put(_Ask("", message.material, message.file, voice=message.voice))

    def _hear(self, asked: _Ask) -> _Ask | _Act | chatchannel.Reply:
        """On the work thread: a voice note as the request, command or file question it says,
        after the owner is told what was heard."""
        from vesper.core.conversation import acknowledgement
        from vesper.core.speech import SpeechModelError, open_transcriber

        try:
            if self._ears is None:
                self._ears = (self._open_ears or open_transcriber)()
            words, detail = voicenote.hear(self._api().file(asked.voice.file_id), self._ears)
        except SpeechModelError:
            return chatchannel.Reply(voicenote.NO_MODEL)
        except voicenote.NotHeard as error:
            return chatchannel.Reply(str(error))
        if not self.send(f'Heard: "{self.policy.tidy(words)}"'):
            self.send(voicenote.NOT_ECHOED)
        command = chatcommands.parse(words)
        if command == "lock":
            self._lock_channel()
        if command == "lock" or self._at_once(command) or acknowledgement(words):
            return chatchannel.Reply("")
        if command and command != "new":
            return _Act(command)
        said = chatcommands.NEW if command == "new" else words
        return replace(asked, words=said, voice=None, heard=detail)

    def _take_forward(self, message: Admitted, now: float, since: int) -> None:
        """Kept, never run. A file in it is kept as a file without words."""
        if now - message.date > STALE_S or message.date < since or not self._within_rate(now):
            return
        if message.file is not None:
            self.requests.put(_Ask("", file=message.file))
        elif message.material:
            self.requests.put(_Act("keep", f"{message.message_id}:{message.material}"))
        else:
            self.send(ATTACHMENT)

    def _pressed(self, message: Admitted, now: float, since: int) -> None:
        """One press of a button: once, while what it belongs to is open."""
        with self._lock:  # a question being sent is open before its buttons can be pressed
            waiting = self._open
        with self._tokens:
            button = self._buttons.pop(message.press, None)
        about = button.question if button else None
        if button is None or button.made < since or (
            about is not None
            and (about is not waiting or now - about.asked_at > self.question_s)
        ):  # fmt: skip
            self._toast(message, CLOSED)
            return
        if button.act.name == "rate":
            verdict, _, trace_id = button.act.value.partition(":")
            self._rate(1 if verdict == "good" else -1, trace_id, "button")
            self._toast(message, f"Noted: {verdict}.")
            return
        if button.act.name == "notice":
            self._notice_pressed(message, button.act.value)
            return
        self._toast(message, "")
        if about is None:
            if waiting is not None:
                self._answer(waiting, "no")
            if button.act.name == "stop":
                self._stop_this(int(button.act.value))
            else:
                self.requests.put(button.act)
        elif button.act.name == "plan":
            plan = self.policy.tidy(about.question.more)
            if len(plan) > REPLY_CHARS:
                plan = plan[:REPLY_CHARS] + " ... (the rest is on the laptop)"
            if not self.send(plan):
                self.send(KEPT)
        else:
            self._answer(about, button.act.value)

    def _rate(self, verdict: int, trace_id: str, via: str) -> None:
        """Kept on the request's own row, once the session thread is free."""
        from vesper.core import feedback

        self.runner.submit_call(lambda s: feedback.rate(s.writer, trace_id, verdict, via))

    def _notice_pressed(self, message: Admitted, value: str) -> None:
        from vesper.capabilities.tools.telegram import keyboard
        from vesper.memory.traces import TraceRecord

        try:
            said, back = chatnotices.press(value)
        except Exception as error:  # noqa: BLE001 - said under the button
            said, back = f"That did not work ({type(error).__name__}).", ""
        self._toast(message, said)
        what, number, _ = value.split(":")
        if number != "0":  # a reminder's buttons: only what is left to press stays
            left = self._tokens_for([("Open it again", _Act("notice", back))] if back else (), None)
            where = {"chat_id": settings().get("owner_id"), "message_id": message.message_id}
            self._quietly("editMessageReplyMarkup", where | (
                {"reply_markup": keyboard(left)} if left else {}))  # fmt: skip
        row = TraceRecord(
            entry_point="schedule", raw_text="a button under a notice", route="tool", tier="tool",
            executed="maintenance.notice_button", outcome="executed",
            decision_detail={"notice_button": {"act": what}},
        )  # fmt: skip
        self.runner.submit_call(lambda s: s.writer.submit(row))

    def notice(self, items: list[dict[str, Any]]) -> bool:
        """The attention hub's ``telegram`` channel: one message, whether Telegram took it. Words
        the gate or a canary stops are said as the generic notice."""
        from vesper.safety.redaction import Redactor
        from vesper.safety.sensitivity import Sensitivity

        said, generic = chatnotices.words(items, self.policy)
        try:
            EgressGate(Redactor()).check(said, destination="api.telegram.org",
                                         ceiling=Sensitivity.NORMAL)  # fmt: skip
        except EgressBlockedError:  # a canary's alarm is raised where it is seen
            said = generic
        offers = [
            (label, _Act(act, value)) for label, act, value in chatnotices.buttons(items, said)
        ]
        return bool(self.send(said, offers))

    def _answer(self, question: _Open, answer: str) -> None:
        """Close ``question`` with ``answer``; its buttons go."""
        question.box.put(answer)
        self._close_buttons(question)

    def _close_buttons(self, question: _Open) -> None:
        with self._tokens:
            for token in [t for t, b in self._buttons.items() if b.question is question]:
                del self._buttons[token]
        if question.message_id:
            where = {"chat_id": settings().get("owner_id"), "message_id": question.message_id}
            self._quietly("editMessageReplyMarkup", where)

    def _toast(self, message: Admitted, words: str) -> None:
        """Telegram shows a press as waiting until it is answered. A number goes as a number: as
        text, a long one can read as a card's."""
        number = message.press_id
        self._quietly("answerCallbackQuery", {
            "callback_query_id": int(number) if re.fullmatch("[1-9][0-9]*", number) else number,
            **({"text": words} if words else {}),
        })  # fmt: skip

    def _quietly(self, method: str, body: dict[str, Any]) -> None:
        if is_on():
            with contextlib.suppress(Exception):  # only how it looks on the phone
                self._api().call(method, body)

    # -------------------------------------------------- commands answered at once
    def _status_words(self) -> str:
        waiting = self.requests.qsize()
        running = "A request is running" if self._running else "Nothing is running"
        return f"{running}{f', {waiting} waiting' if waiting else ''}. vesper core is running."

    def _drop_waiting(self) -> int:
        dropped = 0
        with contextlib.suppress(queue.Empty):
            while True:
                if self.requests.get_nowait() is None:
                    self.requests.put(None)  # the channel is stopping: the worker's to see
                    break
                dropped += 1
        return dropped

    def _stop_this(self, draft: int) -> None:
        """Stop the request whose draft or steps the owner was looking at, never a later one."""
        live = self._live
        if live is not None and live.draft_id == draft:
            live.stop.set()

    def _stop_running(self) -> None:
        running, dropped = self._running, self._drop_waiting()
        if running is not None:
            running.set()
        words = "Stopping after the step it is on." if running else "Nothing is running."
        self.send(words + (f" {dropped} waiting dropped." if dropped else ""))

    def _lock_channel(self) -> None:
        self._drop_waiting()
        with self._lock:
            waiting = self._open
        if waiting is not None:
            waiting.box.put("no")
        if self._running is not None:
            self._running.set()
        try:
            self.send(LOCKED)
        finally:
            save(on=False)

    def _within_rate(self, now: float) -> bool:
        most, window = RATE
        self._read_at = [t for t in self._read_at if now - t < window]
        if len(self._read_at) < most:
            self._read_at.append(now)
            return True
        if now - self._rate_said > window:
            self._rate_said = now
            self.send(f"That is {most} messages in {window / 60:.0f} minutes: the next ones are "
                      "not read until it slows down.")  # fmt: skip
        return False

    def _work(self) -> None:
        while not self._stop.is_set():
            asked = self.requests.get()
            if asked is None:
                return
            self._running = stop = threading.Event()
            self._live = live = self._signs(stop)
            try:
                if isinstance(asked, _Ask) and asked.voice is not None:
                    asked = self._hear(asked)
                if not isinstance(asked, chatchannel.Reply):
                    asked = self._with_files(asked)
                reply = asked if isinstance(asked, chatchannel.Reply) else self.runner.call(
                    lambda s, a=asked, w=live: self._do(s, a, w), timeout=REQUEST_S
                )  # fmt: skip
            except Exception as error:  # noqa: BLE001 - said; the channel keeps reading
                reply = chatchannel.Reply(f"That did not work ({type(error).__name__}).")
            finally:
                self._running = self._live = None
                live.end()
            if not reply.words:
                continue
            kept = bool(reply.withheld)
            if isinstance(asked, _Ask) and not asked.words:  # a file's buttons are requests
                offers = [(c.label, _Act("say", c.answer, asked.batch)) for c in reply.offers]
            else:
                offers = [(c.label, _Act(*c.answer.split(":", 1))) for c in reply.offers]
            if not self._reply(reply, offers):
                kept = True
                self.send(KEPT)
            else:
                if reply.files:
                    self._send_files(reply)
                if isinstance(asked, _Ask) and asked.heard is not None and not kept:
                    self._say(reply.words)
            self.counts["withheld" if kept else "answered"] += 1

    def _with_files(self, asked: str | _Ask | _Act) -> str | _Ask | _Act | chatchannel.Reply:
        """On the work thread, before the request: the file it came with is fetched and kept; "it"
        just after a file without words is that file. A refusal is the reply."""
        from vesper.capabilities.tools.telegram import MAX_FILE_BYTES
        from vesper.memory import uploads

        held, self._held = self._held, None  # until the next request, whatever that is
        if held is not None and self.clock() - held[2] > HELD_S:
            held = None
        alone = _Ask(asked) if isinstance(asked, str) else asked
        if (held and isinstance(alone, _Ask) and alone.words and not alone.file
                and not alone.material and chathanded.points_at(alone.words, held[1])):  # fmt: skip
            return replace(alone, batch=held[0], names=held[1])
        if not isinstance(asked, _Ask) or asked.file is None:
            return asked
        if asked.file.size > MAX_FILE_BYTES:
            return chatchannel.Reply(TOO_LARGE)
        held = None if asked.words else held  # files sent one after another are kept together
        try:
            raw = self._api().file(asked.file.file_id)
            kept = uploads.add(held[0] if held else uploads.new_batch(), asked.file.name, raw)
        except uploads.UploadRefused as error:
            return chatchannel.Reply(f"Not kept: {error}.")
        names = (*(held[1] if held else ()), kept.name)
        if not asked.words:
            self._held = (kept.batch, names, self.clock())
        return replace(asked, file=None, batch=kept.batch, names=names, kind=kept.kind)

    def _handed(self, session: Any, asked: _Ask, live: Live) -> chatchannel.Reply:
        """A request about a file or a forwarded message."""
        from vesper.core.attachwords import name_files
        from vesper.memory import uploads

        if not asked.words:
            return chathanded.keep_file(session, asked.batch, asked.names[-1], asked.kind)
        reply = self.handle(session, chatchannel.Inbound(
            name_files(asked.words, asked.names), live.stop.is_set, live, asked.material,
            uploads.batch_dir(asked.batch) if asked.batch else None, asked.heard,
        ), self)  # fmt: skip
        if asked.batch:  # how forget and purge find the files
            uploads.link(asked.batch, reply.trace_id)
        return reply

    def _do(self, session: Any, asked: str | _Ask | _Act, live: Live) -> chatchannel.Reply:
        """On the session thread: a request, or what a command or a button does."""
        if isinstance(asked, _Act) and asked.name == "say":
            asked = _Ask(asked.value, batch=asked.batch) if asked.batch else asked.value
        if isinstance(asked, _Ask):
            return self._handed(session, asked, live)
        if isinstance(asked, str):
            return self.handle(session, chatchannel.Inbound(asked, live.stop.is_set, live), self)
        if asked.name == "send":  # by its name, read in its own folder: a path is never words
            made = Path(asked.value)
            words = f'send me "{made.name}"'
            return self.handle(session, chatchannel.Inbound(words, live.stop.is_set, live,
                                                            cwd=made.parent), self)  # fmt: skip
        if asked.name == "keep":
            number, _, text = asked.value.partition(":")
            return chathanded.keep_forward(session, text, int(number))
        if asked.name == "undo" and asked.value:
            return chatcommands.undo(session, asked.value, self.ask, self.policy)
        if asked.name in ("why", "receipt"):
            return getattr(chatcommands, asked.name)(session, asked.value, self.policy)
        alone = {"undo": chatcommands.undo_list, "briefing": chatcommands.briefing,
                 "mode": chatcommands.mode}  # fmt: skip
        return alone[asked.name](session, self.policy)

    def _signs(self, stop: threading.Event) -> Live:
        """The phone's typing, drafts and steps for the request about to run."""
        buttons: tuple[tuple[str, str], ...] = ()

        def call(method: str, body: dict[str, Any]) -> Any:
            owner = writable()
            return self._api().call(method, {"chat_id": owner, **body}) if owner else None

        def draft(number: int, words: str) -> None:
            text, entities = chattext.render(self.policy.tidy(words))
            call("sendMessageDraft", {"draft_id": number, "text": text, "entities": entities,
                                      "can_stop": True})  # fmt: skip

        def steps(message: int, words: str, last: bool) -> int:
            from vesper.capabilities.tools.telegram import keyboard

            nonlocal buttons
            if not message:
                act = _Act("stop", str(live.draft_id))
                buttons = self._tokens_for([("Stop after this step", act)], None)
                return self._send(words, buttons)
            markup = {} if last else {"reply_markup": keyboard(buttons)}
            call("editMessageText", {"message_id": message, "text": words, **markup})
            return message

        live = Live(stop, draft=draft, steps=steps, limit=REPLY_CHARS, every_s=self.tick_s,
                    typing=lambda: call("sendChatAction", {"action": "typing"}))  # fmt: skip
        return live.start()

    # -------------------------------------------------- writing
    def _reply(self, reply: chatchannel.Reply, offers: list[tuple[str, _Act]]) -> bool:
        """The answer, in up to three messages; its buttons are under the last."""
        parts = chattext.split(reply.words, REPLY_CHARS)
        if len(parts) > REPLY_PARTS:
            parts = parts[:REPLY_PARTS]
            parts[-1] += f" ... (the rest: vesper trace {reply.trace_id[:8]})"
        for n, part in enumerate(parts, 1):
            number = self.send(part, offers if n == len(parts) else ())
            if not number:
                return False
            if reply.trace_id and not reply.withheld:  # a thumb on it rates the request
                self._answers[number] = reply.trace_id
        while len(self._answers) > BUTTONS_KEPT:
            self._answers.popitem(last=False)
        return True

    def _say(self, words: str) -> None:
        """T8: a voice note's answer said back too, when the owner switched it on (TG18)."""
        from vesper.core import voices

        owner = writable()
        if not owner or settings().get("voice_replies") is not True:
            return
        try:
            engine = self._open_voice() if self._open_voice else voices.engine(voices.chosen())
            made = voicenote.speak(words, engine)
            if made is not None:
                self._api().send_voice(owner, *made)
        except Exception as error:  # noqa: BLE001 - the text was sent; a canary's alarm is raised
            self.problem = f"an answer was not said: {type(error).__name__}"

    def _send_files(self, reply: chatchannel.Reply) -> None:
        """What the request made, after its answer: one row each. A file that may not go stays,
        and the reason is said (the kind of thing in it, never the thing)."""
        from vesper.capabilities.tools import sendfile
        from vesper.core.enums import Outcome, ResolutionPath
        from vesper.memory.traces import TraceRecord

        for made in reply.files:
            owner = writable()
            if not owner:
                return
            size, why, outcome = 0, "", Outcome.EXECUTED
            started = time.perf_counter()
            try:
                path, data = sendfile.load(made)
                size = len(data)
                self._api().send_document(owner, path.name, data)
            except PreconditionError as error:  # what is in it, its kind or its size
                why, outcome = str(error).rpartition(": ")[2], Outcome.BLOCKED
            except EgressBlockedError:  # a canary: its alarm is raised where it was seen
                why, outcome = "it holds something private", Outcome.BLOCKED
            except Exception as error:  # noqa: BLE001 - the answer was sent; the file is there
                why, outcome = f"Telegram did not take it ({type(error).__name__})", Outcome.FAILED
            if why:
                self.send(f"{made.name} stays on the laptop: {why}.")
            row = TraceRecord(
                entry_point=ENTRY_POINT, parent_id=reply.trace_id, propensity=1.0,
                resolution_path=ResolutionPath.NONE, executed="telegram.file", outcome=outcome,
                decision_detail={"file": {"type": made.suffix.lower(), "size": size}},
                latency_ms_total=round((time.perf_counter() - started) * 1000),
            )  # fmt: skip
            self.runner.call(lambda s, r=row: s.writer.submit(r), timeout=REQUEST_S)

    def ask(self, question: chatchannel.Question) -> str | None:
        """Send ``question`` with a button for each answer. The next message answers it too, or is
        a no and a new request."""
        private = any(self.policy.family(capability) for capability in question.capabilities)
        buttons = [(c.label, _Act("answer", c.answer)) for c in question.choices]
        if question.more:
            buttons.append(("Show the whole plan", _Act("plan")))
        asked = _Open(question, self.clock(), queue.Queue())
        # Held while it is sent: the phone shows the question, and may answer it, before
        # Telegram's response to the sending reaches the laptop.
        with self._lock:
            if not private:
                asked.message_id = self.send(self.policy.tidy(question.words), buttons, asked)
            self._open = asked if asked.message_id else None
        if not asked.message_id:
            self.send(ASK_THERE)
            return None
        live = self._live
        if live is not None:
            live.paused = True
        try:
            return asked.box.get(timeout=self.question_s) or None
        except queue.Empty:
            self._close_buttons(asked)
            self.send("No answer: nothing was done.")
            return None
        finally:
            if live is not None:
                live.paused = False
            with self._lock:
                self._open = None

    def _api(self) -> Any:
        with self._tokens:
            if self._sender is None:
                self._sender = self.api(0.0)
            return self._sender

    def _tokens_for(self, buttons: Iterable[tuple[str, _Act]],
                    question: _Open | None) -> tuple[tuple[str, str], ...]:  # fmt: skip
        """Each button's label and a fresh token for it: letters only, so never an identifier."""
        made = []
        with self._tokens:
            for label, act in buttons:
                token = "".join(secrets.choice(string.ascii_lowercase) for _ in range(20))
                self._buttons[token] = _Button(act, self.clock(), question)
                made.append((label if len(label) <= LABEL_CHARS else label[:57] + "...", token))
            while len(self._buttons) > BUTTONS_KEPT:
                self._buttons.popitem(last=False)
        return tuple(made)

    def send(self, words: str, buttons: Iterable[tuple[str, _Act]] = (),
             question: _Open | None = None) -> int:  # fmt: skip
        """One message to the owner, its id; 0 when it was not sent (switched off, refused by the
        gate at the web boundary, or Telegram could not be reached)."""
        return self._send(words, self._tokens_for(buttons, question), together=question is None)

    def _send(self, words: str, pressable: tuple[tuple[str, str], ...], *,
              together: bool = False) -> int:  # fmt: skip
        owner = writable()
        if not owner:
            return 0
        text, entities = chattext.render(words)
        for attempt in (1, 2):
            try:
                return int(self._api().send(owner, text, pressable, entities, together=together))
            except Exception as error:  # noqa: BLE001 - a canary's alarm is raised where it is seen
                told = getattr(error, "retry_after", 0)
                if attempt == 1 and 0 < told <= 30 and not self._stop.wait(told):
                    continue
                self.problem = f"a message was not sent: {type(error).__name__}"
                return 0
        return 0


def start_service(core: Any) -> TelegramChannel:
    """vesper core's starter: the channel follows the owner's switch, read every second; until
    it is bound and on, nothing is asked of Telegram and the token is never read."""
    channel = TelegramChannel(core.runner).start()
    if getattr(core, "hub", None) is not None:  # said there only while the owner chose it (T7)
        core.hub.add_channels(telegram=channel.notice)
    return channel
