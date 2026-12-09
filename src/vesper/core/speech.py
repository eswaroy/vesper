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
# The multilingual model (W12, documents/voice-languages.md): only for the owner's selected
# languages, fetched only when one is switched on (``vesper voice language on te``), never part
# of what the English path checks or loads.
MULTI_REPO = "Systran/faster-whisper-base"
MULTI_COMMIT = "ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66"
_MULTI_HUB = f"https://huggingface.co/{MULTI_REPO}/resolve/{MULTI_COMMIT}"
_MULTI = f"stt/faster-whisper-base/{MULTI_COMMIT}"
MULTILINGUAL: tuple[Pinned, ...] = (
    Pinned(f"{_MULTI}/model.bin", 145_217_532,
           "d01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9",
           f"{_MULTI_HUB}/model.bin"),
    Pinned(f"{_MULTI}/config.json", 2_309, "867cf1a0fece1394e01d55e287ba2f09a577c046",
           f"{_MULTI_HUB}/config.json", git_blob=True),
    Pinned(f"{_MULTI}/tokenizer.json", 2_203_239, "7818adb6de9fa3064d3ff81226fdd675be1f6344",
           f"{_MULTI_HUB}/tokenizer.json", git_blob=True),
    Pinned(f"{_MULTI}/vocabulary.txt", 459_861, "c9074644d9d1205686f16d411564729461324b75",
           f"{_MULTI_HUB}/vocabulary.txt", git_blob=True),
)  # fmt: skip
# Telugu words themselves (W12): Whisper base heard Telugu in the wrong script, 0.071 similar to the
# truth; this one 0.932 (synthetic, documents/voice-languages.md section 2). An int8 CTranslate2
# conversion by ukta-app of vasista22/whisper-telugu-small (IIT Madras), Apache-2.0. The originals
# hold pickle weights, which vesper refuses; a CT2 model.bin holds no code.
TELUGU_REPO = "ukta-app/whisper-telugu-ct2"
TELUGU_COMMIT = "bbe04dab5f753b0fb572b2ce783ea07d8fd93cb0"
_TELUGU_HUB = f"https://huggingface.co/{TELUGU_REPO}/resolve/{TELUGU_COMMIT}"
_TELUGU = f"stt/whisper-telugu-ct2/{TELUGU_COMMIT}"
TELUGU_FILES: tuple[Pinned, ...] = (
    Pinned(f"{_TELUGU}/model.bin", 248_203_797,
           "ace03c0b68402d015b8381ad66f4f712839c8549afffb66263415a8111e83b1f",
           f"{_TELUGU_HUB}/model.bin"),
    Pinned(f"{_TELUGU}/config.json", 2_614, "ef6b3e1551f788970f4a90bb19306ed42ea8723d",
           f"{_TELUGU_HUB}/config.json", git_blob=True),
    Pinned(f"{_TELUGU}/tokenizer.json", 3_653_236, "c96157aeec24bfb6b61cac4b7b2afc37980d8429",
           f"{_TELUGU_HUB}/tokenizer.json", git_blob=True),
    Pinned(f"{_TELUGU}/vocabulary.json", 1_119_969, "9a9f944b0840bfd8d6f4b07ffb00e936eb798b11",
           f"{_TELUGU_HUB}/vocabulary.json", git_blob=True),
    Pinned(f"{_TELUGU}/preprocessor_config.json", 184_990,
           "c2048dfa9fd94a052e62e908d2c4dfb18534b4d2",
           f"{_TELUGU_HUB}/preprocessor_config.json", git_blob=True),
)  # fmt: skip
# The end of a turn read from the sound (top-tier E2, core/turnend.py; the owner approved the list
# documents/e2-download-batch.md on 2026-12-04): Smart Turn v3.2's int8 CPU build, BSD-2-Clause.
# Never required to listen: without it the fixed rule stands.
TURN_REPO = "pipecat-ai/smart-turn-v3"
TURN_COMMIT = "f766f81d3cfdf7737ac64aad813d91bbfd56bf93"
TURN_FILES: tuple[Pinned, ...] = (
    Pinned("turn/smart-turn-v3.2-cpu.onnx", 8_679_182,
           "2bb026316b14a660486a75b1733cd3fbab8c2fd0314dc9af7be49f8cca967e4f",
           f"https://huggingface.co/{TURN_REPO}/resolve/{TURN_COMMIT}/smart-turn-v3.2-cpu.onnx"),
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


def multilingual_dir() -> Path:
    return models_dir() / _MULTI


def telugu_dir() -> Path:
    return models_dir() / _TELUGU


def verify_models(names: tuple[str, ...] | None = None,
                  pins: tuple[Pinned, ...] | None = None,
                  setup: str = "vesper voice setup") -> list[str]:  # fmt: skip
    """Problems with the pinned files (all, or those whose path contains one of ``names``);
    ``setup`` is the command that fetches them, named in what is missing."""
    problems = []
    for pin in PINNED if pins is None else pins:
        if names and not any(name in pin.relative for name in names):
            continue
        path = models_dir() / pin.relative
        if not path.is_file():
            how = setup if pin.url else "placed by hand, see SOURCE.txt"
            problems.append(f"{pin.relative} is missing ({how})")
        elif path.stat().st_size != pin.size or _digest(path, pin) != pin.digest:
            problems.append(f"{pin.relative} is not the pinned file; it will not be loaded")
    return problems


def setup_models(client: Any = None, resolve: Any = None,
                 pins: tuple[Pinned, ...] | None = None) -> list[str]:  # fmt: skip
    """Fetch the pinned files that are missing and have an address, then check every file.

    Returns what was fetched. Every fetch goes through ``web.download`` (the gate on every hop,
    Hugging Face's signed CDN redirect allowed as for ``hf.download``); a file that does not
    match its pin is removed and the setup fails.
    """
    from vesper.capabilities.tools import downloads, web

    owned = client is None
    client = client or web.open_client("*/*")
    fetched: list[str] = []
    pins = PINNED if pins is None else pins
    try:
        for pin in pins:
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
    problems = verify_models(pins=pins)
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
    language: str = "en"  # W12: "te" when the Telugu path heard it
    native: str = ""  # the words in their own script (never kept when the rules read them)
    # What core/telugu made of them: its kind, "request?" when a word had to be written out in
    # Latin letters, "" when it could not read them.
    read: str = ""


# Words a request to vesper is likely to hold that a general English model rarely expects:
# given to the decoder as its prompt, so "vesper" is not heard as "the best for".
# W12: the technical names added took the technical phrases from 33 to 37 of 56 exact (WER 0.122 to
# 0.087) and left plain English where it was (35 of 40; four synthetic voices, two Indian English).
VOCABULARY = ("Hey Vesper. Vesper, open Excel and select a blank workbook. Open Word, "
              "PowerPoint, Chrome, Notepad. Search arXiv, GitHub and Hugging Face. PyTorch, "
              "TensorFlow, Kaggle, GPU, CPU, LLM, PDF, CSV, JSON, docx, 5 GB.")  # fmt: skip
MAX_NAMES = 30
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
        # The owner's own names (``personal_words``), for a request's words only (W12).
        self.names: str | None = None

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
            hotwords=self.names if prompt else None,  # the wake check hears no name of the owner's
        )  # fmt: skip
        # Whisper invents words for near-silence ("Thank you."): a segment the model itself
        # rates as probably no speech, and unsure, is dropped.
        parts = [s for s in segments if not (s.no_speech_prob > 0.6 and s.avg_logprob < -0.7)]
        text = " ".join(s.text.strip() for s in parts).strip()
        probability = sum(math.exp(s.avg_logprob) for s in parts) / len(parts) if parts else 0.0
        text = without_hallucination(text, probability)
        return Heard(text, round(probability, 3), float(info.duration),
                     (time.perf_counter() - started) * 1000)  # fmt: skip


