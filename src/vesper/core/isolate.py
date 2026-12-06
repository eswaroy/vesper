"""The owner's voice out of a room of voices (top-tier E3, documents/voice-isolation.md).

Another person talking while the owner speaks reaches Whisper too, and it writes both. A
target-speaker extractor keeps one voice and drops the rest before the words are transcribed:
**VoxLock** (``arbazsiddiqui/voxlock``, Apache-2.0; a 27M causal band-split RNN fine-tuned from
the REAL-TSE baseline on WeSep and WeSpeaker), its ONNX files pinned by hash in ``FILES`` and
fetched by ``vesper voice setup``. Its processing around the network (reflection padding, frames
of 512 at a hop of 128, overlap-add under the squared Hann window, the network's -2x gain) is
ported from its package's ``core.py`` (Apache-2.0) rather than installed: the package fetches
through Hugging Face's own client, which vesper never uses.

**The voice to keep never touches the disk.** The network takes 3 s of the voice it keeps, and
its enrolment output begins with that sample's spectrogram, from which the voice can be heard
again. So the sample is made only of phrases the owner check accepted while listening, held in
memory (``OwnerSample``), turned into the network's tensors once 3 s are held, and forgotten when
vesper goes to sleep and when listening ends, as the S12 buffer is. Until a sample exists the
words are heard as they came.

**Measured, not admitted (2026-12-05): no front door loads it and no command switches it on.**
The switch below (``set_on``, which needs the voiceprint with the owner check on: only accepted
phrases may make the sample) and ``for_front_door`` are what admitting it would wire in. Nothing
here changes what the words then do: every spoken dispatch still asks with the words as heard.
"""

import threading
import time
from collections.abc import Sequence
from typing import Any

import numpy as np

from vesper.core import speech
from vesper.core.speech import Pinned, SpeechModelError, models_dir

REPO = "arbazsiddiqui/voxlock"
COMMIT = "2413b292bc2c337bfc19a9802aaf3e011e68e9c4"  # the revision its package 1.3.1 pins
_HUB = f"https://huggingface.co/{REPO}/resolve/{COMMIT}"
_DIR = f"isolate/voxlock/{COMMIT}"
FILES: tuple[Pinned, ...] = (
    Pinned(f"{_DIR}/enroll.onnx", 21_023_799,
           "81f305c9b7a32f13d1401f53bb4c6301826a607c9e807e60912f36ef1b9fae29",
           f"{_HUB}/onnx/v2/enroll.onnx"),
    Pinned(f"{_DIR}/chunk_int8.onnx", 56_560_589,
           "c50ffdc8d723fd4f91cb08889f3d0143491f95967b705f35c444a0b4afe88172",
           f"{_HUB}/onnx/v2/chunk_int8.onnx"),
    Pinned(f"{_DIR}/LICENSE", 11_358, "d645695673349e3947e8e5ae42332d0ac3164cd7",
           f"{_HUB}/LICENSE", git_blob=True),
)  # fmt: skip

RATE = 16_000
HOP, NFFT, PAD = 128, 512, 256
WIN2 = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(NFFT) / NFFT)).astype(np.float32) ** 2
GAIN = -0.5  # the network returns the voice at about -2x (a scale-invariant loss)
SAMPLE = 3 * RATE  # the network takes a voice sample of exactly 3 s
KEEP_S = 30.0  # accepted phrases held for the sample, at most
MIN_S = 0.3  # shorter than this holds no word: heard as it came
FRAMES_PER_RUN = 400  # frames the network is given at once (the LSTM state carries over)
STATE = (6, 32, 256)


def problems() -> list[str]:
    """What is wrong with the pinned files (empty when every one is there and checks)."""
    return speech.verify_models(pins=FILES)


def setup(client: Any = None, resolve: Any = None) -> list[str]:
    """Fetch the pinned files that are missing (``vesper voice setup``)."""
    return speech.setup_models(client, resolve, pins=FILES)


class Isolator:
    """The two networks: the voice sample's tensors (``voice``), then the voice kept from a
    phrase (``apply``). Loaded only after every file checks against its pin."""

    def __init__(self, *, threads: int = 2, sessions: Sequence[Any] | None = None) -> None:
        if sessions is None:
            found = problems()
            if found:
                raise SpeechModelError("; ".join(found))
            import onnxruntime as ort

            options = ort.SessionOptions()
            options.intra_op_num_threads = threads
            options.add_session_config_entry("session.intra_op.allow_spinning", "0")
            folder = models_dir() / _DIR
            sessions = tuple(ort.InferenceSession(str(folder / name), options,
                                                  providers=["CPUExecutionProvider"])
                             for name in ("enroll.onnx", "chunk_int8.onnx"))  # fmt: skip
        self.enroll, self.chunk = sessions
        self.lock = threading.Lock()  # one phrase at a time through the networks

    def voice(self, sample: Any) -> dict[str, Any]:
        """The network's tensors for the voice in ``sample`` (its loudest 3 s)."""
        audio = _loudest(np.asarray(sample, np.float32), SAMPLE)
        with self.lock:
            outputs = self.enroll.run(None, {"enroll": audio[None]})
        return dict(zip(("enroll_n", "k", "v"), outputs, strict=True))

    def apply(self, audio: Any, voice: dict[str, Any]) -> Any:
        """``audio`` with only the voice of ``voice`` kept, the same length."""
        x = np.asarray(audio, np.float32)
        # torch.stft's centre padding, by reflection, at both ends (the network's training)
        padded = np.concatenate([x[1 : PAD + 1][::-1], x, x[-PAD - 1 : -1][::-1]])
        count = 1 + (len(padded) - NFFT) // HOP
        padded = np.pad(padded, (0, max(0, (count - 1) * HOP + NFFT - len(padded))))
        ola = np.zeros((count - 1) * HOP + NFFT, np.float32)
        env = np.zeros_like(ola)
        h = np.zeros(STATE, np.float32)
        c = np.zeros_like(h)
        with self.lock:
            for first in range(0, count, FRAMES_PER_RUN):
                k = min(FRAMES_PER_RUN, count - first)
                piece = padded[first * HOP : first * HOP + (k - 1) * HOP + NFFT]
                frames, h, c = self.chunk.run(None, {"wav": piece[None], **voice, "h": h, "c": c})
                for j in range(k):
                    at = (first + j) * HOP
                    ola[at : at + NFFT] += frames[0, j]
                    env[at : at + NFFT] += WIN2
        out = ola / np.where(env > 1e-11, env, 1.0) * GAIN
        return out[PAD : PAD + len(x)].astype(np.float32)


