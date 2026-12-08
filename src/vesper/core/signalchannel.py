"""Signal, Note to Self: vesper from the owner's phone, in Signal (2026-11-22, the second of the
OpenClaw-inspired features; documents/openclaw-features.md).

The owner links vesper to their own Signal account as a linked device, like Signal Desktop
(``vesper signal link``: a code on the laptop's screen, scanned with the phone), and writes to
**Note to Self**. Only that is read: the rule (``admit``) takes a message only when it is a copy
of one the owner sent from their own number **to their own number**. A message from anyone else,
a group, or a message the owner sent to someone else is never read, never answered, and only
counted (``core/channels.refused``, content-free). Nothing is answered with a pairing code: the
link is made on the laptop.

Each note is a request on vesper core's session thread with entry point ``signal`` (surface
SIGNAL: as the paired phone, it may confirm what asks first by replying yes, never what always
asks). A question (the gate's plan, a choice of three) is sent as a note and the next note
answers it, within ``QUESTION_S``; none is a no. A reply goes out only when nothing private is in
it (``chatchannel.share``): the egress gate must rate the words NORMAL, the request must have
been NORMAL, and the answer must not come from the owner's files, past conversations, kept facts
or library;
otherwise the reply says only that the answer is on the laptop, with its trace id. Replies start
with ``PREFIX``, and a note that does is never read (vesper's own words coming back).

The client is signal-cli (``tools/signal-cli``, run by ``tools/java``; both installed by the
owner: ``vesper signal setup`` says how) in its JSON-RPC mode over stdin and stdout, in a Windows
job object, its account data in ``data/signal/cli``. Off until the owner types ``vesper signal
on``; it runs in vesper core.
"""

import contextlib
import json
import queue
import re
import subprocess  # signal-cli through the project's own Java, fixed arguments, never a shell
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from vesper.core import channels, chatchannel
from vesper.core.paths import data_dir, tools_dir

ENTRY_POINT = "signal"
PREFIX = "vesper · "
MAX_CHARS = 2000  # a note longer than this is not read
REPLY_CHARS = 1500  # a reply is cut here; the rest is on the laptop
QUESTION_S = 300.0  # a question not answered within this is a no
RATE = (20, 600.0)  # at most 20 notes read in 10 minutes
CALL_S = 30.0
RESTART_S = (30.0, 300.0)  # signal-cli ended: started again after 30 s, then up to 5 min apart
REQUEST_S = 900.0
_NUMBER = re.compile(r"^\+[1-9]\d{6,14}$")  # E.164
MAIN_CLASS = "org.asamk.signal.Main"


# ------------------------------------------------------------------ settings
def folder() -> Path:
    return data_dir() / "signal"


def cli_dir() -> Path:
    """signal-cli's own account data (its keys): vesper's private folder, never synced."""
    return folder() / "cli"


def _settings_path() -> Path:
    return folder() / "settings.json"


