"""What the phone does beyond the page (W13, documents/phone-continuity.md): hand things in, see
what is going on, run a capture, enroll and prove a fingerprint, ask to be told, review a coding
agent's work. Each call is the server's to route; each one's rules are here, apart from sockets.

Nothing in this file starts work by itself. ``run`` is the owner's press; the request it makes goes
through ``App.submit`` and the normal gate, so a capture confirms nothing.
"""

import contextlib
import io
import re
import threading
import time
from pathlib import Path
from typing import Any

from vesper.api import passkey, remote
from vesper.core import webpush
from vesper.memory import inbox

MAX_FILE = 5_000_000  # bytes in one shared file; more is refused, never cut
MAX_VOICE = 8_000_000  # about ten minutes of the phone's Opus; more is refused, never cut
MAX_PATCH = 200_000  # characters of an agent's patch shown; the rest is said to be there
_NAME = re.compile(r"[^\w .()\-]+", re.UNICODE)
_WAIT_WORDS = (
    (re.compile(r"[\s,.;:-]*\bwhen\s+i(?:'m| am)\s+plugged\s+in\s*[.!]*\s*$", re.I), "plugged_in"),
    (re.compile(r"[\s,.;:-]*\bwhen\s+(?:the\s+laptop|it)\s+is\s+plugged\s+in\s*[.!]*\s*$", re.I),
     "plugged_in"),
    (re.compile(r"[\s,.;:-]*\bwhen\s+i(?:'m| am)\s+(?:back\s+)?at\s+my\s+desk\s*[.!]*\s*$", re.I),
     "at_desk"),
)  # fmt: skip


def _open_inbox() -> inbox.InboxStore:
    return inbox.InboxStore(key=inbox.store_key())


def waits_in(words: str) -> tuple[str, str]:
    """(the words without it, what they wait for): "... when I'm plugged in", said at the end."""
    for pattern, wait in _WAIT_WORDS:
        found = pattern.search(words)
        if found:
            return words[: found.start()].rstrip(), wait
    return words, ""


def project_in(words: str, *, names: list[str] | None = None) -> str:
    """The project these words name, by its exact name and a word that says so ("for atlas", "in
    atlas", "atlas project"): one idea tied to one project. Two named, or none: no project."""
    if names is None:
        from vesper.memory import projects

        names = []
        if projects.default_path().is_file():
            with projects.ProjectStore(key=projects.store_key()) as store:
                names = [project.name for project in store.all()]
    found = [
        name for name in names
        if re.search(rf"\b(?:for|in|on|to)\s+(?:the\s+|my\s+)?{re.escape(name)}\b"
                     rf"|\b{re.escape(name)}\s+project\b", words, re.IGNORECASE)
    ]  # fmt: skip
    return found[0] if len(found) == 1 else ""


def _sensitivity(text: str) -> str:
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    return str(EgressGate(Redactor()).classify(text).level)


def _masked(text: str) -> str:
    """CRITICAL values masked and secrets redacted, as the trace store keeps words: a card number
    or a key said into a phone is never kept as written. The level is classified before this."""
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    redactor = Redactor()
    return redactor.redact(EgressGate(redactor).classify(text).mask_critical(text))