def _loudest(audio: Any, length: int) -> Any:
    """The loudest ``length`` samples (10 ms steps), or all of it when no longer."""
    if len(audio) <= length:
        return np.pad(audio, (0, length - len(audio)))
    step = RATE // 100
    n = len(audio) // step
    energy = (audio[: n * step].reshape(n, step) ** 2).mean(1)
    width = length // step
    start = int(np.convolve(energy, np.ones(width), "valid").argmax()) * step
    return audio[start : start + length]


class OwnerSample:
    """Phrases the owner check accepted, in memory only, and the voice they make once 3 s are
    held. ``clear`` forgets both (sleep, the end of listening)."""

    def __init__(self, isolator: Isolator) -> None:
        self.isolator = isolator
        self._phrases: list[Any] = []
        self._voice: dict[str, Any] | None = None
        self._lock = threading.Lock()

    @property
    def seconds(self) -> float:
        return sum(len(p) for p in self._phrases) / RATE

    @property
    def ready(self) -> bool:
        return self.seconds * RATE >= SAMPLE

    def add(self, samples: Any) -> None:
        """An accepted phrase of the owner's (16 kHz). The newest are kept, at most ``KEEP_S``."""
        with self._lock:
            self._phrases.append(np.asarray(samples, np.float32).copy())
            while len(self._phrases) > 1 and self.seconds > KEEP_S:
                self._phrases.pop(0)
            self._voice = None  # made again from what is held now

    def voice(self) -> dict[str, Any] | None:
        with self._lock:
            if not self.ready:
                return None
            if self._voice is None:
                self._voice = self.isolator.voice(np.concatenate(self._phrases))
            return self._voice

    def clear(self) -> None:
        with self._lock:
            self._phrases = []
            self._voice = None


class IsolatingTranscriber:
    """A transcriber that hears only the owner's voice once the sample exists. ``isolated``
    counts the phrases it isolated and ``last_ms`` the time the last one took (numbers only)."""

    def __init__(self, inner: Any, sample: OwnerSample) -> None:
        self.inner = inner
        self.sample = sample
        self.isolated = 0
        self.last_ms: float | None = None

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    def transcribe(self, audio: Any, **kwargs: Any) -> Any:
        voice = self.sample.voice() if len(audio) >= MIN_S * RATE else None
        if voice is None:
            self.last_ms = None
            return self.inner.transcribe(audio, **kwargs)
        started = time.perf_counter()
        kept = self.sample.isolator.apply(audio, voice)
        self.last_ms = (time.perf_counter() - started) * 1000
        self.isolated += 1
        return self.inner.transcribe(kept, **kwargs)

    def heard_owner(self, samples: Any) -> None:
        """A phrase the owner check accepted: part of the sample."""
        self.sample.add(samples)

    def forget(self) -> None:
        self.sample.clear()


# ------------------------------------------------------------------ the switch
class IsolationRefused(RuntimeError):
    """Switching isolation on without what it needs; the message says what to type."""


def _voiceprint() -> Any:
    from vesper.core import speaker_id

    return speaker_id.load(key=speaker_id.store_key())


def is_on() -> bool:
    from vesper.core import voice

    return voice.load_settings().get("isolate") is True


def set_on(on: bool) -> None:
    """``vesper voice isolate on|off``. On needs the voiceprint with the owner check on: only
    phrases it accepted may make the voice kept."""
    from vesper.core import voice

    if on:
        voiceprint = _voiceprint()
        if voiceprint is None:
            raise IsolationRefused("it keeps only your voice, so it needs your voiceprint first: "
                                   "`vesper voice enroll`")  # fmt: skip
        if not getattr(voiceprint, "wake_check", False):
            raise IsolationRefused("it keeps only your voice, so the owner check must be on: "
                                   "`vesper voice owner on`")  # fmt: skip
    settings = voice.load_settings()
    settings["isolate"] = bool(on)
    voice.save_settings(settings)


def for_front_door(owner: Any, transcriber: Any) -> IsolatingTranscriber | None:
    """The transcriber a front door hears through, or None (off, no owner check, or the files
    are not there or not the pinned ones): the words are then heard as before."""
    if owner is None or not is_on() or problems():
        return None
    return IsolatingTranscriber(transcriber, OwnerSample(Isolator()))
