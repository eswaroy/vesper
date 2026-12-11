"""``vesper ui``'s HTTP server: the local page and its calls (2026-10-04).

**Off the always-run path** (invariant 5). This is a front end, like the terminal: its work
happens before stage 1 (receiving the words) and after stage 16 (showing what came back). The
request in between is ``run_request``'s, on the session thread, with every stage budget exactly
as before. The server's own cost is measured instead (handover, section 4).

Standard library only (``http.server``), as the trigger webhook is: no framework and no new
dependency (documents/ui-frontend-decision.md, decision 1). **Bound to 127.0.0.1**, with no host
setting; every call passes ``access.refusal`` first. **Nothing is logged**: the words of a
request go only to the trace store, through ``run_request``.

Routes::

    GET  /                  the page (and GET /static/<name>: its script and style, read once)
    POST /api/launch        {code}: a one-time launch code for the run's token
    GET  /api/events        the stream: one JSON object per line, a ping every PING_S seconds
    GET  /api/state         what the page shows before anything is asked
    POST /api/request       {text, dry_run, fresh, offline, out, model}: queued on the session
                            thread; ``model`` is the picker's id (absent or "automatic": vesper
                            chooses, as always)
    POST /api/answer        {id, value}: the answer to a question the page was asked
    GET  /api/model-choices the picker's list (core/model_registry.selectable), read when opened

The owner's paired phone, through their own ``tailscale serve`` (``api/remote.py``; off until the
owner runs ``vesper remote on``; the socket stays on 127.0.0.1)::

    POST /api/remote/pair   {code}: the phone trades the code the laptop shows for its token
    POST /api/remote/code   the laptop's page (``:phone``): a pairing code for one phone
    GET  /api/remote/status the laptop's page: on or off, the tailnet name, phones paired
    POST /api/remote/forget the laptop's page: unpair every phone
    POST /api/remote/revoke {id}: the laptop's page: one phone, at once
    GET  /api/remote/devices the laptop's page: the phones paired

What the phone does beyond the page (W13, ``api/phone.py``)::

    POST /api/attach?batch=&name=  a file's bytes for the next request (memory/uploads.py): kept
                            under a batch, named back; POST /api/attach/remove {batch, name}
    POST /api/inbox/add     {client_id, kind, words, shared, wait_for, captured_at}: kept, once
    POST /api/inbox/file    a shared file, sealed       POST /api/inbox/voice  a voice note, heard
    GET  /api/inbox         what was handed in
    GET  /api/tasks         all of it at once, as the phone opens
    POST /api/inbox/run     {id, words}: the owner's press: a new request through the gate, once
    POST /api/inbox/preview {id}: a dry run             POST /api/inbox/dismiss {id, again}
    GET  /api/away?since=   what ended since then
    POST /api/remote/passkey/begin, /finish  {purpose}: enroll, unlock, or answer one question
    GET  /api/remote/level  where this phone stands
    GET  /api/remote/push/key  POST /api/remote/push/subscribe, /unsubscribe: being told
    GET  /api/agent-runs    GET /api/agent-run?id=N: a coding agent's work, to read on the phone

The prompt's colon commands (``api/views.py``, each the terminal's own code)::

    GET  /api/why?trace=ID  :why          GET  /api/briefing   :briefing
    GET  /api/receipt?trace=ID  :receipt (vesper trace ID --receipt: the way back, read from
                            the undo journal)
    GET  /api/evidence?trace=ID&n=N  one passage an answer cited, read again (or said changed)
    GET  /api/history?before=&q=  the owner's past requests, a page at a time, read-only
    GET  /api/memory        facts kept and lines waiting   POST /api/memory/review
                            {number, decision: accept|edit|reject, text}: the laptop's only
    GET  /api/library       the sources enrolled, their state, what it could not answer
    GET  /api/today         Today's memory lines, runs, builds, calendar, commitments, briefing
    GET  /api/rail          the short notes beside the rail's destinations
    GET  /api/projects, /api/learning, /api/research, /api/builds, /api/automation,
         /api/accounts  each space's own store, read-only
    GET  /api/conversations  the newest conversations   GET /api/conversation?trace=ID  one
    POST /api/conversation/continue {trace}: its turns become the context of what is asked next
    GET  /api/draft         POST /api/draft {words, batch, names}: the box's unsent draft, in
                            this process's memory only (a reload finds it; a restart does not)
    GET  /api/models        :models       GET  /api/gaps       :gaps (only when opened)
    GET  /api/undo          :undo list    POST /api/undo       {number | trace}: asked first
    POST /api/rate          {trace, verdict}: :good / :bad, for that request
    POST /api/ask           {text}: :ask        POST /api/compare {text}: :compare, picked blind
    GET  /api/jobs          the queue     POST /api/jobs/cancel {job}
    POST /api/request/stop {rid}: stop a running request's plan before its next step (W04)
    GET  /api/triggers      read-only     POST /api/triggers/pause {paused}: the kill switch
    GET  /api/proofs        read-only: vesper ledger verify and vesper canaries (S1, S2)
    GET  /api/nightshift    read-only: vesper nightshift (S10)
    GET  /api/autonomy      read-only: vesper autonomy; promoting is typed only (S4)
    GET  /api/exposure      read-only: the latest vesper exposure report; scanning is typed (S6)
    GET  /api/truth         read-only: earlier answers whose cited passages changed (S8)
    GET  /api/guard         read-only: guarded MCP servers' policies and calls (S5)
    GET  /api/anticipation  read-only: reads run ahead, hits and waste (S11)
    GET  /api/browser       read-only: the extension's browsers, shield, memory, watches, tab sets
    GET  /api/voices        the voices on this laptop, which is chosen (core/voiceshelf.py)
    GET  /api/orders        read-only: the standing orders and whether vesper core runs them
    GET  /api/modes         read-only: work and personal, what each holds back, the bindings
    GET  /api/places        read-only, the laptop's: places, phones that may say them, events
    GET  /api/signal        read-only: Signal's Note to Self, set up, linked, on; what it read
    GET  /api/telegram      read-only: the owner's Telegram bot, bound, on; what it read
    GET  /api/channels      read-only: every way in, who it lets in, who was turned away
    POST /api/voices/sample {voice, text?}: a WAV of it, made here, in memory; nothing kept
    POST /api/voices/use    {voice}: speak in it from now on (saved; it outlasts a restart)
    GET  /api/report?name=  vesper cost, usage or metrics, as typed with no options
    GET  /api/reminders?all=1  vesper reminders [--all]
    POST /api/reminders/status {number, status}: done, cancelled or open again (reversible)
    GET  /api/google        vesper google status (names only, never a value) and vesper drafts
    GET  /api/github        the GitHub tab: the owner's account in one read (?fresh=1 reads again)
    GET  /api/github/actions  the tab's Actions: recent runs, the newest failure, workflows
    GET  /api/github/commits  the activity calendar's hover: the owner's commits per day
    GET  /api/drafts?number=N  vesper drafts show N (signing in is a command to copy, never a call)

The menu and Settings (``api/menu.py``, 2026-10-19; read-only, off the session thread)::

    GET  /api/menu          one line of live state per view, read as the menu opens
    GET  /api/settings      what is typed at a terminal, each with the command that changes it

Voice through the page (``api/voice.py``; the audio stays on this machine and is never kept)::

    POST /api/voice/start   the microphone button: a conversation, awake at once
    POST /api/voice/wake    {on}: the "Listen for hey vesper" switch (decision 11)
    POST /api/voice/audio   raw 16 kHz 16-bit samples from the page, in memory only
    POST /api/voice/stop    the button again (or "go to sleep", or two quiet minutes)
    POST /api/voice/speak   {on}: say replies aloud through Windows' own local voice
    POST /api/voice/control {action, every}: pause, resume or cancel voice tasks
    POST /api/voice/model   {model}: the picker's choice, for what is said into the page

The corner orb (``api/presence.py``, 2026-11-22; a page's own id and a time, in memory only)::

    POST /api/presence      {page, here}: this laptop's page came to the front, or left it; the
                            phone's is answered and never counted

Push-to-talk from the paired phone (``api/talk.py``, 2026-10-19, decision 13; off until the owner
types ``vesper remote voice on``; the phone's own calls, the laptop refused all but control)::

    POST /api/talk/start    {model}: a press begins (one microphone at a time)
    POST /api/talk/audio    raw 16 kHz 16-bit samples from the phone, in memory only
    POST /api/talk/stop     {cancel}: the press ends and is heard, or dropped
    POST /api/talk/control  {action, every}: pause, resume or cancel the phone's spoken tasks
"""

