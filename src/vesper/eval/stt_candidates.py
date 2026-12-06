"""Speech-to-text candidates, for measurement only (top-tier E4, documents/speech-recognition.md).

**Nothing here is used by a front door.** Each candidate is measured on the routing bench
(``vesper voice bench --stt NAME``) against what vesper hears with today, faster-whisper base.en
int8 on the CPU (``core/speech.Transcriber``). The plan's rule: adopt one only on a lower word error
rate at equal or lower delay.

- ``whisper-small``: faster-whisper small.en (``Systran``, MIT; CTranslate2's own weight format,
  not a pickle) on the GPU, float16. CTranslate2's wheel brings cuDNN; cuBLAS is taken from the
  pinned llama.cpp folder (``KNOWN_BINARIES["llama_server"]``), so no package is added. Decoded
  exactly as base.en is (``Transcriber.transcribe``: vesper's vocabulary as the prompt, beam 5).
- ``whisper-small-cpu``: the same files, int8 on the CPU: the larger model's cost without a GPU.
- ``moonshine``: Moonshine streaming small (``moonshine-ai``, MIT; safetensors) through the
  ``transformers`` classes already in ``.venv`` (never vesper dependencies, imported lazily; no
  code from the model folder is run). Built for laptops' CPUs. It takes no prompt, so vesper's
  vocabulary cannot be given to it.

Files are pinned by hash (``CANDIDATES``), fetched only by ``vesper voice setup --stt NAME`` through
``web.download`` (the Hugging Face CDN allowance) and checked before every load.
"""

import math
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.core import speech
from vesper.core.binaries import resolve_binary
from vesper.core.speech import Heard, Pinned, SpeechModelError, models_dir


@dataclass(frozen=True, slots=True)
class Candidate:
    repo: str
    commit: str
    files: tuple[Pinned, ...]
    folder: str  # under tools/models/
    size_mb: int


def _pins(repo: str, commit: str, folder: str, files: dict[str, tuple[int, str]]) -> tuple:
    hub = f"https://huggingface.co/{repo}/resolve/{commit}"
    return tuple(Pinned(f"{folder}/{name}", size, digest, f"{hub}/{name}",
                        git_blob=len(digest) == 40)
                 for name, (size, digest) in files.items())  # fmt: skip


_SMALL_REPO = "Systran/faster-whisper-small.en"
_SMALL_COMMIT = "d1d751a5f8271d482d14ca55d9e2deeebbae577f"
_SMALL_DIR = f"stt/faster-whisper-small.en/{_SMALL_COMMIT}"
_SMALL = _pins(_SMALL_REPO, _SMALL_COMMIT, _SMALL_DIR, {
    "model.bin": (483_545_366, "62b2a45b05ee59acb4a5341b33ee35e041395d378d418a18acfe4c9e768ee37a"),
    "config.json": (2_657, "ced3fd5bbb3e9f7664658065d2d36164712cf1d5"),
    "tokenizer.json": (2_128_466, "15d7bdf9ba25718ca2504eec6a8f02bc55af0a6a"),
    "vocabulary.txt": (422_309, "ee695b8d3e3c10d488304e04468efec4ca27554a"),
})  # fmt: skip
_MOON_REPO = "moonshine-ai/moonshine-streaming-small"
_MOON_COMMIT = "2c036506f23a09c18df5a50057599ba6d9280999"
_MOON_DIR = f"stt/moonshine-streaming-small/{_MOON_COMMIT}"
_MOON = _pins(_MOON_REPO, _MOON_COMMIT, _MOON_DIR, {
    "model.safetensors": (560_571_228,
                          "003635df57b9a47771fd94a6290ab517d7487d0026c165ca9f2ac90411802646"),
    "config.json": (1_579, "5211b6a78639972f1ca45e474862ba909e918b28"),
    "generation_config.json": (167, "d752582a89c92495de8e15f68dfd9187a36b6da1"),
    "preprocessor_config.json": (195, "16643c36e9f6b7985460c8c4bbfa8c86e3336c54"),
    "processor_config.json": (159, "678c84504f4001d0201483149e9c6ab893a33b83"),
    "special_tokens_map.json": (96, "8a96f945781b179251858977a871a7b1a9787aa3"),
    "tokenizer.json": (1_676_069, "95d18d455dcc0c3049f0f631ea5cfa2bed862222"),
    "tokenizer_config.json": (172, "c90657af99ab53abcb86a31d1f54645cabe2795f"),
})  # fmt: skip
CANDIDATES: dict[str, Candidate] = {
    "whisper-small": Candidate(_SMALL_REPO, _SMALL_COMMIT, _SMALL, _SMALL_DIR, 494),
    "whisper-small-cpu": Candidate(_SMALL_REPO, _SMALL_COMMIT, _SMALL, _SMALL_DIR, 494),
    "moonshine": Candidate(_MOON_REPO, _MOON_COMMIT, _MOON, _MOON_DIR, 563),
}
TOKENS_PER_S = 6.5  # Moonshine's card: a bound on the tokens a second of speech can hold
TOKEN_SLACK = 10


