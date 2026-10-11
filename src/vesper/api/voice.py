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

**The click is the wake word.** The conversation starts awake when the person turns the
microphone on; when it goes to sleep (two quiet minutes, or "go to sleep") the page turns the
microphone off. No wake-word model runs for the page.

**Every dispatch is asked on the page** (the ``HEARD`` surface): the heard words and the full
plan, Go ahead or No by a click; what always asks is never run from speech. A transcription
heard with low confidence is read back first, as a Yes/No on the page. What vesper says in the
conversation ("On it.", what was found) is shown, and spoken aloud only while the page's switch
is on, by Windows' own local SAPI voice, never the browser's.
"""

import contextlib
import queue
import threading
import time
from collections.abc import Callable
from typing import Any

from vesper.core.conversation import ECHO_TAIL_S, Conversation
from vesper.core.voice import FRAME_SAMPLES

MAX_CHUNK = 65_536  # bytes of audio in one post: about two seconds, far more than the page sends
QUEUE_FRAMES = 200  # 16 s of audio waiting at most; past that the oldest is dropped, never kept


class PageMicrophone:
    """The page's audio, as ``cli/voice.Microphone`` gives the device's: 80 ms frames of 16 kHz
    mono int16, in memory only. A listener that falls behind drops blocks; none is kept."""

    def __init__(self, limit: int = QUEUE_FRAMES) -> None:
        import numpy as np

        self._np = np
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
                continue
            if not self.muted():
                yield frame

    def drain(self) -> None:
        while True:
            try:
                self._frames.get_nowait()
            except queue.Empty:
                return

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
    """What vesper says in the conversation: shown on the page, and spoken aloud by Windows' own
    SAPI voice (``core/speech.Speaker``, local) only while the page's switch is on."""

    def __init__(self, publish: Callable[[dict[str, Any]], None], *, aloud: bool = False,
                 speaker_factory: Callable[[], Any] | None = None) -> None:  # fmt: skip
        self.publish = publish
        self.aloud = aloud
        self._factory = speaker_factory
        self._sapi: Any = None

    def say(self, text: str) -> None:
        self.publish({"type": "said", "text": text})
        if self.aloud:
            if self._sapi is None:
                if self._factory is None:
                    from vesper.core.speech import Speaker

                    self._factory = Speaker
                self._sapi = self._factory()
            self._sapi.say(text)

    def close(self) -> None:
        if self._sapi is not None:
            with contextlib.suppress(Exception):
                self._sapi.close()
            self._sapi = None


def ready() -> str | None:
    """Why voice cannot run here, or None: the pinned speech-to-text files and faster-whisper.
    (No wake-word model and no sound device: the page brings the audio.)"""
    from vesper.core.speech import verify_models

    try:
        import faster_whisper  # noqa: F401 - only whether the optional group is installed
    except ImportError:
        return "the voice packages are not installed (pip install -e .[voice])"
    problems = verify_models(("stt",))
    return "; ".join(problems) + " (vesper voice setup)" if problems else None


