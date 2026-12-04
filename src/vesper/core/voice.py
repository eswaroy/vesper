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
# Lowered from openWakeWord's 0.5 on 2026-10-03 (the owner: "the wake word does not trigger
# easily"), together with the automatic gain below; `vesper voice tune` replaces it with a value
# measured on the owner's own voice and microphone (data/voice/settings.json).
WAKE_THRESHOLD = 0.4
# Two frames in a row this close to the threshold also wake it: a wake word said softly
# scores a little under the threshold for several frames rather than once above it.
NEAR_SHARE = 0.75
# Since 2026-10-16 the model's firing is never enough to wake vesper on its own: the phrase's
# start must also be heard to open with the wake word (``core/conversation._asleep``). On
# synthetic speech the "hey vesper" model scored "hey there" up to 0.985, above the lowest real
# "hey vesper" (0.819), so no score alone separates them; the owner's own "hey vesper" through
# their microphone scored 0.03-0.47 when tuned (data/voice/settings.json, numbers only).
# Automatic gain for the wake-word model only: a quiet microphone is raised towards this level
# (int16 RMS) before scoring, never more than MAX_GAIN times; silence is never amplified.
TARGET_RMS = 3000.0
MAX_GAIN = 6.0
GAIN_FLOOR_RMS = 120.0
# A transcription whose mean token probability is below this is read back before anything is
# done with it. Chosen from the voice bench (468 synthetic spoken requests, handover 4.8):
# confidence separates mis-hearings poorly, so the cut is where questions stay rare: 0.60 reads
# back 24 of 105 route-changing transcriptions for 30 of 363 good ones (8%); 0.75 would ask
# about 71% of good ones. Safety does not rest on it: every spoken dispatch asks anyway
# (``decide(..., spoken=True)``). To be re-measured on the owner's own voice.
READ_BACK_BELOW = 0.60
SILENCE_RMS = 350  # int16 RMS under which a block counts as silence (a quiet room is ~50-150)
# The room's own level, read while listening (``NoiseFloor``, 2026-10-18; the owner: "hey vesper"
# never woke the page). A block counts as speech only when it is NOISE_RATIO times louder than
# the quietest block of the last NOISE_WINDOW_MS, and never below the tuned level. The tuned level
# alone is measured once, in a quiet moment (the owner's is 60, the lowest `vesper voice tune`
# sets): a steady sound above it (a fan, the laptop's own under load) made one endless phrase
# while asleep, and only its first two seconds were ever checked for the wake word. The quietest
# block, not a share of them, and only once a whole window has been heard: one pause in five
# seconds keeps it at the room's level however long someone talks.
NOISE_WINDOW_MS = 5000
NOISE_RATIO = 2.5
# This much quiet after speech ends the utterance. 800 ms until 2026-10-10 (never measured; the
# owner: "it stops listening mid-sentence"). Chosen by `vesper voice bench --pauses` (80 golden
# requests, SAPI, each split at a pause drawn from published conversation data): with the hold
# below, 1000 ms hears 86.2% of paused requests whole when the pause falls at any word (800 ms
# with no hold: 71.2%) and 95.0% when it falls after a word a sentence cannot end on (67.5%), for
# 240 ms more quiet on every finished request (1000 ms is 13 blocks of 80 ms: 1,040 ms); 1200 ms
# gained only 3.8 and 2.5 points more, for 400 ms. No unpaused request was held or split.
END_SILENCE_MS = 1000
NO_SPEECH_MS = 4000  # nothing said this long after the wake word: back to listening
# Raised from 12 s on 2026-10-10, with the hold below: the longest spoken golden request is 8.2 s
# at SAPI's pace (20 words; p99 7.2 s, 320 requests), and a held pause adds up to ~3.4 s, so 12 s
# would turn a cut at a pause into a cut at the cap. Whisper hears up to 30 s at once.
MAX_UTTERANCE_MS = 15_000
# Words a request cannot end on (2026-10-10, the owner: "it stops listening mid-sentence").
# When the words heard end on one, the person paused mid-sentence: listening goes on for up to
# HOLD_MS more quiet, and what they say next is joined to it and transcribed again. Chosen from
# the owner's own requests (counts only, documents/voice-and-awareness-state-of-the-build.md):
# 0 of 241 typed live requests end on one, 55 of 4,191 imported questions (1.3%); 10 of 200
# spoken ones did, and none of those 10 did anything useful. Left out on purpose because
# requests do end on them: "it", "this", "that", "you", "her", "do", "is", "please", "so".
UNFINISHED_TELUGU = frozenset(("మరియు", "కానీ", "లేదా", "కోసం", "గురించి", "అయితే", "ఎందుకంటే", "నా", "ఈ", "ఆ"))
UNFINISHED_WORDS = frozenset((
    "a", "an", "the",  # articles
    "and", "or", "but", "nor",  # conjunctions
    "to", "of", "for", "about", "with", "into", "onto", "from", "in", "on", "at", "by", "as",
    "than", "via",  # prepositions
    "my", "your", "our", "their", "its",  # possessives ("her" is also "call her": left out)
    "if", "because", "unless", "although", "whether",  # a clause still to come
    "um", "uh", "er", "erm", "hmm",  # thinking aloud
))  # fmt: skip
HOLD_MS = 2400
MAX_HOLDS = 2  # a sentence paused in more places than this is handed on as heard
PAUSE_MS = 240  # a quiet run this long between words counts as a pause (for the trace)
# The end of a turn read from the sound (top-tier E2, ``core/turnend``), when its model is loaded:
# asked once a quiet run after speech is TURN_AFTER_MS long; at TURN_DONE or above the request
# ends there, below it listening goes on until TURN_WAIT_MS of quiet (None: END_SILENCE_MS).
TURN_AFTER_MS = 320
TURN_DONE = 0.5
TURN_WAIT_MS: int | None = None


