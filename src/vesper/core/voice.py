"""The voice front end's logic: wake word, one utterance, read-back, spoken answers (Phase 4).

A spoken request is an ordinary request with ``entry_point = voice``: the same ``run_request``,
the same gates, the same trace. What differs is how questions are put (spoken, answered by
voice) and one rule the gate itself enforces (``safety/confirm.SPOKEN_ENTRY_POINTS``): an
IRREVERSIBLE or ALWAYS_CONFIRM decision is never confirmed by a spoken yes.

Nothing here touches a device. ``frames`` is any iterator of 80 ms blocks of 16 kHz mono
int16 samples (the microphone in ``cli/voice.py``, a list in the tests); the wake-word scorer,
the transcriber and the speaker are injected. **Audio is never stored or sent**: each block is
scored and dropped, an utterance is held in memory only until it is transcribed, and what the
trace records is the transcribed words, exactly as for a typed request.

The listener's always-on work is the wake-word model on each block (openWakeWord, measured in
``documents/phase-4-state-of-the-build.md``); speech-to-text runs only after the wake word.
Neither is on a request's path: the request starts when the words are ready.
"""

import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, replace
from typing import Any, Protocol

from vesper.core.speech import SAMPLE_RATE, Heard, clean_for_speech

FRAME_SAMPLES = 1280  # 80 ms at 16 kHz: openWakeWord's own step
WAKE_THRESHOLD = 0.5  # openWakeWord's recommended default; the owner's models were trained to it
# A transcription whose mean token probability is below this is read back before anything is
# done with it. Chosen from the voice bench (468 synthetic spoken requests, handover 4.8):
# confidence separates mis-hearings poorly, so the cut is where questions stay rare: 0.60 reads
# back 24 of 105 route-changing transcriptions for 30 of 363 good ones (8%); 0.75 would ask
# about 71% of good ones. Safety does not rest on it: every spoken dispatch asks anyway
# (``decide(..., spoken=True)``). To be re-measured on the owner's own voice.
READ_BACK_BELOW = 0.60
SILENCE_RMS = 350  # int16 RMS under which a block counts as silence (a quiet room is ~50-150)
END_SILENCE_MS = 800  # this much silence after speech ends the utterance
NO_SPEECH_MS = 4000  # nothing said this long after the wake word: back to listening
MAX_UTTERANCE_MS = 12_000


class Scorer(Protocol):
    def score(self, frame: Any) -> float: ...
    def reset(self) -> None: ...


class Transcribes(Protocol):
    def transcribe(self, audio: Any) -> Heard: ...


class Says(Protocol):
    def say(self, text: str) -> None: ...


# ------------------------------------------------------------------ the wake word
class WakeWord:
    """openWakeWord over the owner's two models, loaded only after every file is checked."""

    def __init__(self, threshold: float = WAKE_THRESHOLD) -> None:
        from vesper.core import speech

        problems = speech.verify_models(("wakeword",))
        if problems:
            raise speech.SpeechModelError("; ".join(problems))
        from openwakeword.model import Model

        root = speech.models_dir()
        melspec, embedding = (str(root / name) for name in speech.FEATURE_MODELS)
        self._model = Model(
            wakeword_models=[str(root / path) for path in speech.WAKE_WORDS.values()],
            inference_framework="onnx",
            melspec_model_path=melspec,
            embedding_model_path=embedding,
        )
        self.threshold = threshold

    def score(self, frame: Any) -> float:
        scores = self._model.predict(frame)
        return float(max(scores.values())) if scores else 0.0

    def reset(self) -> None:
        self._model.reset()


# ------------------------------------------------------------------ one utterance
def rms(frame: Any) -> float:
    import numpy as np

    samples = np.asarray(frame, dtype=np.float32)
    return float(np.sqrt(np.mean(samples * samples))) if samples.size else 0.0


def utterance(frames: Iterator[Any], *, frame_ms: int = 80) -> Any:
    """The blocks after the wake word until the speaker stops: float32 samples, or None.

    Ends after ``END_SILENCE_MS`` of silence following speech, at ``MAX_UTTERANCE_MS``, or with
    None when nothing is said within ``NO_SPEECH_MS``.
    """
    import numpy as np

    kept: list[Any] = []
    heard_speech = False
    silent_ms = elapsed_ms = 0
    for frame in frames:
        elapsed_ms += frame_ms
        loud = rms(frame) >= SILENCE_RMS
        if loud:
            heard_speech, silent_ms = True, 0
        else:
            silent_ms += frame_ms
        if heard_speech:
            kept.append(frame)
            if silent_ms >= END_SILENCE_MS or elapsed_ms >= MAX_UTTERANCE_MS:
                break
        elif elapsed_ms >= NO_SPEECH_MS:
            return None
    if not heard_speech:
        return None
    audio = np.concatenate([np.asarray(f, dtype=np.int16) for f in kept])
    return audio.astype(np.float32) / 32768.0


