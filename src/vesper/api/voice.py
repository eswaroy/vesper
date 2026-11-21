"""Voice through the page (``ui_voice``, 2026-10-04; documents/ui-frontend-decision.md, decision 4).

The page captures the microphone (16 kHz mono 16-bit, with the browser's own echo cancellation,
noise suppression and gain switched off) and posts it in small blocks to this server on
127.0.0.1, and nowhere else. Here it is heard by **the pipeline ``vesper voice`` uses**: the
utterance segmentation and the owner's tuned speech level (``core/voice.utterance``),
faster-whisper (``core/speech.Transcriber``), the conversation's rules
(``core/conversation.Conversation``: control phrases; "okay" is not a request) and its
``TaskRunner`` with one worker, whose steps are ``ui_voice`` requests on the session thread (the
tray's pattern: one session, one thread).

**Audio is never stored or sent.** Blocks wait in a bounded queue in memory until the
conversation reads them; an utterance is held until it is transcribed, then dropped; only the
words reach the trace store, as for every request. Nothing in this module opens a file or a
socket (tested).

**The click wakes it; the wake word can too** (2026-10-10, decision 11 of
``documents/ui-frontend-decision.md``, with the owner's yes). The microphone button starts the
conversation awake. The page's "Listen for hey vesper" switch (off on every page load) starts it
asleep instead and keeps the microphone streaming to 127.0.0.1 while it is on: **the same wake
word as ``vesper voice``**, scored here by the pinned openWakeWord models
(``core/voice.WakeWord``) in ``Conversation._asleep``, spotting included. Without the switch,
going to sleep turns the microphone off, as before; with it, going to sleep goes back to
listening for the wake word. A page that stops posting audio (its tab closed, the computer
asleep) is taken as gone after ``STALE_S``, and the microphone here is closed.

**Every dispatch is asked on the page** (the ``HEARD`` surface): the heard words and the full
plan, Go ahead or No by a click; what always asks is never run from speech. A transcription
heard with low confidence is read back first, as a Yes/No on the page. What vesper says in the
conversation ("On it.", what was found) is shown, and spoken aloud only while the page's switch
is on, by Windows' own local SAPI voice, never the browser's.
"""

import contextlib
import math
import queue
import threading
import time
from collections.abc import Callable
from typing import Any

from vesper.core.conversation import ECHO_TAIL_S, Conversation
from vesper.core.voice import FRAME_SAMPLES

MAX_CHUNK = 65_536  # bytes of audio in one post: about two seconds, far more than the page sends
QUEUE_FRAMES = 200  # 16 s of audio waiting at most; past that the oldest is dropped, never kept
# The page posts every 160 ms while it captures; this long with nothing from it, it has gone.
STALE_S = 15.0
LEVEL_EVERY_S = 0.1  # a voice_level at most ten a second (decision 15)
QUIET_DBFS, LOUD_DBFS = -55.0, -15.0  # a quiet room is 0, speech close to the microphone 1


def level_of(samples: Any) -> float:
    """How loud, as one number from 0 to 1 at one decimal (decision 15's ``voice_level``, what
    the orb moves with): the RMS on a log scale from ``QUIET_DBFS`` to ``LOUD_DBFS``. int16
    samples are scaled to [-1, 1]; float ones are taken as they are. A number, never the sound."""
    import numpy as np

    values = np.asarray(samples)
    if values.size == 0:
        return 0.0
    scaled = values.astype(np.float32) / (32768.0 if values.dtype == np.int16 else 1.0)
    rms = float(np.sqrt(np.mean(np.square(scaled))))
    loudness = 20 * math.log10(max(rms, 1e-9))
    return round(min(1.0, max(0.0, (loudness - QUIET_DBFS) / (LOUD_DBFS - QUIET_DBFS))), 1)


