"""Retroactive capture (signature capability S12): "vesper, note what I just said".

While voice is listening, the last ``SECONDS`` (90) of what the microphone heard sit in memory,
so the thought said before you knew you wanted it kept can still be kept.

Z4 was the owner's to decide; on 2026-11-20 they handed it to the builder, who chose **yes, with
these limits** (``documents/retroactive-capture.md``):

- **Off until the owner types ``vesper voice capture on``**, which refuses without the owner's
  voiceprint and the owner check on (``vesper voice enroll``, ``vesper voice owner on``).
- **Memory only.** The audio never reaches disk (tested: nothing opens a file for writing, and
  this module imports no sound-file library). What vesper says is never in it (the listener drops
  the microphone while vesper speaks, before the buffer sees a block).
- **Cleared** when vesper goes to sleep, after every note, when the owner says "forget what I
  just said", and within ``SWITCH_EVERY_S`` of being switched off.
- **Nothing is transcribed unless asked**, and then **only the owner's own voice**: the request
  that asked must pass the owner check, the audio before it is cut into phrases by loudness,
  each phrase's voice is compared with the request's, and only the owner's are transcribed.
  Other people's words are never transcribed, kept or sent. A phrase too short to tell whose
  it is is left out and counted.
- The note is kept in the inbox (``memory/inbox.py``: encrypted, CRITICAL masked, runs nothing
  until the owner presses Run), with one content-free trace row (``maintenance.voice_note``) whose
  id the note carries, so ``vesper forget`` reaches it.
"""

import collections
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

SECONDS = 90
RATE = 16000
FRAME = 1280  # 80 ms, the listener's block
SWITCH_EVERY_S = 5.0  # how often the buffer reads the switch: off takes effect within this
GAP_FRAMES = 8  # 640 ms of quiet ends a phrase
PAD_FRAMES = 3  # 240 ms kept either side of a phrase, so its first and last words are whole
MIN_SPEECH_FRAMES = 4  # under 320 ms of speech is a cough or a click, not a phrase
MIN_JUDGE_S = 0.8  # under this a voice cannot be told: left out, counted
JOIN_S = 0.4  # the quiet put between the owner's phrases for the transcriber
# A phrase is the owner's when its voice is at least this close (cosine) to the request that asked
# for the note. Set on four synthetic stand-ins and reported on two held out
# (documents/retroactive-capture.md); never tuned on the owner's own voice.
SAME_VOICE = 0.50

_TRIM = re.compile(r"[^\w\s']")
_NOTE = re.compile(
    r"^(?:please\s+|can\s+you\s+|could\s+you\s+)?"
    r"(?:(?:note|save|keep|capture|remember)(?:\s+down)?|write\s+down|jot\s+down)\s+"
    r"(?:what\s+i\s+(?:just\s+)?(?:said|was\s+saying|told\s+you))(?:\s+please)?$"
    r"|^(?:please\s+)?(?:save|keep|note)\s+that\s+thought(?:\s+please)?$"
    r"|^(?:please\s+)?(?:note|write|jot)\s+that\s+down(?:\s+please)?$"
)
_FORGET = re.compile(
    r"^(?:please\s+)?(?:forget|clear|delete|erase|drop)\s+"
    r"(?:what\s+i\s+(?:just\s+)?said|what\s+you\s+(?:just\s+)?heard)(?:\s+please)?$"
)


def asked(text: str) -> str | None:
    """ "note" or "forget" when the whole utterance asks for it, else None (a request)."""
    said = " ".join(_TRIM.sub(" ", text.lower()).split())
    if _NOTE.match(said):
        return "note"
    if _FORGET.match(said):
        return "forget"
    return None


# ------------------------------------------------------------------ the owner's switch
class CaptureRefused(RuntimeError):
    """Switching capture on without what it needs; the message says what to type."""


def _voiceprint() -> Any:
    from vesper.core import speaker_id

    return speaker_id.load(key=speaker_id.store_key())


def is_on() -> bool:
    from vesper.core import voice

    return voice.load_settings().get("capture") is True


def set_on(on: bool) -> None:
    """``vesper voice capture on|off``. On needs the voiceprint with the owner check on, because
    only the owner's voice may be noted."""
    from vesper.core import voice

    if on:
        voiceprint = _voiceprint()
        if voiceprint is None:
            raise CaptureRefused("it notes only your voice, so it needs your voiceprint first: "
                                 "`vesper voice enroll`")  # fmt: skip
        if not getattr(voiceprint, "wake_check", False):
            raise CaptureRefused("it notes only your voice, so the owner check must be on: "
                                 "`vesper voice owner on`")  # fmt: skip
    settings = voice.load_settings()
    settings["capture"] = bool(on)
    voice.save_settings(settings)


