"""The voices on this laptop, to hear and to choose from the page (2026-11-21, the owner's
request: "different voice options ... all of them in my local"; documents/voices-gallery.md).

``SHELF`` is the owner's pick: every voice whose files are already on this machine, nothing that
must be fetched. The voice they speak with now (Kokoro's Emma), Windows' own eight English voices
(two of them Indian English) and the three Telugu voices W12 brought. **Nothing here downloads**:
a voice whose files are not on disk is shown as missing and cannot be chosen.

Two slots, both kept in ``data/voice/settings.json`` (so a choice survives closing the page and
restarting vesper):

- ``speaker``: the voice vesper answers in (``core/voices.chosen``), English;
- ``telugu``: the voice Telugu words are said in while Telugu is on (``core/voices.telugu_voice``).
  A Telugu voice reads Telugu only, so it is never offered as the main voice.

A sample is made on this machine, in memory, by the same engine that will speak (the owner's own
words if typed, at most ``MAX_WORDS`` characters) and handed to the page as a WAV: nothing is
written to disk, sent anywhere, or kept beyond the default line's few seconds of audio in memory.
"""

import contextlib
import io
import threading
import time
import wave
from collections import OrderedDict
from dataclasses import asdict, dataclass
from typing import Any

SPEAKER = "speaker"
TELUGU = "telugu"
MAX_WORDS = 240  # a sample of the owner's own words: at most this many characters
WINDOWS_TTL_S = 600.0  # Windows' installed voices are asked for at most this often
KEPT_SAMPLES = 16  # default-line samples kept in memory (a few seconds of audio each)


@dataclass(frozen=True, slots=True)
class Voice:
    id: str  # as core/voices takes it: "kokoro:bf_emma", "windows:ravi", "piper:te_IN-maya-medium"
    name: str
    slot: str  # SPEAKER or TELUGU
    language: str
    accent: str
    gender: str
    engine: str
    kind: str  # "neural" (a learned model on this machine) or "classic" (Windows' own)
    hue: int  # its colour on the page (degrees), fixed so a voice is always the same star
    said_name: str = ""  # its name as its own language writes it (the Telugu voices)

    @property
    def line(self) -> str:
        """What it says when the owner has typed nothing: its own name, in its own language."""
        if self.slot == TELUGU:
            return f"నమస్కారం, నేను {self.said_name or self.name}. ఈ గొంతుతో వెస్పర్ మీతో తెలుగులో మాట్లాడుతుంది."
        return (f"Hi, I'm {self.name}. This is how vesper would sound, reading you the "
                "morning briefing.")  # fmt: skip


SHELF: tuple[Voice, ...] = (
    Voice("kokoro:bf_emma", "Emma", SPEAKER, "English", "British", "female", "Kokoro 82M",
          "neural", 318),
    Voice("windows:ravi", "Ravi", SPEAKER, "English", "Indian", "male", "Windows", "classic", 28),
    Voice("windows:heera", "Heera", SPEAKER, "English", "Indian", "female", "Windows",
          "classic", 342),
    Voice("windows:david", "David", SPEAKER, "English", "American", "male", "Windows",
          "classic", 205),
    Voice("windows:mark", "Mark", SPEAKER, "English", "American", "male", "Windows", "classic",
          188),
    Voice("windows:zira", "Zira", SPEAKER, "English", "American", "female", "Windows",
          "classic", 268),
    Voice("windows:george", "George", SPEAKER, "English", "British", "male", "Windows",
          "classic", 150),
    Voice("windows:hazel", "Hazel", SPEAKER, "English", "British", "female", "Windows",
          "classic", 292),
    Voice("windows:susan", "Susan", SPEAKER, "English", "British", "female", "Windows",
          "classic", 245),
    Voice("piper:te_IN-maya-medium", "Maya", TELUGU, "Telugu", "Telugu", "female", "Piper",
          "neural", 48, "మాయ"),
    Voice("piper:te_IN-padmavathi-medium", "Padmavathi", TELUGU, "Telugu", "Telugu", "female",
          "Piper", "neural", 72, "పద్మావతి"),
    Voice("piper:te_IN-venkatesh-medium", "Venkatesh", TELUGU, "Telugu", "Telugu", "male",
          "Piper", "neural", 10, "వెంకటేష్"),
)  # fmt: skip
BY_ID = {voice.id: voice for voice in SHELF}