def problems(name: str) -> list[str]:
    """What is wrong with the candidate's pinned files (empty when every one checks)."""
    return speech.verify_models(pins=CANDIDATES[name].files,
                                setup=f"vesper voice setup --stt {name}")  # fmt: skip


def setup(name: str, client: Any = None, resolve: Any = None) -> list[str]:
    """Fetch the candidate's missing files (``vesper voice setup --stt NAME``)."""
    return speech.setup_models(client, resolve, pins=CANDIDATES[name].files)


def load(name: str, *, threads: int = 4) -> Any:
    """The candidate's transcriber, after every file checks against its pin."""
    found = problems(name)
    if found:
        raise SpeechModelError("; ".join(found))
    folder = models_dir() / CANDIDATES[name].folder
    if name == "moonshine":
        return Moonshine(folder, threads=threads)
    return WhisperCandidate(folder=folder, gpu=name == "whisper-small", threads=threads)


def cuda_libraries() -> Path:
    """Where cuBLAS is: the pinned llama.cpp CUDA build's own folder."""
    return resolve_binary("llama_server").parent


class WhisperCandidate(speech.Transcriber):
    """A larger faster-whisper, decoded exactly as the shipped transcriber decodes."""

    def __init__(self, *, folder: Path | None = None, gpu: bool = False, threads: int = 4,
                 model: Any = None) -> None:  # fmt: skip
        if model is None:
            from faster_whisper import WhisperModel

            if gpu:
                libraries = str(cuda_libraries())
                os.add_dll_directory(libraries)
                os.environ["PATH"] = libraries + os.pathsep + os.environ.get("PATH", "")
                model = WhisperModel(str(folder), device="cuda", compute_type="float16")
            else:
                model = WhisperModel(str(folder), device="cpu", compute_type="int8",
                                     cpu_threads=threads)  # fmt: skip
        self._model = model
        self.names = None


def token_budget(duration_s: float) -> int:
    return int(duration_s * TOKENS_PER_S) + TOKEN_SLACK


def heard(text: str, probabilities: list[float], duration_s: float, elapsed_ms: float) -> Heard:
    """A ``Heard`` from decoded text and each token's probability."""
    confidence = sum(probabilities) / len(probabilities) if probabilities else 0.0
    text = speech.without_hallucination(text.strip(), confidence)
    return Heard(text, round(confidence, 3), duration_s, elapsed_ms)


class Moonshine:
    """Moonshine streaming small on the CPU, the whole phrase at once (its delay is an upper
    bound: streaming would encode while the phrase is still being said)."""

    def __init__(self, folder: Path, *, threads: int = 4) -> None:
        try:
            import torch
            import transformers
        except ImportError as error:
            raise SpeechModelError("Moonshine is measured through torch and transformers in "
                                   f".venv, and they are missing: {error}") from error  # fmt: skip
        torch.set_num_threads(threads)
        self._torch = torch
        self.processor = transformers.AutoProcessor.from_pretrained(folder, local_files_only=True)
        self.model = transformers.MoonshineStreamingForConditionalGeneration.from_pretrained(
            folder, local_files_only=True, use_safetensors=True, dtype=torch.float32
        ).eval()

    def transcribe(self, audio: Any, *, prompt: bool = True) -> Heard:
        del prompt  # Moonshine takes no prompt
        started = time.perf_counter()
        duration = len(audio) / speech.SAMPLE_RATE
        inputs = self.processor(audio, sampling_rate=speech.SAMPLE_RATE, return_tensors="pt")
        with self._torch.inference_mode():
            out = self.model.generate(**inputs, max_new_tokens=token_budget(duration),
                                      return_dict_in_generate=True, output_scores=True)  # fmt: skip
            scores = self.model.compute_transition_scores(out.sequences, out.scores,
                                                          normalize_logits=True)  # fmt: skip
        text = self.processor.batch_decode(out.sequences, skip_special_tokens=True)[0]
        probabilities = [math.exp(float(s)) for s in scores[0] if math.isfinite(float(s))]
        return heard(text, probabilities, duration, (time.perf_counter() - started) * 1000)