import contextlib
import json
import queue
import threading
import time
import uuid
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from vesper.api import remote
from vesper.api.access import HOST, TOKEN_HEADER, Keys, refusal
from vesper.api.events import EventHub, Numbered
from vesper.api.phone import MAX_FILE, MAX_VOICE, Phone
from vesper.api.presence import Presence
from vesper.api.present import present
from vesper.api.runner import PageChooser, PageConfirm
from vesper.api.talk import PhoneTalk
from vesper.api.voice import MAX_CHUNK as VOICE_CHUNK
from vesper.core import channels
from vesper.memory.uploads import MAX_BYTES as MAX_UPLOAD

STATIC = Path(__file__).with_name("static")
MAX_BODY = 262_144  # a JSON call; a long pasted traceback fits, a file does not
DRAIN_LIMIT = (
    1_048_576  # a refused post's body is read (then dropped) up to this, so it closes cleanly
)
MAX_DRAFT_CHARS = 100_000  # the box's unsent words, kept in memory for a reload
MAX_TEXT = 100_000  # characters in one request; more is refused, never cut
PING_S = 15.0
# Every response: the page runs only its own script, is never framed, sends no referrer, and
# may use the microphone (voice through the page) and nothing else of the machine's.
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "connect-src 'self'; font-src 'self'; media-src 'self'; worker-src 'self'; "
        "manifest-src 'self'; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "microphone=(self), camera=(), geolocation=(), usb=(), payment=()",
    "Cache-Control": "no-store",
}
# The side panel's page (2026-11-21, documents/browser-extension.md): framed by vesper's own
# extension and nothing else. Every other address keeps ``frame-ancestors 'none'``.
PANEL_PATH = "/panel"
EXTENSION_ORIGIN = "chrome-extension://jeeoaehppbaifdfcmcnodibmaganhohg"
PANEL_HEADERS = {
    **{name: value for name, value in SECURITY_HEADERS.items() if name != "X-Frame-Options"},
    "Content-Security-Policy": SECURITY_HEADERS["Content-Security-Policy"].replace(
        "frame-ancestors 'none'", f"frame-ancestors {EXTENSION_ORIGIN}"
    ),
}
# ui_remote: typed on the paired phone; ui_remote_voice: its push-to-talk (api/talk.py)
ENTRY_POINTS = frozenset({"ui", "ui_voice", "ui_remote", "ui_remote_voice"})
_KNOCKED = {401: "unpaired", 423: "locked"}  # else "refused" (core/channels.REASONS)
REMEMBERED_RETRIES = 500  # a phone's requests, kept in memory to run each once
AUTOMATIC = "automatic"  # the picker's first choice: no pick, vesper's own order of models


def picked_model(value: Any) -> tuple[str | None, str | None]:
    """The picker's value as ``run_request``'s ``model``: (id, None), (None, None) for vesper's
    own choice, or (None, why) for a value that is not a model vesper knows. Whether that model
    can answer this request (offline, a personal request, a key) is the request path's to say,
    traced (``decision_detail.model_choice``), never decided here."""
    if value is None or value == "" or value == AUTOMATIC:
        return None, None
    from vesper.core.model_registry import selectable

    if isinstance(value, str) and value in {entry["id"] for entry in selectable()}:
        return value, None
    return None, f"{value!r} is not a model vesper knows: open the model list again"


# By suffix, not `mimetypes`: on Windows that reads the registry, which can call a script
# text/plain, and `nosniff` would then refuse to run it. Any other suffix is not served.
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".webmanifest": "application/manifest+json",
}


def load_static(root: Path = STATIC) -> dict[str, tuple[bytes, str]]:
    """Every file the page may load, read once: {address: (bytes, content type)}. A fixed list,
    so no address can name a file outside it."""
    files: dict[str, tuple[bytes, str]] = {}
    for path in sorted(root.rglob("*")):
        kind = CONTENT_TYPES.get(path.suffix.lower())
        if path.is_file() and kind is not None:
            files["/static/" + path.relative_to(root).as_posix()] = (path.read_bytes(), kind)
    if "/static/index.html" in files:
        files["/"] = files["/static/index.html"]
        # The page inside the browser extension's side panel (2026-11-21): the same page, framed
        # only by vesper's own extension (``PANEL_HEADERS``).
        files[PANEL_PATH] = files["/static/index.html"]
    # At the top, because that is what they answer for: a service worker controls only what is
    # below its own address, and the installed page starts at the capture box (W13).
    for address, name in (("/sw.js", "sw.js"), ("/capture", "capture.html"),
                          ("/manifest.webmanifest", "manifest.webmanifest")):  # fmt: skip
        if f"/static/{name}" in files:
            files[address] = files[f"/static/{name}"]
    return files


