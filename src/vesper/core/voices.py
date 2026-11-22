"""vesper's speaking voice: an offline voice the owner chooses (2026-10-16, feature 1).

The owner: "a natural offline voice ... for 1st i want to check voices first and i want to decide
which one i want". Forty voices were auditioned on this laptop (``documents/jarvis-features.md``
section 1, the audition page): four families, each run here, on this machine, with nothing sent:

- ``supertonic:M1`` ... ``F5``: Supertone's Supertonic 3 (ONNX, ~99M parameters, OpenRAIL-M).
  Natural and fast enough to speak while a model is still answering. Text goes in as characters,
  so no espeak. The inference is a port of Supertone's MIT-licensed sample SDK (below).
- ``kokoro:<voice>``: Kokoro 82M (ONNX, Apache-2.0) through ``kokoro-onnx``. The most natural in
  published comparisons, but slower than speech on this laptop on battery (1.1-1.8x real time).
  Its pronunciation uses espeak-ng through ``phonemizer`` (both GPL-3.0; the optional ``tts``
  group). Only the project's own espeak-ng (``espeakng_loader``, in .venv) is ever loaded.
- ``piper:<voice>``: Piper (GPL-3.0, its own espeak bridge). Fast and steady, less natural.
- ``windows:<name>``: Windows' own OneCore voices (George, Susan, Heera, Ravi, ...), through
  WinRT in Windows PowerShell; nothing to download.

``default`` is the voice vesper has always used (SAPI's default voice, ``core/speech.Speaker``),
and stays until the owner runs ``vesper voice speaker NAME``: no choice is made for them.

**Pinned**: every model file is listed below with its size and SHA-256 (or the git blob id of a
small file the repository keeps without LFS), fetched once from Hugging Face at one exact commit
through ``web.download`` (the egress gate on every hop; Hugging Face's signed CDN redirect, the
owner's allowance of 2026-09-27, as for the speech-to-text model), and checked before every load.
A file that differs is never loaded. **Audio is never stored or sent**: speech is synthesized into
memory and played; nothing here writes a sound file.

Every voice the owner chose is spoken through one path (``VoiceSpeaker``): the words are made
speakable (``speakable``: markdown, links, paths, long numbers and units), split into sentences,
synthesized one sentence ahead of the one playing, and played through one output stream that
``stop()`` silences at once (feature 4 builds on it).
"""

import base64
import contextlib
import io
import json
import os
import re
import subprocess
import threading
import time
import unicodedata
import wave
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from vesper.core.speech import Pinned, SpeechModelError, _digest, clean_for_speech, models_dir

DEFAULT = "default"
SETTING = "speaker"  # the key in data/voice/settings.json (core/voice.load_settings)
THREADS = 4  # half this laptop's logical processors: the microphone and wake word keep the rest
TEST_LINE = "Hello. This is how I will sound from now on."

_HUB = "https://huggingface.co/{repo}/resolve/{commit}/{path}"


# ------------------------------------------------------------------ the catalogue
@dataclass(frozen=True, slots=True)
class Family:
    name: str  # "supertonic"
    label: str
    repo: str  # Hugging Face repository the pinned files come from ("" for Windows')
    commit: str
    folder: str  # under tools/models/
    shared: tuple[tuple[str, int, str, bool], ...]  # (path, size, digest, git_blob), all voices
    voices: dict[str, tuple[tuple[str, int, str, bool], ...]] = field(default_factory=dict)
    packages: tuple[str, ...] = ()  # importable modules the family needs
    licence: str = ""


SUPERTONIC = Family(
    "supertonic", "Supertonic 3", "Supertone/supertonic-3",
    "3cadd1ee6394adea1bd021217a0e650ede09a323", "tts/supertonic-3",
    shared=(
        ("onnx/duration_predictor.onnx", 3_700_147,
         "c3eb91414d5ff8a7a239b7fe9e34e7e2bf8a8140d8375ffb14718b1c639325db", False),
        ("onnx/text_encoder.onnx", 36_416_150,
         "c7befd5ea8c3119769e8a6c1486c4edc6a3bc8365c67621c881bbb774b9902ff", False),
        ("onnx/vector_estimator.onnx", 256_534_781,
         "883ac868ea0275ef0e991524dc64f16b3c0376efd7c320af6b53f5b780d7c61c", False),
        ("onnx/vocoder.onnx", 101_424_195,
         "085de76dd8e8d5836d6ca66826601f615939218f90e519f70ee8a36ed2a4c4ba", False),
        ("onnx/tts.json", 8_253, "28575b0793c92607a0f0a292550df9bd17709a79", True),
        ("onnx/unicode_indexer.json", 277_676, "3aaf4d33024aff0be455633c24b3636b3a810150", True),
        ("LICENSE", 15_007, "1e2cbe6cef94c8cdf3ed1fcebc0f5317ca7ad5a1", True),
    ),
    voices={name: ((f"voice_styles/{name}.json", size, blob, True),) for name, size, blob in (
        ("F1", 292_046, "421365f307ed1535d8da16845031d0e9fa3e60c5"),
        ("F2", 292_423, "b09a3a433df8a4856d1d7d64736a56ddf37a4ea3"),
        ("F3", 290_794, "a366f94c77c4b440404071f1a52bed3ccf83a5ff"),
        ("F4", 291_808, "39c78a52795320c6101b7eaf984c0e2352fbdc18"),
        ("F5", 291_479, "06983f8816ad00a8eeb7efd37a33d457587e16f8"),
        ("M1", 291_748, "bddfff85a7c4c140c11620bd7005d86681dccdac"),
        ("M2", 292_055, "602ff6c4d6d48cdb71c37461f7c175d71fe8b34b"),
        ("M3", 290_198, "000b60436b77619b933fdc33628ad737595e6794"),
        ("M4", 291_522, "aae253ae81185fa06a6469c3f1cdff04ed121ddf"),
        ("M5", 291_469, "0536b252698830f8536c077edcb94e1ce4768ab6"),
    )},
    packages=("onnxruntime", "numpy"),
    licence="model: BigScience OpenRAIL-M (use restrictions: no impersonation); inference "
            "ported from Supertone's MIT-licensed SDK",
)  # fmt: skip

