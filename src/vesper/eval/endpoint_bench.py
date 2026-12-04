"""Where a spoken request ends (2026-10-10): is one sentence with a pause in it heard as one?

The owner: "voice stops listening mid-sentence". The cause was the endpoint: 800 ms of quiet
after speech ended an utterance, so a pause to think split one request into two half-requests,
each run on its own. This bench measures that and any change to it.

Windows' SAPI voice reads each short golden request in two halves, split at a word chosen by a
fixed seed, with a pause of known length between them; **the real conversation code**
(``core/conversation.Conversation``, which both ``vesper voice`` and the page's ``vesper ui``
run) and the pinned Whisper decide where the request ends. Counted, for each endpoint setting:
requests heard **whole** (one task), **split** (more than one task), and the **wait** after the
person stops before the request is handed on (quiet waited for, plus transcription).

The pauses come from published conversation data, not from the owner (whose audio is never
kept): within-speaker pauses in the Swedish and HCRC Map Task corpora had medians of 640 and
580 ms, and 31.0% and 27.7% were longer than a second (Heldner & Edlund 2010, Journal of
Phonetics 38, Table 7 and section 4.3). A log-normal with median 610 ms and that share above
one second is fitted to them. SAPI speech is clean and evenly paced: **synthetic, an upper
bound**; how the owner's own pauses fall is recorded in every spoken request's trace
(``decision_detail.heard``) from this change on.

Unsplit requests are run too: a finished request must still be one task, and the wait it pays
is what every request pays.

A setting may also name the turn model (top-tier E2, ``core/turnend``: Smart Turn v3.2, which
hears how the words were said): asked once a quiet run is ``turn_after_ms`` long, it ends the
request there when it hears the turn finished and otherwise waits ``turn_wait_ms`` of quiet.
An unpaused request it heard as unfinished is counted as waited (the gate wants none).

Halves synthesized apart each end as a finished sentence does (SAPI's falling tone), which is
exactly what such a model listens for. ``inside=True`` is fairer to it: each request is spoken
whole once, and the pause is put into that recording between two words (found by Whisper's word
times), so the words before the pause keep the tone of a sentence still going.

The audio is SAPI's, written to a temporary folder only because
SAPI writes files, and deleted when the bench ends.
"""

from dataclasses import dataclass, field
from statistics import NormalDist
from typing import Any

import numpy as np

from vesper.core.voice import FRAME_SAMPLES, HOLD_MS, SILENCE_RMS, UNFINISHED_WORDS

FRAME_MS = 80
MEDIAN_PAUSE_MS = 610.0  # Heldner & Edlund 2010: 640 (Swedish Map Task), 580 (HCRC Map Task)
OVER_ONE_SECOND = 0.29  # their 31.0% and 27.7%
SIGMA = float(np.log(1000.0 / MEDIAN_PAUSE_MS) / NormalDist().inv_cdf(1 - OVER_ONE_SECOND))
MIN_PAUSE_MS, MAX_PAUSE_MS = 180, 4000  # their shortest pause; a longer one is not a pause
ROOM_RMS = 20.0  # a quiet room, under any speech level vesper uses


@dataclass(frozen=True, slots=True)
class Setting:
    """Where a request ends: the fixed quiet, the word hold, and the turn model's (0: unused)."""

    end_silence_ms: int
    hold_ms: int
    turn_after_ms: int = 0
    turn_wait_ms: int | None = None
    turn_done: float = 0.5


SETTINGS = tuple(Setting(end, hold) for end, hold in ((800, 0), (1000, 0), (1200, 0),
                 (800, HOLD_MS), (1000, HOLD_MS), (1200, HOLD_MS)))  # fmt: skip
# With the turn model: today's rule, then the model asked sooner, then waiting longer when it
# hears the turn unfinished (a pause after finished-looking words), then a stricter "finished".
TURN_SETTINGS = (
    Setting(1000, HOLD_MS),
    Setting(1000, HOLD_MS, 240), Setting(1000, HOLD_MS, 320), Setting(1000, HOLD_MS, 480),
    Setting(1000, HOLD_MS, 320, 2000), Setting(1000, HOLD_MS, 320, 3000),
    Setting(1000, HOLD_MS, 240, 3000), Setting(1000, HOLD_MS, 320, 3000, 0.7),
)  # fmt: skip
# Where the pause falls: at any word boundary, or ("hesitation") right after a word a sentence
# cannot end on, where speakers characteristically stop to think ("the ... report"; Clark and
# Wasow 1998, Cognitive Psychology 37); a request with no such word is split anywhere.
PLACEMENTS = ("any word", "hesitation")
MIN_WORDS = 3


