"""Local speech: the pinned models, speech-to-text and text-to-speech (Phase 4, voice).

Everything runs on this machine; **audio is never stored or sent** (plan section 33, rev 4).
Audio lives in memory for as long as it is being listened to or transcribed, and nothing here
writes a sound file or opens a network connection except ``setup_models``, which fetches the
pinned model files once, through ``web.download`` (the egress gate on every hop; the owner's
allowance for Hugging Face's signed CDN redirects, 2026-09-27).

**Pinned models** (the owner's yes, 2026-09-27; ``documents/phase-4-state-of-the-build.md``
section 3): every file vesper loads for voice is listed in ``PINNED`` with its size and SHA-256,
and is checked before it is loaded, every time. A file that differs is refused, never loaded:
the owner's two wake-word models (copied from ``wakeupword/``), openWakeWord's two feature
models (v0.5.1 release assets, which publish no checksum: fetched twice, identical, pinned on
first use), and ``Systran/faster-whisper-base.en`` at one exact commit (the Hub's LFS sha256).
``model.bin`` here is a CTranslate2 file, not a pickle; it is never unpickled.

- ``Transcriber``: faster-whisper, int8 on the CPU, English, greedy decoding with its voice
  activity filter; returns the words and a **confidence** (the mean token probability) so a
  shaky transcription is read back before anything acts on it.
- ``Speaker``: Windows' own SAPI voice through one long-lived Windows PowerShell process
  (``KNOWN_BINARIES``); the words go in on stdin, one line each, never as code.
"""

import contextlib
import hashlib
import math
import os
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.core.paths import tools_dir

SAMPLE_RATE = 16_000
STT_REPO = "Systran/faster-whisper-base.en"
STT_COMMIT = "3d3d5dee26484f91867d81cb899cfcf72b96be6c"


@dataclass(frozen=True, slots=True)
class Pinned:
    relative: str  # under tools/models/
    size: int
    digest: str  # sha256, or the git blob id for a small file a repository stores without LFS
    url: str | None = None  # where setup fetches it; None: placed by hand (SOURCE.txt says how)
    git_blob: bool = False


_HUB = f"https://huggingface.co/{STT_REPO}/resolve/{STT_COMMIT}"
_STT = f"stt/faster-whisper-base.en/{STT_COMMIT}"
# The wake-word files are placed by hand: the owner's two models (their yes, 2026-09-27) and
# openWakeWord's two feature models, whose GitHub release assets redirect to a signed storage
# address the egress gate refuses (and publish no checksum: fetched twice, identical, pinned).
PINNED: tuple[Pinned, ...] = (
    Pinned("wakeword/vesper.onnx", 203_183,
           "f9026f9fe4b22c1944b75e48d0a4bdd01e18da60d401cae3ff1b259b1bdae67e"),
    Pinned("wakeword/Hey_Vesper_20260523_210700.onnx", 415_224,
           "55758762e9aa63f83919da4296e9b261dee12dcbd7f4a41be464c9a682bfa08d"),
    Pinned("wakeword/melspectrogram.onnx", 1_087_958,
           "ba2b0e0f8b7b875369a2c89cb13360ff53bac436f2895cced9f479fa65eb176f"),
    Pinned("wakeword/embedding_model.onnx", 1_326_578,
           "70d164290c1d095d1d4ee149bc5e00543250a7316b59f31d056cff7bd3075c1f"),
    Pinned(f"{_STT}/model.bin", 145_216_508,
           "2a166925539a16005f14ff328359f9b9adb9dc4fb631bb3b227526862e93e2ef",
           f"{_HUB}/model.bin"),
    Pinned(f"{_STT}/config.json", 2_227, "594369787efe617005d199b03739ee0ead7e3ab7",
           f"{_HUB}/config.json", git_blob=True),
    Pinned(f"{_STT}/tokenizer.json", 2_128_466, "15d7bdf9ba25718ca2504eec6a8f02bc55af0a6a",
           f"{_HUB}/tokenizer.json", git_blob=True),
    Pinned(f"{_STT}/vocabulary.txt", 422_309, "ee695b8d3e3c10d488304e04468efec4ca27554a",
           f"{_HUB}/vocabulary.txt", git_blob=True),
)  # fmt: skip
WAKE_WORDS = {"vesper": "wakeword/vesper.onnx",
              "hey vesper": "wakeword/Hey_Vesper_20260523_210700.onnx"}  # fmt: skip