class Scorer(Protocol):
    def score(self, frame: Any) -> float: ...
    def reset(self) -> None: ...


class Transcribes(Protocol):
    def transcribe(self, audio: Any, *, prompt: bool = True) -> Heard: ...


class Says(Protocol):
    def say(self, text: str) -> None: ...


# ------------------------------------------------------------------ the wake word
class Gain:
    """Automatic gain before wake-word scoring: a slowly moving estimate of the speech level
    (only frames louder than ``GAIN_FLOOR_RMS`` count, so silence is never amplified), and a
    gain that brings it towards ``TARGET_RMS``, at most ``MAX_GAIN``. The audio given to
    speech-to-text is not changed."""

    def __init__(self, target: float = TARGET_RMS, most: float = MAX_GAIN) -> None:
        self.target = target
        self.most = most
        self.level = target  # until speech is heard, no gain

    def apply(self, frame: Any) -> Any:
        import numpy as np

        samples = np.asarray(frame, dtype=np.float32)
        loudness = rms(samples)
        if loudness >= GAIN_FLOOR_RMS:
            self.level = 0.9 * self.level + 0.1 * loudness
        gain = min(self.most, max(1.0, self.target / max(self.level, 1.0)))
        if gain == 1.0:
            return frame
        return np.clip(samples * gain, -32768, 32767).astype(np.int16)


def settings_path() -> Any:
    from vesper.core.paths import data_dir

    return data_dir() / "voice" / "settings.json"


def load_settings() -> dict[str, Any]:
    """The owner's voice settings (``vesper voice tune``); empty when never tuned."""
    import json

    try:
        data = json.loads(settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_settings(settings: dict[str, Any]) -> None:
    import json

    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings, indent=2), encoding="utf-8")


def tuned_threshold(default: float = WAKE_THRESHOLD) -> float:
    value = load_settings().get("wake_threshold")
    return float(value) if isinstance(value, int | float) and 0.05 <= value <= 0.95 else default