KOKORO = Family(
    "kokoro", "Kokoro 82M", "onnx-community/Kokoro-82M-v1.0-ONNX",
    "1939ad2a8e416c0acfeecc08a694d14ef25f2231", "tts/kokoro-82m-onnx",
    shared=(("onnx/model.onnx", 325_532_232,
             "8fbea51ea711f2af382e88c833d9e288c6dc82ce5e98421ea61c058ce21a34cb", False),),
    voices={name: ((f"voices/{name}.bin", 522_240, sha, False),) for name, sha in (
        ("af_heart", "d583ccff3cdca2f7fae535cb998ac07e9fcb90f09737b9a41fa2734ec44a8f0b"),
        ("af_bella", "f69d836209b78eb8c66e75e3cda491e26ea838a3674257e9d4e5703cbaf55c8b"),
        ("af_nicole", "cd2191ab31b914ed7b318416b0e4440fdf392ddad9106a060819aa600a64f59a"),
        ("af_aoede", "4a004c33430762e2461eedb2013fad808ef4ab3121f5300f554476caf58d8361"),
        ("af_kore", "9be5221b6a941c04b561959b8ff0b06e809444dcc4ab7e75a7b23606f691819e"),
        ("af_sarah", "4409fbc125afabacc615d94db5398d847006a737b0247d6892b7a9a0007a2f0a"),
        ("bf_emma", "669fe0647f9dd04fcab92f1439a40eeb4c8b4ab1f82e4996fe3d918ce4a63b73"),
        ("bf_isabella", "3754352c4aaa46d17f27654ab7518d65b62ad6163a0f55a5f4330c2da2c4e94f"),
        ("am_michael", "1d1f21dd8da39c30705cd4c75d039d265e9bc4a2a93ed09bc9e1b1225eb95ba1"),
        ("am_fenrir", "c27989f741f7ee34d273a39d8a595cc0837d35f5ced9a29b7cc162614616df43"),
        ("am_puck", "fcf73c989033e9233e0b98713eca600c8c74dcc1614b37009d5450ff4a2274a0"),
        ("bm_george", "c4b235a4c1f2cd3b939fed08b899ce9385638b763f7b73a59616c4fc9bd6c9bc"),
        ("bm_fable", "f889083196807b4adb15e9204252165f503b8d33d3982e681c52443c49d798f1"),
        ("bm_lewis", "b8f671cef828c30e66fdf0b0756a76bba58f6bb3398cbbf27058642acbcedb97"),
        ("bm_daniel", "6b3194bbceffb746733cbc22c8f593dd44e401a71d53895a2dca891bc595a1e8"),
    )},
    packages=("kokoro_onnx", "phonemizer", "espeakng_loader", "onnxruntime"),
    licence="model: Apache-2.0; kokoro-onnx: MIT; phonemizer and espeak-ng: GPL-3.0",
)  # fmt: skip

_PIPER_VOICES = (
    ("en_GB-alan-medium", "en/en_GB/alan/medium", 63_201_294,
     "0a309668932205e762801f1efc2736cd4b0120329622adf62be09e56339d3330",
     4_888, "31f864659bfb7678af373cf4e58a7a0866ff52af"),
    ("en_GB-northern_english_male-medium", "en/en_GB/northern_english_male/medium", 63_201_294,
     "57a219ae8e638873db7d18893304be5069c42868f392bb95c3ff17f0690d0689",
     4_847, "1e94f02fd642271570a935c813186aaa95b2ad13"),
    ("en_GB-cori-high", "en/en_GB/cori/high", 114_219_352,
     "470b4dd634c98f8a4850d7626ffc3dfc90774628eeef6605a6dd8f88f30a5903",
     4_963, "ec08ff84191b2e7fe7dd91928b6068bca12ff81b"),
    ("en_GB-jenny_dioco-medium", "en/en_GB/jenny_dioco/medium", 63_201_294,
     "469c630d209e139dd392a66bf4abde4ab86390a0269c1e47b4e5d7ce81526b01",
     4_895, "88281754998487c1999a0cce36cbb5a7bab801ab"),
    ("en_US-ryan-high", "en/en_US/ryan/high", 120_786_792,
     "b3990d7606e183ec8dbfba70a4607074f162de1a0c412e0180d1ff60bb154eca",
     4_166, "d50091e9aeb2e7b02517749d953ade2be28dcdb1"),
    ("en_US-lessac-high", "en/en_US/lessac/high", 113_895_201,
     "4cabf7c3a638017137f34a1516522032d4fe3f38228a843cc9b764ddcbcd9e09",
     4_883, "9a525d5a00bddbd71db1dc8d97c543fb20b5dc7e"),
    # Telugu (W12, the owner's selected language; documents/voice-languages.md)
    ("te_IN-maya-medium", "te/te_IN/maya/medium", 62_950_044,
     "c3518ad4e3ca8ea6059c1e002f3772068f634960f58b237a96ff629db1c6200e",
     5_040, "5153c36bdc943b1c40dbec6e02de504d29ae8330"),
    ("te_IN-padmavathi-medium", "te/te_IN/padmavathi/medium", 63_516_050,
     "414aa5960d91ceb6e45bbdf8c27fdc71af09f205130d7be4e99470f3c2cfa57d",
     4_974, "5afaa8eee6ff257ba04497a7cbbf37bd6d513ba9"),
    ("te_IN-venkatesh-medium", "te/te_IN/venkatesh/medium", 63_516_050,
     "dfaa5b7833cd48d946f3fe18c9c934aaa4e8590aac6922fddf34783a694c3c87",
     4_973, "319f97853e9036e84422299b434d25c561b7a450"),
)  # fmt: skip
PIPER = Family(
    "piper", "Piper", "rhasspy/piper-voices", "c10ece1aade47bb51c153c893d14e5bf8e5b7117",
    "tts/piper-voices", shared=(),
    voices={name: ((f"{where}/{name}.onnx", size, sha, False),
                   (f"{where}/{name}.onnx.json", config_size, blob, True))
            for name, where, size, sha, config_size, blob in _PIPER_VOICES},
    packages=("piper", "onnxruntime"),
    licence="engine: GPL-3.0; each voice's recordings carry their own licence (MODEL_CARD)",
)  # fmt: skip

WINDOWS = Family("windows", "Windows voices", "", "", "", shared=(),
                 packages=(), licence="built into Windows")  # fmt: skip
FAMILIES = {family.name: family for family in (SUPERTONIC, KOKORO, PIPER, WINDOWS)}


def parse(voice: str) -> tuple[Family, str]:
    """``"supertonic:M1"`` -> (SUPERTONIC, "M1"). Raises ValueError for an unknown voice; a
    Windows voice is any name (whether Windows has it is found when it is loaded)."""
    family_name, _, name = voice.strip().partition(":")
    family = FAMILIES.get(family_name.lower())
    if family is None or not name:
        raise ValueError(f"unknown voice {voice!r}: say a family and a name, e.g. supertonic:M1")
    if family is WINDOWS:
        if not re.fullmatch(r"[A-Za-z][A-Za-z -]{0,40}", name):
            raise ValueError(f"unknown Windows voice {name!r}")
        return family, name.lower()
    match = next((key for key in family.voices if key.lower() == name.lower()), None)
    if match is None:
        raise ValueError(f"{family.label} has no voice {name!r}; it has "
                         + ", ".join(family.voices))  # fmt: skip
    return family, match


def pins(voice: str) -> tuple[Pinned, ...]:
    """Every pinned file ``voice`` loads (none for Windows' voices)."""
    family, name = parse(voice)
    if family is WINDOWS:
        return ()
    base = f"{family.folder}/{family.commit}"
    return tuple(
        Pinned(f"{base}/{path}", size, digest,
               _HUB.format(repo=family.repo, commit=family.commit, path=path), git_blob=blob)
        for path, size, digest, blob in (*family.shared, *family.voices[name])
    )  # fmt: skip