def settings() -> dict[str, Any]:
    try:
        data = json.loads(_settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    number = data.get("number")
    if not (isinstance(number, str) and _NUMBER.match(number)):
        data.pop("number", None)  # a file vesper did not write is not trusted
    return data


def save(**changes: Any) -> dict[str, Any]:
    data = settings() | changes
    path = _settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
    temporary.replace(path)
    return data


def checked_number(number: str) -> str:
    number = re.sub(r"[\s\-()]", "", str(number or ""))
    if not _NUMBER.match(number):
        raise ValueError("a phone number in full, with its country code: +919876543210")
    return number


def installed() -> str:
    """Empty when signal-cli and Java are where vesper runs them from; else what is missing."""
    try:
        command("--version")
    except LookupError as error:
        return str(error)
    return ""


def state() -> str:
    found = settings()
    if installed():
        return "not set up (vesper signal setup)"
    if not found.get("number"):
        return "not linked (vesper signal link)"
    return "on" if found.get("on") is True else "off"


def is_on() -> bool:
    found = settings()
    return found.get("on") is True and bool(found.get("number"))


def command(*args: str) -> list[str]:
    """signal-cli's command line through the project's Java; LookupError when either is missing."""
    from vesper.core.binaries import resolve_binary

    java = resolve_binary("java")
    lib = tools_dir() / "signal-cli" / "lib"
    if not any(lib.glob("signal-cli*.jar")):
        raise LookupError(f"signal-cli is not in {lib.parent} (vesper signal setup says how)")
    return [str(java), "-Dfile.encoding=UTF-8", "-Dstdout.encoding=UTF-8", "-classpath",
            str(lib / "*"), MAIN_CLASS, "--config", str(cli_dir()), *args]  # fmt: skip


# ------------------------------------------------------------------ who is read
def admit(envelope: Any, own: str) -> tuple[str, str]:
    """(the note's words, "") when it is the owner's own Note to Self; else ("", why), where an
    empty why means "nothing to count" (a receipt, typing, the owner's chat with someone else)."""
    if not isinstance(envelope, dict):
        return "", ""
    source = envelope.get("sourceNumber") or envelope.get("source")
    sync = envelope.get("syncMessage")
    if isinstance(sync, dict) and isinstance(sync.get("sentMessage"), dict):
        if source != own:
            return "", "stranger"  # a sync message comes from the account itself, never another
        sent = sync["sentMessage"]
        destination = sent.get("destinationNumber") or sent.get("destination")
        if destination != own:
            return "", ""  # the owner's own chat with someone else: never read, never counted
        if sent.get("groupInfo") or sent.get("groupV2"):
            return "", ""
        return _words(sent)
    data = envelope.get("dataMessage")
    if isinstance(data, dict):
        if source == own:  # vesper's own reply, delivered as a message to itself
            return "", ""
        return "", "group" if data.get("groupInfo") or data.get("groupV2") else "stranger"
    return "", ""  # receipts, typing, calls: nothing to read


def _words(sent: dict[str, Any]) -> tuple[str, str]:
    text = sent.get("message")
    text = text.strip() if isinstance(text, str) else ""
    if text.startswith(PREFIX.strip()):
        return "", ""  # vesper's own reply, seen again
    if not text:
        return "", "attachment" if sent.get("attachments") else ""
    if len(text) > MAX_CHARS:
        return "", "too_long"
    return text, ""


# ------------------------------------------------------------------ signal-cli, as JSON-RPC
class RpcError(RuntimeError):
    pass


class Rpc:
    """signal-cli's ``jsonRpc`` mode: one JSON object a line each way, in a job object."""

    def __init__(self, argv: list[str], on_notice: Callable[[str, Any], None]) -> None:
        self.argv = argv
        self.on_notice = on_notice
        self._ids = 0
        self._waiting: dict[int, tuple[threading.Event, dict[str, Any]]] = {}
        self._lock = threading.Lock()
        self.process: subprocess.Popen[bytes] | None = None
        self._job: Any = None
        # Notices are handled on a thread of their own: one that sends a reply waits for an
        # answer only the reader can read (a reply from the reader itself waited forever).
        self._notices: queue.Queue[tuple[str, Any] | None] = queue.Queue()

    def start(self) -> "Rpc":
        from vesper.core.processes import contain

        self.process = subprocess.Popen(  # noqa: S603 - the project's Java, fixed arguments
            self.argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, creationflags=0x08000000,  # CREATE_NO_WINDOW
        )  # fmt: skip
        self._job = contain(self.process.pid)
        threading.Thread(target=self._read, name="signal-cli", daemon=True).start()
        threading.Thread(target=self._dispatch, name="signal-notices", daemon=True).start()
        return self

    def _dispatch(self) -> None:
        while True:
            item = self._notices.get()
            if item is None:
                return
            with contextlib.suppress(Exception):  # one bad notice never ends the channel
                self.on_notice(*item)

    @property
    def alive(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def _read(self) -> None:
        process = self.process
        assert process is not None and process.stdout is not None  # noqa: S101 - started above
        for raw in process.stdout:
            try:
                message = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                continue
            if not isinstance(message, dict):
                continue
            if "id" in message and ("result" in message or "error" in message):
                with self._lock:
                    waiting = self._waiting.pop(message.get("id"), None)
                if waiting is not None:
                    waiting[1].update(message)
                    waiting[0].set()
                continue
            method = message.get("method")
            if isinstance(method, str):
                self._notices.put((method, message.get("params")))
        with self._lock:  # ended: nobody waits for an answer that will not come
            for event, box in self._waiting.values():
                box["error"] = {"message": "signal-cli ended"}
                event.set()
            self._waiting.clear()
        self._notices.put(None)

    def call(self, method: str, params: dict[str, Any], timeout: float = CALL_S) -> Any:
        process = self.process
        if process is None or process.stdin is None or not self.alive:
            raise RpcError("signal-cli is not running")
        with self._lock:
            self._ids += 1
            number = self._ids
            event, box = threading.Event(), {}
            self._waiting[number] = (event, box)
        line = json.dumps({"jsonrpc": "2.0", "id": number, "method": method, "params": params})
        try:
            process.stdin.write(line.encode("utf-8") + b"\n")
            process.stdin.flush()
        except OSError as error:
            raise RpcError(f"signal-cli did not take the call: {error}") from error
        if not event.wait(timeout):
            with self._lock:
                self._waiting.pop(number, None)
            raise RpcError(f"signal-cli did not answer {method} in {timeout:.0f} s")
        if "error" in box:
            error = box["error"]
            raise RpcError(str(error.get("message") if isinstance(error, dict) else error))
        return box.get("result")

    def stop(self) -> None:
        from vesper.core.processes import kill_tree, release

        process, self.process = self.process, None
        if process is not None:
            with contextlib.suppress(OSError):
                if process.stdin is not None:
                    process.stdin.close()
            try:
                process.wait(5)
            except subprocess.TimeoutExpired:
                with contextlib.suppress(Exception):
                    kill_tree(process)
        release(self._job)
        self._job = None


# ------------------------------------------------------------------ the shared adapter
private = chatchannel.share  # why a reply must stay on the laptop, "" when it may be sent


def reply_text(outcome: Any) -> str:
    return chatchannel.reply_text(outcome, REPLY_CHARS)


class Notes:
    """Note to Self as ``chatchannel`` sees it: words only, answers typed."""

    entry_point = ENTRY_POINT
    max_chars = REPLY_CHARS
    policy = chatchannel.OPEN

    def __init__(self, channel: "SignalChannel") -> None:
        self.channel = channel

    def ask(self, question: chatchannel.Question) -> str | None:
        return self.channel.ask(question.typed)


class NoteConfirm(chatchannel.Confirm):
    """The gate's question, sent as a note; the next note answers it."""

    def __init__(self, channel: "SignalChannel") -> None:
        super().__init__(Notes(channel).ask)


class NoteChooser(chatchannel.Choose):
    """Two capabilities too close to call: the top three as a note, a number sent back."""

    def __init__(self, channel: "SignalChannel") -> None:
        super().__init__(Notes(channel).ask)


# ------------------------------------------------------------------ the channel
class SignalChannel:
    """vesper core's service: notes read, run one at a time on the session thread, answered."""

    def __init__(self, runner: Any, number: str, *, argv: list[str] | None = None,
                 handle: Callable[[Any, str, "SignalChannel"], str] | None = None,
                 clock: Callable[[], float] = time.time, question_s: float = QUESTION_S,
                 restart_s: tuple[float, float] = RESTART_S,
                 always_on: bool = False) -> None:  # fmt: skip
        self.runner = runner
        self.always_on = always_on  # tests: no switch to read
        self.number = checked_number(number)
        self.argv = argv
        self.handle = handle or handle_note
        self.clock = clock
        self.question_s = question_s
        self.restart_s = restart_s
        self.rpc: Rpc | None = None
        self.notes: queue.Queue[str | None] = queue.Queue()
        self._answer: queue.Queue[str] | None = None
        self._answer_lock = threading.Lock()
        self._read_at: list[float] = []
        self._rate_said = 0.0
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self.counts = {"read": 0, "answered": 0, "withheld": 0, "restarts": 0}
        self.problem = ""
        self.notify_self = settings().get("notify_self", True) is not False

    # -------------------------------------------------- running
    def start(self) -> "SignalChannel":
        if self.switched_on():
            self._open()
        for target, name in ((self._work, "signal-notes"), (self._watch, "signal-watch")):
            thread = threading.Thread(target=target, name=name, daemon=True)
            thread.start()
            self._threads.append(thread)
        return self

    def switched_on(self) -> bool:
        """The owner's switch, read every second: off stops signal-cli at once."""
        return self.always_on or is_on()

    def _open(self) -> None:
        try:
            argv = self.argv or command("-a", self.number, "jsonRpc")
            self.rpc = Rpc(argv, self._notice).start()
        except (LookupError, OSError) as error:
            self.rpc, self.problem = None, f"signal-cli did not start: {error}"

    def _watch(self) -> None:
        """Switched off: signal-cli stopped. Switched on again: started. Ended by itself (a
        network change, an update): started again, further apart each time."""
        wait, ended_at = self.restart_s[0], None
        while not self._stop.wait(1.0):
            if not self.switched_on():
                if self.rpc is not None:
                    self.rpc.stop()
                    self.rpc = None
                self.problem, ended_at, wait = "switched off", None, self.restart_s[0]
                continue
            if self.rpc is None and ended_at is None:  # switched on, or never started: now
                self._open()
                if self.rpc is None:
                    ended_at = self.clock()
                continue
            if self.rpc is not None and self.rpc.alive:
                ended_at, wait, self.problem = None, self.restart_s[0], ""
                continue
            if ended_at is None:
                ended_at, self.problem = self.clock(), "signal-cli ended; starting it again"
            if self.clock() - ended_at >= wait:
                self._open()
                self.counts["restarts"] += 1
                ended_at, wait = None, min(wait * 2, self.restart_s[1])
                if self.rpc is None:
                    ended_at = self.clock()

    def stop(self) -> None:
        self._stop.set()
        self.notes.put(None)
        with self._answer_lock:
            if self._answer is not None:
                self._answer.put("")
        if self.rpc is not None:
            self.rpc.stop()
        channels.flush()

    def status(self) -> dict[str, Any]:
        return {"running": bool(self.rpc and self.rpc.alive), **self.counts,
                "problem": self.problem}  # fmt: skip

    # -------------------------------------------------- reading
    def _notice(self, method: str, params: Any) -> None:
        if method != "receive" or not isinstance(params, dict):
            return
        envelope = params.get("envelope", params)
        text, why = admit(envelope, self.number)
        if why:
            channels.refused("signal", why)
            if why == "too_long":
                self.send(f"That note is longer than {MAX_CHARS} characters: send it shorter.")
            return
        if not text:
            return
        with self._answer_lock:
            waiting = self._answer
        if waiting is not None:  # a question was sent: this note answers it
            waiting.put(text)
            return
        if not self._within_rate():
            channels.refused("signal", "rate")
            return
        self.counts["read"] += 1
        self.notes.put(text)

    def _within_rate(self) -> bool:
        most, window = RATE
        now = self.clock()
        self._read_at = [t for t in self._read_at if now - t < window]
        if len(self._read_at) >= most:
            if now - self._rate_said > window:
                self._rate_said = now
                self.send(f"That is {most} notes in {window / 60:.0f} minutes: the next ones are "
                          "not read until it slows down.")  # fmt: skip
            return False
        self._read_at.append(now)
        return True

    def _work(self) -> None:
        while not self._stop.is_set():
            text = self.notes.get()
            if text is None:
                return
            try:
                reply = self.runner.call(lambda session, t=text: self.handle(session, t, self),
                                         timeout=REQUEST_S)  # fmt: skip
            except Exception as error:  # noqa: BLE001 - said; the channel keeps reading
                reply = f"That did not work ({type(error).__name__})."
            if reply:
                self.send(reply)

    # -------------------------------------------------- writing
    def ask(self, question: str) -> str | None:
        """Send ``question``, then the next note (None when none comes within ``question_s``)."""
        box: queue.Queue[str] = queue.Queue()
        with self._answer_lock:
            self._answer = box
        try:
            if not self.send(question):
                return None
            try:
                answer = box.get(timeout=self.question_s)
            except queue.Empty:
                self.send("No answer, so nothing was done.")
                return None
            return answer or None
        finally:
            with self._answer_lock:
                self._answer = None

    def send(self, words: str) -> bool:
        if self.rpc is None or not self.rpc.alive:
            return False
        params: dict[str, Any] = {"noteToSelf": True, "message": PREFIX + words}
        if self.notify_self:
            params["notifySelf"] = True  # signal-cli 0.13.5+: the phone rings for it
        try:
            self.rpc.call("send", params)
        except RpcError as error:
            if self.notify_self and "notifySelf" in str(error):
                self.notify_self = False  # an older signal-cli: the note arrives, silently
                return self.send(words)
            self.problem = f"a reply was not sent: {error}"
            return False
        return True


def handle_note(session: Any, text: str, channel: SignalChannel) -> str:
    """One note, on the session thread: the request, then the reply that may be sent."""
    reply = chatchannel.handle(session, chatchannel.Inbound(text), Notes(channel))
    channel.counts["withheld" if reply.withheld else "answered"] += 1
    return reply.words


def start_service(core: Any) -> SignalChannel | None:
    """vesper core's starter: None until signal-cli is installed and linked. Once it is, the
    channel follows the owner's switch: signal-cli runs only while ``vesper signal on``."""
    number = settings().get("number")
    if installed() or not number:
        return None
    return SignalChannel(core.runner, number).start()