def recommend_threshold(noise_peak: float, wake_peaks: list[float]) -> tuple[float, str]:
    """A threshold from what was measured: between the loudest score silence or room noise
    reached and the softest wake word, nearer the noise (a missed wake word costs a repeat, a
    false one costs an unwanted "Yes?"). Clamped to [0.15, 0.7]."""
    if not wake_peaks:
        return WAKE_THRESHOLD, "no wake word was heard: the default stays"
    softest = min(wake_peaks)
    if softest <= noise_peak:
        value = max(0.15, min(0.7, softest * 0.9))
        why = (f"your softest wake word ({softest:.2f}) scored no higher than the room "
               f"({noise_peak:.2f}); set to {value:.2f}, expect some false wakes")  # fmt: skip
        return value, why
    value = noise_peak + 0.4 * (softest - noise_peak)
    value = max(0.15, min(0.7, value))
    return value, f"room up to {noise_peak:.2f}, your wake words from {softest:.2f}: {value:.2f}"


def wake_peaks(scores: list[float], floor: float, gap: int = 4) -> list[float]:
    """The peak score of each burst above ``floor`` (one burst per wake word said); bursts
    fewer than ``gap`` frames apart are one."""
    peaks: list[float] = []
    quiet = gap
    for score in scores:
        if score >= floor:
            if quiet < gap and peaks:
                peaks[-1] = max(peaks[-1], score)
            else:
                peaks.append(score)
            quiet = 0
        else:
            quiet += 1
    return peaks


def recommend_silence(room_rms: float, speech_rms: float) -> tuple[float, str]:
    """Where speech starts (int16 RMS), from the quiet room's level and the speaking level:
    twice the room, but never more than half the speech, and within [60, SILENCE_RMS]. A quiet
    microphone otherwise never crosses the fixed level and vesper never hears a request."""
    value = max(60.0, min(float(SILENCE_RMS), room_rms * 2.0))
    if speech_rms > 0:
        value = max(60.0, min(value, speech_rms * 0.5))
    return value, f"room {room_rms:.0f}, speech {speech_rms:.0f}: speech counts from {value:.0f}"


def tuned_silence(default: float = SILENCE_RMS) -> float:
    value = load_settings().get("silence_rms")
    return float(value) if isinstance(value, int | float) and 30 <= value <= 2000 else default