def download_size(voice: str) -> int:
    """Bytes still to fetch for ``voice`` (its pinned files that are not on disk)."""
    return sum(pin.size for pin in pins(voice) if not (models_dir() / pin.relative).is_file())


def problems(voice: str, *, deep: bool = True) -> list[str]:
    """Why ``voice`` cannot load now: a missing package, a missing file, a file that is not the
    pinned one (``deep``: hashed; otherwise only its size is checked)."""
    family, _ = parse(voice)
    found = [f"the {module} package is not installed (pip install -e .[tts])"
             for module in family.packages if not _importable(module)]  # fmt: skip
    for pin in pins(voice):
        path = models_dir() / pin.relative
        if not path.is_file():
            found.append(f"{pin.relative} is missing (vesper voice speaker {voice})")
        elif path.stat().st_size != pin.size or (deep and _digest(path, pin) != pin.digest):
            found.append(f"{pin.relative} is not the pinned file; it will not be loaded")
    return found


def fetch(voice: str, *, client: Any = None, resolve: Any = None,
          on_file: Callable[[str, int], Any] | None = None) -> list[str]:  # fmt: skip
    """Fetch ``voice``'s pinned files that are missing, then check every one. Returns what was
    fetched. Through ``web.download`` like ``speech.setup_models``; a file that does not match its
    pin is removed (vesper's own tools folder, a file it just made) and nothing is chosen."""
    from vesper.capabilities.tools import downloads, web

    owned = client is None
    client = client or web.open_client("*/*")
    fetched: list[str] = []
    try:
        for pin in pins(voice):
            path = models_dir() / pin.relative
            if path.is_file() or pin.url is None:
                continue
            if on_file is not None:
                on_file(pin.relative, pin.size)
            path.parent.mkdir(parents=True, exist_ok=True)
            got = web.download(client, pin.url, path, max_bytes=pin.size, resolve=resolve,
                               what=pin.relative.rsplit("/", 1)[-1],
                               signed_redirects=downloads.SIGNED_REDIRECTS)  # fmt: skip
            if (got.git_sha1 if pin.git_blob else got.sha256) != pin.digest:
                path.unlink(missing_ok=True)
                raise SpeechModelError(f"{pin.relative} does not match its pin; removed")
            fetched.append(pin.relative)
    finally:
        if owned:
            client.close()
    return fetched


def _importable(module: str) -> bool:
    import importlib.util

    return importlib.util.find_spec(module) is not None


# ------------------------------------------------------------------ the owner's choice
def chosen() -> str:
    """The voice the owner chose (``vesper voice speaker NAME``), or ``default``."""
    from vesper.core.voice import load_settings

    value = load_settings().get(SETTING)
    if not isinstance(value, str) or not value.strip():
        return DEFAULT
    if value == DEFAULT:
        return DEFAULT
    try:
        family, name = parse(value)
    except ValueError:
        return DEFAULT
    return f"{family.name}:{name}"


def choose(voice: str) -> None:
    """Remember ``voice`` (or ``default``) in the voice settings, keeping every other setting."""
    from vesper.core.voice import load_settings, save_settings

    settings = load_settings()
    if voice == DEFAULT:
        settings.pop(SETTING, None)
    else:
        family, name = parse(voice)
        settings[SETTING] = f"{family.name}:{name}"
    save_settings(settings)


# ------------------------------------------------------------------ words made speakable
_CODE = re.compile(r"```.*?```", re.S)
_INLINE_CODE = re.compile(r"`([^`]+)`")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s*", re.M)
_BULLET = re.compile(r"^\s*(?:[-*+•]|\d{1,2}[.)])\s+", re.M)
_EMPHASIS = re.compile(r"(\*\*|__|\*)(?=\S)(.+?)(?<=\S)\1")
_LINK = re.compile(r"\[([^\]\n]+)\]\([^)\s]+\)")
_URL = re.compile(r"\bhttps?://(?:www\.)?([A-Za-z0-9.-]+)[^\s)]*")
_PATH = re.compile(r"(?:\b[A-Za-z]:\\|\\\\)(?:[^\\\s]+\\)*([^\\\s]+)")
_ID = re.compile(r"\b(\d{4})\.(\d{4,5})(?:v(\d+))?\b")  # arXiv ids: digit by digit
_LONG_NUMBER = re.compile(r"\b\d{7,}\b")  # an id or a code, never a quantity: digit by digit
_UNIT = re.compile(r"(\d)\s?(GHz|MHz|kHz|Hz|TB|GB|MB|KB|kB|ms|km|kg|°C|°F)(?![A-Za-z])")
_UNITS = {"GHz": "gigahertz", "MHz": "megahertz", "kHz": "kilohertz", "Hz": "hertz",
          "TB": "terabytes", "GB": "gigabytes", "MB": "megabytes", "KB": "kilobytes",
          "kB": "kilobytes", "ms": "milliseconds", "km": "kilometres", "kg": "kilograms",
          "°C": "degrees Celsius", "°F": "degrees Fahrenheit"}  # fmt: skip
_SYMBOLS = ((re.compile(r"\s&\s"), " and "), (re.compile(r"\s\+\s"), " plus "),
            (re.compile(r"\s=\s"), " equals "), (re.compile(r"\s->\s|\s→\s"), " to "),
            (re.compile(r"\band/or\b"), "and or"))  # fmt: skip
_DIGITS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
_ENDS = re.compile(r"[.!?:;,]$")


def _spelled(digits: str) -> str:
    return " ".join(_DIGITS[int(d)] for d in digits)


def speakable(text: str, limit: int = 1200) -> str:
    """Words as a voice should read them: no code, no markdown marks, a link by its text, a web
    address by its site, a Windows path by its file name, an arXiv id or a long code digit by
    digit, units in words. A list item or heading becomes a sentence of its own. One line."""
    text = _CODE.sub(" (code shown on screen). ", str(text))
    text = _INLINE_CODE.sub(r"\1", text)
    text = _LINK.sub(r"\1", text)
    text = _URL.sub(lambda m: f"a link to {m.group(1)}", text)
    text = _PATH.sub(lambda m: m.group(1), text).replace("\\", " ")
    lines = []
    for line in text.splitlines():
        heading = bool(_HEADING.match(line)) or bool(_BULLET.match(line))
        line = _BULLET.sub("", _HEADING.sub("", line)).strip()
        if line and heading and not _ENDS.search(line):
            line += "."
        if line:
            lines.append(line)
    text = " ".join(lines)
    text = _EMPHASIS.sub(r"\2", text)
    text = _ID.sub(lambda m: f"{_spelled(m.group(1))} dot {_spelled(m.group(2))}"
                   + (f" version {m.group(3)}" if m.group(3) else ""), text)  # fmt: skip
    text = _LONG_NUMBER.sub(lambda m: _spelled(m.group(0)), text)
    text = _UNIT.sub(lambda m: f"{m.group(1)} {_UNITS[m.group(2)]}", text)
    text = text.replace("°", " degrees")  # a symbol (So) dropped below; its word is not
    for pattern, words in _SYMBOLS:
        text = pattern.sub(words, text)
    text = "".join(ch for ch in text if unicodedata.category(ch) != "So")  # emoji and pictographs
    return clean_for_speech(text, limit)


