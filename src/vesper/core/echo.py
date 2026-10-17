"""vesper's own voice taken out of what the microphone hears (2026-10-16, feature 4: interrupting
vesper; documents/jarvis-features.md section 4).

Without it, the owner saying "vesper" over vesper's own voice through the laptop's speakers was
heard in 3 of 48 synthetic tries (``eval/barge_bench.py``): the two voices overlap, and the wake
model, Whisper and the speaker check all hear vesper. vesper knows exactly what it plays, so the
microphone's signal can have it subtracted: **acoustic echo cancellation**, WebRTC's (AEC3,
through LiveKit's ``AudioProcessingModule``, Apache-2.0, the optional group ``interrupt``). It
runs on this machine and opens no connection (checked: no socket of either kind while it runs).
On a simulated room it removed 52.6 dB of vesper's voice and left the owner's within 0.5 dB, at
9 ms of processor time per second of sound.

**How the two sides meet.** The player (``core/voices.Player``) keeps a 16 kHz copy of what it
plays and hands each piece to ``REFERENCE`` as the sound card takes it; the microphone's own
callback (``cli/voice.Microphone``) pairs each 10 ms it captures with the oldest unpaired piece
(``EchoCanceller.process``). Both run in real time on PortAudio's threads, so the pairing stays in
step; WebRTC's delay estimator finds the rest. Only while vesper has been speaking in the last
second is the microphone's sound processed: otherwise it passes untouched, so listening for the
wake word is exactly as before. Nothing is stored: pieces live in memory until paired.
"""

import collections
import threading
import time
from typing import Any

RATE = 16_000
CHUNK = 160  # 10 ms, the canceller's frame
MAX_QUEUED = 100  # 1 s of what was played, waiting for the microphone; older is dropped
ACTIVE_S = 1.0  # after vesper's last sound, the microphone is still processed this long
DELAY_MS = 80  # a first guess of playback-to-capture delay; WebRTC estimates its own


def available() -> str | None:
    """Why echo cancellation cannot run here, or None."""
    try:
        from livekit import rtc  # noqa: F401 - only whether the optional group is installed
    except ImportError:
        return "the echo canceller is not installed (pip install -e .[interrupt])"
    return None


class EchoReference:
    """What vesper plays, at 16 kHz in 10 ms pieces, waiting to be paired with the microphone.
    Thread-safe: the player's callback pushes, the microphone's callback pops."""

    def __init__(self, clock: Any = time.monotonic) -> None:
        import numpy as np

        self._np = np
        self._pieces: collections.deque[bytes] = collections.deque(maxlen=MAX_QUEUED)
        self._carry = np.zeros(0, dtype=np.int16)
        self._lock = threading.Lock()
        self._clock = clock
        self.last_sound = float("-inf")

    def push(self, samples: Any) -> None:
        """Float samples at 16 kHz in [-1, 1], played now."""
        np = self._np
        pcm = np.clip(np.asarray(samples, dtype=np.float32) * 32767, -32768, 32767)
        with self._lock:
            joined = np.concatenate([self._carry, pcm.astype(np.int16)])
            whole = len(joined) // CHUNK * CHUNK
            for start in range(0, whole, CHUNK):
                self._pieces.append(joined[start : start + CHUNK].tobytes())
            self._carry = joined[whole:]
            if whole:
                self.last_sound = self._clock()

    def pop(self) -> bytes | None:
        with self._lock:
            return self._pieces.popleft() if self._pieces else None

    @property
    def active(self) -> bool:
        """vesper played something in the last ``ACTIVE_S``."""
        return self._clock() - self.last_sound < ACTIVE_S

    def clear(self) -> None:
        with self._lock:
            self._pieces.clear()
            self._carry = self._np.zeros(0, dtype=self._np.int16)


REFERENCE = EchoReference()  # process-wide: the player pushes, the microphone pulls


class EchoCanceller:
    """WebRTC's echo canceller between ``reference`` (what vesper played) and the microphone."""

    def __init__(self, reference: EchoReference = REFERENCE, *, apm: Any = None,
                 frame: Any = None, delay_ms: int = DELAY_MS) -> None:  # fmt: skip
        if apm is None:
            from livekit import rtc

            apm = rtc.AudioProcessingModule(echo_cancellation=True, noise_suppression=False,
                                            high_pass_filter=True,
                                            auto_gain_control=False)  # fmt: skip
            frame = rtc.AudioFrame
            apm.set_stream_delay_ms(delay_ms)
        self.reference = reference
        self._apm = apm
        self._frame = frame
        self._silence = bytes(CHUNK * 2)
        self.processed = 0  # 10 ms pieces taken through the canceller

    def process(self, block: Any) -> Any:
        """One block from the microphone (int16 at 16 kHz, a multiple of 10 ms): vesper's own
        voice taken out while it speaks; untouched otherwise."""
        import numpy as np

        if not self.reference.active:
            return block
        samples = np.asarray(block, dtype=np.int16)
        out = np.empty_like(samples)
        for start in range(0, len(samples) - CHUNK + 1, CHUNK):
            played = self.reference.pop()
            self._apm.process_reverse_stream(
                self._frame(played if played is not None else self._silence, RATE, 1, CHUNK)
            )
            heard = self._frame(samples[start : start + CHUNK].tobytes(), RATE, 1, CHUNK)
            self._apm.process_stream(heard)
            out[start : start + CHUNK] = np.frombuffer(bytes(heard.data), dtype=np.int16)
            self.processed += 1
        rest = len(samples) // CHUNK * CHUNK
        out[rest:] = samples[rest:]
        return out