def pause_ms(rng: Any) -> int:
    drawn = MEDIAN_PAUSE_MS * float(np.exp(SIGMA * rng.standard_normal()))
    return int(min(MAX_PAUSE_MS, max(MIN_PAUSE_MS, drawn)))


@dataclass(slots=True)
class Result:
    end_silence_ms: int
    hold_ms: int
    placement: str = PLACEMENTS[0]
    inside: bool = False  # the pause put inside one sentence said whole
    turn_after_ms: int = 0
    turn_wait_ms: int | None = None
    turn_done: float = 0.5
    split_trials: int = 0
    whole: int = 0  # paused requests heard as one task
    split: int = 0  # ... as more than one
    lost: int = 0  # ... as none
    by_pause: dict[str, list[int]] = field(default_factory=dict)  # bucket -> [whole, trials]
    finished_trials: int = 0
    finished_whole: int = 0  # unpaused requests heard as one task
    finished_held: int = 0  # ... that waited for more (their words looked unfinished)
    finished_waited: int = 0  # ... that the turn model heard as unfinished
    quiet_ms: list[int] = field(default_factory=list)  # unpaused: quiet waited after speech
    transcribe_ms: list[float] = field(default_factory=list)  # unpaused: Whisper's own time


class _Counted:
    """Frames, counting how many the conversation has taken."""

    def __init__(self, frames: list[Any]) -> None:
        self.frames = frames
        self.taken = 0

    def __iter__(self) -> "_Counted":
        return self

    def __next__(self) -> Any:
        if self.taken >= len(self.frames):
            raise StopIteration
        self.taken += 1
        return self.frames[self.taken - 1]


class _Timed:
    def __init__(self, transcriber: Any) -> None:
        self.transcriber = transcriber
        self.ms = 0.0

    def transcribe(self, audio: Any, *, prompt: bool = True) -> Any:
        heard = self.transcriber.transcribe(audio, prompt=prompt)
        self.ms += heard.elapsed_ms
        return heard


class _Tasks:
    def __init__(self, frames: _Counted) -> None:
        self.frames = frames
        self.words: list[str] = []
        self.at: list[int] = []  # frames taken when each task was handed on
        self.heard: list[Any] = []

    def submit(self, words: str, *, unsure: bool = False, heard: Any = None, **_: Any) -> None:
        self.words.append(words)
        self.at.append(self.frames.taken)
        self.heard.append(heard)

    def active(self) -> list[Any]:
        return []


class _Silent:
    def say(self, text: str) -> None:
        return None


class _NoWake:
    threshold = 1.0

    def score(self, frame: Any) -> float:
        return 0.0

    def reset(self) -> None:
        return None


def _frames(samples: Any) -> list[Any]:
    whole = len(samples) // FRAME_SAMPLES * FRAME_SAMPLES
    return [samples[i : i + FRAME_SAMPLES] for i in range(0, whole, FRAME_SAMPLES)]


def _trim(samples: Any, level: int = 200) -> Any:
    """SAPI's own silence around its speech removed, so the pause put in is the pause heard."""
    loud = np.flatnonzero(np.abs(samples.astype(np.int32)) >= level)
    return samples[loud[0] : loud[-1] + 1] if loud.size else samples


def _hear(audio: Any, transcriber: _Timed, setting: Setting, turn: Any = None) -> _Tasks:
    from vesper.core import conversation as talk

    frames = _Counted(_frames(audio))
    tasks = _Tasks(frames)
    speech = talk.SpeechQueue(_Silent(), background=False)
    chat = talk.Conversation(
        frames, wake=_NoWake(), transcriber=transcriber, speech=speech, runner=tasks,
        box=talk.QuestionBox(speech.say_and_wait), idle_s=1e9, mute_while_speaking=False,
        end_silence_ms=setting.end_silence_ms, hold_ms=setting.hold_ms,
        turn=turn if setting.turn_after_ms else None, turn_after_ms=setting.turn_after_ms,
        turn_wait_ms=setting.turn_wait_ms, turn_done=setting.turn_done,
    )  # fmt: skip
    chat.awake = True  # as the page starts it, and as vesper is after "Yes?"
    chat.silence = SILENCE_RMS  # the default speech level, never this machine's tuned one
    chat.run()
    return tasks