_ABBREVIATIONS = ("mr", "mrs", "ms", "dr", "prof", "st", "vs", "etc", "e.g", "i.e", "approx",
                  "no", "fig", "inc", "ltd", "jr", "sr")  # fmt: skip
_BOUNDARY = re.compile(r"(?<=[.!?])[\"')\]]*\s+(?=[\"'(\[]*[A-Z0-9])")
FIRST_PART = 90  # a longer first sentence is cut at a comma, so the first sound comes sooner
MAX_PART = 280  # Supertonic's chunks are at most 300 characters


def sentences(text: str) -> list[str]:
    """``text`` (already speakable) in the parts a voice is given one at a time: sentences, not
    cut after an abbreviation or an initial; a sentence over ``MAX_PART`` characters at its
    clauses; and a long first sentence at its first comma (after 25 characters), so the person
    hears the first words while the rest is being made."""
    parts: list[str] = []
    start = 0
    for match in _BOUNDARY.finditer(text):
        before = text[start : match.start()].rstrip()
        word = before.rsplit(" ", 1)[-1].rstrip(".!?").lower()
        if word in _ABBREVIATIONS or re.fullmatch(r"[a-z]", word):
            continue
        parts.append(text[start : match.start()].strip())
        start = match.end()
    parts.append(text[start:].strip())
    out: list[str] = []
    for part in (p for p in parts if p):
        out.extend(_shorter(part, MAX_PART))
    if out and len(out[0]) > FIRST_PART:
        comma = out[0].find(", ", 25)
        if 0 < comma < len(out[0]) - 20:
            out[0:1] = [out[0][: comma + 1], out[0][comma + 2 :]]
    return out


def _shorter(part: str, most: int) -> list[str]:
    if len(part) <= most:
        return [part]
    for mark in ("; ", ": ", ", ", " "):
        cut = part.rfind(mark, 0, most)
        if cut > most // 3:
            return [part[: cut + 1].strip(), *_shorter(part[cut + 1 :].strip(), most)]
    return [part[:most], *_shorter(part[most:], most)]


# ------------------------------------------------------------------ engines
class Engine(Protocol):
    voice: str
    rate: int
    pause_s: float  # quiet between two sentences

    def synthesize(self, text: str) -> Any: ...  # float32 mono samples in [-1, 1]


def _session(path: Path, threads: int) -> Any:
    import onnxruntime as rt

    options = rt.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    return rt.InferenceSession(str(path), sess_options=options,
                               providers=["CPUExecutionProvider"])  # fmt: skip