# ------------------------------------------------------------------ the buffer
class Recent:
    """The last ``seconds`` of blocks the listener read, in memory only.

    ``total`` counts every sample ever added (a position); ``mark_back`` and ``before`` use it to
    leave out what came after a point (the phrase that asked for the note)."""

    def __init__(self, seconds: float = SECONDS, *, switch: Callable[[], bool] | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:  # fmt: skip
        self.cap = int(seconds * RATE)
        self._switch = switch if switch is not None else is_on
        self._clock = clock
        self._lock = threading.Lock()
        self._blocks: collections.deque[Any] = collections.deque()
        self._held = 0  # samples in the deque
        self.total = 0
        self._active = True
        self._checked = clock()

    def add(self, block: Any) -> None:
        import numpy as np

        now = self._clock()
        if now - self._checked >= SWITCH_EVERY_S:
            self._checked = now
            active = bool(self._switch())
            if not active:
                self.clear()
            self._active = active
        if not self._active:
            return
        kept = np.array(block, dtype=np.int16, copy=True).reshape(-1)  # never the device's buffer
        with self._lock:
            self._blocks.append(kept)
            self._held += len(kept)
            self.total += len(kept)
            while self._blocks and self._held - len(self._blocks[0]) >= self.cap:
                self._held -= len(self._blocks.popleft())

    def clear(self) -> None:
        with self._lock:
            self._blocks.clear()
            self._held = 0
            self.total = 0

    @property
    def seconds(self) -> float:
        return self._held / RATE

    def mark_back(self, samples: int) -> int:
        """The position ``samples`` before now: where a phrase of that length began."""
        return max(0, self.total - int(samples))

    def after(self, mark: int) -> Any:
        """A copy of what is held from position ``mark`` on (int16): the asking phrase."""
        import numpy as np

        with self._lock:
            if not self._blocks:
                return np.zeros(0, dtype=np.int16)
            audio = np.concatenate(list(self._blocks))
            start = self.total - self._held
        return audio[max(0, min(len(audio), mark - start)) :].copy()

    def before(self, mark: int) -> Any:
        """A copy of what is held before position ``mark`` (int16)."""
        import numpy as np

        with self._lock:
            if not self._blocks:
                return np.zeros(0, dtype=np.int16)
            audio = np.concatenate(list(self._blocks))
            start = self.total - self._held
        return audio[: max(0, min(len(audio), mark - start))].copy()


def for_front_door(owner: Any) -> Recent | None:
    """The buffer a front door feeds, or None: capture off, or no owner check to tell voices."""
    if owner is None or not is_on():
        return None
    return Recent()


# ------------------------------------------------------------------ noting
@dataclass(frozen=True, slots=True)
class Noted:
    text: str  # only the owner's phrases, as heard
    seconds: float  # of audio held when asked
    phrases: int
    owners: int
    others: int  # another voice: never transcribed
    unsure: int  # too short to tell whose: left out
    transcribed_s: float
    elapsed_ms: float
    refused: bool = False  # the request that asked was not in the owner's voice: nothing noted

    def as_counts(self) -> dict[str, Any]:
        return {"seconds": round(self.seconds, 1), "phrases": self.phrases, "owners": self.owners,
                "others": self.others, "unsure": self.unsure,
                "transcribed_s": round(self.transcribed_s, 1), "words": len(self.text.split()),
                "elapsed_ms": round(self.elapsed_ms), "refused": self.refused}  # fmt: skip


def phrases(audio: Any, speech_from: float) -> list[tuple[int, int]]:
    """Speech in ``audio`` (int16) as (start, end) sample spans: loud blocks, joined across
    quiet shorter than ``GAP_FRAMES``, padded by ``PAD_FRAMES``; too little speech is dropped."""
    import numpy as np

    count = len(audio) // FRAME
    if count == 0:
        return []
    blocks = np.asarray(audio[: count * FRAME], dtype=np.float32).reshape(count, FRAME)
    loud = np.sqrt(np.mean(np.square(blocks), axis=1)) >= speech_from
    spans: list[list[int]] = []
    for index in np.flatnonzero(loud):
        if spans and index - spans[-1][1] <= GAP_FRAMES:
            spans[-1][1] = int(index)
            spans[-1][2] += 1
        else:
            spans.append([int(index), int(index), 1])
    return [(max(0, a - PAD_FRAMES) * FRAME, min(count, b + 1 + PAD_FRAMES) * FRAME)
            for a, b, speech in spans if speech >= MIN_SPEECH_FRAMES]  # fmt: skip


def loud(audio: Any, speech_from: float) -> Any:
    """Only the blocks of ``audio`` (int16) at or above ``speech_from``, as float samples: a
    voice is told from its speech, never from the room's quiet between words (measured: the
    quiet in a phrase pulled the owner's own score down by about 0.2)."""
    import numpy as np

    count = len(audio) // FRAME
    blocks = np.asarray(audio[: count * FRAME], dtype=np.float32).reshape(count, FRAME)
    kept = blocks[np.sqrt(np.mean(np.square(blocks), axis=1)) >= speech_from]
    return kept.reshape(-1) / 32768.0


def note(audio: Any, transcriber: Any, owner: Any, *, speech_from: float,
         reference: Any) -> Noted:  # fmt: skip
    """The owner's own words in ``audio`` (int16, 16 kHz), and counts of what was left out.

    ``reference`` is the request that asked for the note (int16): heard a moment ago, in the
    same room, through the same microphone. It must pass the owner check itself, or nothing is
    noted (someone else saying "note what I just said" never gets their own words kept as the
    owner's). Each earlier phrase is kept only when its voice is as close to the request's as
    ``SAME_VOICE``: compared with the enrolled voiceprint alone, other voices scored above the
    owner on free speech (synthetic, documents/retroactive-capture.md)."""
    import numpy as np

    started = time.perf_counter()
    found = phrases(audio, speech_from)
    asked = loud(reference, speech_from)
    voice = owner.voice_of(asked) if len(asked) >= MIN_JUDGE_S * RATE else None
    if voice is None or not owner.wake(asked).accepted:
        return Noted("", len(audio) / RATE, len(found), 0, 0, len(found), 0.0,
                     (time.perf_counter() - started) * 1000, refused=True)  # fmt: skip
    mine: list[Any] = []
    others = unsure = 0
    for start, end in found:
        speech = loud(audio[start:end], speech_from)
        other = owner.voice_of(speech) if len(speech) >= MIN_JUDGE_S * RATE else None
        if other is None:
            unsure += 1
        elif float(np.asarray(voice) @ np.asarray(other)) >= SAME_VOICE:
            mine.append(np.asarray(audio[start:end], dtype=np.float32) / 32768.0)
        else:
            others += 1
    text, transcribed = "", 0.0
    if mine:
        gap = np.zeros(int(JOIN_S * RATE), dtype=np.float32)
        joined = np.concatenate([part for samples in mine for part in (samples, gap)][:-1])
        transcribed = len(joined) / RATE
        text = transcriber.transcribe(joined, prompt=False).text.strip()  # as said, no vocabulary
        del joined
    del mine
    return Noted(text, len(audio) / RATE, len(found), len(found) - others - unsure, others,
                 unsure, transcribed, (time.perf_counter() - started) * 1000)  # fmt: skip


# ------------------------------------------------------------------ keeping a note
def record(noted: Noted, *, kept: bool, capture_id: int | None, entry_point: str,
           trace_id: str | None = None) -> Any:  # fmt: skip
    """One content-free row per note asked for: counts only, never a word heard."""
    from vesper.core.enums import Outcome, ResolutionPath, SideEffectLevel
    from vesper.memory.traces import TraceRecord, new_trace_id

    return TraceRecord(
        id=trace_id or new_trace_id(),
        entry_point=entry_point,
        raw_text="voice note",  # never what was said
        resolution_path=ResolutionPath.NONE,
        propensity=1.0,
        executed="maintenance.voice_note",
        side_effect_level=SideEffectLevel.FILESYSTEM_READ,  # writes only vesper's own inbox
        params_json={**noted.as_counts(), "kept": kept, "capture_id": capture_id},
        outcome=Outcome.EXECUTED,
        latency_ms_total=round(noted.elapsed_ms),
        decision_detail={"route_reason": "asked to note what was just said (S12)"},
    )


def _masked(text: str) -> tuple[str, str]:
    """(the words with CRITICAL values masked and secrets redacted, their sensitivity)."""
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    redactor = Redactor()
    verdict = EgressGate(redactor).classify(text)
    return redactor.redact(verdict.mask_critical(text)), str(verdict.level)


def keep(noted: Noted, *, writer: Any = None, entry_point: str = "voice") -> str:
    """Keep the note in the inbox and write its row; returns what to say (counts, never words:
    someone may be listening)."""
    if noted.refused:
        if writer is not None:
            writer.submit(record(noted, kept=False, capture_id=None, entry_point=entry_point))
        return "That didn't sound like your voice, so I noted nothing."
    left_out = []
    if noted.others:
        left_out.append(f"{noted.others} in another voice")
    if noted.unsure:
        left_out.append(f"{noted.unsure} too short to tell whose")
    rest = f" I left out {' and '.join(left_out)}." if left_out else ""
    if not noted.text:
        if writer is not None:
            writer.submit(record(noted, kept=False, capture_id=None, entry_point=entry_point))
        heard = "nothing" if not noted.phrases else "nothing in your voice"
        return f"I heard {heard} in the last {round(noted.seconds)} seconds, so I noted nothing." \
            + rest  # fmt: skip
    from vesper.memory import inbox
    from vesper.memory.traces import new_trace_id

    words, sensitivity = _masked(noted.text)
    trace_id = new_trace_id()
    with inbox.InboxStore(key=inbox.store_key()) as store:
        item, _ = store.add(f"voice-{trace_id}", "note", words, device="voice",
                            sensitivity=sensitivity, trace_id=trace_id)  # fmt: skip
    row = record(noted, kept=True, capture_id=item.id, entry_point=entry_point, trace_id=trace_id)
    if writer is not None:
        writer.submit(row)
    count = len(noted.text.split())
    return f"Noted {count} word{'s' if count != 1 else ''}; it's in your inbox.{rest}"