class App:
    """What the server does, apart from sockets (the tests drive it directly)."""

    def __init__(
        self, *, hub: EventHub, keys: Keys, runner: Any, cwd: Path,
        static: dict[str, tuple[bytes, str]] | None = None,
        run: Callable[..., Any] | None = None, output: Any = None,
    ) -> None:  # fmt: skip
        from vesper.api.views import Views

        self.hub = hub
        self.keys = keys
        self.runner = runner
        self.cwd = cwd
        self.output = output  # cli/overlay.ThreadOutput: what a view prints, on its own thread
        self.views = Views(self)
        from vesper.api.voice import PageVoice

        self.voice = PageVoice(self)  # nothing loads until the microphone button is pressed
        # One microphone at a time (decision 13): the laptop's or the paired phone's.
        self.microphones = threading.Lock()
        self.talk = PhoneTalk(self)  # the phone's push-to-talk, off until the owner types it
        self.presence = Presence(hub.publish)  # a laptop page in front hides the corner orb
        self.static = load_static() if static is None else static
        self.port = 0  # set once the socket is bound
        self.info: dict[str, Any] = {}  # set once the session is open (``describe``)
        self.stopping = threading.Event()
        # W04 item 7: a stop per running request, asked between a composite's steps.
        self.stops: dict[str, threading.Event] = {}
        self.heard_model: str | None = None  # the picker's choice for spoken requests
        self.pairing = remote.Pairing()  # the phones known here (api/remote.py)
        self.phone = Phone(self)  # what a phone does beyond the page (api/phone.py)
        self.stay: Any = None  # core/reachable.StayAwake, once running
        self.attention: Any = None  # core/attention's hub, once running: how a phone is told
        self.running: dict[str, dict[str, Any]] = {}  # a request queued or going, by its id
        self._retried: dict[str, str] = {}  # a phone's request id -> what it became: run once
        self._lock = threading.Lock()
        self.phone_streams = 0  # phones with the page open right now
        self.local_streams = 0  # this machine's pages open right now: the owner is at the desk
        hub.on_question = self._question_out
        self._run = run  # run_in_session; replaced in the tests
        from vesper.api.reading import Readings

        # What each attached file holds, read as it arrives (api/reading.py): memory only.
        self.readings = Readings(hub.publish)
        # The box's unsent words, per screen (2026-11-15): kept in this process's memory only, so
        # a reload finds them and nothing of them is ever written to a disk or the browser.
        self.drafts: dict[str, dict[str, Any]] = {}

    # ------------------------------------------------------------ calls
    def launch(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        token = self.keys.redeem(str(body.get("code") or ""))
        if token is None:
            return 403, {"error": "that address was used already or belongs to another run: "
                         "press Enter in the vesper ui terminal for a new one"}  # fmt: skip
        return 200, {"token": token}

    def stop_request(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        """Stop a running request before its next step (a plan, a composite): never in the
        middle of a change to the person's files. Safe from the phone too: it only stops."""
        stop = self.stops.get(str(body.get("rid") or ""))
        if stop is None:
            return 404, {"error": "that request is not running"}
        stop.set()
        return 200, {"stopping": True}

    def state(self, *, phone: bool = False) -> dict[str, Any]:
        """What the page shows before anything is asked. ``talk``: the phone may use its
        microphone now (``vesper remote voice on``), read again at every hello and state."""
        talk = phone and remote.voice_on()
        return {**self.info, "cwd": str(self.cwd), "pages": self.hub.pages, "remote": phone,
                "talk": talk}  # fmt: skip

    def laptop_microphone(self, begin: Callable[[], Any]) -> tuple[int, dict[str, Any]]:
        """The laptop's microphone button or wake switch, unless the phone's is live."""
        with self.microphones:
            if self.talk.live:
                return 409, {"error": "your phone's microphone is on: one microphone at a "
                                      "time; try again when its press ends"}  # fmt: skip
            return begin()

    def answer(self, body: dict[str, Any], *, phone: bool = False,
               token: str = "") -> tuple[int, dict[str, Any]]:  # fmt: skip
        question_id, value = str(body.get("id") or ""), body.get("value")
        if phone and value is True and (self.hub.question(question_id) or {}).get("always"):
            return 403, {"error": "this one always asks, and only the laptop may say go ahead"}
        if phone and value is True:
            settings = remote.current()
            if settings is None or not self.pairing.may_approve(token, question_id, settings.since):
                return 403, {"error": "your fingerprint first", "stepup": True}
        if self.hub.answer(question_id, value):
            return 200, {"ok": True}
        return 409, {"error": "that question is no longer waiting"}

    # ------------------------------------------------------------ the paired phone
    def pair(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        """The phone's side: the code the laptop shows, for this phone's own token."""
        settings = remote.current()
        if settings is None:
            return 403, {"error": "remote access is off: vesper remote on, at the laptop"}
        token = self.pairing.pair(str(body.get("code") or ""), settings.since)
        self._trace_pairing(token is not None)
        if token is None:
            return 403, {"error": "that code is wrong or has lapsed: press Pair a phone on the "
                                  "laptop's page (:phone) for a new one"}  # fmt: skip
        return 200, {"token": token}

    def pairing_code(self) -> tuple[int, dict[str, Any]]:
        """The laptop's side (``:phone``): a code for one phone, shown for two minutes."""
        settings = remote.current()
        if settings is None:
            return 409, {"error": "remote access is off: switch it on at a terminal with "
                                  "vesper remote on"}  # fmt: skip
        code, seconds = self.pairing.new_code()
        return 200, {"code": code, "seconds": round(seconds), "host": settings.host,
                     "address": f"{settings.origin}/"}  # fmt: skip

    def remote_status(self) -> tuple[int, dict[str, Any]]:
        state = remote.described()
        settings = remote.current()
        address = f"{settings.origin}/" if settings is not None else None
        return 200, {**state, "address": address,
                     "phones": self.pairing.phones if state["on"] else 0}  # fmt: skip

    def forget_phones(self) -> tuple[int, dict[str, Any]]:
        return 200, {"forgotten": self.pairing.forget()}

    def devices(self) -> tuple[int, dict[str, Any]]:
        return 200, {"devices": self.pairing.listing()}

    def revoke_device(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        """A lost phone, from the laptop: refused from its next call, and told nothing more."""
        from vesper.core import webpush

        device = str(body.get("id") or "")
        if not self.pairing.revoke(device):
            return 404, {"error": "no such phone"}
        webpush.unsubscribe(device)
        return 200, {"revoked": True}

    # ------------------------------------------------------------ telling the phone
    def running_now(self) -> list[dict[str, Any]]:
        now = time.time()
        with self._lock:
            return [
                {
                    "rid": rid,
                    "text": held["text"][:200],
                    "entry": held["entry"],
                    "age_s": round(now - held["since"]),
                }
                for rid, held in self.running.items()
            ]

    def _from_phone(self, request_id: Any) -> bool:
        with self._lock:
            held = self.running.get(str(request_id))
        return held is not None and held["entry"].startswith("ui_remote")

    def _question_out(self, event: dict[str, Any]) -> None:
        """A request from the phone is asking, and no phone has the page open: say something waits.
        Never the question: a notification goes through Google, and says nothing."""
        if self.phone_streams == 0 and self._from_phone(event.get("rid")):
            self.tell_phone("task.question", str(event.get("id")), 600.0)

    def tell_phone(self, kind: str, key: str, lifetime_s: float) -> None:
        """A notice through the one policy (W08), so quiet hours and pauses hold for a phone too."""
        hub = self.attention
        if hub is None:
            return
        from vesper.core.attention import Notice

        now = time.time()
        with contextlib.suppress(Exception):  # being told must never stop the work
            hub.offer(Notice(key=f"phone:{kind}:{key}", kind=kind, observed=now,
                             expires=now + lifetime_s))  # fmt: skip

    def _trace_pairing(self, paired: bool) -> None:
        """One content-free row per try (invariant 1): never the code or the token."""
        from vesper.core.enums import Outcome, ResolutionPath
        from vesper.memory.traces import TraceRecord

        session = getattr(self.runner, "session", None)
        if session is None:
            return
        session.writer.submit(TraceRecord(
            entry_point="ui_remote", raw_text="pair this phone",
            resolution_path=ResolutionPath.NONE, propensity=1.0, executed="remote.pair",
            outcome=Outcome.EXECUTED if paired else Outcome.FAILED,
            error=None if paired else "a wrong or lapsed pairing code",
            decision_detail={"route_reason": "the owner's phone, paired on the laptop's page"},
        ))  # fmt: skip

    def submit(
        self, body: dict[str, Any], *, entry_point: str = "ui", heard: str | None = None,
        on_done: Callable[[Any], None] | None = None,
    ) -> tuple[int, dict[str, Any]]:  # fmt: skip
        """Queue a request on the session thread; its events and result stream to the page.
        ``client_id``: a phone's own name for this request. It may send twice when its connection
        is bad; the second answers with the first's id and nothing runs again (W13)."""
        client_id = str(body.get("client_id") or "")
        if client_id:
            with self._lock:
                earlier = self._retried.get(client_id)
            if earlier is not None:
                return 202, {"rid": earlier, "again": True}
        if entry_point not in ENTRY_POINTS:
            raise ValueError(
                f"the page's requests are {', '.join(sorted(ENTRY_POINTS))}, not {entry_point}"
            )
        text = str(body.get("text") or "").strip()
        batch, names, wrong = attached_files(body.get("attached"))
        if wrong:
            return 400, {"error": wrong}
        if not text and not names:
            return 400, {"error": "type what you want first"}
        # Sent: the box's kept draft is this request now (a reload must not offer it again).
        if entry_point in ("ui", "ui_remote"):  # typed: a spoken request leaves the box alone
            self.drafts.pop("phone" if entry_point == "ui_remote" else "laptop", None)
        if names:
            # A file in the box is named in the words, as a person names one at a terminal
            # (core/attachwords.py), and read from the folder it was kept in.
            from vesper.core.attachwords import name_files

            text = name_files(text, names)
        if len(text) > MAX_TEXT:
            return 413, {"error": f"that is {len(text):,} characters; one request takes up to "
                         f"{MAX_TEXT:,}. Save it to a file and name the file"}  # fmt: skip
        model, wrong = picked_model(body.get("model"))
        if wrong:
            return 400, {"error": wrong}
        pasted, wrong = pasted_spans(body.get("pasted"), text)
        if wrong:
            return 400, {"error": wrong}
        options = {
            "dry_run": body.get("dry_run") is True,
            "fresh": body.get("fresh") is True,
            "offline": True if body.get("offline") is True else None,
            "deliver_to": self._folder(body.get("out")),
            "model": model,
            "pasted": pasted,
        }
        if names:
            from vesper.memory import uploads

            options["cwd"] = uploads.batch_dir(batch)
            earlier = on_done

            def on_done(outcome: Any, earlier: Any = earlier) -> None:
                # the batch names the request that used it: how forget and purge find it
                trace = getattr(outcome, "trace_id", None)
                if trace:
                    uploads.link(batch, str(trace))
                if earlier is not None:
                    earlier(outcome)

        request_id = "r" + uuid.uuid4().hex[:12]
        with self._lock:
            self.running[request_id] = {"text": text, "entry": entry_point, "since": time.time()}
            if client_id:
                self._retried[client_id] = request_id
                while len(self._retried) > REMEMBERED_RETRIES:
                    self._retried.pop(next(iter(self._retried)))
        self.hub.publish({"type": "request", "rid": request_id, "text": text,
                          "entry": entry_point, "options": _shown(options),
                          "attached": list(names)})  # fmt: skip
        self.runner.submit_call(
            lambda session: self.run_one(
                session, request_id, text, options, entry_point, heard, on_done=on_done
            ),
            sink=lambda printed: self.hub.publish(
                {"type": "console", "rid": request_id, "text": printed}
            ),
        )
        return 202, {"rid": request_id}

    def attach(self, raw: bytes, query: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
        """Keep one file the page was handed (memory/uploads.py). Its bytes come in the post: a
        browser never gives a page a file's path. The first file of a request makes its batch;
        the page names that batch for the rest. A refusal says why, in words for the page."""
        from vesper.memory import uploads

        name = (query.get("name") or [""])[0]
        try:
            batch = (query.get("batch") or [""])[0] or uploads.new_batch()
            kept = uploads.add(batch, name, raw)
        except uploads.UploadRefused as error:
            return 400, {"error": str(error)}
        path = uploads.batch_dir(batch) / kept.name
        self.readings.start(batch, kept.name, path, kept.kind)  # the page is told as it reads
        return 200, kept.as_item() | {"state": "reading"}

    def detach(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        """A chip closed before sending: its file goes to the Recycle Bin."""
        from vesper.memory import uploads

        try:
            uploads.remove(str(body.get("batch") or ""), str(body.get("name") or ""))
        except uploads.UploadRefused as error:
            return 400, {"error": str(error)}
        self.readings.forget(str(body.get("batch") or ""), str(body.get("name") or ""))
        return 200, {"removed": True}

    # ------------------------------------------------------------ the box's draft (2026-11-15)
    def draft(self, *, phone: bool) -> tuple[int, dict[str, Any]]:
        """What this screen had typed and attached but not sent, with each file's state."""
        from vesper.memory import uploads

        kept = self.drafts.get("phone" if phone else "laptop") or {}
        files = []
        batch = kept.get("batch") or ""
        if batch:
            try:
                present = set(uploads.names(batch))
            except uploads.UploadRefused:
                present = set()
            for name in kept.get("names") or []:
                if name in present:  # a file sent to the Recycle Bin since is not shown
                    files.append(
                        {
                            "name": name,
                            "batch": batch,
                            **(self.readings.state(batch, name) or {"state": "kept"}),
                        }
                    )
        return 200, {"words": kept.get("words") or "", "batch": batch if files else "",
                     "files": files}  # fmt: skip

    def keep_draft(self, body: dict[str, Any], *, phone: bool) -> tuple[int, dict[str, Any]]:
        words = body.get("words")
        names = body.get("names") or []
        batch = body.get("batch") or ""
        if not isinstance(words, str) or len(words) > MAX_DRAFT_CHARS:
            return 400, {"error": f"a draft is words, at most {MAX_DRAFT_CHARS:,} characters"}
        if not isinstance(names, list) or not all(isinstance(n, str) for n in names) or (
            len(names) > 10) or not isinstance(batch, str):  # fmt: skip
            return 400, {"error": "a draft's files are a batch and at most 10 names"}
        key = "phone" if phone else "laptop"
        if not words.strip() and not names:
            self.drafts.pop(key, None)
        else:
            self.drafts[key] = {"words": words, "batch": batch, "names": list(names)}
        return 200, {"kept": key in self.drafts}

    def pick_for_voice(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        """The picker's choice for what is said into the page (a typed request carries its own
        in its body). The page sends it when the picker changes and when the microphone starts."""
        model, wrong = picked_model(body.get("model"))
        if wrong:
            return 400, {"error": wrong}
        self.heard_model = model
        return 200, {"model": model or AUTOMATIC}

    def _folder(self, out: Any) -> Path | None:
        """``--out``, as typed: read against the folder ``vesper ui`` started in, exactly as the
        terminal reads it (a missing folder is the request path's question, never created)."""
        if not isinstance(out, str) or not out.strip():
            return None
        return (self.cwd / Path(out.strip()).expanduser()).resolve()

    def run_heard(self, text: str, *, heard: dict[str, Any] | None = None,
                  on_text: Any = None, entry_point: str = "ui_voice",
                  model: str | None = None) -> Any:  # fmt: skip
        """One thing said into the page (a step of a voice task): a ``ui_voice`` request on the
        session thread, shown and asked about on the page; returns its outcome. ``heard`` is how
        its words were cut from the sound (``core/voice.Endpoint``), for its trace; ``on_text``
        also takes a model's answer as it streams (said aloud as it is written).
        ``entry_point="ui_remote_voice"``: said into the paired phone (``api/talk.py``), with the
        phone's own pick, ``model``; the laptop's spoken requests follow ``heard_model``."""
        if entry_point not in ("ui_voice", "ui_remote_voice"):
            raise ValueError(f"heard on the page is ui_voice or ui_remote_voice, not {entry_point}")
        request_id = "r" + uuid.uuid4().hex[:12]
        picked = self.heard_model if entry_point == "ui_voice" else model
        options = {"model": picked} if picked else {}
        self.hub.publish({"type": "request", "rid": request_id, "text": text,
                          "entry": entry_point, "options": options})  # fmt: skip
        return self.runner.call(
            lambda session: self.run_one(
                session, request_id, text, options, entry_point, text, cut=heard, on_text=on_text
            ),
            sink=lambda printed: self.hub.publish(
                {"type": "console", "rid": request_id, "text": printed}
            ),
            timeout=3600.0,  # the gate waits for the person; the hub declines it after 10 minutes
        )

    # ------------------------------------------------------------ on the session thread
    def run_one(
        self, session: Any, request_id: str, text: str, options: dict[str, Any],
        entry_point: str, heard: str | None, cut: dict[str, Any] | None = None,
        on_text: Any = None, on_done: Callable[[Any], None] | None = None,
    ) -> Any:  # fmt: skip
        from vesper.cli.session import model_answerer

        run = self._run
        if run is None:
            from vesper.cli.request import run_in_session as run

        from vesper.core.canvas import StreamFilter

        hold = StreamFilter()  # a picture's JSON never streams onto the page (core/canvas.py)

        def shown(piece: str) -> None:
            visible = hold.feed(piece)
            if not visible:
                return
            self.hub.publish({"type": "text", "rid": request_id, "piece": visible})
            if on_text is not None:
                on_text(visible)

        answerer = model_answerer(session, shown)
        from vesper.cli.request import describe_progress

        stop = self.stops.setdefault(request_id, threading.Event())

        def progressed(event: Any) -> None:  # the terminal's own line, and its parts
            self.hub.publish({"type": "progress", "rid": request_id, "step": event.step_id,
                              "capability": event.capability, "number": event.number,
                              "of": event.of, "state": event.state,
                              "line": describe_progress(event)})  # fmt: skip

        try:
            outcome = run(
                session, text,
                confirm=PageConfirm(self.hub, request_id, heard=heard,
                                    patient=entry_point.startswith("ui_remote")),
                disambiguator=PageChooser(self.hub, request_id), answerer=answerer,
                entry_point=entry_point, progress=progressed, should_stop=stop.is_set,
                **options, **({"heard": cut} if cut else {}),
            )  # fmt: skip
        except Exception as error:  # noqa: BLE001 - said on the page; the thread lives on
            self.stops.pop(request_id, None)
            self.hub.publish({"type": "result", "rid": request_id, "status": "error",
                              "kind": "failed",
                              "headline": f"error: {type(error).__name__}: {error}"})  # fmt: skip
            self._ended(request_id, entry_point, None, on_done)
            return None
        self.stops.pop(request_id, None)
        self.hub.publish({"type": "result", "rid": request_id, **present(outcome, heard=heard),
                          "undoable": undoable(session, outcome)})  # fmt: skip
        self._ended(request_id, entry_point, outcome, on_done)
        return outcome

    def _ended(self, request_id: str, entry_point: str, outcome: Any,
               on_done: Callable[[Any], None] | None) -> None:  # fmt: skip
        with self._lock:
            self.running.pop(request_id, None)
        if on_done is not None:
            with contextlib.suppress(Exception):  # a capture's state must not stop the session
                on_done(outcome)
        if entry_point.startswith("ui_remote") and self.phone_streams == 0:
            self.tell_phone("task.finished", request_id, 6 * 3600.0)


def undoable(session: Any, outcome: Any) -> bool:
    """Would ``vesper undo`` find something of this request's? A reversible change it made, in
    the undo journal (a file, or a change on another service such as a calendar event). Read
    from the outcome's own trace, never from which capability ran (2026-10-09)."""
    journal, trace = getattr(session, "journal", None), getattr(outcome, "trace_id", None)
    if journal is None or not trace:
        return False
    entries = [*journal.entries(trace), *getattr(journal, "remote_entries", lambda t: [])(trace)]
    return any(entry.status == "done" and entry.reversible for entry in entries)


def describe(session: Any) -> dict[str, Any]:
    """What the page shows from the start (run once, on the session thread). Whether voice can
    run is checked here once: it hashes the pinned speech files, too slow for every page load."""
    from vesper import __version__
    from vesper.api import voice

    why = voice.ready()
    return {"version": __version__, "capabilities": len(session.registry),
            "models": session.vault is not None, "voice": why is None,
            "voice_why": why, "wake": why is None and voice.ready(wake=True) is None}  # fmt: skip


def _still_paired(app: App, token: str) -> bool:
    """Is the phone holding this stream still paired, with remote access still on?"""
    settings = remote.current()
    return settings is not None and app.pairing.alive(token, settings.since)


def _shown(options: dict[str, Any]) -> dict[str, Any]:
    """A request's switches as the page labels them (what was pasted is already in its words,
    and where its attached files were kept is vesper's own business)."""
    return {k: (str(v) if isinstance(v, Path) else v) for k, v in options.items()
            if v and k not in ("pasted", "cwd")}  # fmt: skip


def attached_files(value: Any) -> tuple[str, tuple[str, ...], str | None]:
    """The files a request was sent with, as ``{"batch": ..., "names": [...]}``: the batch, the
    names, and why not. Only files this page was handed, still kept, are named; anything else is
    refused, never dropped silently."""
    from vesper.memory import uploads

    if value is None or value == {}:
        return "", (), None
    if not isinstance(value, dict) or not isinstance(value.get("names"), list):
        return "", (), "attached files are sent as a batch and its names"
    names = value["names"]
    if not names:
        return "", (), None
    if len(names) > uploads.MAX_FILES:
        return "", (), f"one request takes at most {uploads.MAX_FILES} files"
    batch = str(value.get("batch") or "")
    try:
        uploads.paths(batch, names)
    except uploads.UploadRefused as error:
        return "", (), str(error)
    return batch, tuple(names), None


MAX_PASTES = 20  # spans the page reports for one request; more is refused, never cut


def pasted_spans(value: Any, text: str) -> tuple[tuple[str, ...], str | None]:
    """W02: what the page's box saw pasted (its paste events), as ``run_request``'s ``pasted``:
    (spans still in the words, None), or ((), why) for a value that is not a list of strings.
    A span the person deleted since is dropped (``core/provenance.marked``); it is never a way to
    send words the request does not hold."""
    if value is None:
        return (), None
    if not isinstance(value, list) or not all(isinstance(span, str) for span in value):
        return (), "pasted is a list of the pasted texts"
    if len(value) > MAX_PASTES:
        return (), f"pasted holds up to {MAX_PASTES} texts"
    from vesper.core.provenance import marked

    return tuple(marked(text, value)), None


# ------------------------------------------------------------------ the socket
def _handler(app: App) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "vesper"
        sys_version = ""
        phone = False  # set by _refused for each call: it came from the paired phone

        def log_message(self, *args: Any) -> None:  # nothing is logged: the trace is the record
            return

        def _lowered(self) -> dict[str, str]:
            return {key.lower(): value for key, value in self.headers.items()}

        def _send(self, status: int, body: bytes, kind: str,
                  headers: dict[str, str] | None = None) -> None:  # fmt: skip
            self.send_response(status)
            for name, value in (headers or SECURITY_HEADERS).items():
                self.send_header(name, value)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, reply: dict[str, Any]) -> None:
            self._send(status, json.dumps(reply).encode("utf-8"), "application/json")

        def _refused(self, path: str) -> bool:
            """The laptop's three locks (``access.refusal``), or, for a call addressed to the
            tailnet name while remote access is on, the phone's (``remote.refusal``)."""
            headers = self._lowered()
            # The laptop's own address never reads the switch (about 0.3 ms: the microphone
            # posts ten times a second); any other name may be the tailnet's.
            settings = None
            if headers.get("host", "") != f"{HOST}:{app.port}":
                settings = remote.current()
            self.phone = settings is not None and remote.addressed(headers, settings)
            refused = (
                remote.refusal(path, headers, app.pairing, settings)
                if self.phone and settings is not None
                else refusal(path, headers, app.keys, app.port)
            )
            if refused is not None and self.phone and "on the laptop" not in refused[1]:
                # counted, content-free: who knocks on the phone's way in (core/channels.py)
                channels.refused("phone", _KNOCKED.get(refused[0], "refused"))
            if refused is not None:
                reply = {"error": refused[1]}
                if refused[0] == 423:  # known, not unlocked: the page shows how to unlock
                    reply["locked"] = True
                self._json(refused[0], reply)
            return refused is not None

        def _token(self) -> str:
            return self._lowered().get(TOKEN_HEADER, "") if self.phone else ""

        def do_GET(self) -> None:  # noqa: N802 - the name http.server calls
            address = urlsplit(self.path)
            path = address.path
            if self._refused(path):
                return
            views = app.views
            reads = {"/api/briefing": views.briefing, "/api/models": views.models,
                     "/api/model-choices": views.model_choices,
                     "/api/gaps": views.gaps, "/api/undo": views.undo_list,
                     "/api/jobs": views.jobs, "/api/triggers": views.triggers,
                     "/api/proofs": views.proofs, "/api/nightshift": views.night,
                     "/api/autonomy": views.autonomy, "/api/exposure": views.exposure,
                     "/api/guard": views.guard,
                     "/api/anticipation": views.anticipation,
                     "/api/browser": views.browser, "/api/voices": views.voices,
                     "/api/orders": views.orders, "/api/modes": views.modes,
                     "/api/places": views.places, "/api/signal": views.signal,
                     "/api/telegram": views.telegram,
                     "/api/channels": views.channels}  # fmt: skip
            if path == "/api/events":
                self._stream()
            elif path == "/api/state":
                self._json(200, app.state(phone=self.phone))
            elif path == "/api/remote/status":  # the laptop's :phone (the phone is refused)
                self._json(*app.remote_status())
            elif path == "/api/remote/devices":
                self._json(*app.devices())
            elif path == "/api/remote/level":
                self._json(*app.phone.level(token=self._token()))
            elif path == "/api/remote/push/key":
                self._json(*app.phone.push_key())
            elif path == "/api/tasks":
                self._json(*app.phone.tasks(phone=self.phone))
            elif path == "/api/inbox":
                every = parse_qs(address.query).get("all", [""])[0] == "1"
                self._json(*app.phone.items(everything=every))
            elif path == "/api/away":
                self._json(*app.phone.away(parse_qs(address.query).get("since", [""])[0]))
            elif path == "/api/phone/app":  # E6: the Android wrapper built for this name
                from vesper.api.phone import android_app

                status, body, kind, name = android_app()
                headers = dict(SECURITY_HEADERS)
                if name:
                    headers["Content-Disposition"] = f'attachment; filename="{name}"'
                self._send(status, body, kind, headers)
            elif path == "/api/agent-runs":
                self._json(*app.phone.agent_runs())
            elif path == "/api/agent-run":
                self._json(*app.phone.agent_run(parse_qs(address.query).get("id", [""])[0]))
            elif path == "/api/why":
                self._json(*views.why(parse_qs(address.query).get("trace", [""])[0]))
            elif path == "/api/receipt":
                self._json(*views.receipt(parse_qs(address.query).get("trace", [""])[0]))
            elif path == "/api/memory":  # facts kept, lines waiting (api/spaces.py)
                self._json(*views.memory_space(phone=self.phone))
            elif path == "/api/today":  # what Today shows beyond the questions (spaces.py)
                self._json(*views.today_extra(phone=self.phone))
            elif path == "/api/rail":  # the notes beside the rail's destinations
                self._json(*views.rail_notes())
            elif path == "/api/truth":  # S8: earlier answers that may no longer hold
                self._json(*views.truth(phone=self.phone))
            elif path == "/api/library":  # the sources enrolled (api/spaces.py)
                self._json(*views.library_space(phone=self.phone))
            elif path in (
                "/api/projects",
                "/api/learning",
                "/api/research",
                "/api/builds",
                "/api/automation",
                "/api/accounts",
            ):  # api/spaces.py, read-only
                self._json(*views.space(path.rsplit("/", 1)[1], phone=self.phone))
            elif path == "/api/draft":  # the box's unsent words, from memory
                self._json(*app.draft(phone=self.phone))
            elif path == "/api/conversations":  # the newest conversations (api/history.py)
                self._json(*views.conversations(phone=self.phone))
            elif path == "/api/conversation":  # one read back, read-only
                trace = parse_qs(address.query).get("trace", [""])[0]
                self._json(*views.conversation(trace, phone=self.phone))
            elif path == "/api/history":  # past requests, read-only (api/history.py)
                query = parse_qs(address.query)
                self._json(*views.history(query.get("before", [""])[0],
                                          query.get("q", [""])[0], phone=self.phone))  # fmt: skip
            elif path == "/api/evidence":  # one cited passage, read again (views.evidence)
                query = parse_qs(address.query)
                self._json(*views.evidence(query.get("trace", [""])[0], query.get("n", [""])[0]))
            elif path == "/api/report":
                self._json(*views.report(parse_qs(address.query).get("name", [""])[0]))
            elif path == "/api/reminders":
                every = parse_qs(address.query).get("all", [""])[0] == "1"
                self._json(*views.reminders(every))
            elif path == "/api/google":
                self._json(*views.google())
            elif path == "/api/github":  # the GitHub tab (api/githubview.py), read-only
                fresh = parse_qs(address.query).get("fresh", [""])[0] == "1"
                self._json(*views.github(phone=self.phone, fresh=fresh))
            elif path == "/api/github/actions":
                fresh = parse_qs(address.query).get("fresh", [""])[0] == "1"
                self._json(*views.github_actions(fresh=fresh))
            elif path == "/api/github/commits":  # the activity calendar's hover, per day
                fresh = parse_qs(address.query).get("fresh", [""])[0] == "1"
                self._json(*views.github_commits(fresh=fresh))
            elif path == "/api/drafts":
                self._json(*views.draft(parse_qs(address.query).get("number", [""])[0]))
            elif path == "/api/menu":
                self._json(*views.menu(phone=self.phone))
            elif path == "/api/settings":
                self._json(*views.settings(phone=self.phone))
            elif path in reads:
                self._json(*reads[path]())
            elif path in app.static:
                self._send(200, *app.static[path],
                           headers=PANEL_HEADERS if path == PANEL_PATH else None)  # fmt: skip
            else:
                self._json(404, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802 - the name http.server calls
            # A post answered without its body read (refused, or a path that reads none) must
            # not leave that body on the connection: the next request on it would be parsed from
            # the body's bytes (2026-11-27, found live: a stale page's beacon broke the next load).
            self.read_body = False
            try:
                self._post()
            finally:
                pending = self._declared_length()
                if not self.read_body and pending:
                    self.close_connection = True
                    # Read it first (2026-11-28, found by the full suite: 25 of 300 refused posts
                    # under load ended in a reset, not the 401): a socket closed with bytes unread
                    # is reset by Windows, and the reset can destroy the answer already sent.
                    if pending <= DRAIN_LIMIT:
                        with contextlib.suppress(OSError, ValueError):
                            self.rfile.read(pending)

        def _declared_length(self) -> int:
            try:
                return max(0, int(self.headers.get("Content-Length") or 0))
            except ValueError:
                return 0

        def _post(self) -> None:
            address = urlsplit(self.path)
            path = address.path
            if self._refused(path):
                return
            if path in ("/api/inbox/file", "/api/inbox/voice"):  # a body that is not JSON
                limit = MAX_FILE if path.endswith("file") else MAX_VOICE
                raw = self._raw(limit)
                if raw is not None:
                    keep = app.phone.add_file if path.endswith("file") else app.phone.add_voice
                    self._json(*keep(raw, parse_qs(address.query), token=self._token()))
                return
            if path == "/api/attach":  # a file's bytes, not JSON (memory/uploads.py)
                raw = self._raw(MAX_UPLOAD)
                if raw is not None:
                    self._json(*app.attach(raw, parse_qs(address.query)))
                return
            if path == "/api/voice/audio":  # raw 16-bit samples, not JSON; never kept
                audio = self._raw()
                if audio is not None:
                    self._json(*app.voice.feed(audio))
                return
            if path.startswith("/api/talk/") and path != "/api/talk/control" and not self.phone:
                why = "that is the paired phone's push-to-talk; the laptop's is the box's button"
                self._json(403, {"error": why})
                return
            if path == "/api/talk/audio":  # the phone's press: raw samples, never kept
                audio = self._raw()
                if audio is not None:
                    self._json(*app.talk.feed(audio))
                return
            body = self._body()
            if body is None:
                return
            if path == "/api/voices/sample":  # the answer is a WAV, not JSON
                status, made = app.views.voice_sample(body)
                if isinstance(made, tuple):
                    wav, parts = made
                    self._send(status, wav, "audio/wav",
                               {**SECURITY_HEADERS, "X-Voice-Parts": str(parts)})  # fmt: skip
                else:
                    self._json(status, made)
                return
            views, voice, phone = app.views, app.voice, self.phone
            entry = "ui_remote" if phone else "ui"
            token = self._token()
            if phone and path == "/api/triggers/pause" and body.get("paused") is not True:
                self._json(403, {"error": "turning triggers back on is done on the laptop"})
                return
            if phone and path == "/api/memory/review":  # D6: the owner reviews at the laptop
                self._json(403, {"error": "a line about you is reviewed on the laptop"})
                return
            if not phone and path == remote.PAIR_PATH:
                self._json(400, {"error": "a phone pairs itself; this is the laptop's page"})
                return
            if path == remote.NODE_PATH:  # the phone's automation app (core/nodes.py)
                if not phone:
                    self._json(403, {"error": "a place is said by the paired phone"})
                    return
                from vesper.core import nodes

                self._json(*nodes.event(body, self._lowered().get(nodes.HEADER, ""),
                                        paired=app.pairing.ids))  # fmt: skip
                return
            route = {"/api/launch": app.launch,
                     "/api/request": lambda b: app.submit(b, entry_point=entry),
                     "/api/answer": lambda b: app.answer(b, phone=phone, token=token),
                     "/api/attach/remove": app.detach,
                     "/api/draft": lambda b: app.keep_draft(b, phone=phone),
                     "/api/inbox/add": lambda b: app.phone.add(b, token=token),
                     "/api/inbox/run": lambda b: app.phone.run(b, phone=phone),
                     "/api/inbox/preview": lambda b: app.phone.run(b, phone=phone, preview=True),
                     "/api/inbox/dismiss": app.phone.dismiss,
                     "/api/remote/passkey/begin": lambda b: app.phone.passkey_begin(b, token=token),
                     "/api/remote/passkey/finish":
                         lambda b: app.phone.passkey_finish(b, token=token),
                     "/api/remote/push/subscribe":
                         lambda b: app.phone.push_subscribe(b, token=token),
                     "/api/remote/push/unsubscribe":
                         lambda _: app.phone.push_unsubscribe(token=token),
                     "/api/remote/revoke": app.revoke_device,
                     "/api/rate": views.rate,
                     "/api/voices/use": views.use_voice,
                     "/api/undo": lambda b: views.undo(b, entry_point=entry),
                     "/api/jobs/cancel": views.cancel_job,
                     "/api/request/stop": app.stop_request,
                     "/api/ask": lambda b: views.ask(b, entry_point=entry),
                     "/api/compare": lambda b: views.compare(b, entry_point=entry),
                     "/api/triggers/pause": views.pause_triggers,
                     remote.PAIR_PATH: app.pair,
                     "/api/remote/code": lambda _: app.pairing_code(),
                     "/api/remote/forget": lambda _: app.forget_phones(),
                     "/api/reminders/status": views.reminder_status,
                     "/api/memory/review": views.memory_review,
                     "/api/conversation/continue":
                         lambda b: views.continue_conversation(b, entry_point=entry),
                     "/api/voice/start": lambda _: app.laptop_microphone(voice.start),
                     "/api/voice/wake": lambda b: app.laptop_microphone(lambda: voice.wake(b))
                     if b.get("on") is True else voice.wake(b),
                     "/api/voice/stop": lambda _: voice.stop(),
                     "/api/voice/speak": voice.speak,
                     "/api/voice/control": voice.control,
                     "/api/voice/model": app.pick_for_voice,
                     "/api/talk/start": app.talk.start,
                     "/api/talk/stop": app.talk.stop,
                     "/api/talk/control": app.talk.control,
                     "/api/presence":
                         lambda b: (200, {"counted": False}) if phone else app.presence.said(b),
                     }.get(path)  # fmt: skip
            if route is None:
                self._json(404, {"error": "not found"})
                return
            self._json(*route(body))

        def _raw(self, limit: int = VOICE_CHUNK) -> bytes | None:
            """A post's bytes as they came (the page's audio, a shared file), at most ``limit``."""
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if length < 0 or length > limit:
                self.close_connection = True
                self._json(413, {"error": f"at most {limit:,} bytes in one post"})
                return None
            self.read_body = True
            return self.rfile.read(length)

        def _body(self) -> dict[str, Any] | None:
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if length < 0 or length > MAX_BODY:
                self.close_connection = True
                self._json(413, {"error": f"a call carries at most {MAX_BODY:,} bytes"})
                return None
            try:
                self.read_body = True
                data = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            except (UnicodeDecodeError, ValueError):
                self._json(400, {"error": "the body must be JSON"})
                return None
            if not isinstance(data, dict):
                self._json(400, {"error": "the body must be a JSON object"})
                return None
            return data

        def _stream(self) -> None:
            after = None
            with contextlib.suppress(TypeError, ValueError):
                after = int(parse_qs(urlsplit(self.path).query).get("after", [""])[0])
            page = app.hub.subscribe(after)
            attr = "phone_streams" if self.phone else "local_streams"
            with app._lock:  # noqa: SLF001 - the server's own count, under its own lock
                setattr(app, attr, getattr(app, attr) + 1)
            # A phone's stream ends as soon as it is no longer paired (switched off, unpaired,
            # idle): checked at every event and ping, never counted as the phone's own use.
            phone_token = self._lowered().get(TOKEN_HEADER, "") if self.phone else None
            self.close_connection = True
            try:
                self.send_response(200)
                for name, value in SECURITY_HEADERS.items():
                    self.send_header(name, value)
                self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
                self.send_header("Connection", "close")
                self.end_headers()
                self._line({"type": "hello", "place": app.hub.place(),
                            **app.state(phone=self.phone)})  # fmt: skip
                while not app.stopping.is_set():
                    try:
                        event = page.get(timeout=PING_S)
                    except queue.Empty:
                        event = {"type": "ping"}
                    if phone_token is not None and not _still_paired(app, phone_token):
                        break
                    self._line(event)
            except OSError:  # the page went away (closed, reloaded): nothing to do
                pass
            finally:
                app.hub.unsubscribe(page)
                with app._lock:  # noqa: SLF001
                    setattr(app, attr, getattr(app, attr) - 1)

        def _line(self, event: dict[str, Any]) -> None:
            if isinstance(event, Numbered):  # its place: a page that reconnects says where it was
                event = {**event, "seq": event.seq}
            self.wfile.write(json.dumps(event, default=str).encode("utf-8") + b"\n")
            self.wfile.flush()

    return Handler


class PageServer:
    """The listening socket, bound to 127.0.0.1 only. ``port`` 0: the system picks one."""

    def __init__(self, app: App, *, port: int = 0) -> None:
        self.app = app
        self._server = ThreadingHTTPServer((HOST, port), _handler(app))
        self._server.daemon_threads = True
        app.port = self.port
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        return int(self._server.server_address[1])

    def start(self) -> "PageServer":
        self._thread = threading.Thread(
            target=self._server.serve_forever, name="vesper-ui-server", daemon=True
        )
        self._thread.start()
        return self

    def stop(self) -> None:
        self.app.stopping.set()
        self._server.shutdown()
        self._server.server_close()