class SupertonicEngine:
    """Supertonic 3 on the CPU. A port of the inference in Supertone's sample SDK (supertonic
    1.3.1, ``core.py``; MIT License, Copyright (c) 2025 Supertone Inc.): the text as the model's
    character indices, the duration predictor, the text encoder, ``steps`` flow-matching steps of
    the vector estimator, the vocoder. The SDK itself is not used: it fetches its own files
    through huggingface_hub, which vesper does not (the egress gate)."""

    pause_s = 0.3  # the SDK's own silence between chunks

    def __init__(self, name: str, *, steps: int | None = None, speed: float = 1.05,
                 threads: int = THREADS, folder: Path | None = None) -> None:  # fmt: skip
        import numpy as np

        self.voice = f"supertonic:{name}"
        base = folder or models_dir() / SUPERTONIC.folder / SUPERTONIC.commit
        self._dp = _session(base / "onnx" / "duration_predictor.onnx", threads)
        self._encoder = _session(base / "onnx" / "text_encoder.onnx", threads)
        self._estimator = _session(base / "onnx" / "vector_estimator.onnx", threads)
        self._vocoder = _session(base / "onnx" / "vocoder.onnx", threads)
        config = json.loads((base / "onnx" / "tts.json").read_text(encoding="utf-8"))
        self.rate = int(config["ae"]["sample_rate"])
        self._chunk = int(config["ae"]["base_chunk_size"] * config["ttl"]["chunk_compress_factor"])
        self._latent = int(config["ttl"]["latent_dim"] * config["ttl"]["chunk_compress_factor"])
        self._index = json.loads((base / "onnx" / "unicode_indexer.json").read_text(
            encoding="utf-8"))  # fmt: skip
        style = json.loads((base / "voice_styles" / f"{name}.json").read_text(encoding="utf-8"))
        self._ttl = np.array(style["style_ttl"]["data"], dtype=np.float32).reshape(
            *style["style_ttl"]["dims"])  # fmt: skip
        self._dp_style = np.array(style["style_dp"]["data"], dtype=np.float32).reshape(
            *style["style_dp"]["dims"])  # fmt: skip
        self._steps = steps
        self.speed = speed
        self._noise = np.random.default_rng()

    @property
    def steps(self) -> int:
        """Refinement steps: 8 plugged in (the SDK's default), 5 on battery, where the laptop
        slows down and 8 measured 1.0x real time (5: 0.7x), unless set."""
        if self._steps is not None:
            return self._steps
        from vesper.core import power

        status = power.read()
        return 5 if status is not None and status.on_battery else 8

    def ids(self, text: str) -> tuple[Any, Any]:
        """The SDK's preprocessing: NFKD, its symbol replacements, punctuation spacing, a final
        full stop, the language tags; characters the model has no index for are left out."""
        import numpy as np

        text = unicodedata.normalize("NFKD", text)
        for old, new in _SUPERTONIC_REPLACE.items():
            text = text.replace(old, new)
        text = re.sub(r" ([,.!?;:'])", r"\1", text)
        text = " ".join(text.split())
        if not re.search(r"[.!?;:,'\")\]}…]$", text):
            text += "."
        text = f"<en>{text}</en>"
        codes = [self._index[ord(c)] for c in text if ord(c) < len(self._index)]
        codes = [c for c in codes if c >= 0]
        return np.array([codes], dtype=np.int64), np.ones((1, 1, len(codes)), dtype=np.float32)

    def synthesize(self, text: str) -> Any:
        import numpy as np

        ids, mask = self.ids(text)
        duration, *_ = self._dp.run(None, {"text_ids": ids, "style_dp": self._dp_style,
                                           "text_mask": mask})  # fmt: skip
        duration = duration / self.speed
        embedded, *_ = self._encoder.run(None, {"text_ids": ids, "style_ttl": self._ttl,
                                                "text_mask": mask})  # fmt: skip
        frames = max(1, (int(float(duration.max()) * self.rate) + self._chunk - 1) // self._chunk)
        latent = self._noise.standard_normal((1, self._latent, frames)).astype(np.float32)
        latent_mask = np.ones((1, 1, frames), dtype=np.float32)
        steps = self.steps
        total = np.array([steps], dtype=np.float32)
        for step in range(steps):
            latent, *_ = self._estimator.run(None, {
                "noisy_latent": latent, "text_emb": embedded, "style_ttl": self._ttl,
                "text_mask": mask, "latent_mask": latent_mask,
                "current_step": np.array([step], dtype=np.float32), "total_step": total,
            })  # fmt: skip
        wav, *_ = self._vocoder.run(None, {"latent": latent})
        return np.clip(np.asarray(wav, dtype=np.float32).reshape(-1), -1.0, 1.0)


_SUPERTONIC_REPLACE = {"–": "-", "‑": "-", "—": "-", "¯": " ", "_": " ",
                       "“": '"', "”": '"', "‘": "'", "’": "'",
                       "´": "'", "`": "'", "[": " ", "]": " ", "|": " ", "/": " ",
                       "#": " ", "→": " ", "←": " "}  # fmt: skip


class KokoroEngine:
    """Kokoro 82M (fp32: the int8 file measured 4.8x real time here, its quantized convolutions
    being slow on this CPU) through kokoro-onnx 0.6.1. Its voices are the pinned ``.bin`` files
    (raw float32, never a pickle), read after their hash is checked. Pronunciation is espeak-ng
    from the project's own ``espeakng_loader``: an espeak-ng elsewhere on the machine is never
    loaded (kokoro-onnx would fall back to one, or take ``PHONEMIZER_ESPEAK_LIBRARY``)."""

    pause_s = 0.0  # kokoro-onnx joins its own batches with the pauses punctuation asks for

    def __init__(self, name: str, *, speed: float = 1.0, threads: int = THREADS,
                 folder: Path | None = None) -> None:  # fmt: skip
        import ctypes

        import espeakng_loader
        import numpy as np
        from kokoro_onnx import Kokoro
        from kokoro_onnx.config import SAMPLE_RATE, EspeakConfig
        from kokoro_onnx.session import embedded_vocab, input_dtypes
        from kokoro_onnx.tokenizer import Tokenizer

        if os.environ.get("PHONEMIZER_ESPEAK_LIBRARY"):
            raise SpeechModelError("PHONEMIZER_ESPEAK_LIBRARY is set: vesper loads only its own "
                                   "espeak-ng; unset it to use a Kokoro voice")  # fmt: skip
        library = espeakng_loader.get_library_path()
        ctypes.cdll.LoadLibrary(library)  # raises here rather than falling back to another
        base = folder or models_dir() / KOKORO.folder / KOKORO.commit
        session = _session(base / "onnx" / "model.onnx", threads)
        style = np.fromfile(base / "voices" / f"{name}.bin", dtype="<f4").reshape(-1, 1, 256)
        # kokoro-onnx's own _setup, given the voice as an array instead of an .npz path
        # (kokoro-onnx 0.6.1, pinned): the same attributes, nothing else changed.
        engine = Kokoro.__new__(Kokoro)
        engine.sess = session
        engine.voices = {name: style}
        engine.tokenizer = Tokenizer(EspeakConfig(lib_path=library,
                                                  data_path=espeakng_loader.get_data_path()),
                                     vocab=embedded_vocab(session) or None)  # fmt: skip
        engine._input_dtypes = input_dtypes(session)
        engine._tokens_input = "input_ids" if "input_ids" in engine._input_dtypes else "tokens"
        engine.has_timings = "duration" in {o.name for o in session.get_outputs()}
        vocab = engine.tokenizer.vocab
        engine._stops = frozenset(vocab[mark] for mark in ".!?" if mark in vocab)
        engine._spaces = frozenset(vocab[mark] for mark in " " if mark in vocab)
        self._engine = engine
        self._name = name
        self._lang = "en-gb" if name.startswith("b") else "en-us"
        self.voice = f"kokoro:{name}"
        self.rate = int(SAMPLE_RATE)
        self.speed = speed

    def synthesize(self, text: str) -> Any:
        import numpy as np

        audio, _ = self._engine.create(text, voice=self._name, speed=self.speed, lang=self._lang)
        return np.clip(np.asarray(audio, dtype=np.float32), -1.0, 1.0)


class PiperEngine:
    """A Piper voice (its own espeak bridge and data, inside the piper-tts package)."""

    pause_s = 0.25

    def __init__(self, name: str, *, folder: Path | None = None) -> None:
        from piper import PiperVoice

        where = next(w for n, w, *_ in _PIPER_VOICES if n == name)
        base = folder or models_dir() / PIPER.folder / PIPER.commit
        model = base / where / f"{name}.onnx"
        self._voice = PiperVoice.load(model, config_path=f"{model}.json")
        self.voice = f"piper:{name}"
        self.rate = int(self._voice.config.sample_rate)

    def synthesize(self, text: str) -> Any:
        import numpy as np

        parts = [chunk.audio_float_array for chunk in self._voice.synthesize(text)]
        return np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)


class WindowsEngine:
    """A Windows OneCore voice, through WinRT in one long-lived Windows PowerShell process
    (``KNOWN_BINARIES``): the voice's name in an environment variable, the words on stdin one
    line each, never as code; each answer is the WAV it made, base64 on one line, in memory."""

    pause_s = 0.0  # Windows' voice ends its own sentences with a pause

    _SCRIPT = (
        "$ErrorActionPreference = 'Stop';"
        "[Console]::InputEncoding = [Text.Encoding]::UTF8;"
        "Add-Type -AssemblyName System.Runtime.WindowsRuntime;"
        "$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {"
        " $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and"
        " $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0];"
        "[void][Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis,"
        " ContentType = WindowsRuntime];"
        "$synth = New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer;"
        "$voice = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices | Where-Object {"
        " $_.DisplayName -eq $env:VESPER_VOICE } | Select-Object -First 1;"
        "if ($null -eq $voice) { [Console]::Out.WriteLine('novoice'); exit 3 };"
        "$synth.Voice = $voice;"
        "[Console]::Out.WriteLine('ready'); [Console]::Out.Flush();"
        "while ($null -ne ($line = [Console]::In.ReadLine())) {"
        " try {"
        " $op = $asTask.MakeGenericMethod([Windows.Media.SpeechSynthesis.SpeechSynthesisStream])"
        ".Invoke($null, @($synth.SynthesizeTextToStreamAsync($line)));"
        " $op.Wait(-1) | Out-Null;"
        " $net = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($op.Result);"
        " $ms = New-Object System.IO.MemoryStream; $net.CopyTo($ms);"
        " [Console]::Out.WriteLine([Convert]::ToBase64String($ms.ToArray()))"
        " } catch { [Console]::Out.WriteLine('error') };"
        " [Console]::Out.Flush() }"
    )

    def __init__(self, name: str, *, popen: Callable[..., Any] | None = None) -> None:
        from vesper.core.binaries import resolve_binary

        self.voice = f"windows:{name}"
        display = f"Microsoft {name.title()}"
        self._lock = threading.Lock()
        self._process = (popen or subprocess.Popen)(  # noqa: S603 - a fixed program and script
            [str(resolve_binary("powershell")), "-NoProfile", "-NonInteractive", "-Command",
             self._SCRIPT],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", env={**_windows_env(), "VESPER_VOICE": display},
            creationflags=0x08000000,
        )  # fmt: skip
        first = self._process.stdout.readline().strip() if self._process.stdout else ""
        if first != "ready":
            self.close()
            raise SpeechModelError(
                f"Windows has no voice called {display}"
                if first == "novoice"
                else "Windows' voice did not start"
            )
        self.rate = 0  # set from the first answer's WAV header
        self._probe()

    def _probe(self) -> None:
        audio, rate = self._wav("Ready.")
        self.rate = rate

    def _wav(self, text: str) -> tuple[Any, int]:
        line = " ".join(text.split())
        with self._lock:
            if self._process.stdin is None or self._process.stdout is None:
                raise SpeechModelError("Windows' voice is not running")
            self._process.stdin.write(line + "\n")
            self._process.stdin.flush()
            answer = self._process.stdout.readline().strip()
        if not answer:
            raise SpeechModelError("Windows' voice stopped")
        if answer == "error":
            raise SpeechModelError("Windows' voice could not say that line")
        return decode_wav(base64.b64decode(answer))

    def synthesize(self, text: str) -> Any:
        audio, rate = self._wav(text)
        if rate != self.rate:
            raise SpeechModelError(f"Windows' voice changed rate ({rate} after {self.rate})")
        return audio

    def close(self) -> None:
        if self._process.stdin is not None:
            self._process.stdin.close()
        try:
            self._process.wait(5)
        except subprocess.TimeoutExpired:
            self._process.kill()


