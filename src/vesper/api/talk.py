"""Push-to-talk from the paired phone (``ui_remote_voice``, 2026-10-19; decision 13 of
documents/ui-frontend-decision.md, a reversal of decision 12 with the owner's yes).

**Off until the owner types ``vesper remote voice on``** (``api/remote.turn_voice``), and only
for a phone paired over their own tailnet (``api/remote.refusal`` has already let the call in).
Switching remote access off, or on again, turns it off: a phone never regains a microphone
silently.

**A press is one utterance.** The phone's page captures while its button is held (or between two
taps), at most ``MAX_PRESS_S`` a press, turns the sound into 16 kHz 16-bit blocks in its worklet
and posts them to these calls of the phone's own (``/api/talk/``; ``/api/voice/`` stays the
laptop's). When the press ends, the sound is heard by **the same pinned faster-whisper as the
laptop's voice** (``PageVoice.transcriber``) and dropped, and the words go through the
conversation's own rules (``core/conversation.Conversation.handle``): "okay" does nothing, "good
answer" rates the phone's newest request, "wait", "cancel" and "what are you doing" reach the
phone's spoken tasks, "brief me" gives the day; anything else is a task, split into steps by
``core/multitask``, each a ``ui_remote_voice`` request on the session thread, put on the phone
with the words heard (``safety/confirm.PHONE_HEARD``: every dispatch asks, and what always asks
is never run from speech). There is no wake word on a phone and no endpointing: the release is
the end.

**Audio is never stored.** A press's samples wait in memory until it ends, are transcribed, and
are dropped; only the words reach the trace store, as for every request. Nothing in this module
opens a file or a socket (tested). **One microphone at a time** (``App.microphones``): a press is
refused while the laptop's microphone is live, and the laptop's while a press is. A phone that
stops posting for ``STALE_S`` is taken as gone and its press dropped unheard. What vesper says
back is shown on every page and never spoken on the laptop: the owner is at the phone.
"""

import contextlib
import threading
import time
from collections.abc import Callable
from typing import Any

from vesper.api.voice import MAX_CHUNK, Levels, NoWakeWord, PageSpeaker
from vesper.core.conversation import Conversation

MAX_PRESS_S = 30.0  # one press, at most (decision 13); the page stops itself at the same mark
STALE_S = 15.0  # a press with no post for this long: the phone went away, nothing is heard
SAMPLE_RATE = 16_000
MAX_PRESS_BYTES = int(MAX_PRESS_S * SAMPLE_RATE) * 2  # 16-bit samples
MIN_PRESS_S = 0.25  # shorter than this is a slip of the thumb: nothing to hear
ENTRY_POINT = "ui_remote_voice"
# The phone's own requests, typed and spoken: what a rating said into the phone rates.
PHONE_ENTRY_POINTS = ("ui_remote", ENTRY_POINT)


class PhoneConversation(Conversation):
    """``Conversation``'s rules, one heard press at a time (``handle``): a phone has no wake word
    and no listening to end, so "go to sleep" only clears what was still to be said."""

    def sleep(self, said: str = "") -> None:
        self.speech.interrupt()
        self.speech.say("Okay.")


class _Pressed:
    """How a press's words were cut from the sound, for the trace: ``voice.Endpoint``'s numbers,
    marked as a press (its length is the press, from the tap to the release)."""

    def __init__(self, cut: Any) -> None:
        self.cut = cut

    def as_trace_detail(self) -> dict[str, Any]:
        return {**self.cut.as_trace_detail(), "push_to_talk": True}