def tune_settings(
    quiet_scores: list[float],
    quiet_rms: list[float],
    spoken_scores: list[float],
    spoken_rms: list[float],
) -> tuple[dict[str, Any], list[str]]:
    """What ``vesper voice tune`` saves, from what it measured (scores and loudness of each 80 ms
    block, first in a quiet room, then while the wake word was said), and why, in lines.

    No wake word heard: the threshold is not changed (only the speech level is saved)."""
    noise_peak = max(quiet_scores, default=0.0)
    peaks = wake_peaks(spoken_scores, floor=noise_peak + 0.03)
    ordered = sorted(quiet_rms)
    room = ordered[int(0.9 * (len(ordered) - 1))] if ordered else 0.0
    loud = sorted(r for r in spoken_rms if r > max(room * 2.0, 60.0))
    speech = loud[len(loud) // 2] if loud else 0.0
    silence, silence_why = recommend_silence(room, speech)
    lines = [f"the room scored up to {noise_peak:.2f}",
             f"heard {len(peaks)} wake word(s)" + (
                 ": " + ", ".join(f"{p:.2f}" for p in peaks) if peaks else ""),
             silence_why]  # fmt: skip
    settings: dict[str, Any] = {"silence_rms": round(silence), "noise_peak": round(noise_peak, 3),
                                "wake_peaks": [round(p, 3) for p in peaks]}  # fmt: skip
    if peaks:
        value, why = recommend_threshold(noise_peak, peaks)
        settings["wake_threshold"] = round(value, 3)
        lines.append(why)
    else:
        lines.append("no wake word was heard, so the wake threshold is unchanged; try again "
                     "closer to the microphone")  # fmt: skip
    return settings, lines


def triggered(score: float, previous: float, threshold: float) -> bool:
    """Above the threshold, or two frames in a row near it (``NEAR_SHARE``)."""
    near = threshold * NEAR_SHARE
    return score >= threshold or (score >= near and previous >= near)


class WakeWord:
    """openWakeWord over the owner's two models, loaded only after every file is checked."""

    def __init__(self, threshold: float | None = None) -> None:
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
        self.threshold = threshold if threshold is not None else tuned_threshold()
        self.gain = Gain()

    def score(self, frame: Any) -> float:
        scores = self._model.predict(self.gain.apply(frame))
        return float(max(scores.values())) if scores else 0.0

    def reset(self) -> None:
        self._model.reset()


# ------------------------------------------------------------------ one utterance
def rms(frame: Any) -> float:
    import numpy as np

    samples = np.asarray(frame, dtype=np.float32)
    return float(np.sqrt(np.mean(samples * samples))) if samples.size else 0.0


class NoiseFloor:
    """The room's level: the quietest block of the last ``NOISE_WINDOW_MS``. Where speech starts
    is ``NOISE_RATIO`` times it, never under the tuned level (``speech_from``). One per listener,
    fed every block it hears, asleep or awake, so a fan that starts, or a laptop that grows loud
    under load, moves where speech starts within the window. Numbers only: no audio is kept."""

    def __init__(self, *, window_ms: int = NOISE_WINDOW_MS, ratio: float = NOISE_RATIO,
                 frame_ms: int = 80) -> None:  # fmt: skip
        import collections

        self.ratio = ratio
        self._recent: collections.deque[float] = collections.deque(
            maxlen=max(1, window_ms // frame_ms)
        )

    def observe(self, loudness: float) -> None:
        self._recent.append(loudness)

    @property
    def level(self) -> float:
        """The room's level now (int16 RMS); 0 until a whole window has been heard."""
        if len(self._recent) < (self._recent.maxlen or 1):
            return 0.0
        return min(self._recent)

    def speech_from(self, tuned: float) -> float:
        """Where speech starts now: the tuned level, or above the room, whichever is higher."""
        return max(tuned, self.ratio * self.level)


def utterance(
    frames: Iterator[Any],
    *,
    frame_ms: int = 80,
    no_speech_ms: int = NO_SPEECH_MS,
    silence_rms: float = SILENCE_RMS,
    end_silence_ms: int = END_SILENCE_MS,
    max_ms: int = MAX_UTTERANCE_MS,
    keep_lead: bool = False,
    floor: NoiseFloor | None = None,
    turn: Callable[[Any], float] | None = None,
    turn_after_ms: int = 0,
    turn_done: float = 0.5,
    turn_wait_ms: int | None = None,
    turn_checks: list[float] | None = None,
) -> Any:
    """The blocks after the wake word until the speaker stops: float32 samples, or None.

    Ends after ``end_silence_ms`` of silence following speech, at ``max_ms``, or with None when
    nothing is said within ``no_speech_ms``. ``silence_rms`` is where speech starts (``vesper
    voice tune`` measures it for a quiet microphone); with ``floor``, it rises above the room's
    own level when that is louder. ``keep_lead`` keeps the quiet before the speech too (a
    sentence's pause, when its rest is joined to what came before).

    With ``turn`` (the chance the speaker has finished, read from the sound: ``core/turnend``),
    once a quiet run after speech reaches ``turn_after_ms`` the audio so far is scored once: at
    ``turn_done`` or above it ends there; below, it waits for ``turn_wait_ms`` of quiet (default
    ``end_silence_ms``). Each score is appended to ``turn_checks`` (numbers only).
    """
    kept: list[Any] = []
    heard_speech = False
    silent_ms = elapsed_ms = 0
    asked = False  # the model was asked in this quiet run
    needed = end_silence_ms
    for frame in frames:
        elapsed_ms += frame_ms
        loudness = rms(frame)
        if floor is not None:
            floor.observe(loudness)
        loud = loudness >= (floor.speech_from(silence_rms) if floor is not None else silence_rms)
        if loud:
            heard_speech, silent_ms, asked, needed = True, 0, False, end_silence_ms
        else:
            silent_ms += frame_ms
        if heard_speech:
            kept.append(frame)
            if turn is not None and not asked and turn_after_ms and silent_ms >= turn_after_ms:
                asked = True
                chance = float(turn(_float(kept)))
                if turn_checks is not None:
                    turn_checks.append(chance)
                if chance >= turn_done:
                    break
                needed = end_silence_ms if turn_wait_ms is None else turn_wait_ms
            if silent_ms >= needed or elapsed_ms >= max_ms:
                break
        elif elapsed_ms >= no_speech_ms:
            return None
        elif keep_lead:
            kept.append(frame)
    if not heard_speech:
        return None
    return _float(kept)


def _float(kept: list[Any]) -> Any:
    import numpy as np

    audio = np.concatenate([np.asarray(f, dtype=np.int16) for f in kept])
    return audio.astype(np.float32) / 32768.0


def unfinished(text: str) -> bool:
    """True when the words heard stop where a sentence cannot: on a word in
    ``UNFINISHED_WORDS`` ("find a paper about"), or trailing off as Whisper writes it ("open the
    downloads folder and...")."""
    stripped = text.strip()
    if stripped.endswith(("...", "…", ",", "-", "—")):
        return True
    if not stripped.isascii() and stripped.rsplit(None, 1)[-1] in UNFINISHED_TELUGU:
        return True
    words = _TOKEN.findall(stripped.lower())
    return bool(words) and words[-1].strip("'") in UNFINISHED_WORDS


@dataclass(frozen=True, slots=True)
class Endpoint:
    """How one spoken request was cut from the sound, for its trace (numbers only, never audio):
    how long it was, its pauses, and whether listening went on after unfinished words."""

    speech_ms: int
    pauses: int  # quiet runs of at least PAUSE_MS between words
    longest_pause_ms: int
    held: int  # times the words ended unfinished and vesper kept listening
    joined: int  # times the person went on during a hold (their words joined to what came before)
    confidence: float
    room_rms: int = 0  # the room's level while it was heard (``NoiseFloor``); 0: not measured
    speech_from: int = 0  # where speech started (int16 RMS): the tuned level or above the room
    turn_checks: int = 0  # times the turn model was asked (``core/turnend``); 0: not used
    turn_waited: int = 0  # ... and heard the turn unfinished, so listening went on
    turn_last: float = 0.0  # its last chance that the turn had ended

    def as_trace_detail(self) -> dict[str, Any]:
        detail = {"speech_ms": self.speech_ms, "pauses": self.pauses,
                  "longest_pause_ms": self.longest_pause_ms, "held": self.held,
                  "joined": self.joined, "confidence": round(self.confidence, 3),
                  "room_rms": self.room_rms, "speech_from": self.speech_from}  # fmt: skip
        if self.turn_checks:
            detail["turn"] = {"checks": self.turn_checks, "waited": self.turn_waited,
                              "last": round(self.turn_last, 3)}  # fmt: skip
        return detail


def pauses(audio: Any, silence_rms: float, frame_ms: int = 80) -> list[int]:
    """The quiet runs between speech in ``audio`` (float32 at 16 kHz), in ms, at least
    ``PAUSE_MS`` long; the quiet before the first word and after the last is not a pause."""
    import numpy as np

    samples = np.asarray(audio, dtype=np.float32) * 32768.0
    step = SAMPLE_RATE * frame_ms // 1000
    loud = [rms(samples[i : i + step]) >= silence_rms for i in range(0, len(samples) - step + 1,
                                                                      step)]  # fmt: skip
    found, quiet, spoke = [], 0, False
    for is_loud in loud:
        if is_loud:
            if spoke and quiet * frame_ms >= PAUSE_MS:
                found.append(quiet * frame_ms)
            spoke, quiet = True, 0
        else:
            quiet += 1
    return found


def hold_for_more(
    frames: Iterator[Any],
    transcriber: Transcribes,
    audio: Any,
    heard: Heard,
    *,
    words: Callable[[Heard], str] = lambda heard: heard.text,
    silence_rms: float = SILENCE_RMS,
    end_silence_ms: int = END_SILENCE_MS,
    hold_ms: int = HOLD_MS,
    frame_ms: int = 80,
    floor: NoiseFloor | None = None,
    turn: Callable[[Any], float] | None = None,
    turn_after_ms: int = 0,
    turn_done: float = 0.5,
    turn_wait_ms: int | None = None,
    turn_checks: list[float] | None = None,
) -> tuple[Any, Heard, int, int]:
    """While the words end ``unfinished``, keep listening for up to ``hold_ms`` more; speech
    that comes back is joined to the audio and everything is transcribed again (Whisper hears a
    whole sentence better than its pieces). Returns (audio, heard, held, joined).

    ``words`` is what is judged (the request without the wake word). With ``hold_ms`` 0, or at
    ``MAX_UTTERANCE_MS``, nothing waits: the words are handed on as heard. ``turn`` and its
    settings are ``utterance``'s; the model judges everything said so far, not the rest alone."""
    import numpy as np

    held = joined = 0
    while hold_ms > 0 and held < MAX_HOLDS and unfinished(words(heard)):
        left = MAX_UTTERANCE_MS - len(audio) * 1000 // SAMPLE_RATE
        if left <= frame_ms:
            break
        held += 1
        whole = None if turn is None else _after(turn, audio)
        more = utterance(frames, frame_ms=frame_ms, no_speech_ms=hold_ms,
                         silence_rms=silence_rms, end_silence_ms=end_silence_ms,
                         max_ms=left, keep_lead=True, floor=floor, turn=whole,
                         turn_after_ms=turn_after_ms, turn_done=turn_done,
                         turn_wait_ms=turn_wait_ms, turn_checks=turn_checks)  # fmt: skip
        if more is None:
            break  # nothing more was said: the words go on as they are
        joined += 1
        audio = np.concatenate([audio, more])
        heard = transcriber.transcribe(audio)
    return audio, heard, held, joined


def quiet_waited(cut: Endpoint, end_silence_ms: int, hold_ms: int, turn_after_ms: int,
                 turn_wait_ms: int | None, turn_done: float) -> int:  # fmt: skip
    """The quiet waited after the last words before the request went on (for its timing): the
    turn model's first check when it heard the turn finished, its longer wait when it did not,
    else the fixed quiet; and the word hold when the words ended unfinished."""
    if cut.turn_checks and cut.turn_last >= turn_done:
        base = turn_after_ms
    elif cut.turn_waited:
        base = end_silence_ms if turn_wait_ms is None else turn_wait_ms
    else:
        base = end_silence_ms
    return base + (hold_ms if cut.held else 0)


def _after(turn: Callable[[Any], float], before: Any) -> Callable[[Any], float]:
    """``turn`` judging what came ``before`` with the rest."""
    import numpy as np

    return lambda more: turn(np.concatenate([before, more]))


def endpoint(audio: Any, heard: Heard, held: int, joined: int, silence_rms: float,
             floor: NoiseFloor | None = None, turn_checks: list[float] | None = None,
             turn_done: float = 0.5) -> Endpoint:  # fmt: skip
    start = floor.speech_from(silence_rms) if floor is not None else silence_rms
    found = pauses(audio, start)
    room = round(floor.level) if floor is not None else 0
    checks = turn_checks or []
    return Endpoint(len(audio) * 1000 // SAMPLE_RATE, len(found), max(found, default=0), held,
                    joined, heard.confidence, room, round(start), len(checks),
                    sum(c < turn_done for c in checks), checks[-1] if checks else 0.0)  # fmt: skip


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


_TOKEN = re.compile(r"[A-Za-z']+")
# How like "vesper" a heard word must be (difflib ratio): "vespa" 0.73, "vespers" 0.92, "vester"
# 0.83 count; "whisper" 0.62, "pepper" 0.67, "best" 0.60 do not.
NEAR_VESPER = 0.72
MAX_WAKE_POSITION = 2  # "hey vesper", "okay vesper": the wake word opens the phrase
_OPENERS = frozenset({"hey", "hi", "hello", "ok", "okay", "yo", "oh", "a", "the"})
# How Whisper, without vesper's vocabulary, hears "vesper" said with an Indian-English accent
# (2026-10-18; Windows' own Indian-English voices, Ravi and Heera: "Vesper" came back "Whisper."
# every time, "Hey Vesper" "He whisper", "Okay Vesper" "Okay, whisper"; with the vocabulary,
# "Vesper." every time). "Whisper" is also the near-miss the check exists to refuse, so these
# count as the wake word only for the owner's enrolled voice (``Conversation._opens_with_wake_word``
# then checks the voice), never for anyone else.
ACCENT_SPELLINGS = ("whisper", "whispers")
MAX_SPELLINGS = 4  # spellings learnt from the owner's takes at enrolment, at most


def after_wake_word(text: str, *, also: Iterable[str] = ()) -> str | None:
    """What follows "vesper" in a phrase heard while asleep: "" for the wake word alone, the
    request for "vesper, open excel", None when the phrase does not open with the wake word.
    ``also``: more words that count as the wake word (the owner's own, said in their voice);
    with them, "he" opens a phrase too ("He whisper" is how "hey vesper" came back)."""
    import difflib

    extra = {word.lower() for word in also}
    openers = _OPENERS | {"he"} if extra else _OPENERS
    tokens = list(_TOKEN.finditer(text))
    for token in tokens[: MAX_WAKE_POSITION + 1]:
        word = token.group(0).lower().strip("'")
        if word in extra or difflib.SequenceMatcher(None, word, "vesper").ratio() >= NEAR_VESPER:
            return text[token.end() :].strip(" ,.!?;:-").strip()
        if word not in openers:
            return None
    return None


def wake_spelling(text: str) -> str | None:
    """The word at the wake word's place in ``text`` when it could be a way of hearing "vesper"
    (enrolment, where the owner was asked to say it): four to ten letters, somewhat like
    "vesper", and not an opener. None otherwise: "okay" or "what" are never learnt."""
    import difflib

    for token in list(_TOKEN.finditer(text))[: MAX_WAKE_POSITION + 1]:
        word = token.group(0).lower().strip("'")
        if word in _OPENERS or word == "he":
            continue
        like = difflib.SequenceMatcher(None, word, "vesper").ratio()
        return word if 4 <= len(word) <= 10 and word.isalpha() and like >= 0.5 else None
    return None


def wake_word_anywhere(text: str) -> str | None:
    """What follows the last "vesper" in words heard while vesper itself was speaking (feature 4):
    the window can open with the tail of vesper's own sentence, so the wake word may come late.
    None when it is not there."""
    import difflib

    found = None
    for token in _TOKEN.finditer(text):
        word = token.group(0).lower().strip("'")
        if difflib.SequenceMatcher(None, word, "vesper").ratio() >= NEAR_VESPER:
            found = text[token.end() :].strip(" ,.!?;:-").strip()
    return found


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
        threshold: float | None = None,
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
        self.threshold = (
            threshold if threshold is not None else getattr(wake, "threshold", WAKE_THRESHOLD)
        )
        self.silence = tuned_silence()
        self.floor = NoiseFloor()  # the room's level, so a steady noise never reads as speech
        self.endpoint: Endpoint | None = None  # how the last utterance was cut (for the trace)

    def run(self, should_stop: Callable[[], bool] = lambda: False) -> int:
        """Listen until the frames end or ``should_stop()``; returns the turns handled."""
        turns = 0
        previous = 0.0
        for frame in self.frames:
            if should_stop():
                break
            self.floor.observe(rms(frame))
            score = self.wake.score(frame)
            hit = triggered(score, previous, self.threshold)
            previous = score
            if not hit:
                continue
            previous = 0.0
            self.wake.reset()  # the wake word's own tail must not wake it again
            if self.on_wake is not None:
                self.on_wake()
            if self.turn() is not None:
                turns += 1
        return turns

    def listen(self) -> Heard | None:
        audio = utterance(self.frames, silence_rms=self.silence, floor=self.floor)
        if audio is None:
            return None
        heard = self.transcriber.transcribe(audio)
        audio, heard, held, joined = hold_for_more(
            self.frames, self.transcriber, audio, heard,
            words=lambda h: strip_wake_word(h.text), silence_rms=self.silence, floor=self.floor,
        )  # fmt: skip
        self.endpoint = endpoint(audio, heard, held, joined, self.silence, self.floor)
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
        changes = "your files" in " ".join(others) or bool(
            getattr(gate, "opens", ()) or getattr(gate, "acts", ())
        )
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


def spoken_result(result: Any) -> str:
    """What a capability found, in a sentence: the count and the first titles of a list of
    results ("I found 10; the first is Attention Is All You Need, then ..."), or the one thing
    looked up, or what was done in an app. "" when the result holds nothing to say."""
    if not isinstance(result, dict):
        return ""
    events = result.get("events")
    if isinstance(events, list):  # calendar.agenda
        if not events:
            return "Nothing is on your calendar then."
        said = [f"{e.get('when')}, {e.get('title')}" for e in events[:3] if isinstance(e, dict)]
        more = f", and {len(events) - 3} more" if len(events) > 3 else ""
        return f"You have {len(events)}: " + "; ".join(said) + more + "."
    items = result.get("results")
    if isinstance(items, list):
        titles = [str(i.get("title") or i.get("id") or "").strip() for i in items
                  if isinstance(i, dict)]  # fmt: skip
        titles = [t for t in titles if t]
        if not titles:
            return "I found nothing for that."
        count = result.get("count") if isinstance(result.get("count"), int) else len(titles)
        rest = ""  # one result said alone (2026-10-17: titles[1] was read before the check)
        if len(titles) > 1:
            rest = f", then {titles[1]}" + (f", and {titles[2]}" if len(titles) > 2 else "")
        return f"I found {count}. The first is {titles[0]}{rest}."
    excerpt = result.get("excerpt")
    if isinstance(excerpt, str) and excerpt.strip() and "words" in result:  # browser.read_page
        title = str(result.get("title") or "").strip()
        return (f"{title}. " if title else "") + excerpt.removesuffix(" ...")
    done = result.get("done")
    if isinstance(done, list) and done:
        last = done[-1]
        verb = {"click": "clicked", "type": "typed", "press": "pressed"}.get(
            str(last.get("action")), "did")  # fmt: skip
        steps = f"{len(done)} steps; last, I {verb}" if len(done) > 1 else f"I {verb}"
        return f"Done: {steps} {last.get('target')}."
    if result.get("id") and result.get("url"):
        about = result.get("description") or result.get("task") or ""
        return f"{result['id']}" + (f": {about}" if about else "") + "."
    said = result.get("said")  # a sentence the tool wrote to be said (views, Kaggle; 2026-10-16)
    if isinstance(said, str) and said.strip():
        return said.strip()
    return ""


def spoken_reply(outcome: Any) -> str:
    """A short spoken version of what happened; the screen shows the rest."""
    status = outcome.status
    execution = outcome.execution
    capability = spoken_id(getattr(execution, "capability_id", "") or "") if execution else ""
    reply = getattr(outcome, "reply", None)
    if reply and status in ("answered", "no_capability"):
        return clean_for_speech(reply, limit=500)  # a model's own sentence (core/interpreter.py)
    if status == "answered":
        cascade = getattr(outcome.answer, "cascade", None)
        completion = getattr(cascade, "completion", None)
        text = getattr(completion, "text", "") if completion is not None else ""
        return clean_for_speech(text, limit=400) or "The answer is on screen."
    if status == "executed":
        said = spoken_result(getattr(execution, "result", None))
        goal = getattr(outcome, "goal", None)
        if goal is not None and not goal.accepts_completion:  # W01: never a plain "done"
            return clean_for_speech(f"{said} {_shortfall(goal)}".strip(), limit=500)
        if said:
            return clean_for_speech(said, limit=400)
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
    if status == "recovered":  # W03: made before an interruption; nothing done again
        return clean_for_speech(outcome.reason or "That was already done.", limit=300)
    if status == "blocked":
        return "That was not sent: it looked sensitive. The reason is on screen."
    if status == "failed":
        return "That did not work. The reason is on screen."
    return "Done. The details are on screen."


def _shortfall(goal: Any) -> str:
    """What of a request that ran was not achieved, said after what was found (W01)."""
    from vesper.verify.goal import GoalStatus

    if goal.status is GoalStatus.PARTIAL:
        return "Only part of it is done. Not done: " + "; ".join(goal.not_done) + "."
    return {
        GoalStatus.CONTRADICTED: "It ran, but it is not as you asked.",
        GoalStatus.UNVERIFIABLE: "It ran, but I could not confirm it.",
        GoalStatus.HANDED_OVER: "It needs a step from you.",
    }.get(goal.status, "It is not done.") + " The details are on screen."


def seconds(samples: int) -> float:
    return samples / SAMPLE_RATE
