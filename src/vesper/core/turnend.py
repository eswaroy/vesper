"""Whether a spoken turn has ended, read from the sound (top-tier E2).

The fixed rule (``core/voice.py``: 1,000 ms of quiet, then a hold when the words end on "the",
"and", "about") hears only how long the quiet was and which word came last. Smart Turn v3.2
(Daily / Pipecat, BSD-2-Clause; ``documents/e2-download-batch.md``, approved 2026-12-04) also
hears how it was said: a Whisper Tiny encoder with a linear head, 8M parameters, int8 ONNX, gives
the chance that the speaker has finished from the last 8 s of 16 kHz sound. The discriminative row
(invariant 3): one small pass, no generative model.

The file is pinned (``speech.TURN_FILES``), checked before it is loaded, and never required: with
it missing or not the pinned file, ``load`` gives None and the fixed rule stands. The model's
reference code turns sound into Whisper's log-mel features with the ``transformers`` package; that
one step is ported here to numpy (a test holds it to the reference). Audio is scored in memory
and dropped; nothing is kept or sent.
"""

from typing import Any

from vesper.core import speech

MODEL = "turn/smart-turn-v3.2-cpu.onnx"
SECONDS = 8
N_FFT, HOP, MELS = 400, 160, 80


def problems() -> list[str]:
    return speech.verify_models(pins=speech.TURN_FILES)


def _filters() -> Any:
    from faster_whisper.feature_extractor import FeatureExtractor  # numpy only, slaney mels

    return FeatureExtractor.get_mel_filters(speech.SAMPLE_RATE, N_FFT, n_mels=MELS)


_FILTERS: Any = None


def features(audio: Any) -> Any:
    """Whisper's 80-band log-mel of the last ``SECONDS`` of ``audio`` (16 kHz, int16 or float),
    padded with silence at the start: shape (1, 80, 800), as the model reads it."""
    import numpy as np

    global _FILTERS
    if _FILTERS is None:
        _FILTERS = _filters()
    samples = np.asarray(audio)
    x = samples.astype(np.float64) / (32768.0 if samples.dtype == np.int16 else 1.0)
    length = SECONDS * speech.SAMPLE_RATE
    x = x[-length:]
    if len(x) < length:
        x = np.pad(x, (length - len(x), 0))
    x = (x - x.mean()) / np.sqrt(x.var() + 1e-7)
    window = 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(N_FFT) / N_FFT)  # periodic Hann
    padded = np.pad(x, N_FFT // 2, mode="reflect")
    frames = np.lib.stride_tricks.sliding_window_view(padded, N_FFT)[::HOP]
    power = np.abs(np.fft.rfft(frames * window, axis=-1)) ** 2
    mel = _FILTERS @ power.T
    log = np.log10(np.maximum(mel, 1e-10))[:, :-1]
    log = (np.maximum(log, log.max() - 8.0) + 4.0) / 4.0
    return log[None].astype(np.float32)


class TurnDetector:
    """The chance a turn has ended. ``session`` is an onnxruntime session (or a stand-in)."""

    def __init__(self, *, session: Any) -> None:
        self.session = session

    def finished(self, audio: Any) -> float:
        out = self.session.run(None, {"input_features": features(audio)})
        return float(out[0].reshape(-1)[0])


def load(*, threads: int = 2) -> TurnDetector | None:
    """The detector from the pinned file, or None when it is missing or not that file."""
    if problems():
        return None
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    path = speech.models_dir() / MODEL
    session = ort.InferenceSession(str(path), sess_options=options,
                                   providers=["CPUExecutionProvider"])  # fmt: skip
    return TurnDetector(session=session)