# ------------------------------------------------------------------ yes, no, which one
_YES = re.compile(
    r"^(?:yes|yeah|yep|yup|sure|ok(?:ay)?|correct|right|go ahead|do it|please do|confirm(?:ed)?)\b"
)
_NO = re.compile(r"^(?:no|nope|nah|stop|cancel|don'?t|do not|never ?mind|wrong|wait)\b")
_NUMBERS = {"one": 1, "first": 1, "two": 2, "second": 2,
            "three": 3, "third": 3, "1": 1, "2": 2, "3": 3}  # fmt: skip


_WAKE_WORDS = re.compile(r"^[^a-z]*(?:hey[^a-z]+)?vesper(?![a-z])[^a-z]*", re.IGNORECASE)


def strip_wake_word(text: str) -> str:
    """The wake word can reach the transcription: Vesper, convert this -> convert this."""
    return _WAKE_WORDS.sub("", text.strip(), count=1).strip()


def yes_or_no(text: str) -> bool | None:
    """True for a clear yes, False for a clear no, None for anything else (asked again)."""
    words = re.sub(r"[^a-z' ]", " ", text.lower()).split()
    said = " ".join(words)
    if _NO.match(said):
        return False  # "no, go ahead" is a no: a no anywhere first wins
    if _YES.match(said) and not any(w in {"no", "not", "don't", "dont"} for w in words):
        return True
    return None


def number(text: str, most: int) -> int | None:
    for word in re.sub(r"[^a-z0-9 ]", " ", text.lower()).split():
        found = _NUMBERS.get(word)
        if found is not None and 1 <= found <= most:
            return found
    return None


# ------------------------------------------------------------------ the loop
@dataclass(slots=True)
class Turn:
    """One spoken request, as the loop handled it (for the screen and the tests)."""

    heard: Heard
    read_back: bool
    confirmed: bool | None  # the read-back's answer; None when there was none
    reply: str | None  # what was said back; None when nothing was done


class VoiceLoop:
    """Wake word, then one utterance, then ``handle(words)``, then the reply spoken.

    ``handle`` is the request path (``cli/voice.py`` gives it ``run_in_session`` with the
    voice confirmer and chooser). ``on_turn`` shows each turn on screen.
    """

    def __init__(
        self,
        frames: Iterable[Any],
        *,
        wake: Scorer,
        transcriber: Transcribes,
        speaker: Says,
        handle: Callable[[str], str | None],
        on_turn: Callable[[Turn], None] | None = None,
        on_wake: Callable[[], None] | None = None,
        drain: Callable[[], None] | None = None,
        threshold: float = WAKE_THRESHOLD,
    ) -> None:
        self.frames = iter(frames)
        self.wake = wake
        self.transcriber = transcriber
        self.speaker = speaker
        self.handle = handle
        self.on_turn = on_turn
        self.on_wake = on_wake
        self.drain = drain  # forgets what the microphone heard while vesper spoke
        self.pending: str | None = None  # the words being handled, for the gate to read back
        self.threshold = threshold

    def run(self, should_stop: Callable[[], bool] = lambda: False) -> int:
        """Listen until the frames end or ``should_stop()``; returns the turns handled."""
        turns = 0
        for frame in self.frames:
            if should_stop():
                break
            if self.wake.score(frame) < self.threshold:
                continue
            self.wake.reset()  # the wake word's own tail must not wake it again
            if self.on_wake is not None:
                self.on_wake()
            if self.turn() is not None:
                turns += 1
        return turns

    def listen(self) -> Heard | None:
        audio = utterance(self.frames)
        if audio is None:
            return None
        heard = self.transcriber.transcribe(audio)
        del audio  # held only until it was transcribed
        text = strip_wake_word(heard.text)
        return replace(heard, text=text) if text else None

    def say(self, text: str) -> None:
        """Speak, then forget what the microphone heard meanwhile (vesper's own voice)."""
        self.speaker.say(text)
        if self.drain is not None:
            self.drain()

    def turn(self) -> Turn | None:
        heard = self.listen()
        if heard is None:
            return None
        confirmed: bool | None = None
        read_back = heard.confidence < READ_BACK_BELOW
        if read_back:
            confirmed = self.ask_yes_no(f"I heard: {heard.text}. Is that right?")
            if not confirmed:
                self.say("Okay, nothing done.")
                return self._shown(Turn(heard, True, confirmed, None))
        # What the gate reads back: the words, unless the person has just confirmed them.
        self.pending = None if confirmed else heard.text
        try:
            reply = self.handle(heard.text)
        finally:
            self.pending = None
        if reply:
            self.say(reply)
        return self._shown(Turn(heard, read_back, confirmed, reply))

    def ask_yes_no(self, question: str, tries: int = 2) -> bool:
        """A spoken question; anything but a clear yes, twice, is a no."""
        for _ in range(tries):
            self.say(question)
            heard = self.listen()
            answer = yes_or_no(heard.text) if heard is not None else None
            if answer is not None:
                return answer
            question = "Please say yes or no."
        return False

    def _shown(self, turn: Turn) -> Turn:
        if self.on_turn is not None:
            self.on_turn(turn)
        return turn