class PageConversation(Conversation):
    """``Conversation`` that starts awake and ends when it sleeps: it never listens for a wake
    word (the click is the wake), and going to sleep turns the page's microphone off."""

    def __init__(self, *args: Any, on_sleep: Callable[[], None], **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._on_sleep = on_sleep

    def _asleep(self) -> None:
        self._on_sleep()

    def sleep(self, said: str = "") -> None:
        super().sleep(said)
        self._on_sleep()


class PageVoice:
    """The page's one voice conversation: started by the microphone button, fed by the page's
    posts, stopped by the button, by "go to sleep" or by two quiet minutes."""

    def __init__(self, app: Any, *, transcriber_factory: Callable[[], Any] | None = None,
                 speaker_factory: Callable[[], Any] | None = None) -> None:  # fmt: skip
        self.app = app
        self._transcriber_factory = transcriber_factory
        self._transcriber: Any = None
        self.speaker = PageSpeaker(app.hub.publish, speaker_factory=speaker_factory)
        self.microphone: PageMicrophone | None = None
        self.runner: Any = None
        self.state = "off"
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._announcing = threading.Event()  # the microphone is muted while it is set
        self._announce_lock = threading.Lock()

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
                    from vesper.core.speech import Speaker as factory
                voice = factory()
                try:
                    voice.say(text)
                finally:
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
        self.app.hub.publish({"type": "voice", "state": state, "detail": detail})

    # ------------------------------------------------------------ the page's calls
    def start(self) -> tuple[int, dict[str, Any]]:
        with self._lock:
            if self.state in ("loading", "listening"):
                return 200, {"state": self.state}
            if self._transcriber is None and self._transcriber_factory is None:
                why = ready()
                if why:
                    return 409, {"error": f"voice is not set up here: {why}"}
            self.microphone = PageMicrophone()
            self._say_state("loading")
            self._thread = threading.Thread(target=self._converse, args=(self.microphone,),
                                            name="vesper-ui-voice", daemon=True)  # fmt: skip
            self._thread.start()
        return 202, {"state": "loading"}

    def feed(self, data: bytes) -> tuple[int, dict[str, Any]]:
        microphone = self.microphone
        if microphone is None or microphone.closed or self.state != "listening":
            return 409, {"error": "not listening", "state": self.state}
        if len(data) > MAX_CHUNK:
            return 413, {"error": f"at most {MAX_CHUNK} bytes of audio in one post"}
        return 200, {"frames": microphone.feed(data)}

    def stop(self) -> tuple[int, dict[str, Any]]:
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
    def _converse(self, microphone: PageMicrophone) -> None:
        from vesper.core import conversation as talk
        from vesper.core.multitask import split

        hub = self.app.hub
        speaking = runner = None
        try:
            if self._transcriber is None:
                factory = self._transcriber_factory
                if factory is None:
                    from vesper.core.speech import Transcriber as factory
                self._transcriber = factory()
            speaking = talk.SpeechQueue(self.speaker)
            microphone.muted = lambda: (
                (self.speaker.aloud and speaking.busy()) or self._announcing.is_set()
            )
            box = talk.QuestionBox(speaking.say_and_wait)  # never asked: questions go to the page
            runner = self.runner = talk.TaskRunner(
                lambda: contextlib.nullcontext(None),
                lambda session, step, task: self.app.run_heard(step),
                say=speaking.say, split=lambda session, words: list(split(words).steps),
                ask_yes_no=lambda question: hub.ask("heard", {"text": question}) is True,
                workers=1, on_change=self._tasks,
            ).start()  # fmt: skip
            chat = PageConversation(
                microphone, wake=NoWakeWord(), transcriber=self._transcriber, speech=speaking,
                runner=runner, box=box, on_sleep=microphone.close,
                on_heard=lambda text, confidence: hub.publish(
                    {"type": "heard", "text": text, "confidence": round(confidence, 2)}),
                show=lambda state, detail: None, mute_while_speaking=False,  # the mic mutes
            )  # fmt: skip
            chat.awake = True
            chat.last_heard = chat.clock()
            self._say_state("listening")
            chat.run(should_stop=lambda: microphone.closed)
        except Exception as error:  # noqa: BLE001 - said on the page; the server lives on
            self._say_state("off", f"{type(error).__name__}: {error}")
            return
        finally:
            microphone.close()
            if runner is not None:
                runner.stop(timeout=2.0)
            if speaking is not None:
                speaking.close()
            self.runner = None
        self._say_state("off")

    def _tasks(self, tasks: list[Any]) -> None:
        self.app.hub.publish({"type": "tasks", "tasks": [
            {"id": t.id, "words": t.words, "state": t.state, "now": t.describe(),
             "held": not t.go.is_set()}  # fmt: skip
            for t in tasks if not t.finished
        ]})  # fmt: skip