# Below this share for English a sound is taken as Telugu (W12, documents/voice-languages.md,
# synthetic, the multilingual model's own language detection): English min 0.85 (60 clips), Telugu
# under it 67 of 72 (the rest are mostly "థాంక్స్", an English word); noise, silence and coughs never
# below it (min 0.20, 60 clips), and noise is what the Telugu model hallucinates on, at a confidence
# no threshold separates from speech (no_speech 0.00, 0.64-0.78). Which Indian language the detector
# names cannot be used: for this voice it said Portuguese more often than Telugu.
TELUGU_BELOW = 0.2


class LanguageTranscriber:
    """English as before, and Telugu when the owner has switched it on (W12).

    The English model and the language detector run side by side (689 ms p50 against 545 alone and
    1,068 one after the other, AC), so English pays least. ``prompt=False``, the check that a phrase
    opens with the wake word, is always English alone: the wake word is never weakened. Whisper's
    own translation is never used: it invented "Let it cook for about 5 minutes on low flame" for
    "remind me tomorrow morning at nine" (synthetic). What the Telugu rules read becomes the English
    words they mean; what they cannot stays in Telugu, and nothing runs or answers from it, unless
    the owner has admitted the translator (E5): then it is read as English, marked "translated",
    held at HIGH and read back before it runs."""

    def __init__(self, english: Any, *, threads: int = 4, detector: Any = None,
                 telugu: Any = None, translator: Any = None) -> None:  # fmt: skip
        import concurrent.futures

        self.english = english
        # E5 (core/telugutranslate.py): IndicTrans2, only once the owner admitted it; it reads what
        # the rules could not, and the request is then held at HIGH and read back before it runs.
        self.translator = translator
        if detector is None or telugu is None:
            problems = verify_models(pins=MULTILINGUAL + TELUGU_FILES)
            if problems:
                raise SpeechModelError("; ".join(problems))
            from faster_whisper import WhisperModel

            def load(folder: Path) -> Any:
                return WhisperModel(str(folder), device="cpu", compute_type="int8",
                                    cpu_threads=threads)  # fmt: skip

            detector = detector or load(multilingual_dir())
            telugu = telugu or load(telugu_dir())
        self._detector, self._telugu = detector, telugu
        self._pool = concurrent.futures.ThreadPoolExecutor(1, thread_name_prefix="vesper-english")

    def transcribe(self, audio: Any, *, prompt: bool = True) -> Heard:
        if not prompt:
            return self.english.transcribe(audio, prompt=False)
        import time

        started = time.perf_counter()
        said_in_english = self._pool.submit(self.english.transcribe, audio)
        _, _, shares = self._detector.detect_language(audio)
        if dict(shares).get("en", 0.0) >= TELUGU_BELOW:
            return said_in_english.result()
        heard = self._heard_in_telugu(audio, started)
        return heard if heard is not None else said_in_english.result()

    def _heard_in_telugu(self, audio: Any, started: float) -> Heard | None:
        import time

        from vesper.core import telugu
        from vesper.core.languages import has_telugu

        segments, info = self._telugu.transcribe(
            audio, language="te", task="transcribe", beam_size=5, vad_filter=False,
            condition_on_previous_text=False,
        )  # fmt: skip
        parts = list(segments)
        native = " ".join(s.text.strip() for s in parts).strip()
        if not has_telugu(native):
            return None  # not Telugu after all: the English hearing stands
        probability = sum(math.exp(s.avg_logprob) for s in parts) / len(parts)
        wake, rest = telugu.after_wake_word(native)
        reading = telugu.read(rest) if rest else None
        text = reading.english if reading is not None else rest
        read = _read_as(reading)
        if reading is None and rest and self.translator is not None:
            from vesper.core.telugutranslate import READ

            text, read = self.translator.translate(rest).text.strip(), READ
        text = f"vesper {text}".strip() if wake else text
        return Heard(text, round(probability, 3), float(info.duration),
                     (time.perf_counter() - started) * 1000, "te", native, read)  # fmt: skip