class SapiEngine(WindowsEngine):
    """Today's voice (SAPI's default, at vesper's rate) made into audio in memory rather than
    played: what vesper's own voice sounds like when the owner has not chosen another, for the
    owner check (``core/speaker_id.py``). Same process and protocol as ``WindowsEngine``."""

    _SCRIPT = (
        "$ErrorActionPreference = 'Stop';"
        "[Console]::InputEncoding = [Text.Encoding]::UTF8;"
        "Add-Type -AssemblyName System.Speech;"
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
        "$s.Rate = 1;"
        "[Console]::Out.WriteLine('ready'); [Console]::Out.Flush();"
        "while ($null -ne ($line = [Console]::In.ReadLine())) {"
        " try {"
        " $ms = New-Object System.IO.MemoryStream; $s.SetOutputToWaveStream($ms);"
        " $s.Speak($line); $s.SetOutputToNull();"
        " [Console]::Out.WriteLine([Convert]::ToBase64String($ms.ToArray()))"
        " } catch { [Console]::Out.WriteLine('error') };"
        " [Console]::Out.Flush() }"
    )

    def __init__(self, *, popen: Callable[..., Any] | None = None) -> None:
        super().__init__("default", popen=popen)
        self.voice = DEFAULT


def _windows_env() -> dict[str, str]:
    """All a WinRT voice script is given of vesper's environment: WinRT's synthesizer fails
    ("file not found") without WINDIR as well as SYSTEMROOT (found 2026-10-16)."""
    root = os.environ.get("SYSTEMROOT", "")
    return {"SYSTEMROOT": root, "WINDIR": os.environ.get("WINDIR", root)}


_LIST_SCRIPT = (
    "[void][Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis,"
    " ContentType = WindowsRuntime];"
    "[Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices | ForEach-Object {"
    " $_.DisplayName + '|' + $_.Language }"
)


def windows_voices(run: Callable[..., Any] | None = None) -> list[str]:
    """The English Windows voices installed here, as ``windows:<name>`` takes them."""
    from vesper.core.binaries import resolve_binary

    try:
        done = (run or subprocess.run)(  # noqa: S603 - a fixed program and script
            [str(resolve_binary("powershell")), "-NoProfile", "-NonInteractive", "-Command",
             _LIST_SCRIPT],
            capture_output=True, text=True, encoding="utf-8", timeout=20, env=_windows_env(),
            creationflags=0x08000000,
        )  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return []
    names = []
    for line in (done.stdout or "").splitlines():
        display, _, language = line.strip().partition("|")
        if language.lower().startswith("en") and display.startswith("Microsoft "):
            name = display.removeprefix("Microsoft ").split(" ")[0].lower()
            if name not in names:
                names.append(name)
    return names


def decode_wav(data: bytes) -> tuple[Any, int]:
    """16-bit PCM WAV bytes -> (float32 mono samples, rate). Nothing is written."""
    import numpy as np

    with wave.open(io.BytesIO(data), "rb") as handle:
        rate, width, channels = (handle.getframerate(), handle.getsampwidth(),
                                 handle.getnchannels())  # fmt: skip
        raw = handle.readframes(handle.getnframes())
    if width != 2:
        raise SpeechModelError(f"unexpected sample width {width}")
    audio = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    return audio, int(rate)


def load_engine(voice: str, *, verify: bool = True) -> Engine:
    """The engine for ``voice``, its pinned files checked first (``verify``); ``default`` is
    today's SAPI voice made into audio in memory (``SapiEngine``)."""
    if voice == DEFAULT:
        return SapiEngine()
    family, name = parse(voice)
    if verify:
        found = problems(voice)
        if found:
            raise SpeechModelError("; ".join(found))
    if family is SUPERTONIC:
        return SupertonicEngine(name)
    if family is KOKORO:
        return KokoroEngine(name)
    if family is PIPER:
        return PiperEngine(name)
    return WindowsEngine(name)


_ENGINES: dict[str, Engine] = {}
_ENGINES_LOCK = threading.Lock()


def engine(voice: str) -> Engine:
    """``voice``'s engine, loaded once per process (a reminder said by ``vesper ui`` does not
    reload a model each time)."""
    with _ENGINES_LOCK:
        if voice not in _ENGINES:
            _ENGINES[voice] = load_engine(voice)
        return _ENGINES[voice]