class VoiceError(ValueError):
    """A voice that is not on the shelf, not on this machine, or cannot say what was asked."""


# ------------------------------------------------------------------ what is here
_windows: tuple[float, list[str]] | None = None
_windows_lock = threading.Lock()


def installed_windows(now: float | None = None) -> list[str]:
    """Windows' installed English voices (``core/voices.windows_voices``: one PowerShell start),
    asked for at most every ``WINDOWS_TTL_S`` seconds."""
    global _windows
    from vesper.core import voices

    moment = time.monotonic() if now is None else now
    with _windows_lock:
        if _windows is None or moment - _windows[0] > WINDOWS_TTL_S:
            _windows = (moment, voices.windows_voices())
        return list(_windows[1])


def missing(voice: Voice, windows: list[str] | None = None) -> str:
    """Why ``voice`` cannot speak on this machine now ("" when it can). Never fetches."""
    from vesper.core import voices

    family, name = voices.parse(voice.id)
    if family is voices.WINDOWS:
        here = installed_windows() if windows is None else windows
        return "" if name in here else f"Windows has no voice called Microsoft {name.title()}"
    found = voices.problems(voice.id, deep=False)
    return found[0] if found else ""


def listing() -> dict[str, Any]:
    """The shelf as the page shows it: each voice, whether it is here, and which is chosen."""
    from vesper.core import languages, voices

    windows = installed_windows()
    current, telugu = voices.chosen(), voices.telugu_voice()
    shown = []
    for voice in SHELF:
        why = missing(voice, windows)
        chosen = voice.id == (current if voice.slot == SPEAKER else telugu)
        shown.append({**asdict(voice), "line": voice.line, "here": not why, "why": why,
                      "chosen": chosen})  # fmt: skip
    return {
        "speaker": current,
        "telugu": telugu,
        "telugu_on": languages.TELUGU in languages.selected(),
        "voices": shown,
        "max_words": MAX_WORDS,
    }


# ------------------------------------------------------------------ ready before the first tap
_warming = threading.Lock()
_warm: set[str] = set()


def warm_order() -> list[str]:
    """The neural voices to load ahead (measured 2026-11-21: a neural voice's first sample took
    17-22 s, its pinned files hashed and its model loaded; again, 30 ms): the voice vesper speaks
    with, the Telugu voice, then the others on the shelf. Windows' voices start in about 2.7 s and
    each keeps a process, so they load when tapped."""
    from vesper.core import voices

    first = [voices.chosen(), voices.telugu_voice()]
    rest = [v.id for v in SHELF if v.kind == "neural"]
    order = [v for v in dict.fromkeys(first + rest) if v in BY_ID and BY_ID[v].kind == "neural"]
    return [v for v in order if v not in _warm]


def warm(order: list[str] | None = None, *, wait: bool = False) -> bool:
    """Load the neural voices one at a time on a thread of their own, once per process; False
    when a warm-up is already going (or nothing is left to load)."""
    from vesper.core import voices

    ids = warm_order() if order is None else order
    if not ids or not _warming.acquire(blocking=False):
        return False

    def run() -> None:
        try:
            for voice_id in ids:
                if voice_id in _warm or missing(BY_ID[voice_id]):
                    continue
                with contextlib.suppress(Exception):  # tapping it says why, if it cannot load
                    engine = voices.engine(voice_id)
                    # Its first sentence is slow too (Kokoro: 14.7 s after loading, measured):
                    # one short word, made in memory and dropped, readies it.
                    engine.synthesize("Ready." if BY_ID[voice_id].slot == SPEAKER else "సరే.")
                    _warm.add(voice_id)
        finally:
            _warming.release()

    if wait:
        run()
    else:
        threading.Thread(target=run, daemon=True, name="voices-warm").start()
    return True


# ------------------------------------------------------------------ hearing one
_samples: "OrderedDict[str, tuple[bytes, float]]" = OrderedDict()
_samples_lock = threading.Lock()


def _voice(voice_id: str) -> Voice:
    voice = BY_ID.get(str(voice_id or ""))
    if voice is None:
        raise VoiceError("that voice is not one of the voices on this laptop")
    return voice


