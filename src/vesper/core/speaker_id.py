"""The owner's voice: a voiceprint a wake (and, from feature 4, an interruption) is checked against
(2026-10-16, feature 3: "a wake word that knows the owner's voice"; documents/jarvis-features.md
section 3).

``vesper voice enroll`` hears the owner say the wake word a few times through their own
microphone, in their own room, and keeps one thing: a **voiceprint**, the mean of the takes'
speaker embeddings (256 numbers), with how closely the takes agree and the threshold chosen from
them. **No audio is kept**: each take lives in memory until it is embedded. The voiceprint is
encrypted with the trace store's key whenever the trace store is (as reminders, drafts and facts
are), never leaves the machine, and ``vesper voice enroll --forget`` removes it.

**The embedding** is WeSpeaker's ResNet34 r-vector (trained on VoxCeleb2's 5,994 speakers; EER
0.72% on VoxCeleb1-O; CC-BY-4.0), ONNX, pinned by hash at one commit and checked before every
load. Its input is Kaldi's 80-bin log mel filterbank, computed here in numpy (``fbank``): checked
against kaldi-native-fbank on 16 s of synthesized speech, within 2e-4 on 131,000 values (a test
pins it).

**Two decisions use it.**

- A wake (``core/conversation.Conversation._opens_with_wake_word``): after Whisper has heard the
  phrase open with the wake word, its first two seconds must be the owner's voice, at or above a
  threshold set leniently at enrolment (``wake_threshold``): a refused owner has to say it again,
  while another voice let through must still have said "vesper" first.
- An interruption (feature 4, ``Verdict`` from ``OwnerCheck.interruption``): the phrase must be
  closer to the owner than to vesper's own voice, whose centroid is made at enrolment from the
  voice vesper speaks with (``voices``). On 39 synthetic voices in a simulated room, vesper's own
  voice was never taken for the owner (0 of 8,892) and the owner was refused 0.38% of the time.

Measured (synthetic: TTS voices standing in for people, an upper bound; the owner's own room is
theirs to try): one phrase embeds in ~90 ms on four threads; clean, an EER of 1.9% across 39
voices; with a simulated room on the test phrases only, 6.8%.
"""

import base64
import json
import os
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vesper.core.speech import Pinned, SpeechModelError, _digest, models_dir

REPO = "Wespeaker/wespeaker-voxceleb-resnet34-LM"
COMMIT = "f0c48c298fd835726c27956a5d617bad7115627e"
MODEL = Pinned(
    f"speaker/wespeaker-resnet34-lm/{COMMIT}/voxceleb_resnet34_LM.onnx", 26_530_309,
    "7bb2f06e9df17cdf1ef14ee8a15ab08ed28e8d0ef5054ee135741560df2ec068",
    f"https://huggingface.co/{REPO}/resolve/{COMMIT}/voxceleb_resnet34_LM.onnx",
)  # fmt: skip
RATE = 16_000
TAKES = 8
MIN_TAKE_S, MAX_TAKE_S = 0.4, 4.0
HEAD_S = 2.0  # what a wake is checked on: the phrase's first two seconds (Conversation.HEAD_MS)
PHRASE_S = 8.0  # what a phrase kept for a note is checked on (S12): at most its first eight seconds
# Where a wake threshold may sit, and how far under the owner's own lowest take it goes. Chosen
# on synthetic voices in a simulated room (documents/jarvis-features.md 3.2): a fixed 0.30
# refused no owner and let 9% of other voices through; tighter rules refused the owner 5-12%.
FLOOR, CEILING, MARGIN = 0.20, 0.45, 0.15
# Words vesper's own voice is enrolled with: what it says most (spoken replies, the gate).
VESPER_PHRASES = ("Yes?", "On it.", "Here is what I found.",
                  "That did not work. The reason is on screen.", "Go ahead?")  # fmt: skip
# Windows' own voices, there on every machine: the impostors the threshold is set against.
COHORT = ("george", "susan", "hazel", "mark", "zira", "david", "ravi", "heera")
COHORT_PHRASES = ("Hey vesper.", "Vesper, are you there?")
_AAD = b"vesper voiceprint 1"


# ------------------------------------------------------------------ Kaldi's filterbank
_FRAME, _SHIFT, _FFT, _MELS = 400, 160, 512, 80  # 25 ms, 10 ms at 16 kHz
_LOW_HZ, _PREEMPHASIS = 20.0, 0.97
_BANKS: Any = None
_WINDOW: Any = None


