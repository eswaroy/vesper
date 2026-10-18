"""Does "vesper" wake it, and does nothing else? (2026-10-16; `vesper voice bench --wake`).

Windows' SAPI voices say wake phrases ("vesper", "hey vesper", "okay vesper", the wake word with a
short request, and with a long one in the same breath) and near-misses ("whisper", "best for",
"Jasper", "pepper", "vessel", "hey there", ordinary sentences); each clip, padded with a quiet
room, goes through **the real asleep loop** (``core/conversation.Conversation``, which both
``vesper voice`` and the page's wake word run) with the pinned wake-word models and Whisper, at
the owner's tuned threshold and speech level when they exist. Counted: wake phrases that woke
vesper, requests heard with them, and near-misses that woke it (a false wake). Since 2026-10-18
every phrase is heard a second time under a steady fan louder than the tuned speech level
(``fan_rms``), the room the owner's page could not wake in.

**Synthetic speech, an upper bound**: SAPI is clean and evenly paced, and the owner's own voice
scores far lower on the wake-word models (their tuning measured 0.03-0.47 where SAPI scores 0.99).
The real room is the owner's to try. The audio is SAPI's, written to a temporary folder only
because SAPI writes files, and deleted when the bench ends; no person's audio is involved.
"""

import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from vesper.core.voice import FRAME_SAMPLES

WAKE_PHRASES = {
    "vesper": ("Vesper", ""),
    "vesper?": ("Vesper?", ""),
    "hey vesper": ("Hey Vesper", ""),
    "okay vesper": ("Okay Vesper", ""),
    "vesper + request": ("Vesper, open Excel", "open excel"),
    "hey vesper + question": ("Hey Vesper, what time is it", "what time is it"),
    "vesper + long request": (
        "Vesper, find me a research paper about vision transformers and summarise it",
        "find me a research paper",
    ),
}
NEAR_MISSES = {
    "whisper": "Whisper",
    "best for": "Best for",
    "jasper": "Jasper",
    "pepper": "Pepper",
    "vessel": "Vessel",
    "hey there": "Hey there",
    "hey, can you hear me": "Hey, can you hear me",
    "the west side": "The west side",
    "evening vespers": "Evening vespers at the church",
    "a sentence": "I think we should go to the market tomorrow morning",
}
RATES = (0, 2)
LEVELS = (None, 200.0)  # as SAPI made it (speech RMS ~2,800), and a quiet microphone
ROOM_RMS = 20.0
LEAD_S, TAIL_S = 1.0, 2.5
# A second room (2026-10-18): a steady fan louder than the tuned speech level, as the owner's
# room can be (their tuned level is 60, and "hey vesper" never woke the page). Pink noise at
# FAN_MIN_RMS or FAN_ABOVE times the speech level, whichever is louder, with the clip's speech
# as SAPI made it (a quiet microphone under a fan is barely above it), after FAN_LEAD_S of the
# fan: a listener has heard the room for minutes before anyone speaks. Before the room's own
# level was read (voice.NoiseFloor), every wake phrase in it failed (0 of 16, four voices).
FAN_MIN_RMS = 150.0
FAN_ABOVE = 2.0
FAN_LEAD_S = 6.0


def fan_rms(silence: float) -> float:
    return max(FAN_MIN_RMS, FAN_ABOVE * silence)


def pink(n: int, rms: float, rng: Any) -> Any:
    """Steady pink noise (a fan's, a laptop's under load) at ``rms`` (int16 scale)."""
    spectrum = np.fft.rfft(rng.normal(0.0, 1.0, n))
    freqs = np.fft.rfftfreq(n, 1 / 16000)
    spectrum[1:] /= np.sqrt(np.maximum(freqs[1:], 30.0))
    spectrum[0] = 0
    x = np.fft.irfft(spectrum, n)
    return x * (rms / max(float(np.sqrt(np.mean(x * x))), 1e-9))


@dataclass(slots=True)
class Result:
    threshold: float
    silence: float
    room: str = "a quiet room"
    wakes: dict[str, list[bool]] = field(default_factory=dict)  # wake phrase -> woke, per clip
    requests: dict[str, list[bool]] = field(default_factory=dict)  # ... its request heard
    false: dict[str, list[bool]] = field(default_factory=dict)  # near-miss -> woke, per clip
    transcriptions: list[int] = field(default_factory=list)  # per clip
    seconds: list[float] = field(default_factory=list)  # per clip, wall time
    fan: "Result | None" = None  # the same phrases under a steady fan (``fan_rms``)


class _Speaker:
    def __init__(self) -> None:
        self.said: list[str] = []

    def say(self, text: str) -> None:
        self.said.append(text)


class _Runner:
    """The task runner's stand-in: what the conversation would run, never run."""

    def __init__(self) -> None:
        self.submitted: list[str] = []

    def submit(self, words: str, **kw: Any) -> None:
        self.submitted.append(words)

    def active(self) -> list[Any]:
        return []

    def status(self) -> str:
        return ""


class _Counted:
    def __init__(self, transcriber: Any) -> None:
        self.transcriber = transcriber
        self.calls = 0

    def transcribe(self, audio: Any, *, prompt: bool = True) -> Any:
        self.calls += 1
        return self.transcriber.transcribe(audio, prompt=prompt)