def wav_bytes(audio: Any, rate: int) -> bytes:
    """Float samples in [-1, 1] as a 16-bit mono WAV, in memory."""
    import numpy as np

    clipped = np.clip(np.asarray(audio, dtype=np.float32), -1.0, 1.0)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(int(rate))
        out.writeframes((clipped * 32767.0).astype("<i2").tobytes())
    return buffer.getvalue()


def _words(voice: Voice, text: str | None) -> str:
    """What the sample says: the owner's words, or the voice's own line."""
    from vesper.core import voices
    from vesper.core.languages import is_telugu

    typed = " ".join(str(text or "").split())
    if not typed:
        return voice.line
    if len(typed) > MAX_WORDS:
        raise VoiceError(f"a sample says at most {MAX_WORDS} characters")
    telugu = any(is_telugu(c) for c in typed if c.isalpha())
    if voice.slot == TELUGU and not telugu:
        raise VoiceError(f"{voice.name} reads Telugu: type the words in Telugu")
    if voice.slot == SPEAKER and telugu:
        raise VoiceError(f"{voice.name} reads English; Telugu words go to a Telugu voice")
    return voices.speakable(typed) if voice.slot == SPEAKER else typed


def parts_of(voice: Voice, words: str) -> list[str]:
    """What is made at a time: a sentence for an English voice (the first one plays while the
    next is made: Kokoro on battery makes speech slower than it plays, measured), the whole for a
    Telugu one."""
    from vesper.core import voices

    return (voices.sentences(words) or [words]) if voice.slot == SPEAKER else [words]


def sample(voice_id: str, text: str | None = None, part: int | None = None) -> tuple[bytes, int]:
    """(a WAV of ``voice_id`` saying ``text`` or its own line, how many parts it has). ``part``:
    only that part (from 0), so the page can play the first while the next is made; None: all
    of it. Made by the engine that will speak, on this machine; the own line is kept in memory."""
    import numpy as np

    from vesper.core import voices

    voice = _voice(voice_id)
    why = missing(voice)
    if why:
        raise VoiceError(why)
    words = _words(voice, text)
    parts = parts_of(voice, words)
    if part is not None and not 0 <= part < len(parts):
        raise VoiceError(f"there are {len(parts)} parts to this sample")
    chosen = parts if part is None else [parts[part]]
    key = f"{voice.id}#{'all' if part is None else part}"
    default = words == voice.line
    if default:
        with _samples_lock:
            if key in _samples:
                _samples.move_to_end(key)
                return _samples[key][0], len(parts)
    started = time.perf_counter()
    engine = voices.engine(voice.id)
    gap = np.zeros(int(engine.rate * engine.pause_s), dtype=np.float32)
    pieces: list[Any] = []
    for words_now in chosen:
        if pieces:
            pieces.append(gap)
        pieces.append(np.asarray(engine.synthesize(words_now), dtype=np.float32))
    if part is not None and part < len(parts) - 1:
        pieces.append(gap)  # the pause before the next part, so the parts join as one line
    audio = np.concatenate(pieces) if pieces else np.zeros(0, dtype=np.float32)
    made = wav_bytes(audio, engine.rate)
    if default:
        with _samples_lock:
            _samples[key] = (made, (time.perf_counter() - started) * 1000)
            while len(_samples) > KEPT_SAMPLES * 3:
                _samples.popitem(last=False)
    return made, len(parts)


# ------------------------------------------------------------------ choosing one
def use(voice_id: str) -> dict[str, Any]:
    """Make ``voice_id`` the voice of its slot: loaded first (a voice that cannot speak is never
    chosen), then saved in the voice settings, which outlast the page and vesper itself."""
    from vesper.core import voices

    voice = _voice(voice_id)
    why = missing(voice)
    if why:
        raise VoiceError(why)
    voices.engine(voice.id)  # loads, its pinned files checked: refused here, never after saving
    before = voices.chosen() if voice.slot == SPEAKER else voices.telugu_voice()
    if voice.slot == SPEAKER:
        voices.choose(voice.id)
    else:
        voices.choose_telugu(voice.id)
    return {"slot": voice.slot, "voice": voice.id, "name": voice.name, "before": before}