# ------------------------------------------------------------------ playing
class Player:
    """Audio played through one output stream at one rate, fed a sentence at a time. While the
    next sentence is still being made, the stream plays quiet; ``end()`` lets it finish what it
    has; ``stop()`` silences it at once and drops the rest."""

    def __init__(self, rate: int, *, stream: Callable[..., Any] | None = None,
                 tap: Callable[[Any], None] | None = None) -> None:  # fmt: skip
        self.rate = rate
        self._pending: deque[Any] = deque()
        self._offset = 0
        self._ended = False
        # Feature 4: what is played, at 16 kHz, handed to ``tap`` as the sound card takes it
        # (core/echo.REFERENCE, so the microphone can have vesper's own voice taken out).
        self._tap = tap
        self._pending16: deque[Any] = deque()
        self._offset16 = 0
        self._owed16 = 0.0
        self._lock = threading.Lock()
        self._stopped = threading.Event()
        self._done = threading.Event()
        self._started = False
        self.played_s = 0.0
        open_stream = stream or _output_stream
        self._stream, self._finished_signal = open_stream(rate, self._fill, self._done.set)

    def feed(self, audio: Any) -> None:
        if self._stopped.is_set() or len(audio) == 0:
            return
        twin = None
        if self._tap is not None:
            from vesper.core.speaker_id import to_16k

            twin = to_16k(audio, self.rate)  # made here, never on the sound card's thread
        with self._lock:
            self._pending.append(audio)
            if twin is not None:
                self._pending16.append(twin)
        if not self._started:
            self._started = True
            self._stream.start()

    def end(self) -> None:
        with self._lock:
            self._ended = True
        if not self._started:
            self._done.set()

    def stop(self) -> None:
        self._stopped.set()
        with self._lock:
            self._pending.clear()
            self._pending16.clear()
        if self._started:
            with contextlib.suppress(Exception):  # a stream already ended is already silent
                self._stream.abort()
        self._done.set()

    @property
    def stopped(self) -> bool:
        return self._stopped.is_set()

    def wait(self, timeout: float | None = None) -> bool:
        return self._done.wait(timeout)

    def close(self) -> None:
        with contextlib.suppress(Exception):  # closing a stream that never opened
            self._stream.close()

    def _fill(self, out: Any, frames: int, time_info: Any, status: Any) -> None:
        written = 0
        with self._lock:
            if self._stopped.is_set():
                out.fill(0)
                raise self._finished_signal
            while written < frames and self._pending:
                chunk = self._pending[0]
                take = min(frames - written, len(chunk) - self._offset)
                out[written : written + take, 0] = chunk[self._offset : self._offset + take]
                written += take
                self._offset += take
                if self._offset >= len(chunk):
                    self._pending.popleft()
                    self._offset = 0
            finished = self._ended and not self._pending
            played16 = self._played16(frames) if self._tap is not None else None
        self.played_s += written / self.rate
        if written < frames:
            out[written:, 0] = 0
        if played16 is not None:
            self._tap(played16)
        if finished:
            raise self._finished_signal

    def _played16(self, frames: int) -> Any:
        """The 16 kHz copy of the ``frames`` just handed to the sound card (quiet where it played
        quiet). Under the lock."""
        import numpy as np

        self._owed16 += frames * 16_000 / self.rate
        count = int(self._owed16)
        self._owed16 -= count
        taken: list[Any] = []
        need = count
        while need and self._pending16:
            chunk = self._pending16[0]
            take = min(need, len(chunk) - self._offset16)
            taken.append(chunk[self._offset16 : self._offset16 + take])
            self._offset16 += take
            need -= take
            if self._offset16 >= len(chunk):
                self._pending16.popleft()
                self._offset16 = 0
        if need:
            taken.append(np.zeros(need, dtype=np.float32))
        return np.concatenate(taken) if taken else np.zeros(0, dtype=np.float32)


def _output_stream(rate: int, callback: Callable[..., None],
                   finished: Callable[[], None]) -> tuple[Any, type[BaseException]]:  # fmt: skip
    import sounddevice

    stream = sounddevice.OutputStream(samplerate=rate, channels=1, dtype="float32",
                                      callback=callback, finished_callback=finished,
                                      latency="low")  # fmt: skip
    return stream, sounddevice.CallbackStop


# ------------------------------------------------------------------ the speaker
class VoiceSpeaker:
    """The chosen voice, as the front doors use a speaker: ``say(text)`` returns once it has
    been said (or stopped); ``stop()``, from any thread, silences it at once. Each sentence is
    made while the one before it plays, so a long answer has no gaps whenever the voice is
    faster than speech, and the first words come after one short part is made."""

    def __init__(self, voice: str, *, load: Callable[[str], Engine] | None = None,
                 player: Callable[[int], Player] | None = None, preload: bool = True,
                 tap: Callable[[Any], None] | None = None) -> None:  # fmt: skip
        self.voice = voice
        self._load = load or engine
        self._player_factory = player or (lambda rate: Player(rate, tap=tap))
        self._engine: Engine | None = None
        self._player: Player | None = None
        # One stop token per line: a stopped line's sentence still being made never resumes
        # when the next line starts (feature 4: the owner interrupting).
        self._stopped = threading.Event()
        self._synth = threading.Lock()  # one sentence at a time per engine
        self.last: dict[str, float] = {}  # first_audio_ms, synth_ms, audio_s of the last line
        if preload:
            self._engine = self._load(voice)

    @property
    def engine(self) -> Engine:
        if self._engine is None:
            self._engine = self._load(self.voice)
        return self._engine

    def say(self, text: str) -> None:
        parts = sentences(speakable(text))
        if not parts:
            return
        engine = self.engine
        stopped = self._stopped = threading.Event()
        player = self._player_factory(engine.rate)
        self._player = player
        started = time.perf_counter()
        timing = {"first_audio_ms": 0.0, "synth_ms": 0.0, "audio_s": 0.0}
        failure: list[BaseException] = []

        def make() -> None:
            import numpy as np

            try:
                for number, part in enumerate(parts):
                    if stopped.is_set():
                        break
                    made = time.perf_counter()
                    with self._synth:
                        audio = engine.synthesize(part)
                    timing["synth_ms"] += (time.perf_counter() - made) * 1000
                    if number == 0:
                        timing["first_audio_ms"] = (time.perf_counter() - started) * 1000
                    if engine.pause_s and number < len(parts) - 1:
                        audio = np.concatenate([audio, np.zeros(int(engine.pause_s * engine.rate),
                                                                dtype=np.float32)])  # fmt: skip
                    timing["audio_s"] += len(audio) / engine.rate
                    player.feed(audio)
            except BaseException as error:  # noqa: BLE001 - handed to the caller below
                failure.append(error)
            finally:
                player.end()

        maker = threading.Thread(target=make, name="vesper-voice-synth", daemon=True)
        maker.start()
        try:
            while not player.wait(0.1):
                if stopped.is_set():
                    player.stop()
            # Stopped: return at once (the owner is speaking; vesper must stop counting as
            # speaking). The sentence being made finishes on its own thread and is dropped.
            maker.join(0.0 if stopped.is_set() else 5.0)
        finally:
            player.close()
            self._player = None
            self.last = {k: round(v, 3) for k, v in timing.items()}
        if failure and not stopped.is_set():
            raise failure[0]

    def stop(self) -> None:
        self._stopped.set()
        player = self._player
        if player is not None:
            player.stop()

    def close(self) -> None:
        self.stop()


class Fallback:
    """Today's voice, with the reason the chosen one is not speaking (said once, not spoken)."""

    def __init__(self, speaker: Any, why: str) -> None:
        self.speaker = speaker
        self.why = why

    def say(self, text: str) -> None:
        self.speaker.say(text)

    def stop(self) -> None:
        stop = getattr(self.speaker, "stop", None)
        if stop is not None:
            stop()

    def close(self) -> None:
        self.speaker.close()


TELUGU_VOICE = "piper:te_IN-maya-medium"
TELUGU_SETTING = "telugu_speaker"  # the owner's Telugu voice (the Voices view, 2026-11-21)


def telugu_voice() -> str:
    """The voice Telugu words are said in: the owner's choice of the Telugu voices on the shelf,
    else Maya (W12's)."""
    from vesper.core.voice import load_settings

    value = load_settings().get(TELUGU_SETTING)
    names = {f"piper:{name}" for name in PIPER.voices if name.startswith("te_IN-")}
    return value if isinstance(value, str) and value in names else TELUGU_VOICE