def _cut_inside(audio: Any, words: list[tuple[str, float, float]], placement: str,
                rng: Any) -> tuple[Any, Any] | None:  # fmt: skip
    """``audio`` (one sentence said whole) cut in the quiet between two of its ``words``
    ((text, start s, end s), Whisper's word times), at a word chosen as ``_split_at`` chooses;
    None when it has fewer than two words."""
    if len(words) < 2:
        return None
    cut = _split_at([w[0].strip() for w in words], placement, rng)
    at = int((words[cut - 1][2] + words[cut][1]) / 2 * 16_000)
    return audio[:at], audio[at:]


def _word_times(transcriber: Any, audio: Any) -> list[tuple[str, float, float]]:
    """Whisper's words in ``audio`` (int16, 16 kHz) with their times, from the pinned model."""
    model = transcriber._model  # the bench's own measuring; never on the request path
    segments, _ = model.transcribe(audio.astype(np.float32) / 32768.0, language="en",
                                   beam_size=5, word_timestamps=True)  # fmt: skip
    return [(w.word, w.start, w.end) for segment in segments for w in (segment.words or [])]


def _split_at(words: list[str], placement: str, rng: Any) -> int:
    after = [i for i in range(1, len(words)) if words[i - 1].lower().strip(",.?!") in
             UNFINISHED_WORDS]  # fmt: skip
    if placement == "hesitation" and after:
        return int(after[int(rng.integers(0, len(after)))])
    return int(rng.integers(1, len(words)))


def bench(golden: Any, transcriber: Any, *, limit: int | None = 60, seed: int = 10,
          settings: tuple[Setting, ...] = SETTINGS, placement: str = PLACEMENTS[0],
          voice: str = "Microsoft David Desktop", turn: Any = None,
          inside: bool = False) -> list[Result]:  # fmt: skip
    """Every setting on the same requests, halves and pauses (``placement`` says where);
    ``turn`` is the turn model's chance a turn is finished, for the settings that name it."""
    from vesper.eval.voice_bench import spoken_entries, synthesize

    entries = [e for e in spoken_entries(golden) if len(e.request.split()) >= MIN_WORDS][:limit]
    rng = np.random.default_rng(seed)
    wholes = synthesize([e.request for e in entries], voice)
    pairs: list[tuple[Any, Any]] = []
    plans: list[int] = []
    if inside:
        for spoken in wholes:
            trimmed = _trim(spoken)
            found = _cut_inside(trimmed, _word_times(transcriber, trimmed), placement, rng)
            if found is not None:
                pairs.append(found)
                plans.append(pause_ms(rng))
    else:
        cuts = []
        for entry in entries:
            words = entry.request.split()
            cut = _split_at(words, placement, rng)
            cuts.append((" ".join(words[:cut]), " ".join(words[cut:])))
            plans.append(pause_ms(rng))
        halves = synthesize([c[0] for c in cuts] + [c[1] for c in cuts], voice)
        pairs = [(_trim(halves[i]), _trim(halves[len(cuts) + i])) for i in range(len(cuts))]
    noise = np.random.default_rng(seed + 1)

    def room(ms: int) -> Any:
        return noise.normal(0.0, ROOM_RMS, 16 * ms).astype(np.int16)

    timed = _Timed(transcriber)
    results = []
    for setting in settings:
        result = Result(setting.end_silence_ms, setting.hold_ms, placement, inside,
                        setting.turn_after_ms, setting.turn_wait_ms, setting.turn_done)  # fmt: skip
        tail = max(setting.end_silence_ms, setting.turn_wait_ms or 0) + setting.hold_ms + 1500
        for (first, second), pause in zip(pairs, plans, strict=True):
            audio = np.concatenate([room(1000), first, room(pause), second, room(tail)])
            timed.ms = 0.0
            tasks = _hear(audio, timed, setting, turn)
            result.split_trials += 1
            counts = result.by_pause.setdefault(_bucket(pause), [0, 0])
            counts[1] += 1
            if len(tasks.words) == 1:
                result.whole += 1
                counts[0] += 1
            elif tasks.words:
                result.split += 1
            else:
                result.lost += 1
        for index in range(len(entries)):
            spoken = _trim(wholes[index])
            audio = np.concatenate([room(1000), spoken, room(tail)])
            speech_end = (16000 + len(spoken)) // FRAME_SAMPLES
            timed.ms = 0.0
            tasks = _hear(audio, timed, setting, turn)
            result.finished_trials += 1
            result.finished_whole += len(tasks.words) == 1
            if tasks.words:
                result.quiet_ms.append((tasks.at[0] - speech_end) * FRAME_MS)
                result.transcribe_ms.append(timed.ms)
                heard = tasks.heard[0] or {}
                result.finished_held += bool(heard.get("held"))
                result.finished_waited += bool((heard.get("turn") or {}).get("waited"))
        results.append(result)
    return results


