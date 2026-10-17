"""Interrupting vesper, measured on synthetic speech (2026-10-16, feature 4; ``vesper voice bench
--interrupt``). Nothing is played and no microphone is opened: the microphone is simulated.

vesper's own voice (the one it speaks with) reads typical answers; the simulated microphone hears
it through a room (reverberation, then noise). A Windows voice stands in for the owner: it enrols
(``core/speaker_id.make_voiceprint``, with vesper's own voice learnt as enrolment learns it), then
says the wake word over vesper's speech at three loudness levels. Every 80 ms block goes through
``core/conversation.BargeIn`` with the real wake-word models, the pinned Whisper and the pinned
speaker model. Two numbers matter: **how often vesper interrupts itself** on its own voice (it
must be never), and **how often the owner's wake word stops it**, and how fast.

With ``aec`` (as ``vesper voice`` runs it when interrupting is on), the simulated microphone
goes through WebRTC's echo canceller (``core/echo.py``) with vesper's own sound as its reference,
the echo arriving 50 ms after it was played. Without echo cancellation the owner's wake word
over vesper's voice was heard in 3 of 48 tries (2026-10-16); that is why it exists.

Synthetic, so an upper bound: a laptop's speaker colours vesper's voice in ways a simulated room
does not (the canceller then leaves more of it), and a person varies more than a TTS voice.
``vesper voice bench --interrupt --live`` is the owner's own measurement, in their room.
"""

import time
from dataclasses import dataclass, field
from typing import Any

FRAME = 1280  # 80 ms at 16 kHz
ANSWERS = (
    "Here is what I found. The paper introduces a new way to train small models on long "
    "documents, and it reports results on three benchmarks.",
    "Your next meeting starts at half past two. It is the weekly review, and two people have "
    "said they will be late.",
    "I converted the report to a Word document and saved it next to the original. Nothing else "
    "in the folder was changed.",
    "The weather today is mild, with a light wind from the west and a chance of rain this "
    "evening. Tomorrow looks clearer.",
    "That did not work. The file is open in another program, so I could not save it. Close it "
    "and ask me again.",
    "There are three reminders due this week. The first is tomorrow morning, and the other two "
    "are on Friday afternoon.",
)
WAKE_PHRASES = ("Hey vesper.", "Vesper.", "Vesper, stop.", "Hey vesper, wait.")
ENROL_PHRASES = ("Hey vesper.", "Vesper.", "Hey Vesper!", "Vesper, are you there?",
                 "Okay vesper.", "Vesper, wake up.")  # fmt: skip
LEVELS_DB = (6.0, 0.0, -6.0)  # the owner's wake word against vesper's voice at the microphone
ECHO_DELAY_S = 0.05  # from the speaker playing a sound to the microphone hearing it
WAKE_AT_S = 2.5  # into an answer: the canceller has been listening to vesper for a while


@dataclass(slots=True)
class Result:
    voice: str
    owner: str
    aec: bool = False
    echo_seconds: float = 0.0
    fired_on_echo: int = 0
    voice_on_echo: int = 0  # windows of vesper's own voice that passed for the owner talking
    words_on_echo: int = 0  # Whisper heard "vesper" in vesper's own voice
    self_interruptions: int = 0  # accepted on vesper's own voice: must be 0
    tries: dict[float, int] = field(default_factory=dict)
    stopped: dict[float, int] = field(default_factory=dict)
    delays_ms: list[float] = field(default_factory=list)  # end of the wake word -> stopped


def room(samples: Any, rng: Any, *, gain: float = 1.0) -> Any:
    """A small room: reverberation decaying over ~0.35 s."""
    import numpy as np

    tail = int(0.35 * 16000)
    impulse = rng.standard_normal(tail) * np.exp(-np.arange(tail) / (0.06 * 16000)) * 0.25
    impulse[0] = 1.0
    wet = np.convolve(samples, impulse)[: len(samples)]
    return (wet / (np.max(np.abs(wet)) + 1e-9) * np.max(np.abs(samples)) * gain).astype(np.float32)


def blocks(samples: Any, rng: Any, *, noise_db: float = -45.0) -> list[Any]:
    """16 kHz float samples -> 80 ms int16 blocks, room noise added."""
    import numpy as np

    noise = rng.standard_normal(len(samples)) * 10 ** (noise_db / 20)
    pcm = np.clip((samples + noise) * 32767, -32768, 32767).astype(np.int16)
    usable = len(pcm) // FRAME * FRAME
    return [pcm[i : i + FRAME] for i in range(0, usable, FRAME)]


class _Microphone:
    """The simulated microphone: vesper's sound reaches it ``ECHO_DELAY_S`` after it is played
    (and, with ``aec``, is handed to the echo canceller as it is played)."""

    def __init__(self, aec: bool) -> None:
        from vesper.core import echo

        self.reference = echo.EchoReference()
        self.canceller = echo.EchoCanceller(self.reference) if aec else None

    def hear(self, room_sound: Any, played: Any, rng: Any) -> list[Any]:
        """80 ms blocks the microphone gives: ``room_sound`` (what it picks up, already in the
        room) with ``played`` (vesper's clean sound, 16 kHz) as the reference."""
        import numpy as np

        delay = int(ECHO_DELAY_S * 16000)
        heard = np.concatenate([np.zeros(delay, dtype=np.float32), room_sound])[: len(room_sound)]
        pieces = blocks(heard, rng)
        if self.canceller is None:
            return pieces
        out = []
        for index, block in enumerate(pieces):
            start = index * FRAME
            self.reference.push(played[start : start + FRAME])
            out.append(self.canceller.process(block))
        return out