def _mel(hz: Any) -> Any:
    import numpy as np

    return 1127.0 * np.log(1.0 + np.asarray(hz, dtype=np.float64) / 700.0)


def _tables() -> tuple[Any, Any]:
    """Kaldi's triangular mel weights (the Nyquist column zero) and its Hamming window."""
    import numpy as np

    global _BANKS, _WINDOW
    if _BANKS is None:
        low, high = _mel(_LOW_HZ), _mel(RATE / 2)
        delta = (high - low) / (_MELS + 1)
        index = np.arange(_MELS)[:, None]
        left, centre, right = (low + index * delta, low + (index + 1) * delta,
                               low + (index + 2) * delta)  # fmt: skip
        mel = _mel(RATE / _FFT * np.arange(_FFT // 2))[None, :]
        weights = np.maximum(0.0, np.minimum((mel - left) / (centre - left),
                                             (right - mel) / (right - centre)))  # fmt: skip
        _BANKS = np.concatenate([weights, np.zeros((_MELS, 1))], axis=1)
        _WINDOW = 0.54 - 0.46 * np.cos(2 * np.pi * np.arange(_FRAME) / (_FRAME - 1))
    return _BANKS, _WINDOW


def fbank(samples: Any) -> Any:
    """Kaldi's log mel filterbank as WeSpeaker computes its input (torchaudio's
    ``compliance.kaldi.fbank``: 80 bins, 25/10 ms frames, Hamming, no dither, no energy, the
    samples at int16 scale): ``samples`` float mono at 16 kHz in [-1, 1] -> (frames, 80)."""
    import numpy as np

    banks, window = _tables()
    wave = np.asarray(samples, dtype=np.float64) * 32768.0
    if len(wave) < _FRAME:
        return np.zeros((0, _MELS), dtype=np.float32)
    count = 1 + (len(wave) - _FRAME) // _SHIFT
    frames = wave[np.arange(count)[:, None] * _SHIFT + np.arange(_FRAME)[None, :]]
    frames = frames - frames.mean(axis=1, keepdims=True)
    frames = frames - _PREEMPHASIS * np.concatenate([frames[:, :1], frames[:, :-1]], axis=1)
    spectrum = np.abs(np.fft.rfft(frames * window, n=_FFT, axis=1)) ** 2
    energies = spectrum @ banks.T
    return np.log(np.maximum(energies, float(np.finfo(np.float32).eps))).astype(np.float32)


# ------------------------------------------------------------------ the embedding model
def model_problems() -> list[str]:
    path = models_dir() / MODEL.relative
    if not path.is_file():
        return [f"{MODEL.relative} is missing (vesper voice enroll fetches it)"]
    if path.stat().st_size != MODEL.size or _digest(path, MODEL) != MODEL.digest:
        return [f"{MODEL.relative} is not the pinned file; it will not be loaded"]
    return []


def fetch_model(*, client: Any = None, resolve: Any = None) -> bool:
    """Fetch the pinned model if it is missing, through ``web.download`` (the egress gate on
    every hop; Hugging Face's signed CDN redirect, as for the other voice models). True when it
    was fetched; a file that does not match its pin is removed and an error raised."""
    from vesper.capabilities.tools import downloads, web

    path = models_dir() / MODEL.relative
    if path.is_file():
        return False
    owned = client is None
    client = client or web.open_client("*/*")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        got = web.download(client, MODEL.url, path, max_bytes=MODEL.size, resolve=resolve,
                           what=path.name, signed_redirects=downloads.SIGNED_REDIRECTS)  # fmt: skip
        if got.sha256 != MODEL.digest:
            path.unlink(missing_ok=True)  # vesper's own tools folder, a file it just made
            raise SpeechModelError(f"{MODEL.relative} does not match its pin; removed")
    finally:
        if owned:
            client.close()
    return True


class SpeakerModel:
    """The pinned ResNet34 on the CPU, checked before it loads. ``embed`` takes float mono
    samples at 16 kHz and returns a unit vector: two phrases' cosine is their dot product."""

    def __init__(self, *, threads: int = 2, session: Any = None) -> None:
        if session is None:
            problems = model_problems()
            if problems:
                raise SpeechModelError("; ".join(problems))
            import onnxruntime as rt

            options = rt.SessionOptions()
            options.intra_op_num_threads = threads
            options.inter_op_num_threads = 1
            session = rt.InferenceSession(str(models_dir() / MODEL.relative),
                                          sess_options=options,
                                          providers=["CPUExecutionProvider"])  # fmt: skip
        self._session = session
        self._input = session.get_inputs()[0].name

    def embed(self, samples: Any) -> Any:
        import numpy as np

        feats = fbank(samples)
        if len(feats) < 10:
            raise ValueError("too little speech to tell whose voice it is")
        feats = feats - feats.mean(axis=0, keepdims=True)  # WeSpeaker's mean normalisation
        vector = np.asarray(self._session.run(None, {self._input: feats[None]})[0][0],
                            dtype=np.float64)  # fmt: skip
        return vector / (np.linalg.norm(vector) or 1.0)


def to_16k(samples: Any, rate: int) -> Any:
    """Float mono samples at ``rate`` -> at 16 kHz."""
    import numpy as np

    audio = np.asarray(samples, dtype=np.float32)
    if rate == RATE:
        return audio
    from math import gcd

    from scipy.signal import resample_poly

    common = gcd(RATE, rate)
    return resample_poly(audio, RATE // common, rate // common).astype(np.float32)


# ------------------------------------------------------------------ the voiceprint
@dataclass(slots=True)
class Voiceprint:
    owner: list[float]  # the unit mean of the owner's takes
    own_scores: list[float]  # each take against the mean of the others
    cohort_max: float  # the most a Windows voice scored against the owner
    threshold: float  # a wake is the owner's at or above this
    takes: int
    created: str
    voices: dict[str, list[float]] = field(default_factory=dict)  # vesper's own, by voice id
    wake_check: bool = True  # `vesper voice owner off` keeps the voiceprint, stops checking wakes
    # How Whisper, without vesper's vocabulary, heard the owner's wake word at enrolment when it
    # was not "vesper"-like ("whisper" for an Indian-English "vesper"; 2026-10-18): words only,
    # never audio. They count as the wake word in the owner's voice alone.
    spellings: list[str] = field(default_factory=list)

    def score(self, embedding: Any) -> float:
        import numpy as np

        return float(np.asarray(self.owner) @ np.asarray(embedding))

    def as_dict(self) -> dict[str, Any]:
        return {"version": 1, "model": f"{REPO}@{COMMIT[:8]}",
                "owner": [round(v, 6) for v in self.owner], "own_scores": self.own_scores,
                "cohort_max": self.cohort_max, "threshold": self.threshold, "takes": self.takes,
                "created": self.created, "voices": self.voices,
                "wake_check": self.wake_check, "spellings": self.spellings}  # fmt: skip

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Voiceprint":
        return cls([float(v) for v in data["owner"]], [float(v) for v in data["own_scores"]],
                   float(data["cohort_max"]), float(data["threshold"]), int(data["takes"]),
                   str(data["created"]),
                   {k: [float(x) for x in v] for k, v in (data.get("voices") or {}).items()},
                   bool(data.get("wake_check", True)),
                   [str(s) for s in data.get("spellings") or []])  # fmt: skip


def centroid(vectors: Sequence[Any]) -> Any:
    import numpy as np

    mean = np.mean(np.asarray(vectors, dtype=np.float64), axis=0)
    return mean / (np.linalg.norm(mean) or 1.0)


def leave_one_out(vectors: Sequence[Any]) -> list[float]:
    """Each take against the mean of the others: how the owner's own voice scores."""
    scores = []
    for index, vector in enumerate(vectors):
        rest = centroid([v for i, v in enumerate(vectors) if i != index])
        scores.append(round(float(rest @ vector), 4))
    return scores


def wake_threshold(own_scores: Sequence[float], cohort_scores: Sequence[float]) -> float:
    """Leniently under the owner: the lower of their lowest take less ``MARGIN`` and the middle
    between that take and the closest Windows voice, kept within [``FLOOR``, ``CEILING``]."""
    own_low = min(own_scores)
    middle = (own_low + max(cohort_scores, default=0.0)) / 2
    return round(min(max(min(own_low - MARGIN, middle), FLOOR), CEILING), 4)


def make_voiceprint(
    owner_takes: Sequence[Any],
    model: Any,
    *,
    cohort: Iterable[Any] = (),
    vesper_voice: tuple[str, Sequence[Any]] | None = None,
) -> Voiceprint:
    """The voiceprint from the owner's takes (16 kHz audio), the Windows voices' phrases (the
    threshold's impostors) and vesper's own voice's phrases (its centroid, for interruptions)."""
    if len(owner_takes) < 3:
        raise ValueError("at least three takes are needed to tell how the owner's voice varies")
    owned = [model.embed(take) for take in owner_takes]
    owner = centroid(owned)
    cohort_scores = [float(owner @ model.embed(clip)) for clip in cohort]
    own = leave_one_out(owned)
    voices = {}
    if vesper_voice is not None:
        name, clips = vesper_voice
        voices[name] = [round(float(v), 6) for v in centroid([model.embed(c) for c in clips])]
    return Voiceprint(
        [round(float(v), 6) for v in owner], own,
        round(max(cohort_scores, default=0.0), 4), wake_threshold(own, cohort_scores),
        len(owned), time.strftime("%Y-%m-%d %H:%M"), voices,
    )  # fmt: skip


def learn_voice(voice: str, *, model: Any = None, engine: Any = None, key: Any = None,
                where: Path | None = None) -> bool:  # fmt: skip
    """Teach the stored voiceprint ``voice`` (one vesper speaks with), so an interruption is
    never vesper's own voice (feature 4). False when there is no voiceprint or it already knows
    the voice. ``engine``: the voice, synthesizing; loaded when not given."""
    key = key if key is not None else store_key()
    voiceprint = load(key=key, where=where)
    if voiceprint is None or voice in voiceprint.voices:
        return False
    if engine is None:
        from vesper.core import voices

        engine = voices.load_engine(voice)
    clips = [to_16k(engine.synthesize(line), engine.rate) for line in VESPER_PHRASES]
    model = model or SpeakerModel()
    voiceprint.voices[voice] = [round(float(v), 6)
                                for v in centroid([model.embed(c) for c in clips])]  # fmt: skip
    save(voiceprint, key=key, where=where)
    return True


# ------------------------------------------------------------------ kept on this machine
def path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "voice" / "voiceprint.json"


def store_key() -> Any:
    """The trace store's key when the trace store is encrypted, else None (plaintext, as the
    store itself is)."""
    from vesper.memory import sqlite as db
    from vesper.memory.traces import default_db_path

    return db.stored_key() if db.is_encrypted(default_db_path()) else None


def _raw_key(key: Any) -> bytes:
    text = key.reveal() if hasattr(key, "reveal") else str(key)
    return bytes.fromhex(text)


def save(voiceprint: Voiceprint, *, key: Any = None, where: Path | None = None) -> Path:
    """Write the voiceprint, encrypted (AES-GCM under ``key``) when a key is given; whole or not
    at all (a staged file replaced)."""
    target = where or path()
    plain = json.dumps(voiceprint.as_dict()).encode("utf-8")
    if key is not None:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        nonce = os.urandom(12)
        sealed = AESGCM(_raw_key(key)).encrypt(nonce, plain, _AAD)
        document = {"version": 1, "encrypted": True, "nonce": base64.b64encode(nonce).decode(),
                    "data": base64.b64encode(sealed).decode()}  # fmt: skip
    else:
        document = {"version": 1, "encrypted": False, "voiceprint": voiceprint.as_dict()}
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_suffix(".tmp")
    staged.write_bytes(json.dumps(document).encode("utf-8"))
    staged.replace(target)
    return target


def load(*, key: Any = None, where: Path | None = None) -> Voiceprint | None:
    """The owner's voiceprint, or None when there is none. An encrypted one needs ``key``."""
    source = where or path()
    try:
        document = json.loads(source.read_bytes().decode("utf-8"))
    except FileNotFoundError:
        return None
    if document.get("encrypted"):
        if key is None:
            raise SpeechModelError("the voiceprint is encrypted and the store's key is missing")
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        plain = AESGCM(_raw_key(key)).decrypt(base64.b64decode(document["nonce"]),
                                              base64.b64decode(document["data"]), _AAD)  # fmt: skip
        return Voiceprint.from_dict(json.loads(plain.decode("utf-8")))
    return Voiceprint.from_dict(document["voiceprint"])


def forget(where: Path | None = None) -> bool:
    """Remove the voiceprint (vesper's own file: nothing of the owner's files is touched)."""
    target = where or path()
    if not target.is_file():
        return False
    target.unlink()
    return True


# ------------------------------------------------------------------ the checks
@dataclass(frozen=True, slots=True)
class Verdict:
    accepted: bool
    score: float  # cosine to the owner's voiceprint
    threshold: float
    against: float | None = None  # cosine to vesper's own voice (an interruption)

    def as_detail(self) -> dict[str, Any]:
        """Numbers only, for the trace's ``heard`` detail."""
        detail = {"owner": round(self.score, 3), "threshold": round(self.threshold, 3),
                  "accepted": self.accepted}  # fmt: skip
        if self.against is not None:
            detail["vesper_voice"] = round(self.against, 3)
        return detail


class OwnerCheck:
    """The voiceprint and the model, as the listener uses them."""

    def __init__(self, model: Any, voiceprint: Voiceprint, *, voice: str | None = None) -> None:
        self.model = model
        self.voiceprint = voiceprint
        self.voice = voice  # the voice vesper speaks with now
        self.last: Verdict | None = None

    @property
    def spellings(self) -> tuple[str, ...]:
        """Words that count as the wake word in the owner's voice only: how Whisper hears an
        Indian-English "vesper" without the vocabulary, and what enrolment heard for theirs."""
        from vesper.core.voice import ACCENT_SPELLINGS

        return tuple(dict.fromkeys([*ACCENT_SPELLINGS, *self.voiceprint.spellings]))

    def wake(self, samples: Any) -> Verdict:
        """A phrase that opened with the wake word: the owner's voice? (16 kHz samples; the
        first ``HEAD_S`` seconds are used.)"""
        head = samples[: int(HEAD_S * RATE)]
        try:
            score = self.voiceprint.score(self.model.embed(head))
        except ValueError:  # too short to tell: not refused for it
            score = self.voiceprint.threshold
        verdict = Verdict(score >= self.voiceprint.threshold, score, self.voiceprint.threshold)
        self.last = verdict
        return verdict

    def voice_of(self, samples: Any) -> Any:
        """The voice in ``samples`` as a unit vector (S12), or None when too short to tell.
        At most ``PHRASE_S`` seconds are used."""
        try:
            return self.model.embed(samples[: int(PHRASE_S * RATE)])
        except ValueError:
            return None

    def lean(self, samples: Any) -> float | None:
        """How much more the voice in ``samples`` is the owner's than vesper's own (a cosine
        difference), or None without vesper's own voice learnt: while vesper speaks, a rise
        means the owner has started talking over it (feature 4)."""
        import numpy as np

        own = self.voiceprint.voices.get(self.voice or "")
        if own is None:
            return None
        embedding = self.model.embed(samples)
        return self.voiceprint.score(embedding) - float(np.asarray(own) @ embedding)

    def interruption(self, samples: Any, *, margin: float = 0.0) -> Verdict:
        """Feature 4: closer to the owner than to vesper's own voice by ``margin``? Without a
        centroid for the voice vesper speaks with, never: vesper must not interrupt itself."""
        import numpy as np

        own = self.voiceprint.voices.get(self.voice or "")
        embedding = self.model.embed(samples[: int(HEAD_S * RATE)])
        score = self.voiceprint.score(embedding)
        if own is None:
            verdict = Verdict(False, score, margin)
        else:
            against = float(np.asarray(own) @ embedding)
            verdict = Verdict(score - against >= margin, score, margin, against)
        self.last = verdict
        return verdict


def load_check(
    *, voice: str | None = None, model_factory: Callable[[], Any] | None = None
) -> tuple[OwnerCheck | None, str]:
    """(the check, "") when the owner has enrolled and wakes are checked; else (None, why)."""
    try:
        voiceprint = load(key=store_key())
    except Exception as error:  # noqa: BLE001 - a voiceprint that cannot be read checks nothing
        return None, f"the voiceprint could not be read ({type(error).__name__})"
    if voiceprint is None:
        return None, "not enrolled (vesper voice enroll)"
    if not voiceprint.wake_check:
        return None, "the owner check is off (vesper voice owner on)"
    try:
        model = (model_factory or SpeakerModel)()
    except Exception as error:  # noqa: BLE001 - said; vesper listens without the check
        return None, f"the speaker model could not load ({error})"
    return OwnerCheck(model, voiceprint, voice=voice), ""