class InboxWatch:
    """Says when what a capture waits for has come true: plugged in, or back at the desk. It tells
    the owner and runs nothing. One look a minute, of one column, on its own thread."""

    EVERY_S = 60.0

    def __init__(self, app: Any, *, plugged_in: Any = None) -> None:
        self.app = app
        self._plugged_in = plugged_in or self._read_power
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @staticmethod
    def _read_power() -> bool:
        from vesper.core import power

        status = power.read()
        return status is not None and not status.on_battery

    def tick(self) -> int:
        if not inbox.default_path().is_file():
            return 0
        came_true = []
        if self._plugged_in():
            came_true.append("plugged_in")
        if self.app.local_streams > 0:
            came_true.append("at_desk")
        told = 0
        with _open_inbox() as store:
            for wait in came_true:
                ready = store.waiting_on(wait)
                if ready:
                    store.told(c.id for c in ready)
                    told += len(ready)
                    self.app.tell_phone("inbox.ready", f"{wait}:{ready[0].id}", 6 * 3600.0)
                    self.app.hub.publish({"type": "inbox", "ready": len(ready)})
        return told

    def _run(self) -> None:
        while not self._stop.wait(self.EVERY_S):
            with contextlib.suppress(Exception):  # a locked store is not worth stopping the page
                self.tick()

    def start(self) -> "InboxWatch":
        self._thread = threading.Thread(target=self._run, name="vesper-inbox-watch", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(1.0)


class Phone:
    def __init__(self, app: Any) -> None:
        self.app = app
        self.challenges = passkey.Challenges()
        self._lock = threading.Lock()

    def _device(self, token: str) -> str:
        settings = remote.current()
        if settings is None:
            return ""
        return self.app.pairing.device_id(token, settings.since) or ""

    # -------------------------------------------------------- handing things in
    def add(self, body: dict[str, Any], *, token: str = "") -> tuple[int, dict[str, Any]]:
        """Keep a capture. The same ``client_id`` again answers as the first did: the phone deletes
        its copy only on this answer, so it may ask as often as its connection needs."""
        client_id = str(body.get("client_id") or "").strip()
        kind = str(body.get("kind") or "note")
        words = str(body.get("words") or "").strip()
        shared = str(body.get("shared") or "").strip()
        if not client_id or kind not in inbox.KINDS:
            return 400, {"error": "that is not a capture"}
        if not words and not shared:
            return 400, {"error": "nothing was captured"}
        if len(words) > inbox.MAX_WORDS or len(shared) > inbox.MAX_SHARED:
            return 413, {"error": "that is too long to keep here: save it as a file"}
        words, wait = waits_in(words)
        wait = str(body.get("wait_for") or wait)
        if wait not in inbox.WAITS:
            return 400, {"error": "it can wait for plugged_in or at_desk"}
        return self._keep(client_id, kind, words, shared=shared, wait=wait, token=token,
                          captured_at=_when(body.get("captured_at")))  # fmt: skip

    def _keep(self, client_id: str, kind: str, words: str, *, shared: str = "", wait: str = "",
              token: str = "", captured_at: float | None = None, file_name: str = "",
              file_size: int = 0, language: str = "en") -> tuple[int, dict[str, Any]]:  # fmt: skip
        from vesper.core.enums import Outcome, ResolutionPath
        from vesper.memory.traces import TraceRecord

        project = project_in(words)
        whole = f"{words}\n{shared}"
        # One content-free row per capture (invariant 1), never its words: forget reaches a capture
        # through this row's id.
        row = TraceRecord(
            entry_point="ui_remote", raw_text="kept a capture from the phone",
            resolution_path=ResolutionPath.NONE, propensity=1.0, executed="inbox.capture",
            outcome=Outcome.EXECUTED,
            decision_detail={"route_reason": "the owner's phone", "inbox": {"kind": kind}},
        )  # fmt: skip
        try:
            with _open_inbox() as store:
                capture, made = store.add(
                    client_id, kind, _masked(words), shared=_masked(shared), project=project,
                    wait_for=wait, captured_at=captured_at, device=self._device(token),
                    sensitivity=_sensitivity(whole), file_name=file_name, file_size=file_size,
                    language=language, trace_id=row.id,
                )  # fmt: skip
        except inbox.InboxFull as error:
            return 507, {"error": str(error)}
        if made:
            self.app.hub.publish({"type": "inbox", "id": capture.id, "kind": capture.kind})
            session = getattr(self.app.runner, "session", None)
            if session is not None:
                session.writer.submit(row)
        return 200, {"id": capture.id, "made": made, "project": capture.project,
                     "state": capture.state}  # fmt: skip

    def add_file(self, raw: bytes, query: dict[str, list[str]], *,
                 token: str = "") -> tuple[int, dict[str, Any]]:  # fmt: skip
        """A file shared in: kept sealed with the store's key, until a capture runs."""
        client_id = (query.get("client_id") or [""])[0].strip()
        name = _safe_name((query.get("name") or [""])[0])
        if not client_id or not name:
            return 400, {"error": "a file needs its capture and its name"}
        if len(raw) > MAX_FILE:
            return 413, {"error": f"a shared file is at most {MAX_FILE // 1_000_000} MB here"}
        with _open_inbox() as store:
            found = store.by_client(client_id)
        if found is None:
            _seal_to(_file_path(client_id), raw)
        status, reply = self._keep(
            client_id, "file", (query.get("words") or [""])[0].strip(), token=token,
            captured_at=_when((query.get("captured_at") or [None])[0]), file_name=name,
            file_size=len(raw),
        )  # fmt: skip
        return status, reply

    def add_voice(self, raw: bytes, query: dict[str, list[str]], *,
                  token: str = "", decode: Any = None) -> tuple[int, dict[str, Any]]:  # fmt: skip
        """A voice note the phone kept while the laptop was away (the owner's written exception:
        kept on the phone only). Heard here, in memory, and dropped: only the words stay."""
        client_id = (query.get("client_id") or [""])[0].strip()
        if not client_id:
            return 400, {"error": "a voice note needs its capture"}
        if len(raw) > MAX_VOICE:
            return 413, {"error": "that voice note is too long to hear here"}
        with _open_inbox() as store:
            found = store.by_client(client_id)
        if found is not None:
            return 200, {"id": found.id, "made": False, "state": found.state}
        try:
            samples = (decode or _decoded)(raw)
            heard = self.app.voice.transcriber().transcribe(samples)
        except Exception as error:  # noqa: BLE001 - said; the phone keeps its copy
            return 503, {"error": f"it could not be heard here yet ({type(error).__name__})"}
        finally:
            del raw
        words, wait = waits_in(heard.text.strip())
        if not words:
            return 422, {"error": "nothing was heard in that note", "empty": True}
        return self._keep(
            client_id, "voice", words, wait=wait, token=token,
            captured_at=_when((query.get("captured_at") or [None])[0]),
            language=getattr(heard, "language", "en"),
        )  # fmt: skip

    # -------------------------------------------------------- looking
    def items(self, *, everything: bool = False) -> tuple[int, dict[str, Any]]:
        if not inbox.default_path().is_file():
            return 200, {"items": [], "counts": {"new": 0, "expired": 0, "running": 0}}
        now = time.time()
        with _open_inbox() as store:
            kept = store.all(None if everything else ("new", "running"))
            counts = store.counts(now)
        return 200, {"items": [c.as_item(now) for c in kept[:200]], "counts": counts}

    def tasks(self, *, phone: bool = False) -> tuple[int, dict[str, Any]]:
        """All at once, as the phone opens: what is running, what is waiting for an answer, what
        was handed in, and how the laptop stands. The words are the owner's own."""
        app = self.app
        running = getattr(app.runner, "session", None) is not None
        _, jobs = app.views.jobs() if running else (200, {"jobs": []})
        _, kept = self.items()
        return 200, {
            "place": app.hub.place(),
            "running": app.running_now(),
            "questions": [q for q in app.hub.open_events()],
            "jobs": [j for j in jobs.get("jobs", []) if j["state"] in ("pending", "running")],
            "inbox": kept["counts"],
            "laptop": self.laptop(),
            "notify": webpush.subscribed() if phone else 0,
        }  # fmt: skip

    def laptop(self) -> dict[str, Any]:
        from vesper.core import power, reachable

        stay = getattr(self.app, "stay", None)
        status = power.read()
        return {"reachable_mode": reachable.is_on(), "guard": getattr(stay, "state", "off"),
                "plugged_in": status is not None and not status.on_battery,
                "temperature": getattr(stay, "temperature", None)}  # fmt: skip

    def away(self, since: Any) -> tuple[int, dict[str, Any]]:
        """While you were away: what ended since then, from the trace store's own columns. A
        request's words only when NORMAL: this may be read on a phone, on a train."""
        from vesper.cli.store import store_key
        from vesper.memory import sqlite as db
        from vesper.memory.traces import default_db_path

        try:
            moment = max(0.0, float(since or 0))
        except (TypeError, ValueError):
            return 400, {"error": "since is a time"}
        rows: list[Any] = []
        path = default_db_path()
        if path.is_file():
            conn = db.connect(path, store_key(path), read_only=True)
            try:
                rows = conn.execute(
                    "SELECT id, ts, raw_text, outcome, sensitivity, entry_point FROM traces_live "
                    "WHERE parent_id IS NULL AND ts>? AND is_shadow=0 AND (executed IS NULL OR "
                    "executed NOT LIKE 'maintenance.%') ORDER BY ts DESC LIMIT 200",
                    (moment,),
                ).fetchall()
            finally:
                conn.close()
        ended = [r for r in rows if r[3] not in (None, "needs_input")]
        failed = sum(1 for r in ended if r[3] in ("failed", "blocked"))
        _, kept = self.items()
        return 200, {
            "since": moment, "ended": len(ended), "failed": failed,
            "waiting": len(self.app.hub.open_events()), "inbox": kept["counts"],
            "items": [{"trace": r[0][:8], "at": r[1], "outcome": r[3],
                       "what": r[2][:160] if r[4] == "NORMAL" and r[2] else "a private request"}
                      for r in ended[:12]],
        }  # fmt: skip

    # -------------------------------------------------------- acting on a capture
    def run(self, body: dict[str, Any], *, phone: bool = False,
            preview: bool = False) -> tuple[int, dict[str, Any]]:  # fmt: skip
        """The owner pressed Run: a new request through the normal gate, once. Run-once is the
        store's (``claim``); a preview is a dry run, which changes nothing and may repeat."""
        try:
            capture_id = int(body.get("id"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return 400, {"error": "which capture?"}
        extra = str(body.get("words") or "").strip()
        with _open_inbox() as store:
            found = store.get(capture_id)
            if found is None:
                return 404, {"error": "no such capture"}
            if found.state == "new" and time.time() >= found.expires_at:
                return 409, {"error": "this capture is too old to run: say it again if you still "
                                      "want it", "expired": True}  # fmt: skip
            if found.state != "new":
                return 409, {"error": f"this capture is already {found.state}"}
            words = " ".join(found.words.split()) if found.kind != "text" else found.words
            words = extra or words
            if not words:
                return 400, {"error": "say what to do with what was shared", "needs_words": True}
            if not preview and store.claim(capture_id) is None:
                return 409, {"error": "this capture has already been started"}
        text = f"{words}\n\n{found.shared}" if found.shared else words
        path = None if preview else self._file_to_hand_over(found)
        if path is not None:
            text = f"{text}\n{path}"
        entry = "ui_remote" if phone else "ui"
        request = {"text": text, "pasted": [found.shared] if found.shared else None,
                   "dry_run": preview}  # fmt: skip
        status, reply = self.app.submit(
            request, entry_point=entry,
            on_done=None if preview else lambda outcome: self._ran(capture_id, outcome),
        )  # fmt: skip
        if status >= 400 and not preview:
            with _open_inbox() as store:
                store.finish(capture_id, state="new")
        return status, {**reply, "id": capture_id}

    def _file_to_hand_over(self, capture: inbox.Capture) -> Path | None:
        """A shared file, opened out of its seal for the run, under vesper's own folder."""
        if not capture.file_name:
            return None
        sealed = _file_path(capture.client_id)
        if not sealed.is_file():
            return None
        folder = inbox.default_dir() / "open" / str(capture.id)
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / capture.file_name
        target.write_bytes(_unsealed(sealed))
        return target

    def _ran(self, capture_id: int, outcome: Any) -> None:
        """Back to ``new`` when it asked and nobody answered, or could not be placed; done once it
        did something or was said no to. Never run twice to find out."""
        status = getattr(outcome, "status", None)
        nobody = status == "declined" and "no terminal" in str(getattr(outcome, "reason", ""))
        state = "new" if nobody or status in (None, "needs_input", "ambiguous") else "done"
        with _open_inbox() as store:
            store.finish(capture_id, state=state, run_trace=str(getattr(outcome, "trace_id", "")))
        opened = inbox.default_dir() / "open" / str(capture_id)
        if opened.is_dir():  # out of its seal only for the run; the sealed copy stays
            for path in opened.iterdir():
                path.unlink(missing_ok=True)  # vesper's own copy of what it holds sealed
            opened.rmdir()
        self.app.hub.publish({"type": "inbox", "id": capture_id, "state": state})

    def dismiss(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        try:
            capture_id = int(body.get("id"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return 400, {"error": "which capture?"}
        with _open_inbox() as store:
            if body.get("again") is True:
                done = store.reopen(capture_id)
            else:
                done = store.dismiss(capture_id)
        if not done:
            return 409, {"error": "that capture cannot change now"}
        return 200, {"ok": True}

    # -------------------------------------------------------- the fingerprint
    def passkey_begin(self, body: dict[str, Any], *, token: str) -> tuple[int, dict[str, Any]]:
        settings = remote.current()
        device = self._device(token)
        if settings is None or not device:
            return 401, {"error": "pair this phone first"}
        purpose = _purpose(body)
        if purpose is None:
            return 400, {"error": "a fingerprint for what?"}
        held = self.app.pairing.passkey(device)
        challenge = self.challenges.new(device, purpose)
        if purpose == "enroll":
            if not self.app.pairing.valid(token, settings.since):
                return 423, {"error": "enroll while this phone is unlocked: a code from the "
                                      "laptop's page (:phone)"}  # fmt: skip
            return 200, {"options": passkey.enroll_options(settings.host, device, challenge)}
        if held is None:
            return 409, {"error": "no fingerprint is set up on this phone", "no_passkey": True}
        return 200, {"options": passkey.assert_options(settings.host, held["id"], challenge)}

    def passkey_finish(self, body: dict[str, Any], *, token: str) -> tuple[int, dict[str, Any]]:
        settings = remote.current()
        device = self._device(token)
        purpose = _purpose(body)
        if settings is None or not device or purpose is None:
            return 401, {"error": "pair this phone first"}
        challenge = self.challenges.take(device, purpose)
        if challenge is None:
            return 409, {"error": "that took too long: try again"}
        answer = body.get("credential")
        if not isinstance(answer, dict):
            return 400, {"error": "no answer from the phone"}
        try:
            if purpose == "enroll":
                if not self.app.pairing.valid(token, settings.since):
                    return 423, {"error": "enroll while this phone is unlocked"}
                made = passkey.verify_enrollment(answer, challenge, settings.origin, settings.host)
                self.app.pairing.enroll(device, made)
                return 200, {"enrolled": True}
            held = self.app.pairing.passkey(device)
            if held is None:
                return 409, {"error": "no fingerprint is set up on this phone"}
            count = passkey.verify_assertion(
                answer, challenge, settings.origin, settings.host, held
            )
        except passkey.PasskeyError as error:
            return 403, {"error": f"that fingerprint did not check out: {error}"}
        self.app.pairing.proved(device, purpose, count)
        return 200, {"proved": purpose}

    def level(self, *, token: str) -> tuple[int, dict[str, Any]]:
        """Where this phone stands: what it can do now, and whether it can unlock itself."""
        settings = remote.current()
        device = self._device(token)
        if settings is None or not device:
            return 401, {"error": "pair this phone"}
        return 200, {"unlocked": self.app.pairing.alive(token, settings.since),
                     "fingerprint": self.app.pairing.passkey(device) is not None,
                     "limits": {"file": MAX_FILE, "voice": MAX_VOICE}}  # fmt: skip

    # -------------------------------------------------------- being told
    def push_key(self) -> tuple[int, dict[str, Any]]:
        return 200, {"key": webpush.public_key()}

    def push_subscribe(self, body: dict[str, Any], *, token: str) -> tuple[int, dict[str, Any]]:
        try:
            webpush.subscribe(body.get("endpoint"), self._device(token))
        except webpush.PushError as error:
            return 400, {"error": str(error)}
        self._add_phone_channel()
        return 200, {"subscribed": webpush.subscribed()}

    def push_unsubscribe(self, *, token: str) -> tuple[int, dict[str, Any]]:
        return 200, {"removed": webpush.unsubscribe(self._device(token))}

    def _add_phone_channel(self) -> None:
        """Pressing "Notify this phone" says so in the one place channels are chosen."""
        from vesper.memory import attention

        with attention.AttentionStore(attention.default_path(), key=attention.store_key()) as store:
            channels = store.policy()["channels"]
            if "phone" not in channels:
                store.configure(channels=[*channels, "phone"])

    # -------------------------------------------------------- a coding agent's work
    def agent_runs(self) -> tuple[int, dict[str, Any]]:
        from vesper.memory import agentruns

        if not agentruns.default_path().is_file():
            return 200, {"runs": []}
        with agentruns.AgentStore(key=agentruns.store_key()) as store:
            runs = store.all()
        return 200, {"runs": [_run_row(run) for run in runs[-20:][::-1]]}

    def agent_run(self, number: Any) -> tuple[int, dict[str, Any]]:
        """What the agent did and what was checked, for reading on a phone. Applying is a request
        like any other ("apply claude's changes"), with its own gate and fresh confirmation."""
        from vesper.memory import agentruns

        try:
            run_id = int(number)
        except (TypeError, ValueError):
            return 400, {"error": "which run?"}
        if not agentruns.default_path().is_file():
            return 404, {"error": "no such run"}
        with agentruns.AgentStore(key=agentruns.store_key()) as store:
            run = store.get(run_id)
            latest = store.latest(states=("done",))
        if run is None:
            return 404, {"error": "no such run"}
        patch = ""
        cut = False
        path = agentruns.patch_path(run.trace_id)
        if path.is_file():
            patch = path.read_text(encoding="utf-8", errors="replace")
            cut = len(patch) > MAX_PATCH
            patch = patch[:MAX_PATCH]
        return 200, {**_run_row(run), "patch": patch, "cut": cut,
                     "summary": run.summary,
                     "acceptance": run.acceptance, "validation": run.validation,
                     # "apply claude's changes" means the newest finished work: offered only there
                     "can_apply": latest is not None and latest.id == run.id}  # fmt: skip


APK_KIND = "application/vnd.android.package-archive"


def android_app() -> tuple[int, bytes, str, str]:
    """The Android wrapper built for this tailnet name (E6, core/androidapp.py), as
    (status, body, content type, file name). Only while remote access is on and only the app
    built for its name, still the file that was built; installing it is the owner's."""
    from vesper.core import androidapp

    settings = remote.current()
    if settings is None:
        return 404, b"remote access is off", "text/plain; charset=utf-8", ""
    apk = androidapp.apk_for(settings.host)
    if apk is not None:
        return 200, apk.read_bytes(), APK_KIND, "vesper.apk"
    built = androidapp.current()
    if built is not None and built.host != settings.host:
        return (409, b"the app was built for another tailnet name: type `vesper remote app "
                b"build` on the laptop", "text/plain; charset=utf-8", "")  # fmt: skip
    return (404, b"no app is built yet: type `vesper remote app setup` then `vesper remote app "
            b"build` on the laptop", "text/plain; charset=utf-8", "")  # fmt: skip


def _run_row(run: Any) -> dict[str, Any]:
    return {"id": run.id, "state": run.state, "repo": Path(run.repo).name, "task": run.task[:300],
            "files": run.files[:200], "cost_usd": run.cost_usd}  # fmt: skip


def _purpose(body: dict[str, Any]) -> str | None:
    kind = body.get("purpose")
    if kind in ("enroll", "unlock"):
        return str(kind)
    question = str(body.get("question") or "")
    return f"answer:{question}" if kind == "answer" and question else None


def _when(value: Any) -> float | None:
    try:
        moment = float(value)
    except (TypeError, ValueError):
        return None
    return moment if moment > 0 else None


def _safe_name(name: str) -> str:
    """A file name only: no folder, nothing Windows reads as more than a name."""
    plain = _NAME.sub("_", Path(str(name).replace("\\", "/")).name).strip(" .")
    return plain[:120]


def _file_path(client_id: str) -> Path:
    import hashlib

    name = hashlib.sha256(client_id.encode()).hexdigest()[:32]
    return inbox.default_dir() / "files" / f"{name}.sealed"


def _seal_to(path: Path, raw: bytes) -> None:
    from vesper.safety.protected import seal

    path.parent.mkdir(parents=True, exist_ok=True)
    key = inbox.store_key()
    path.write_bytes(seal(raw, key, aad=b"inbox-file") if key is not None else raw)


def _unsealed(path: Path) -> bytes:
    from vesper.safety.protected import open_sealed, sealed

    raw = path.read_bytes()
    return open_sealed(raw, inbox.store_key(), aad=b"inbox-file") if sealed(raw) else raw


def _decoded(raw: bytes) -> Any:
    """The phone's Opus as 16 kHz samples, in memory. PyAV, as faster-whisper already uses it."""
    from faster_whisper.audio import decode_audio

    return decode_audio(io.BytesIO(raw), sampling_rate=16_000)