def bench(engine: Any, owner_engine: Any, wake: Any, transcriber: Any, model: Any, *,
          threshold: float, cohort: list[Any], seed: int = 3, voice: str = "default",
          aec: bool = True) -> Result:  # fmt: skip
    """``engine``: vesper's voice; ``owner_engine``: the owner's stand-in (both synthesize
    float samples at their own rate); ``cohort``: Windows voices' wake phrases at 16 kHz."""
    import numpy as np

    from vesper.core import speaker_id
    from vesper.core.conversation import BargeIn

    rng = np.random.default_rng(seed)
    microphone = _Microphone(aec)

    def said(source: Any, text: str) -> Any:
        return speaker_id.to_16k(source.synthesize(text), source.rate)

    own = [said(engine, line) for line in speaker_id.VESPER_PHRASES]
    takes = [said(owner_engine, line) for line in ENROL_PHRASES]
    voiceprint = speaker_id.make_voiceprint(takes, model, cohort=cohort,
                                            vesper_voice=(voice, own))  # fmt: skip
    check = speaker_id.OwnerCheck(model, voiceprint, voice=voice)
    barge = BargeIn(wake, transcriber, check, threshold=threshold)
    result = Result(voice, getattr(owner_engine, "voice", "owner"), aec)
    clean = [said(engine, text) for text in ANSWERS]
    speech = [room(c, rng, gain=0.5) for c in clean]
    gap = np.zeros(int(0.4 * 16000), dtype=np.float32)

    # vesper's own voice alone: it must never take it for the owner
    echo = np.concatenate([part for s in speech for part in (s, gap)])
    played = np.concatenate([part for c in clean for part in (c * 0.5, gap)])
    result.echo_seconds = len(echo) / 16000
    before = dict(barge.counts)
    for block in microphone.hear(echo, played, rng):
        if barge.feed(block) is not None:
            result.self_interruptions += 1
    result.fired_on_echo = barge.counts["fired"] - before["fired"]
    result.voice_on_echo = barge.counts["voice"] - before["voice"]
    result.words_on_echo = result.fired_on_echo - (barge.counts["not_the_word"]
                                                   - before["not_the_word"])  # fmt: skip

    # the owner's wake word over vesper's voice, at three loudness levels
    for level in LEVELS_DB:
        result.tries[level] = result.stopped[level] = 0
        for index, phrase in enumerate(WAKE_PHRASES):
            background = speech[index % len(speech)]
            reference = clean[index % len(clean)] * 0.5
            wake_audio = room(said(owner_engine, phrase), rng)
            vesper_rms = float(np.sqrt(np.mean(background**2)) + 1e-9)
            owner_rms = float(np.sqrt(np.mean(wake_audio**2)) + 1e-9)
            wake_audio = wake_audio * (vesper_rms / owner_rms) * 10 ** (level / 20)
            start = int(WAKE_AT_S * 16000)
            mixed = background.copy()
            end = min(len(mixed), start + len(wake_audio))
            mixed[start:end] += wake_audio[: end - start]
            end += int(ECHO_DELAY_S * 16000)  # as the microphone hears it
            barge.reset()
            wake.reset()
            result.tries[level] += 1
            for number, block in enumerate(microphone.hear(mixed, reference, rng)):
                started = time.perf_counter()
                if barge.feed(block) is not None:
                    compute = (time.perf_counter() - started) * 1000
                    heard_at = (number + 1) * FRAME / 16
                    result.stopped[level] += 1
                    result.delays_ms.append(heard_at - end / 16 + compute)
                    break
    return result


def render(results: list[Result]) -> str:
    import statistics

    lines = ["Interrupting vesper (synthetic: a simulated room, TTS voices; an upper bound)"]
    for r in results:
        aec = "with echo cancellation" if r.aec else "without echo cancellation"
        lines.append(f"  vesper's voice {r.voice}, the owner's stand-in {r.owner}, {aec}:")
        lines.append(f"    on {r.echo_seconds:.0f} s of vesper's own voice: the wake model fired "
                     f"{r.fired_on_echo} times, a window passed for the owner talking "
                     f"{r.voice_on_echo} times, Whisper heard \"vesper\" {r.words_on_echo} "
                     f"times, vesper interrupted itself {r.self_interruptions} times")  # fmt: skip
        for level in LEVELS_DB:
            lines.append(f"    the owner {level:+.0f} dB against vesper: stopped it "
                         f"{r.stopped[level]} of {r.tries[level]}")  # fmt: skip
        if r.delays_ms:
            lines.append(f"    from the end of the wake word to silence: p50 "
                         f"{statistics.median(r.delays_ms):.0f} ms, slowest "
                         f"{max(r.delays_ms):.0f} ms")  # fmt: skip
    return "\n".join(lines)
