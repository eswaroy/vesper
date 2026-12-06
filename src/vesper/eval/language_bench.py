"""W12: how spoken words come back, by language and room (``vesper voice bench --languages``).

Synthetic voices through the real models, nothing kept: Piper's Telugu voices and Windows' English
ones (the Indian English ones when installed), quiet, under a fan, under another voice talking,
and with a pause in the middle. Synthetic speech is an upper bound on any person in any room: the
owner's own numbers are ``vesper voice trial``'s. What counts most is never a wrong reading: a
"no" heard as a "yes", or a Telugu request read as a different request.
"""

import re
import time
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import numpy as np
import yaml

AUDIO = Path(__file__).with_name("golden") / "voice_audio.yaml"
RATE = 16_000
TELUGU_VOICES = ("te_IN-maya-medium", "te_IN-venkatesh-medium", "te_IN-padmavathi-medium")
ROOMS = ("quiet", "fan", "voice", "pause")
_WORDS = re.compile(r"[^a-z0-9.% ]")


def load(path: Path = AUDIO) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def plain(text: str) -> str:
    return " ".join(_WORDS.sub(" ", text.lower().replace(",", " ")).split()).rstrip(".")


def to_16k(audio: Any, rate: int) -> Any:
    samples = np.asarray(audio, dtype=np.float32)
    if rate == RATE:
        return samples
    length = int(len(samples) * RATE / rate)
    return np.interp(np.linspace(0, len(samples) - 1, length), np.arange(len(samples)),
                     samples).astype(np.float32)  # fmt: skip