class PhoneTalk:
    """The phone's push-to-talk: the press on show (at most one), and the conversation its words
    go to, made at the first press and kept while ``vesper ui`` runs."""

    def __init__(self, app: Any, *, clock: Callable[[], float] = time.monotonic,
                 stale_s: float = STALE_S, watch: bool = True) -> None:  # fmt: skip
        self.app = app
        self.state = "off"  # off | listening | hearing
        self.heard_model: str | None = None  # the phone's picker, sent with each press
        self.stale_s = stale_s
        self._clock = clock
        self._watching = watch  # a thread per press ends one the phone abandoned (tests: off)
        self._lock = threading.Lock()
        self._press: bytearray | None = None
        self._started = 0.0
        self._fed = 0.0
        self._chat: PhoneConversation | None = None
        self._runner: Any = None
        self._speaking: Any = None
        # The press's loudness for the orbs (decision 15), marked as the phone's: one number.
        self.levels = Levels(app.hub.publish, clock=clock, dir="in", **{"from": "phone"})

    @property
    def live(self) -> bool:
        """Is the phone's microphone on now (one microphone at a time)?"""
        return self.state == "listening"

    def _say_state(self, state: str, detail: str = "") -> None:
        self.state = state
        self._show(state, detail)

    def _show(self, state: str, detail: str = "") -> None:
        """Every page hears it: the phone's button, and the laptop's line that the phone's
        microphone is on (decision 13: both screens say so)."""
        self.app.hub.publish({"type": "talk", "state": state, "detail": detail})

    # ------------------------------------------------------------ the phone's calls
    def start(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        """A press begins: the phone's microphone is live until it ends (``stop``)."""
        from vesper.api import remote
        from vesper.api.server import picked_model

        if not remote.voice_on():
            return 403, {"error": "push-to-talk from the phone is off: vesper remote voice on, "
                                  "typed at the laptop"}  # fmt: skip
        if not self.app.info.get("voice"):
            why = self.app.info.get("voice_why") or "voice is not set up on the laptop"
            return 409, {"error": f"the laptop cannot hear yet: {why}"}
        model, wrong = picked_model(body.get("model"))
        if wrong:
            return 400, {"error": wrong}
        with self.app.microphones:
            if self.state == "listening":
                return 200, {"state": "listening", "max_s": MAX_PRESS_S}
            if self.state == "hearing":
                return 409, {"error": "a moment: the last press is still being heard"}
            if self.app.voice.state in ("loading", "listening", "standby"):
                return 409, {"error": "the laptop's microphone is on: one microphone at a time "
                                      "(turn it off on the laptop's page)"}  # fmt: skip
            with self._lock:
                self._press = bytearray()
                self._started = self._fed = self._clock()
                self.heard_model = model
                self.state = "listening"
            self._show("listening")
        if self._watching:
            threading.Thread(target=self._watch, args=(self._started,),
                             name="vesper-talk-watch", daemon=True).start()  # fmt: skip
        return 202, {"state": "listening", "max_s": MAX_PRESS_S}

    def feed(self, data: bytes) -> tuple[int, dict[str, Any]]:
        """One post's samples (little-endian int16), kept in memory until the press ends."""
        if len(data) > MAX_CHUNK:
            return 413, {"error": f"at most {MAX_CHUNK} bytes of audio in one post"}
        with self._lock:
            press = self._press
            if self.state != "listening" or press is None:
                return 409, {"error": "not listening", "state": self.state}
            room = MAX_PRESS_BYTES - len(press)
            taken = data[: max(0, min(room, len(data))) // 2 * 2]
            press += taken
            self._fed = self._clock()
            full = len(press) >= MAX_PRESS_BYTES
            seconds = round(len(press) / 2 / SAMPLE_RATE, 2)
        if taken:
            import numpy as np

            self.levels.offer(np.frombuffer(taken, dtype="<i2"))
        if full:  # thirty seconds: the press ends here and is heard, as a release would
            self.stop({})
            return 200, {"seconds": seconds, "full": True}
        return 200, {"seconds": seconds}

    def stop(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        """The press ends: heard (on a thread of its own), or dropped with ``cancel``."""
        with self._lock:
            if self.state != "listening" or self._press is None:
                return 200, {"state": self.state}
            press, self._press = bytes(self._press), None
            heard = body.get("cancel") is not True and len(press) >= MIN_PRESS_S * SAMPLE_RATE * 2
            self.state = "hearing" if heard else "off"
        if not heard:
            del press  # never heard, never kept
            self._show("off")
            return 200, {"state": "off"}
        self._show("hearing")
        threading.Thread(target=self._hear, args=(press,), name="vesper-talk-hear",
                         daemon=True).start()  # fmt: skip
        return 202, {"state": "hearing"}

    def control(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        """Pause, resume or cancel the phone's spoken tasks (as saying it would)."""
        action, every = body.get("action"), body.get("every") is True
        if self._runner is None or action not in ("pause", "resume", "cancel"):
            return 400, {"error": "pause, resume or cancel, while the phone has spoken tasks"}
        changed = getattr(self._runner, action)(every)
        return 200, {"tasks": len(changed)}

    def check(self) -> bool:
        """Drop a press the phone stopped posting to (``STALE_S``), and end one past
        ``MAX_PRESS_S``; True once there is no press left to watch."""
        with self._lock:
            if self.state != "listening" or self._press is None:
                return True
            now = self._clock()
            idle, length = now - self._fed, now - self._started
            if idle >= self.stale_s:
                self._press = None  # the phone went away mid-press: nothing is heard
                self.state = "off"
        if idle >= self.stale_s:
            self._show("off", "the phone stopped sending: nothing was heard")
            return True
        if length >= MAX_PRESS_S + 2.0:  # a page that never says the press ended
            self.stop({})
            return True
        return False

    def _watch(self, started: float) -> None:
        wait = threading.Event()
        while not wait.wait(0.5):
            if self._started != started or self.check():
                return

    # ------------------------------------------------------------ hearing a press
    def _hear(self, press: bytes) -> None:
        import numpy as np

        from vesper.core.voice import endpoint, strip_wake_word, tuned_silence

        detail = ""
        try:
            transcriber = self.app.voice.transcriber()
            samples = np.frombuffer(press, dtype="<i2").astype(np.float32) / 32768.0
            del press  # held only until it was transcribed
            heard = transcriber.transcribe(samples)
            cut = _Pressed(endpoint(samples, heard, 0, 0, tuned_silence()))
            del samples
            text = strip_wake_word(heard.text)
            if not text:
                detail = "nothing was heard: hold the button while you speak"
                return
            self.app.hub.publish({"type": "heard", "text": text, "from": "phone",
                                  "confidence": round(heard.confidence, 2)})  # fmt: skip
            self._conversation().handle(text, heard.confidence, cut, spoken=heard)
        except Exception as error:  # noqa: BLE001 - said on the page; the server lives on
            detail = f"{type(error).__name__}: {error}"
        finally:
            self._say_state("off", detail)

    def _conversation(self) -> PhoneConversation:
        """The phone's conversation (rules only) and its one task worker, made once."""
        with self._lock:
            if self._chat is not None:
                return self._chat
            from vesper.core import conversation as talk
            from vesper.core.multitask import split

            hub = self.app.hub
            # What vesper says back is shown on every page, marked as the phone's; never aloud.
            shown = PageSpeaker(lambda event: hub.publish({**event, "from": "phone"}))
            speaking = self._speaking = talk.SpeechQueue(shown)
            runner = self._runner = talk.TaskRunner(
                lambda: contextlib.nullcontext(None),
                lambda session, step, task: self.app.run_heard(
                    step, heard=task.heard, entry_point=ENTRY_POINT, model=self.heard_model),
                say=speaking.say, split=lambda session, words: list(split(words).steps),
                ask_yes_no=lambda question: hub.ask("heard", {"text": question}) is True,
                workers=1, on_change=self._tasks,
            ).start()  # fmt: skip
            self._chat = PhoneConversation(
                (), wake=NoWakeWord(), transcriber=None, speech=speaking, runner=runner,
                box=talk.QuestionBox(speaking.say_and_wait), briefing=self._brief,
                rate=self._rate, mute_while_speaking=False,
            )  # fmt: skip
            return self._chat

    def _brief(self) -> str:
        """The day when the phone hears "brief me" (core/alarms.give_briefing), traced."""
        from vesper.core.alarms import give_briefing

        session = getattr(getattr(self.app, "runner", None), "session", None)
        return give_briefing(getattr(session, "writer", None), entry_point=ENTRY_POINT)

    def _rate(self, verdict: int) -> str:
        """ "good answer" said into the phone: the phone's newest request, typed or spoken,
        within ten minutes (core/feedback.py), read on a connection of this thread's own."""
        from vesper.core import feedback

        session = getattr(getattr(self.app, "runner", None), "session", None)
        return feedback.rate_latest(
            verdict, writers=[session.writer] if session is not None else [],
            store=getattr(session, "store", None), entry_points=PHONE_ENTRY_POINTS, via="voice",
        )  # fmt: skip

    def _tasks(self, tasks: list[Any]) -> None:
        self.app.hub.publish({"type": "tasks", "from": "phone", "tasks": [
            {"id": t.id, "words": t.words, "state": t.state, "now": t.describe(),
             "held": not t.go.is_set()}  # fmt: skip
            for t in tasks if not t.finished
        ]})  # fmt: skip

    def close(self) -> None:
        """At ``vesper ui``'s end: a press dropped, the tasks' worker and the lines stopped."""
        with self._lock:
            self._press = None
        if self._runner is not None:
            self._runner.stop(timeout=2.0)
        if self._speaking is not None:
            self._speaking.close()