FEATURE_MODELS = ("wakeword/melspectrogram.onnx", "wakeword/embedding_model.onnx")


class SpeechModelError(RuntimeError):
    """A pinned model file is missing or is not the file that was pinned."""


def models_dir() -> Path:
    return tools_dir() / "models"


def stt_dir() -> Path:
    return models_dir() / _STT


def verify_models(names: tuple[str, ...] | None = None) -> list[str]:
    """Problems with the pinned files (all, or those whose path contains one of ``names``)."""
    problems = []
    for pin in PINNED:
        if names and not any(name in pin.relative for name in names):
            continue
        path = models_dir() / pin.relative
        if not path.is_file():
            how = "vesper voice setup" if pin.url else "placed by hand, see SOURCE.txt"
            problems.append(f"{pin.relative} is missing ({how})")
        elif path.stat().st_size != pin.size or _digest(path, pin) != pin.digest:
            problems.append(f"{pin.relative} is not the pinned file; it will not be loaded")
    return problems


def setup_models(client: Any = None, resolve: Any = None) -> list[str]:
    """Fetch the pinned files that are missing and have an address, then check every file.

    Returns what was fetched. Every fetch goes through ``web.download`` (the gate on every hop,
    Hugging Face's signed CDN redirect allowed as for ``hf.download``); a file that does not
    match its pin is removed and the setup fails.
    """
    from vesper.capabilities.tools import downloads, web

    owned = client is None
    client = client or web.open_client("*/*")
    fetched: list[str] = []
    try:
        for pin in PINNED:
            path = models_dir() / pin.relative
            if path.is_file() or pin.url is None:
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            got = web.download(client, pin.url, path, max_bytes=pin.size, resolve=resolve,
                               what=pin.relative.rsplit("/", 1)[-1],
                               signed_redirects=downloads.SIGNED_REDIRECTS)  # fmt: skip
            if (got.git_sha1 if pin.git_blob else got.sha256) != pin.digest:
                path.unlink(missing_ok=True)  # vesper's own tools folder, a file it just made
                raise SpeechModelError(f"{pin.relative} does not match its pin; removed")
            fetched.append(pin.relative)
    finally:
        if owned:
            client.close()
    problems = verify_models()
    if problems:
        raise SpeechModelError("; ".join(problems))
    return fetched


# ------------------------------------------------------------------ speech to text
@dataclass(frozen=True, slots=True)
class Heard:
    text: str
    confidence: float  # the mean token probability, 0-1
    duration_s: float  # of the speech
    elapsed_ms: float  # transcription time


# Words a request to vesper is likely to hold that a general English model rarely expects:
# given to the decoder as its prompt, so "vesper" is not heard as "the best for".
VOCABULARY = ("Hey Vesper. Vesper, open Excel and select a blank workbook. Open Word, "
              "PowerPoint, Chrome, Notepad. Search arXiv, GitHub and Hugging Face.")  # fmt: skip
# What Whisper says for silence or noise (its training data's subtitles), dropped when unsure.
HALLUCINATIONS = frozenset({"thank you", "thanks for watching", "thank you for watching", "you",
                            "bye", "thank you so much"})  # fmt: skip


def without_hallucination(text: str, probability: float) -> str:
    """ "" for one of Whisper's stock phrases heard with little confidence, else ``text``."""
    return "" if text.lower().strip(" .!") in HALLUCINATIONS and probability < 0.6 else text