def in_room(clip: Any, room: str, other: Any, rng: Any, *, under_db: float = 10.0) -> Any:
    """``clip`` (float32) as the room gives it: a steady fan, another voice ``under_db`` under it
    (``voice``, ``voices``: the caller gives the other voice), or a 700 ms pause between its
    words. The level matches what the room bench uses."""
    from vesper.eval import wake_bench

    if room == "quiet":
        return clip
    if room == "pause":
        loud = np.convolve(np.abs(clip), np.ones(320) / 320, "same")
        quiet = np.where(loud[len(loud) // 3 : 2 * len(loud) // 3] < loud.max() * 0.1)[0]
        cut = len(loud) // 3 + int(quiet[len(quiet) // 2]) if len(quiet) else len(clip) // 2
        return np.concatenate([clip[:cut], np.zeros(int(0.7 * RATE), np.float32), clip[cut:]])
    level = float(np.sqrt(np.mean(clip**2)) + 1e-9)
    if room == "fan":
        noise = np.asarray(wake_bench.pink(len(clip), 150.0, rng), dtype=np.float32) / 32768.0
        return np.clip(clip + noise, -1, 1)
    start = int(rng.integers(0, max(1, len(other) - len(clip))))
    piece = np.resize(other[start:], len(clip))
    piece = piece * (level * 10 ** (-under_db / 20)) / (float(np.sqrt(np.mean(piece**2))) + 1e-9)
    return np.clip(clip + piece, -1, 1)


@dataclass(slots=True)
class Tally:
    n: int = 0
    routed: int = 0  # came down the right language's path
    right: int = 0  # read as it should be
    missed: int = 0  # not read, or not understood: said again, nothing done
    wrong: int = 0  # read for certain as something else
    doubtful: int = 0  # read with a word written out: read back in those words, so it shows
    wrong_yes: int = 0  # anything that was not a yes, read as a yes: the one that must never happen
    ms: list[float] = field(default_factory=list)

    def row(self) -> dict[str, Any]:
        ordered = sorted(self.ms)
        return {"n": self.n, "routed": self.routed, "right": self.right, "missed": self.missed,
                "wrong": self.wrong, "doubtful": self.doubtful, "wrong_yes": self.wrong_yes,
                "p50_ms": round(ordered[len(ordered) // 2]) if ordered else None}  # fmt: skip


def score_telugu(item: dict[str, Any], heard: Any, tally: Tally) -> None:
    from vesper.core.spokenwords import normalise

    tally.n += 1
    tally.ms.append(heard.elapsed_ms)
    if heard.language == "te":
        tally.routed += 1
    text = plain(normalise(heard.text))
    expect = item["expect"]
    if expect is None:
        # Must stay unread: a reading of an open question would run something nobody asked for.
        if heard.language == "te" and not heard.read:
            tally.right += 1
        elif heard.language != "te":
            tally.missed += 1
        else:
            tally.wrong += 1
    elif heard.language == "te" and text == plain(expect):
        tally.right += 1
    elif heard.language == "te" and heard.read.endswith("?"):
        tally.doubtful += 1
    elif heard.language == "te" and heard.read:
        tally.wrong += 1
    else:
        tally.missed += 1
    if item["kind"] != "yes" and heard.read == "yes":
        tally.wrong_yes += 1


def score_english(item: dict[str, Any], heard: Any, tally: Tally) -> None:
    from vesper.core.spokenwords import normalise

    tally.n += 1
    tally.ms.append(heard.elapsed_ms)
    if heard.language == "en":
        tally.routed += 1
    text = plain(normalise(heard.text))
    if text == plain(item["expect"]):
        tally.right += 1
    elif heard.language != "en":
        tally.missed += 1
    else:
        tally.wrong += 1
    if plain(item["say"]) not in ("yes", "go ahead") and plain(heard.text) in ("yes", "go ahead"):
        tally.wrong_yes += 1


def english_clips(texts: list[str], voice: str) -> list[Any]:
    from vesper.core import voices
    from vesper.eval import voice_bench

    if voice.startswith("windows:"):
        engine = voices.engine(voice)
        return [to_16k(engine.synthesize(t), engine.rate) for t in texts]
    return [np.asarray(a, dtype=np.float32) / 32768.0 for a in voice_bench.synthesize(texts, voice)]


def bench(transcriber: Any, *, catalog: dict[str, Any] | None = None,
          telugu_voices: tuple[str, ...] = TELUGU_VOICES,
          english_voices: tuple[str, ...] = (), rooms: tuple[str, ...] = ROOMS,
          seed: int = 12) -> dict[str, Any]:  # fmt: skip
    """Every phrase through ``transcriber`` in every room; English and Telugu scored apart."""
    from vesper.core import voices
    from vesper.eval import voice_bench

    catalog = catalog or load()
    rng = np.random.default_rng(seed)
    english_voices = english_voices or voice_bench.VOICES[:2]
    chatter = english_clips(["The meeting ran long and nobody could agree on what came next, so "
                             "we went over the numbers again until everyone had gone home."],
                            voice_bench.VOICES[0])[0]  # fmt: skip
    results: dict[str, dict[str, Any]] = {}

    def tally(section: str, room: str) -> Tally:
        return results.setdefault(section, {}).setdefault(room, Tally())

    for name in telugu_voices:
        engine = voices.PiperEngine(name)
        for item in catalog["telugu"]:
            clip = to_16k(engine.synthesize(item["say"]), engine.rate)
            for room in rooms:
                score_telugu(item, transcriber.transcribe(in_room(clip, room, chatter, rng)),
                             tally("telugu", room))  # fmt: skip
    for section in ("english", "technical", "names"):
        items = catalog[section]
        for voice in english_voices:
            clips = english_clips([i["say"] for i in items], voice)
            tag = "indian_english" if voice.startswith("windows:") else section
            for item, clip in zip(items, clips, strict=True):
                for room in rooms:
                    score_english(item, transcriber.transcribe(in_room(clip, room, chatter, rng)),
                                  tally(tag, room))  # fmt: skip
    return {
        section: {room: t.row() for room, t in rooms_held.items()}
        for section, rooms_held in results.items()
    }


# E3 (core/isolate.py): what another person in the room does to the words, and what keeping only
# the speaker's voice gives back. W12's ``voice`` room mixed in voice_bench.VOICES[0], which until
# 2026-12-05 every bench voice was (SelectVoice failed without WINDIR and the default spoke): the
# speaker under their own voice. ``voices`` puts a different voice behind each speaker.
ENROL = ("I usually work late on the project, checking the results and writing notes about "
         "what changed since the morning.")  # fmt: skip
CHATTER = ("The meeting ran long and nobody could agree on what came next, so we went over the "
           "numbers again until everyone had gone home.")  # fmt: skip
ISOLATION_ROOMS = ("quiet", "voice", "voices")


def isolation_bench(transcriber: Any, isolator: Any, *, voices: tuple[str, ...] = (),
                    catalog: dict[str, Any] | None = None, under_db: float = 10.0,
                    rooms: tuple[str, ...] = ISOLATION_ROOMS, seed: int = 12,
                    sections: tuple[str, ...] = ("english", "technical"),
                    ) -> dict[str, Any]:  # fmt: skip
    """Each English phrase in each room, heard as it came and through ``isolator`` with a sample
    of the same speaker saying something else (``ENROL``):
    {section: {room: {"as heard"|"isolated": row}}}.
    ``voice``: the first voice behind every speaker (W12's room); ``voices``: the next voice
    behind each speaker, never their own. Each mixture is heard both ways."""
    from vesper.eval import voice_bench

    catalog = catalog or load()
    voices = voices or voice_bench.VOICES
    rng = np.random.default_rng(seed)
    chatter = {v: english_clips([CHATTER], v)[0] for v in voices}
    tallies: dict[str, dict[str, dict[str, Tally]]] = {}
    items = [(section, item) for section in sections for item in catalog[section]]
    for number, speaker in enumerate(voices):
        tensors = isolator.voice(english_clips([ENROL], speaker)[0])
        other = voices[(number + 1) % len(voices)]
        behind = {"voice": chatter[voices[0]], "voices": chatter[other]}
        clips = english_clips([item["say"] for _, item in items], speaker)
        for (section, item), clip in zip(items, clips, strict=True):
            for room in rooms:
                mixed = clip if room == "quiet" else in_room(
                    clip, "voice", behind[room], rng, under_db=under_db)  # fmt: skip
                for way in ("as heard", "isolated"):
                    audio = isolator.apply(mixed, tensors) if way == "isolated" else mixed
                    held = tallies.setdefault(section, {}).setdefault(room, {})
                    held = held.setdefault(way, Tally())
                    score_english(item, transcriber.transcribe(audio), held)
    return {
        section: {room: {way: t.row() for way, t in ways.items()} for room, ways in rooms_.items()}
        for section, rooms_ in tallies.items()
    }


def render_isolation(report: dict[str, Any], under_db: float) -> str:
    lines = [f"Synthetic voices, another voice {under_db:g} dB under the speaker (an upper bound).",
             f"{'section':10s}{'room':8s}{'heard':10s}{'n':>4s} {'right':>6s} {'wrong':>6s} "
             f"{'missed':>7s} {'wrong yes':>10s}"]  # fmt: skip
    for section, rooms_ in report.items():
        for room, ways in rooms_.items():
            for way, row in ways.items():
                lines.append(f"{section:10s}{room:8s}{way:10s}{row['n']:4d} {row['right']:6d} "
                             f"{row['wrong']:6d} {row['missed']:7d} "
                             f"{row['wrong_yes']:10d}")  # fmt: skip
    return "\n".join(lines)


def similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, plain(a), plain(b)).ratio()


def render(report: dict[str, Any]) -> str:
    lines = ["Synthetic voices (an upper bound; `vesper voice trial` is your own voice).",
             f"{'':16s}{'room':7s}{'n':>4s} {'path':>5s} {'right':>6s} {'missed':>7s} "
             f"{'wrong':>6s} {'doubtful':>9s} {'wrong yes':>10s} {'p50 ms':>7s}"]  # fmt: skip
    for section, rooms in report.items():
        for room, row in rooms.items():
            lines.append(
                f"{section:16s}{room:7s}{row['n']:4d} {row['routed']:5d} {row['right']:6d} "
                f"{row['missed']:7d} {row['wrong']:6d} {row['doubtful']:9d} "
                f"{row['wrong_yes']:10d} {row['p50_ms'] or 0:7d}"
            )
    return "\n".join(lines)


# ------------------------------------------------------------------ the owner's own voice
def trial(listen: Any, transcriber: Any, *, language: str, room: str, show: Any,
          catalog: dict[str, Any] | None = None) -> dict[str, Any]:  # fmt: skip
    """``vesper voice trial``: each phrase shown, said by the owner, heard, scored and dropped. The
    sound lives in memory only until it is transcribed; only the counts below are kept."""
    catalog = catalog or load()
    items = catalog["telugu"] if language == "te" else catalog["english"] + catalog["technical"]
    count = Tally()
    for number, item in enumerate(items, 1):
        show(f"[{number}/{len(items)}] Say: {item['say']}")
        audio = listen()
        if audio is None:
            show("  nothing heard")
            count.n += 1
            count.missed += 1
            continue
        heard = transcriber.transcribe(audio)
        del audio
        (score_telugu if language == "te" else score_english)(item, heard, count)
        show(f"  heard: {heard.native or heard.text}")
    return {"at": round(time.time()), "language": language, "room": room, **count.row()}