def _read_as(reading: Any) -> str:
    """What the rules made of it: its kind, marked when a word had to be written out."""
    if reading is None:
        return ""
    return reading.kind if reading.sure else f"{reading.kind}?"


def personal_words() -> str | None:
    """The names of the owner's contacts and projects, for Whisper to expect (W12). Read once when
    listening starts, on this machine, and given only to the local model. Synthetic: named phrases
    went from 11 to 20 of 20 exact with 30 names offered; no name was heard that was not said, and
    technical and plain speech lost nothing (documents/voice-languages.md section 4). A store that
    cannot be read means no names, and nothing else changes."""
    from vesper.memory import contacts, projects

    names: list[str] = []
    for module, opened in ((contacts, contacts.ContactStore), (projects, projects.ProjectStore)):
        try:
            if not module.default_path().is_file():
                continue
            with opened(key=module.store_key()) as store:
                names.extend(item.name for item in store.all())
        except Exception:  # noqa: BLE001, S112 - a hint to a hearing model, never worth stopping for
            continue
    kept = list(dict.fromkeys(n.strip() for n in names if n.strip()))[:MAX_NAMES]
    return ", ".join(kept) or None


def open_transcriber(say: Any = None) -> Any:
    """What a front door hears with: English, plus the languages the owner switched on. One that
    cannot load is said and left out (English still works); it never stops vesper listening."""
    from vesper.core.languages import TELUGU, selected

    english = Transcriber()
    english.names = personal_words()
    if TELUGU not in selected():
        return english
    translator = None
    from vesper.core import telugutranslate

    if telugutranslate.switched_on():
        from vesper.core import indictrans

        try:
            translator = indictrans.Translator(indictrans.READ_TELUGU)
        except Exception as error:  # noqa: BLE001 - said; the Telugu rules go on alone
            if say is not None:
                say(f"The Telugu translator could not load ({error}); Telugu by rules only.")
    try:
        if translator is None:
            return LanguageTranscriber(english)
        return LanguageTranscriber(english, translator=translator)
    except Exception as error:  # noqa: BLE001 - said; English goes on
        if say is not None:
            say(f"Telugu could not load ({error}); listening in English only.")
        return english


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

    from vesper.core.canvas import without_blocks

    text = without_blocks(str(text))  # a picture for the page is never read out (2026-11-22)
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