# ------------------------------------------------------------------ the gate and the chooser
class VoiceConfirm:
    """The confirmation gate's question, spoken. Shows the full plan on screen first.

    Every spoken dispatch reaches here (``decide(..., spoken=True)``): the heard words are read
    back with what will run, so a mis-heard request is caught before it does anything. An
    ``always`` decision never reaches here: the gate declines it for a spoken entry point.
    Should one arrive anyway, it is refused (None) rather than asked.
    """

    def __init__(self, loop: VoiceLoop, show: Callable[[Any], None] | None = None) -> None:
        self.loop = loop
        self.show = show

    def __call__(self, gate: Any) -> bool | None:
        if gate.always:
            return None
        if self.show is not None:
            self.show(gate)
        from vesper.safety.confirm import SPOKEN_REASON

        heard = f"I heard: {self.loop.pending}. " if self.loop.pending else ""
        others = [reason for reason in gate.reasons if reason != SPOKEN_REASON]
        why = f", and it asks first: {others[0]}" if others else ""
        changes = "your files" in " ".join(others) or bool(getattr(gate, "opens", ()))
        undo = (" It can be undone." if gate.reversible else " It cannot be undone.") if (
            changes) else ""  # fmt: skip
        return self.loop.ask_yes_no(
            f"{heard}That runs {spoken_id(gate.capability)}{why}.{undo} Go ahead?"
        )


class VoiceChooser:
    """Two capabilities too close to call: the top three read out, the person says a number."""

    def __init__(self, loop: VoiceLoop) -> None:
        from vesper.core.enums import ResolutionPath

        self.loop = loop
        self.path = ResolutionPath.CLARIFY

    def choose(self, text: str, candidates: Any) -> Any:
        shortlist = list(candidates[:3])
        options = "; ".join(
            f"{i}, {spoken_id(m.spec.id)}" for i, m in enumerate(shortlist, start=1)
        )
        for _ in range(2):
            self.loop.say(f"That could mean more than one thing: {options}. Which one?")
            heard = self.loop.listen()
            if heard is None or yes_or_no(heard.text) is False:
                return None
            picked = number(heard.text, len(shortlist))
            if picked is not None:
                return shortlist[picked - 1]
        return None


# ------------------------------------------------------------------ what is said back
def spoken_id(capability: str) -> str:
    """doc.convert@1.1.0 -> "doc convert"."""
    return capability.split("@", 1)[0].replace(".", " ").replace("_", " ")


def spoken_reply(outcome: Any) -> str:
    """A short spoken version of what happened; the screen shows the rest."""
    status = outcome.status
    execution = outcome.execution
    capability = spoken_id(getattr(execution, "capability_id", "") or "") if execution else ""
    if status == "answered":
        cascade = getattr(outcome.answer, "cascade", None)
        completion = getattr(cascade, "completion", None)
        text = getattr(completion, "text", "") if completion is not None else ""
        return clean_for_speech(text, limit=400) or "The answer is on screen."
    if status == "executed":
        return f"Done{': ' + capability if capability else ''}. The details are on screen."
    if status == "queued":
        return "Started as a job. I will tell you when it finishes."
    if status == "dry_run":
        return "That is what would happen; nothing was done."
    if status in {"needs_input", "ambiguous"}:
        return clean_for_speech(outcome.question or "I need more to go on.", limit=300)
    if status == "declined":
        return clean_for_speech(outcome.reason or "Nothing was done.", limit=300)
    if status in {"no_capability", "unavailable"}:
        return "I cannot do that yet. It is noted on the wish list."
    if status == "nothing_to_do":
        return "There was nothing to change."
    if status == "blocked":
        return "That was not sent: it looked sensitive. The reason is on screen."
    if status == "failed":
        return "That did not work. The reason is on screen."
    return "Done. The details are on screen."


def seconds(samples: int) -> float:
    return samples / SAMPLE_RATE