class Levels:
    """``voice_level`` events for one microphone or one voice, at most every ``LEVEL_EVERY_S``:
    ``{"type": "voice_level", "dir": "in"|"out", "level": 0.4}`` (and ``"from": "phone"`` for the
    phone's press). Content-free: one number."""

    def __init__(self, publish: Callable[[dict[str, Any]], None], *,
                 clock: Callable[[], float] = time.monotonic, **marks: str) -> None:  # fmt: skip
        self._publish = publish
        self._clock = clock
        self._marks = marks
        self._at = -math.inf

    def offer(self, samples: Any) -> None:
        now = self._clock()
        if now - self._at < LEVEL_EVERY_S:
            return
        self._at = now
        self._publish({"type": "voice_level", **self._marks, "level": level_of(samples)})


class PageMicrophone:
    """The page's audio, as ``cli/voice.Microphone`` gives the device's: 80 ms frames of 16 kHz
    mono int16, in memory only. A listener that falls behind drops blocks; none is kept."""

    def __init__(self, limit: int = QUEUE_FRAMES, *, stale_s: float = STALE_S) -> None:
        import time

        import numpy as np

        self._np = np
        self._clock = time.monotonic
        self.stale_s = stale_s
        self.last_fed = self._clock()
        # While vesper's own voice is coming out of the speakers, what the microphone hears is
        # dropped (it must not hear itself). Only then: with replies shown and not spoken,
        # nothing is muted, so the person's next words are never lost (found by the tests).
        self.muted: Callable[[], bool] = lambda: False
        self._frames: queue.Queue[Any] = queue.Queue(maxsize=limit)
        self._carry = np.zeros(0, dtype=np.int16)
        self._stopped = threading.Event()
        self._lock = threading.Lock()

    def feed(self, data: bytes) -> int:
        """Take one post's bytes (little-endian int16); returns the whole frames queued."""
        if self._stopped.is_set():
            return 0
        self.last_fed = self._clock()
        np = self._np
        with self._lock:
            samples = np.frombuffer(data[: len(data) // 2 * 2], dtype="<i2").astype(np.int16)
            samples = np.concatenate([self._carry, samples])
            whole = len(samples) // FRAME_SAMPLES * FRAME_SAMPLES
            for start in range(0, whole, FRAME_SAMPLES):
                with contextlib.suppress(queue.Full):
                    self._frames.put_nowait(samples[start : start + FRAME_SAMPLES].copy())
            self._carry = samples[whole:].copy()
        return whole // FRAME_SAMPLES

    def __iter__(self) -> Any:
        while not self._stopped.is_set():
            try:
                frame = self._frames.get(timeout=0.5)
            except queue.Empty:
                if self._clock() - self.last_fed > self.stale_s:
                    self.close()  # the page stopped sending: its tab is closed, or it slept
                continue
            if not self.muted():
                yield frame

    def drain(self) -> None:
        while True:
            try:
                self._frames.get_nowait()
            except queue.Empty:
                return

    def backlog(self) -> list[Any]:
        """The frames posted but not yet read, taken now (2026-10-16): heard before vesper
        speaks, so never its own voice (``core/conversation._Frames.keep_backlog``)."""
        taken: list[Any] = []
        while True:
            try:
                taken.append(self._frames.get_nowait())
            except queue.Empty:
                return taken

    def close(self) -> None:
        self._stopped.set()
        self.drain()

    @property
    def closed(self) -> bool:
        return self._stopped.is_set()


class NoWakeWord:
    """The page's wake word is a click: nothing listens for one."""

    threshold = 1.0

    def score(self, frame: Any) -> float:
        return 0.0

    def reset(self) -> None:
        return None


class PageSpeaker:
    """What vesper says in the conversation: shown on the page, and spoken aloud on this machine
    in the owner's chosen voice (``core/voices.open_speaker``; Windows' SAPI voice until they
    choose) only while the page's switch is on."""

    def __init__(self, publish: Callable[[dict[str, Any]], None], *, aloud: bool = False,
                 speaker_factory: Callable[[], Any] | None = None) -> None:  # fmt: skip
        self.publish = publish
        self.aloud = aloud
        self._factory = speaker_factory
        self._sapi: Any = None
        self._stale = False  # the owner chose another voice: reopened before the next line
        self.levels = Levels(publish, dir="out")

    def say(self, text: str) -> None:
        self.publish({"type": "said", "text": text})
        self.speak(text)

    def speak(self, text: str) -> None:
        """Aloud only, not shown again: an answer the page already shows as it streams. The page
        hears when vesper starts and stops speaking (``speaking``: the orb turns gold)."""
        if self.aloud:
            if self._stale:
                self._stale = False
                self.close()
            if self._sapi is None:
                self._sapi = self._factory() if self._factory is not None else self._open()
            self.publish({"type": "speaking", "on": True})
            try:
                self._sapi.say(text)
            finally:
                self.publish({"type": "speaking", "on": False})

    def _open(self) -> Any:
        """The owner's voice. A chosen one plays through vesper's own player, whose 16 kHz copy
        gives the orb vesper's level; Windows' own voice plays from its own process, so with it
        the orb pulses steadily instead (decision 15)."""
        from vesper.core import voices

        tap = self.levels.offer if voices.chosen() != voices.DEFAULT else None
        return voices.open_speaker(tap=tap)

    def voice_changed(self) -> None:
        """The owner chose another voice (the Voices view): the next line is said in it. A line
        being said now is never cut off for it."""
        self._stale = True

    def stop(self) -> None:
        stop = getattr(self._sapi, "stop", None)
        if stop is not None:
            stop()

    def close(self) -> None:
        if self._sapi is not None:
            with contextlib.suppress(Exception):
                self._sapi.close()
            self._sapi = None


def ready(*, wake: bool = False) -> str | None:
    """Why voice cannot run here, or None: the pinned speech-to-text files and faster-whisper;
    with ``wake``, the pinned wake-word files and openWakeWord as well. (No sound device: the
    page brings the audio.)"""
    from vesper.core.speech import verify_models

    try:
        import faster_whisper  # noqa: F401 - only whether the optional group is installed
    except ImportError:
        return "the voice packages are not installed (pip install -e .[voice])"
    if wake:
        try:
            import openwakeword  # noqa: F401 - the same, for the wake word
        except ImportError:
            return "the wake-word package is not installed (pip install -e .[voice])"
    problems = verify_models(("stt", "wakeword") if wake else ("stt",))
    return "; ".join(problems) + " (vesper voice setup)" if problems else None


class PageConversation(Conversation):
    """``Conversation`` for the page. With ``wake_mode`` off it never listens for a wake word
    (the click wakes it) and going to sleep turns the page's microphone off. With it on (the
    "Listen for hey vesper" switch), asleep is ``vesper voice``'s own: the wake word and
    spotting, from ``Conversation._asleep``, and going to sleep goes back to that."""

    def __init__(self, *args: Any, on_sleep: Callable[[], None], wake_mode: bool = False,
                 **kwargs: Any) -> None:  # fmt: skip
        super().__init__(*args, **kwargs)
        self._on_sleep = on_sleep
        self.wake_mode = wake_mode

    def _asleep(self) -> None:
        if self.wake_mode:
            super()._asleep()
        else:
            self._on_sleep()

    def sleep(self, said: str = "") -> None:
        super().sleep(said)
        if not self.wake_mode:
            self._on_sleep()


class PageVoice:
    """The page's one voice conversation: started by the microphone button (awake) or by the
    "Listen for hey vesper" switch (asleep, waking on the wake word), fed by the page's posts,
    and ended by the button, by the switch turned off, or, without the switch, by "go to sleep"
    or two quiet minutes."""

    def __init__(self, app: Any, *, transcriber_factory: Callable[[], Any] | None = None,
                 speaker_factory: Callable[[], Any] | None = None,
                 wake_factory: Callable[[], Any] | None = None) -> None:  # fmt: skip
        self.app = app
        self._transcriber_factory = transcriber_factory
        self._transcriber: Any = None
        self._wake_factory = wake_factory
        self._wake: Any = None  # the pinned wake-word models, loaded when the switch is first on
        self._loading_wake = threading.Lock()
        self._loading_stt = threading.Lock()
        self.speaker = PageSpeaker(app.hub.publish, speaker_factory=speaker_factory)
        self.microphone: PageMicrophone | None = None
        self.runner: Any = None
        self.chat: PageConversation | None = None
        self.state = "off"  # off | loading | standby (the wake word) | listening
        self.wake_mode = False  # the page's switch: never remembered across page loads
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._announcing = threading.Event()  # the microphone is muted while it is set
        self._announce_lock = threading.Lock()
        self.levels = Levels(app.hub.publish, dir="in")  # the microphone's, for the orb

    def _brief(self) -> str:
        """The day when the page hears "brief me" (core/alarms.give_briefing), traced."""
        from vesper.core.alarms import give_briefing

        session = getattr(getattr(self.app, "runner", None), "session", None)
        return give_briefing(getattr(session, "writer", None), entry_point="ui_voice")

    def _note(self, noted: Any) -> str:
        """S12's note heard on the page, kept in the inbox and traced by the page's writer."""
        from vesper.core import capture

        session = getattr(getattr(self.app, "runner", None), "session", None)
        return capture.keep(noted, writer=getattr(session, "writer", None),
                            entry_point="ui_voice")  # fmt: skip

    def _rate(self, verdict: int) -> str:
        """ "good answer", "thumbs down" heard on the page (core/feedback.py): the page's newest
        request, typed or spoken, within ten minutes. Read on a connection of this thread's own,
        so a request waiting at the gate on the session thread never holds it up."""
        from vesper.core import feedback

        session = getattr(getattr(self.app, "runner", None), "session", None)
        return feedback.rate_latest(
            verdict, writers=[session.writer] if session is not None else [],
            store=getattr(session, "store", None), entry_points=("ui", "ui_voice"), via="voice",
        )  # fmt: skip

    def announce(self, text: str) -> None:
        """Say ``text`` aloud now, whatever the replies switch says: a reminder falling due
        (``core/alarms.py``), which the owner asked to hear. Windows' own voice, on this machine;
        a listening microphone is muted while it is said and drained after the room's echo, so
        the reminder is never heard back as a request."""
        with self._announce_lock:
            self._announcing.set()
            try:
                factory = self.speaker._factory
                if factory is None:
                    from vesper.core.voices import open_speaker as factory
                voice = factory()
                self.app.hub.publish({"type": "speaking", "on": True})
                try:
                    voice.say(text)
                finally:
                    self.app.hub.publish({"type": "speaking", "on": False})
                    with contextlib.suppress(Exception):
                        voice.close()
            finally:
                time.sleep(ECHO_TAIL_S)
                microphone = self.microphone
                if microphone is not None:
                    microphone.drain()
                self._announcing.clear()

    def _say_state(self, state: str, detail: str = "") -> None:
        self.state = state
        self.app.hub.publish({"type": "voice", "state": state, "detail": detail,
                              "wake": self.wake_mode})  # fmt: skip

    # ------------------------------------------------------------ the page's calls
    def start(self) -> tuple[int, dict[str, Any]]:
        """The microphone button: a conversation, awake at once. Pressed while vesper listens
        for the wake word, it wakes it, as saying "hey vesper" would."""
        with self._lock:
            chat = self.chat
            if self.state == "standby" and chat is not None:
                chat.wake_up()
                return 200, {"state": "listening"}
            if self.state in ("loading", "listening", "standby"):
                return 200, {"state": self.state}
            return self._begin(awake=True)

    def wake(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        """The "Listen for hey vesper" switch (decision 11). On: the microphone stays live to
        127.0.0.1 and vesper wakes on its wake word. Off: the microphone is turned off."""
        on = body.get("on")
        if not isinstance(on, bool):
            return 400, {"error": "on is true or false"}
        if not on:
            return self.stop()
        with self._lock:
            if self._wake is None and self._wake_factory is None:
                why = ready(wake=True)
                if why:
                    return 409, {"error": f"the wake word is not set up here: {why}"}
            self.wake_mode = True
            if self.state in ("loading", "listening", "standby"):
                # A conversation is already going: from now on it sleeps to the wake word.
                threading.Thread(target=self._arm, name="vesper-ui-wake", daemon=True).start()
                return 202, {"state": self.state, "wake": True}
            return self._begin(awake=False)

    def _begin(self, *, awake: bool) -> tuple[int, dict[str, Any]]:
        if self._transcriber is None and self._transcriber_factory is None:
            why = ready()
            if why:
                self.wake_mode = False
                return 409, {"error": f"voice is not set up here: {why}"}
        self.microphone = PageMicrophone()
        self._say_state("loading")
        self._thread = threading.Thread(target=self._converse, args=(self.microphone, awake),
                                        name="vesper-ui-voice", daemon=True)  # fmt: skip
        self._thread.start()
        return 202, {"state": "loading"}

    def feed(self, data: bytes) -> tuple[int, dict[str, Any]]:
        microphone = self.microphone
        if microphone is None or microphone.closed or self.state not in ("listening", "standby"):
            return 409, {"error": "not listening", "state": self.state}
        if len(data) > MAX_CHUNK:
            return 413, {"error": f"at most {MAX_CHUNK} bytes of audio in one post"}
        frames = microphone.feed(data)
        if self.state == "listening":  # what the orb moves with; never while only spotting
            import numpy as np

            self.levels.offer(np.frombuffer(data[: len(data) // 2 * 2], dtype="<i2"))
        return 200, {"frames": frames}

    def stop(self) -> tuple[int, dict[str, Any]]:
        self.wake_mode = False  # the microphone off is the switch off
        chat = self.chat
        if chat is not None:
            chat.wake_mode = False
        microphone = self.microphone
        if microphone is not None:
            microphone.close()
        if self.runner is not None:
            self.runner.cancel(every=False)  # a task half done is left at its current step
        return 200, {"state": "off"}

    def speak(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        on = body.get("on")
        if not isinstance(on, bool):
            return 400, {"error": "on is true or false"}
        self.speaker.aloud = on
        return 200, {"aloud": on}

    def control(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        """Pause, resume or cancel the voice tasks from the page (as saying it would)."""
        action, every = body.get("action"), body.get("every") is True
        if self.runner is None or action not in ("pause", "resume", "cancel"):
            return 400, {"error": "pause, resume or cancel, while voice is on"}
        changed = getattr(self.runner, action)(every)
        return 200, {"tasks": len(changed)}

    # ------------------------------------------------------------ the conversation
    def transcriber(self) -> Any:
        """The pinned faster-whisper, loaded once and shared with the phone's push-to-talk
        (``api/talk.py``, 2026-10-19): one model in memory, one microphone at a time."""
        with self._loading_stt:
            if self._transcriber is None:
                factory = self._transcriber_factory
                if factory is None:
                    from vesper.core.speech import open_transcriber as factory
                self._transcriber = factory()
            return self._transcriber

    def _wake_scorer(self) -> Any:
        """The wake-word models, loaded once (each file checked against its pin first)."""
        with self._loading_wake:
            if self._wake is None:
                factory = self._wake_factory
                if factory is None:
                    from vesper.core.voice import WakeWord as factory
                self._wake = factory()
            return self._wake

    def _arm(self) -> None:
        """Give a running conversation the wake word (the switch turned on while it was going)."""
        try:
            scorer = self._wake_scorer()
        except Exception as error:  # noqa: BLE001 - said on the page; the click still works
            self.wake_mode = False
            self.app.hub.publish({"type": "notice", "title": "No wake word",
                                  "body": f"{type(error).__name__}: {error}"})  # fmt: skip
            return
        chat = self.chat
        if chat is not None and self.wake_mode:
            chat.wake, chat.threshold = scorer, scorer.threshold
            chat.wake_mode = True

    def _shown(self, state: str) -> None:
        """The conversation's own state, as the page shows it: asleep with the switch on is
        "standby" (the microphone is still live, listening for the wake word)."""
        chat = self.chat
        if state == "listening":
            self._say_state("listening")
        elif state == "sleeping" and chat is not None and chat.wake_mode:
            self._say_state("standby")

    def _converse(self, microphone: PageMicrophone, awake: bool = True) -> None:
        from vesper.core import conversation as talk
        from vesper.core.multitask import split

        hub = self.app.hub
        speaking = runner = None
        try:
            transcriber = self.transcriber()
            wake = self._wake_scorer() if self.wake_mode else NoWakeWord()
            speaking = talk.SpeechQueue(self.speaker)
            microphone.muted = lambda: (
                (self.speaker.aloud and speaking.busy()) or self._announcing.is_set()
            )
            box = talk.QuestionBox(speaking.say_and_wait)  # never asked: questions go to the page

            def run_step(session: Any, step: str, task: Any) -> Any:
                if not self.speaker.aloud:
                    return self.app.run_heard(step, heard=task.heard)
                # Spoken replies on: a model's answer is said as it is written (shown already).
                stream = talk.SpokenStream(lambda line: speaking.say(line, show=False))
                try:
                    return self.app.run_heard(step, heard=task.heard, on_text=stream.feed)
                finally:
                    stream.finish()
                    task.streamed = stream.said

            runner = self.runner = talk.TaskRunner(
                lambda: contextlib.nullcontext(None), run_step,
                say=speaking.say, split=lambda session, words: list(split(words).steps),
                ask_yes_no=lambda question: hub.ask("heard", {"text": question}) is True,
                workers=1, on_change=self._tasks,
            ).start()  # fmt: skip
            from vesper.core import capture as capturing

            owner = None
            # The wake word is heard here, or S12 keeps the last 90 seconds: both need to know
            # the owner's voice (a note keeps only theirs).
            if self.wake_mode or capturing.is_on():
                from vesper.core import speaker_id, voices

                owner, _ = speaker_id.load_check(voice=voices.chosen())
            chat = self.chat = PageConversation(
                microphone, wake=wake, transcriber=transcriber, speech=speaking,
                runner=runner, box=box, on_sleep=microphone.close, wake_mode=self.wake_mode,
                owner=owner,
                on_heard=lambda text, confidence: hub.publish(
                    {"type": "heard", "text": text, "confidence": round(confidence, 2)}),
                # A wake that did not happen, said on the page in numbers only (2026-10-18): the
                # owner saw nothing at all when one was refused.
                on_not_owner=lambda verdict: hub.publish(
                    {"type": "wake_miss", "why": "voice", "owner": round(verdict.score, 2),
                     "threshold": round(verdict.threshold, 2)}),
                on_wake_miss=lambda peak: hub.publish(
                    {"type": "wake_miss", "why": "words", "score": round(peak, 2)}),
                show=lambda state, detail: self._shown(state),
                mute_while_speaking=False,  # the microphone mutes itself
                briefing=self._brief, rate=self._rate,
                capture=capturing.for_front_door(owner), note=self._note,
            )  # fmt: skip
            chat.awake = awake
            chat.last_heard = chat.clock()
            self._say_state("listening" if awake else "standby")
            chat.run(should_stop=lambda: microphone.closed)
        except Exception as error:  # noqa: BLE001 - said on the page; the server lives on
            self.wake_mode = False
            self._say_state("off", f"{type(error).__name__}: {error}")
            return
        finally:
            microphone.close()
            if runner is not None:
                runner.stop(timeout=2.0)
            if speaking is not None:
                speaking.close()
            self.runner = None
            self.chat = None
        self.wake_mode = False
        self._say_state("off")

    def _tasks(self, tasks: list[Any]) -> None:
        self.app.hub.publish({"type": "tasks", "tasks": [
            {"id": t.id, "words": t.words, "state": t.state, "now": t.describe(),
             "held": not t.go.is_set()}  # fmt: skip
            for t in tasks if not t.finished
        ]})  # fmt: skip