def frames(samples: Any, level: float | None, rng: Any, fan: float | None = None) -> list[Any]:
    """A clip as the microphone would give it: a quiet room before and after, 80 ms blocks; with
    ``fan``, a steady fan at that RMS throughout, heard for ``FAN_LEAD_S`` first."""
    x = np.asarray(samples, dtype=np.float32)
    if level is not None:
        blocks = [x[i : i + FRAME_SAMPLES] for i in range(0, len(x) - FRAME_SAMPLES, FRAME_SAMPLES)]
        loud = sorted((float(np.sqrt(np.mean(b * b))) for b in blocks), reverse=True)
        speech = float(np.mean(loud[: max(1, len(loud) // 2)])) if loud else 1.0
        x = x * (level / max(speech, 1.0))
    lead = FAN_LEAD_S if fan is not None else LEAD_S
    padded = np.concatenate([np.zeros(int(lead * 16000), np.float32), x,
                             np.zeros(int(TAIL_S * 16000), np.float32)])  # fmt: skip
    if fan is not None:
        noisy = padded + pink(len(padded), fan, rng)
    else:
        noisy = padded + rng.normal(0.0, ROOM_RMS, size=padded.shape)
    clipped = np.clip(noisy, -32768, 32767).astype(np.int16)
    return [clipped[i : i + FRAME_SAMPLES]
            for i in range(0, len(clipped) - FRAME_SAMPLES + 1, FRAME_SAMPLES)]  # fmt: skip


def hear(clip: list[Any], wake: Any, transcriber: Any, threshold: float,
         silence: float) -> tuple[bool, str, int]:  # fmt: skip
    """One clip through the real asleep loop: (woke, the first request it would run,
    transcriptions made)."""
    from vesper.core.conversation import Conversation, QuestionBox, SpeechQueue

    reset = getattr(wake, "reset", None)
    if callable(reset):
        reset()
    if hasattr(wake, "gain"):
        from vesper.core.voice import Gain

        wake.gain = Gain()  # each clip from a fresh microphone level
    counted = _Counted(transcriber)
    speech = SpeechQueue(_Speaker(), background=False, echo_tail_s=0.0)
    runner = _Runner()
    chat = Conversation(clip, wake=wake, transcriber=counted, speech=speech, runner=runner,
                        box=QuestionBox(speech.say_and_wait), threshold=threshold)  # fmt: skip
    chat.silence = silence
    chat.run()
    woke = chat.awake or bool(runner.submitted)
    return woke, runner.submitted[0] if runner.submitted else "", counted.calls


def bench(transcriber: Any, wake: Any, *, threshold: float, silence: float, seed: int = 16,
          synthesize: Any = None, voices: tuple[str, ...] | None = None,
          fan: bool = True) -> Result:  # fmt: skip
    """Every phrase, voice, rate and level through ``hear`` in a quiet room; with ``fan``, every
    phrase again (as SAPI made it) under a steady fan louder than the speech level."""
    from vesper.eval import voice_bench

    synthesize = synthesize or voice_bench.synthesize
    voices = voices or voice_bench.VOICES
    rng = np.random.default_rng(seed)
    result = Result(threshold, silence)
    loud = fan_rms(silence)
    if fan:
        result.fan = Result(threshold, silence, room=f"a steady fan at RMS {loud:.0f}")
    texts = [text for text, _ in WAKE_PHRASES.values()] + list(NEAR_MISSES.values())
    kinds = list(WAKE_PHRASES) + list(NEAR_MISSES)
    for voice in voices:
        for rate in RATES:
            for kind, samples in zip(kinds, synthesize(texts, voice, rate), strict=True):
                runs = [(result, frames(samples, level, rng)) for level in LEVELS]
                if result.fan is not None:
                    runs.append((result.fan, frames(samples, None, rng, fan=loud)))
                for into, clip in runs:
                    started = time.perf_counter()
                    heard = hear(clip, wake, transcriber, threshold, silence)
                    _count(into, kind, heard, time.perf_counter() - started)
    return result


def _count(result: Result, kind: str, heard: tuple[bool, str, int], seconds: float) -> None:
    woke, request, calls = heard
    result.seconds.append(seconds)
    result.transcriptions.append(calls)
    if kind in WAKE_PHRASES:
        expected = WAKE_PHRASES[kind][1]
        result.wakes.setdefault(kind, []).append(woke)
        said = " ".join(request.lower().replace(",", " ").split())
        result.requests.setdefault(kind, []).append(
            (said == "" if not expected else said.startswith(expected)) if woke else False
        )
    else:
        result.false.setdefault(kind, []).append(woke)


def render(result: Result) -> str:
    def share(rows: dict[str, list[bool]]) -> tuple[int, int]:
        return sum(sum(v) for v in rows.values()), sum(len(v) for v in rows.values())

    woke, clips = share(result.wakes)
    right, _ = share(result.requests)
    false, near = share(result.false)
    lines = [
        f"wake bench (synthetic: an upper bound), threshold {result.threshold:.2f}, speech from "
        f"RMS {result.silence:.0f}, {result.room}",
        f"  wake phrases that woke vesper   {woke}/{clips}",
        f"  ... with the right request       {right}/{clips}",
        f"  near-misses that woke it         {false}/{near}   (a false wake: should be 0)",
    ]
    for kind, runs in result.wakes.items():
        lines.append(f"    {kind:24s} woke {sum(runs)}/{len(runs)}, request right "
                     f"{sum(result.requests[kind])}/{len(runs)}")  # fmt: skip
    for kind, runs in result.false.items():
        lines.append(f"    {kind:24s} woke {sum(runs)}/{len(runs)}")
    if result.seconds:
        ordered = sorted(result.seconds)
        lines.append(f"  per clip: p50 {ordered[len(ordered) // 2]:.2f} s, "
                     f"{sum(result.transcriptions) / len(result.transcriptions):.2f} "
                     "transcriptions on average")  # fmt: skip
    if result.fan is not None:
        lines.append(render(result.fan))
    return "\n".join(lines)
