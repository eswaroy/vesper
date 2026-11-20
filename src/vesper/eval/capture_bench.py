"""Retroactive capture, measured on synthetic speech (S12; ``vesper voice bench --capture``).

Nothing is played, recorded or written: Windows' own voices speak into memory. One voice stands
in for the owner and enrols as ``vesper voice enroll`` would (``core/speaker_id.make_voiceprint``,
its threshold set against a cohort of other Windows voices). Each scene is what a room might hold
in the minute and a half before "note what I just said": the owner's thought and someone else's
remark, in either order, with pauses, through a small room with noise. The scene goes through
``core/capture.note`` with the pinned speaker model and the pinned Whisper, exactly as a front
door calls it.

Two numbers matter: **how much of the owner's thought is kept**, and **how much of the other
person's remark leaks into the note** (it must be next to none). Other voices are scored apart
when they were in the cohort the threshold was set against and when they were not (held out),
because only the second is honest about a stranger.

Synthetic, so an upper bound: real voices vary more than a TTS voice, and a real room more than
this one. The owner's own room is the owner's to try.
"""

import re
import time
from dataclasses import dataclass, field
from typing import Any

THOUGHTS = (
    "I should call the plumber about the kitchen sink before Friday.",
    "Remember to renew the passport application next month.",
    "The second experiment needs a smaller learning rate and longer warmup.",
    "Buy oat milk, coffee beans and batteries on the way home.",
    "Ask the landlord whether the parking spot is still available.",
    "Move the dentist appointment to Thursday afternoon.",
)
REMARKS = (
    "Did anyone see where I left the umbrella this morning?",
    "The football match starts at seven tonight on channel four.",
    "My sister is visiting us with her two children next weekend.",
    "Could you turn the music down a little, please?",
    "The train was delayed again because of the snow.",
    "We are out of tomatoes and onions for dinner.",
)
STOPWORDS = frozenset((
    "a", "an", "the", "to", "of", "and", "or", "on", "at", "in", "for", "is", "was", "are", "be",
    "with", "about", "before", "after", "this", "that", "it", "i", "you", "we", "my", "our",
    "your", "her", "his", "their", "its", "am", "do", "did", "could", "would", "should", "next",
))  # fmt: skip


def words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z']+", text.lower()) if w not in STOPWORDS}


# The stand-ins the same-voice bar was set on, and the ones held out of setting it.
CALIBRATION = ("george", "susan", "hazel", "mark")
HELD_OUT = ("ravi", "heera", "zira", "david")


@dataclass(slots=True)
class Result:
    owner: str
    group: str  # "calibration" or "held out"
    scenes: int = 0
    owner_words: int = 0
    owner_kept: int = 0
    other_words: int = 0
    other_leaked: int = 0
    thoughts_kept: int = 0  # any of the owner's words in the note
    remarks_leaked: int = 0  # any of the other person's words in the note
    refused: int = 0  # the owner's own request not taken as theirs
    unsure: int = 0
    note_ms: list[float] = field(default_factory=list)


def _in_room(samples: Any, rng: Any) -> Any:
    """A clip as the microphone hears it: the room, then 80 ms int16 blocks with noise."""
    import numpy as np

    from vesper.eval.barge_bench import blocks, room

    return np.concatenate(blocks(room(samples, rng) * 0.6, rng))