def _bucket(pause: int) -> str:
    for edge in (500, 800, 1200, 2000, 3000):
        if pause < edge:
            return f"< {edge} ms"
    return ">= 3000 ms"


def render(results: list[Result]) -> str:
    if not results:
        return "Nothing measured."
    first = results[0]
    lines = [
        f"Where a request ends: {first.split_trials} spoken golden requests (SAPI, synthetic), "
        f"each said {'whole, a pause put inside it' if first.inside else 'in two halves'} "
        f"split at {first.placement}, with a pause between "
        f"(log-normal, median {MEDIAN_PAUSE_MS:.0f} ms, {OVER_ONE_SECOND:.0%} over 1 s: "
        f"Heldner & Edlund 2010), and each said whole.",
        f"  {'end quiet':>9} {'hold':>5} {'turn model':>18} | {'paused, heard whole':>20} | "
        f"{'split':>5} {'lost':>4} | {'unpaused whole':>14} {'held':>4} {'waited':>6} | "
        f"unpaused: quiet waited, then transcription (p50 / p95)",
    ]
    for r in results:
        lines.append(
            f"  {r.end_silence_ms:>7} ms {r.hold_ms:>5} {_turn(r):>18} | "
            f"{r.whole:>3}/{r.split_trials:<3} ({100 * r.whole / max(r.split_trials, 1):5.1f}%) "
            f"| {r.split:>5} {r.lost:>4} | {r.finished_whole:>3}/{r.finished_trials:<3}"
            f"      {r.finished_held:>4} {r.finished_waited:>6} | {_p(r.quiet_ms, 50)} / "
            f"{_p(r.quiet_ms, 95)} ms, then {_p(r.transcribe_ms, 50)} / "
            f"{_p(r.transcribe_ms, 95)} ms"
        )
    buckets = sorted({b for r in results for b in r.by_pause}, key=_bucket_order)
    lines.append("  heard whole, by pause: " + " | ".join(buckets))
    for r in results:
        cells = [f"{r.by_pause.get(b, [0, 0])[0]}/{r.by_pause.get(b, [0, 0])[1]}" for b in buckets]
        lines.append(f"  {r.end_silence_ms:>7} ms {r.hold_ms:>5} {_turn(r):>18} | "
                     + " | ".join(cells))  # fmt: skip
    return "\n".join(lines)


def _turn(result: Result) -> str:
    if not result.turn_after_ms:
        return "no turn"
    wait = result.turn_wait_ms if result.turn_wait_ms is not None else result.end_silence_ms
    done = "" if result.turn_done == 0.5 else f" at {result.turn_done:g}"
    return f"turn {result.turn_after_ms}/{wait}{done}"


def _p(values: list[Any], percent: int) -> str:
    ordered = sorted(values)
    if not ordered:
        return "-"
    return f"{ordered[min(len(ordered) - 1, len(ordered) * percent // 100)]:.0f}"


def _bucket_order(bucket: str) -> int:
    return int("".join(ch for ch in bucket if ch.isdigit()))