class Transcriber:
    """faster-whisper base.en, int8 on the CPU. Loads the pinned model only after checking it."""

    def __init__(self, *, threads: int = 4) -> None:
        problems = verify_models(("stt",))
        if problems:
            raise SpeechModelError("; ".join(problems))
        from faster_whisper import WhisperModel

        self._model = WhisperModel(
            str(stt_dir()), device="cpu", compute_type="int8", cpu_threads=threads
        )

    def transcribe(self, audio: Any, *, prompt: bool = True) -> Heard:
        """``audio``: float32 mono samples at 16 kHz, in memory. Nothing is written.

        Measured 2026-10-03 through this laptop's speakers and microphone (the same recordings
        decoded each way): the old settings (greedy, voice-activity filter) heard "hey vesper
        what time is it" as nothing and "select a blank workbook" as nothing; with a prompt of
        vesper's own words (``VOCABULARY``), beam 5 and no filter they came back right. The
        filter dropped quiet speech; ``utterance`` already cuts the silence around it.

        ``prompt=False`` hears without that vocabulary: the check of whether a phrase heard
        while asleep opens with the wake word (2026-10-16, ``core/conversation._asleep``). With
        the prompt, Whisper heard "Vesper" in 15 of 36 short near-misses ("whisper", "best for",
        "Jasper", "pepper", "vessel"; SAPI's three voices, two levels); without it, in none,
        while it still heard 71 of 72 real wake phrases as "Vesper" or "Vespa" (synthetic: an
        upper bound, documents/conversation-memory.md).
        """
        import time

        started = time.perf_counter()
        segments, info = self._model.transcribe(
            audio, language="en", beam_size=5, vad_filter=False,
            condition_on_previous_text=False, initial_prompt=VOCABULARY if prompt else None,
        )  # fmt: skip
        # Whisper invents words for near-silence ("Thank you."): a segment the model itself
        # rates as probably no speech, and unsure, is dropped.
        parts = [s for s in segments if not (s.no_speech_prob > 0.6 and s.avg_logprob < -0.7)]
        text = " ".join(s.text.strip() for s in parts).strip()
        probability = sum(math.exp(s.avg_logprob) for s in parts) / len(parts) if parts else 0.0
        text = without_hallucination(text, probability)
        return Heard(text, round(probability, 3), float(info.duration),
                     (time.perf_counter() - started) * 1000)  # fmt: skip


# ------------------------------------------------------------------ text to speech
class Speaker:
    """Windows' SAPI voice through one long-lived Windows PowerShell process: the voice vesper
    has always used, and the default until the owner chooses another (``core/voices.py``).

    One line of text in on stdin, spoken, and a line "done" back when it has been said. The
    text is data read by a fixed script, never code; control characters are removed first.
    ``stop()`` silences a line mid-sentence (2026-10-16): SAPI's ``Speak()`` has no cancel to
    call, so its process is ended, and the next line starts a fresh one.
    """

    _SCRIPT = (
        "Add-Type -AssemblyName System.Speech;"
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
        "$s.Rate = 1;"
        "while ($null -ne ($line = [Console]::In.ReadLine())) {"
        " if ($line.Length -gt 0) { $s.Speak($line) };"
        " [Console]::Out.WriteLine('done'); [Console]::Out.Flush() }"
    )

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._process = self._start()

    def _start(self) -> subprocess.Popen[str]:
        from vesper.core.binaries import resolve_binary

        return subprocess.Popen(  # noqa: S603 - a fixed program and script
            [str(resolve_binary("powershell")), "-NoProfile", "-NonInteractive", "-Command",
             self._SCRIPT],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8",
            env={"SYSTEMROOT": os.environ.get("SYSTEMROOT", "")},
            creationflags=0x08000000,
        )  # fmt: skip

    def say(self, text: str) -> None:
        """Speak ``text`` and return when it has been said (or stopped)."""
        line = clean_for_speech(text)
        if not line:
            return
        with self._lock:
            if self._process.poll() is not None:  # stopped mid-line: a fresh voice
                self._process = self._start()
            process = self._process
            if process.stdin is None or process.stdout is None:
                return
            try:
                process.stdin.write(line + "\n")
                process.stdin.flush()
                process.stdout.readline()  # "done", or nothing once stop() ended it
            except OSError:  # ended between the check and the write: nothing to say now
                return

    def stop(self) -> None:
        """Silence the line being said now; the next ``say`` starts a fresh voice."""
        process = self._process
        if process.poll() is None:
            process.kill()

    def close(self) -> None:
        if self._process.stdin is not None:
            with contextlib.suppress(OSError):
                self._process.stdin.close()
        try:
            self._process.wait(5)
        except subprocess.TimeoutExpired:
            self._process.kill()


def clean_for_speech(text: str, limit: int = 600) -> str:
    """One line, printable, bounded; code blocks and paths are not read out character by
    character."""
    import re

    text = re.sub(r"```.*?```", " (code shown on screen) ", text, flags=re.S)
    flat = " ".join(str(text).split())
    flat = "".join(ch for ch in flat if ch.isprintable())
    return flat[:limit]


def _digest(path: Path, pin: Pinned) -> str:
    if pin.git_blob:
        data = path.read_bytes()
        header = (
            b"blob " + str(len(data)).encode() + bytes(1)
        )  # git ends its header in one zero byte
        return hashlib.sha1(header + data).hexdigest()  # noqa: S324 - git blob id, not security
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()