def speech_from(pcm: Any) -> float:
    """Where speech starts, as the listener's ``NoiseFloor`` sets it: 2.5 times the quietest
    block, never under the default speech level."""
    import numpy as np

    from vesper.core import capture

    usable = pcm[: len(pcm) // capture.FRAME * capture.FRAME].astype(np.float32)
    levels = np.sqrt(np.mean(np.square(usable.reshape(-1, capture.FRAME)), axis=1))
    return max(300.0, 2.5 * float(levels.min()))


def bench(owner_name: str, *, engines: dict[str, Any], model: Any, transcriber: Any,
          seed: int = 7) -> Result:  # fmt: skip
    """``engines``: every Windows voice by name (``voices.WindowsEngine``). The owner enrols in
    the room (as they would in theirs); each scene is their thought and another voice's remark,
    then "Vesper, note what I just said." in their voice."""
    import numpy as np

    from vesper.core import capture, speaker_id
    from vesper.eval.barge_bench import ENROL_PHRASES

    rng = np.random.default_rng(seed)

    def said(name: str, text: str) -> Any:
        engine = engines[name]
        return speaker_id.to_16k(engine.synthesize(text), engine.rate)

    others = [n for n in engines if n != owner_name]
    cohort = [said(n, p) for n in others for p in speaker_id.COHORT_PHRASES]
    takes = [_in_room(said(owner_name, p), rng).astype(np.float32) / 32768 for p in ENROL_PHRASES]
    check = speaker_id.OwnerCheck(model, speaker_id.make_voiceprint(takes, model, cohort=cohort))
    group = "calibration" if owner_name in CALIBRATION else "held out"
    result = Result(owner_name, group)
    offset = list(engines).index(owner_name)
    for index, (thought, remark) in enumerate(zip(THOUGHTS, REMARKS, strict=True)):
        other = others[(index + offset) % len(others)]
        parts = [said(owner_name, thought), said(other, remark)]
        if rng.random() < 0.5:
            parts.reverse()
        quiet = [np.zeros(int(rng.uniform(0.8, 1.5) * 16000), dtype=np.float32) for _ in range(3)]
        audio = np.concatenate([_in_room(np.concatenate([quiet[0], parts[0], quiet[1], parts[1],
                                                         quiet[2]]), rng)])  # fmt: skip
        asked = _in_room(said(owner_name, "Vesper, note what I just said."), rng)
        started = time.perf_counter()
        noted = capture.note(audio, transcriber, check, speech_from=speech_from(audio),
                             reference=asked)  # fmt: skip
        result.note_ms.append((time.perf_counter() - started) * 1000)
        heard = words(noted.text)
        mine, theirs = words(thought), words(remark) - words(thought)
        result.scenes += 1
        result.owner_words += len(mine)
        result.owner_kept += len(mine & heard)
        result.other_words += len(theirs)
        result.other_leaked += len(theirs & heard)
        result.thoughts_kept += 1 if mine & heard else 0
        result.remarks_leaked += 1 if theirs & heard else 0
        result.refused += 1 if noted.refused else 0
        result.unsure += noted.unsure
    return result


def render(results: list[Result]) -> str:
    def share(a: int, b: int) -> str:
        return f"{a}/{b} ({100 * a / b:.0f}%)" if b else "-"

    lines = ["Retroactive capture, synthetic (Windows voices, a simulated room, "
             f"same-voice bar {_bar():.2f}):",
             f"{'owner':<8} {'group':<12} {'owner words kept':>17} {'others leaked':>14} "
             f"{'refused':>7} {'unsure':>6} {'note p50 ms':>11}"]  # fmt: skip
    for r in results:
        ms = sorted(r.note_ms)
        lines.append(f"{r.owner:<8} {r.group:<12} {share(r.owner_kept, r.owner_words):>17} "
                     f"{share(r.other_leaked, r.other_words):>14} {r.refused:>7} {r.unsure:>6} "
                     f"{ms[len(ms) // 2]:>11.0f}")  # fmt: skip
    for group in ("calibration", "held out"):
        part = [r for r in results if r.group == group]
        if not part:
            continue
        ms = sorted(m for r in part for m in r.note_ms)
        total = {k: sum(getattr(r, k) for r in part) for k in (
            "scenes", "owner_words", "owner_kept", "other_words", "other_leaked",
            "thoughts_kept", "remarks_leaked", "refused", "unsure")}  # fmt: skip
        lines.append(f"{group}: owner words kept {share(total['owner_kept'], total['owner_words'])}"
                     f", others' words leaked {share(total['other_leaked'], total['other_words'])};"
                     f" thoughts kept {share(total['thoughts_kept'], total['scenes'])}, remarks "
                     f"leaked {share(total['remarks_leaked'], total['scenes'])}; requests refused "
                     f"{total['refused']}; note p50 {ms[len(ms) // 2]:.0f} ms")  # fmt: skip
    lines.append("Synthetic: an upper bound. Real voices and rooms vary more.")
    return "\n".join(lines)


def _bar() -> float:
    from vesper.core import capture

    return capture.SAME_VOICE