def choose_telugu(voice: str) -> None:
    """Remember ``voice`` as the Telugu voice, keeping every other setting."""
    from vesper.core.voice import load_settings, save_settings

    family, name = parse(voice)
    if family is not PIPER or not name.startswith("te_IN-"):
        raise ValueError(f"{voice} is not a Telugu voice")
    settings = load_settings()
    settings[TELUGU_SETTING] = f"piper:{name}"
    save_settings(settings)


class ScriptSpeaker:
    """Telugu words in a Telugu voice, everything else in the owner's chosen one (W12): only when
    Telugu is switched on. The Telugu voice loads on its first word, a line in one script alone
    goes straight to its voice, and a voice that cannot load says nothing rather than noise."""

    def __init__(self, main: Any, *, tap: Callable[[Any], None] | None = None,
                 voice: str | None = None,
                 telugu: Callable[[], Any] | None = None) -> None:  # fmt: skip
        self.main = main
        self._make = telugu or (
            lambda: VoiceSpeaker(voice or telugu_voice(), preload=False, tap=tap)
        )
        self._telugu: Any = None
        self._stopped = threading.Event()
        self.why = getattr(main, "why", "")

    def __getattr__(self, name: str) -> Any:
        return getattr(self.main, name)

    def say(self, text: str) -> None:
        from vesper.core.languages import is_telugu

        self._stopped.clear()
        for run, in_telugu in script_runs(text, is_telugu):
            if self._stopped.is_set():
                return
            if not in_telugu:
                self.main.say(run)
                continue
            try:
                if self._telugu is None:
                    self._telugu = self._make()
                self._telugu.say(run)
            except Exception as error:  # noqa: BLE001 - the main voice cannot read this script
                self.why = f"the Telugu voice could not speak ({type(error).__name__})"

    def stop(self) -> None:
        self._stopped.set()
        for speaker in (self.main, self._telugu):
            stop = getattr(speaker, "stop", None)
            if stop is not None:
                stop()

    def close(self) -> None:
        for speaker in (self.main, self._telugu):
            close = getattr(speaker, "close", None)
            if close is not None:
                close()


def script_runs(text: str, in_script: Callable[[str], bool]) -> list[tuple[str, bool]]:
    """``text`` cut where its script changes; a digit or a mark goes with what it follows, and a
    run with nothing to say is dropped ("విన్నది: open excel. సరేనా?" is three runs)."""
    runs: list[tuple[str, bool]] = []
    current: list[str] = []
    state: bool | None = None
    for character in text:
        here = in_script(character) if character.isalpha() or _is_mark(character) else None
        if here is not None and state is not None and here != state:
            runs.append(("".join(current).strip(), state))
            current = []
        if here is not None:
            state = here
        current.append(character)
    if current:
        runs.append(("".join(current).strip(), bool(state)))
    return [(run, script) for run, script in runs if any(c.isalnum() or _is_mark(c) for c in run)]


def _is_mark(character: str) -> bool:
    import unicodedata

    return unicodedata.category(character)[0] == "M"


def open_speaker(*, preload: bool = True, voice: str | None = None,
                 today: Callable[[], Any] | None = None,
                 tap: Callable[[Any], None] | None = None) -> Any:  # fmt: skip
    """The speaker every front door uses: the owner's chosen voice, or today's (SAPI's default
    voice, ``core/speech.Speaker``) when none is chosen. A chosen voice that cannot load (a file
    gone, a package missing) falls back to today's voice and says why in ``.why``; it never
    stops vesper from speaking.

    ``tap`` (feature 4: interrupting): every voice, today's included, plays through vesper's own
    player, which hands what it plays to ``tap`` (``core/echo.REFERENCE``)."""
    from vesper.core.languages import TELUGU, selected
    from vesper.core.speech import Speaker

    make_today = today or Speaker
    voice = voice or chosen()
    if voice == DEFAULT and tap is None:
        main = make_today()
    else:
        try:
            main = VoiceSpeaker(voice, preload=preload, tap=tap)
        except Exception as error:  # noqa: BLE001 - never silent: today's voice speaks instead
            main = Fallback(make_today(), f"{voice} could not load ({error}); using today's voice")
    return ScriptSpeaker(main, tap=tap) if TELUGU in selected() else main


def choice_mark() -> tuple[str, str, bool]:
    """What decides which speaker speaks: the chosen voice, the Telugu voice, Telugu on."""
    from vesper.core.languages import TELUGU, selected

    return chosen(), telugu_voice(), TELUGU in selected()


class Following:
    """A speaker that follows the owner's choice (2026-11-22, vesper core): before each line it
    reads the choice again, and when it changed (the Voices view, ``vesper voice speaker``, Telugu
    switched) the old speaker is closed and the new one opened, so a long-running front door (the
    tray, ``vesper voice``, the core) speaks in it from its next line, never mid-line."""

    def __init__(self, make: Callable[[], Any], mark: Callable[[], Any] = choice_mark) -> None:
        self._make, self._mark = make, mark
        self._seen = mark()
        self.speaker = make()

    def __getattr__(self, name: str) -> Any:
        return getattr(self.speaker, name)

    def say(self, text: str) -> None:
        now = self._mark()
        if now != self._seen:
            old, self._seen = self.speaker, now
            self.speaker = self._make()
            close = getattr(old, "close", None)
            if close is not None:
                with contextlib.suppress(Exception):
                    close()
        self.speaker.say(text)

    def stop(self) -> None:
        stop = getattr(self.speaker, "stop", None)
        if stop is not None:
            stop()

    def close(self) -> None:
        close = getattr(self.speaker, "close", None)
        if close is not None:
            close()


def following(*, tap: Callable[[Any], None] | None = None,
              today: Callable[[], Any] | None = None) -> Following:  # fmt: skip
    """``open_speaker`` that follows the owner's choice while the process runs."""
    extra = {"today": today} if today is not None else {}
    return Following(lambda: open_speaker(tap=tap, **extra))


def say_once(text: str) -> None:
    """One line in the chosen voice (a reminder falling due, ``core/alarms.py``)."""
    speaker = open_speaker()
    try:
        speaker.say(text)
    finally:
        speaker.close()


def describe(voice: str) -> str:
    """One line for ``vesper voice speaker``: what ``voice`` is."""
    if voice == DEFAULT:
        return "default: Windows' default SAPI voice, at vesper's usual speed (today's voice)"
    family, name = parse(voice)
    return f"{family.name}:{name} ({family.label})"


def catalogue() -> Iterable[str]:
    """Every voice id that can be chosen, Windows' known ones included."""
    yield DEFAULT
    for family in (SUPERTONIC, KOKORO, PIPER):
        for name in family.voices:
            yield f"{family.name}:{name}"
    for name in ("george", "susan", "hazel", "ravi", "heera", "mark", "david", "zira"):
        yield f"windows:{name}"
