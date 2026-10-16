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
is what every request pays. The audio is SAPI's, written to a temporary folder only because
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
SETTINGS = ((800, 0), (1000, 0), (1200, 0), (800, HOLD_MS), (1000, HOLD_MS), (1200, HOLD_MS))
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
    split_trials: int = 0
    whole: int = 0  # paused requests heard as one task
    split: int = 0  # ... as more than one
    lost: int = 0  # ... as none
    by_pause: dict[str, list[int]] = field(default_factory=dict)  # bucket -> [whole, trials]
    finished_trials: int = 0
    finished_whole: int = 0  # unpaused requests heard as one task
    finished_held: int = 0  # ... that waited for more (their words looked unfinished)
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

    def submit(self, words: str, *, unsure: bool = False, heard: Any = None) -> None:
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


def _hear(audio: Any, transcriber: _Timed, end: int, hold: int) -> _Tasks:
    from vesper.core import conversation as talk

    frames = _Counted(_frames(audio))
    tasks = _Tasks(frames)
    speech = talk.SpeechQueue(_Silent(), background=False)
    chat = talk.Conversation(
        frames, wake=_NoWake(), transcriber=transcriber, speech=speech, runner=tasks,
        box=talk.QuestionBox(speech.say_and_wait), idle_s=1e9, mute_while_speaking=False,
        end_silence_ms=end, hold_ms=hold,
    )  # fmt: skip
    chat.awake = True  # as the page starts it, and as vesper is after "Yes?"
    chat.silence = SILENCE_RMS  # the default speech level, never this machine's tuned one
    chat.run()
    return tasks


def _split_at(words: list[str], placement: str, rng: Any) -> int:
    after = [i for i in range(1, len(words)) if words[i - 1].lower().strip(",.?!") in
             UNFINISHED_WORDS]  # fmt: skip
    if placement == "hesitation" and after:
        return int(after[int(rng.integers(0, len(after)))])
    return int(rng.integers(1, len(words)))


def bench(golden: Any, transcriber: Any, *, limit: int | None = 60, seed: int = 10,
          settings: tuple[tuple[int, int], ...] = SETTINGS, placement: str = PLACEMENTS[0],
          voice: str = "Microsoft David Desktop") -> list[Result]:  # fmt: skip
    """Every setting on the same requests, halves and pauses (``placement`` says where)."""
    from vesper.eval.voice_bench import spoken_entries, synthesize

    entries = [e for e in spoken_entries(golden) if len(e.request.split()) >= MIN_WORDS][:limit]
    rng = np.random.default_rng(seed)
    plans = []
    for entry in entries:
        words = entry.request.split()
        cut = _split_at(words, placement, rng)
        plans.append((" ".join(words[:cut]), " ".join(words[cut:]), pause_ms(rng)))
    halves = synthesize([p[0] for p in plans] + [p[1] for p in plans], voice)
    wholes = synthesize([e.request for e in entries], voice)
    noise = np.random.default_rng(seed + 1)

    def room(ms: int) -> Any:
        return noise.normal(0.0, ROOM_RMS, 16 * ms).astype(np.int16)

    timed = _Timed(transcriber)
    results = []
    for end, hold in settings:
        result = Result(end, hold, placement)
        tail = end + hold + 1500
        for index, (_, _, pause) in enumerate(plans):
            first, second = _trim(halves[index]), _trim(halves[len(plans) + index])
            audio = np.concatenate([room(1000), first, room(pause), second, room(tail)])
            timed.ms = 0.0
            tasks = _hear(audio, timed, end, hold)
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
            tasks = _hear(audio, timed, end, hold)
            result.finished_trials += 1
            result.finished_whole += len(tasks.words) == 1
            if tasks.words:
                result.quiet_ms.append((tasks.at[0] - speech_end) * FRAME_MS)
                result.transcribe_ms.append(timed.ms)
                result.finished_held += bool((tasks.heard[0] or {}).get("held"))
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
        f"each said in two halves split at {first.placement}, with a pause between "
        f"(log-normal, median {MEDIAN_PAUSE_MS:.0f} ms, {OVER_ONE_SECOND:.0%} over 1 s: "
        f"Heldner & Edlund 2010), and each said whole.",
        f"  {'end quiet':>9} {'hold':>5} | {'paused, heard whole':>20} | {'split':>5} "
        f"{'lost':>4} | {'unpaused whole':>14} {'held':>4} | unpaused: quiet waited, then "
        f"transcription (p50 / p95)",
    ]
    for r in results:
        lines.append(
            f"  {r.end_silence_ms:>7} ms {r.hold_ms:>5} | "
            f"{r.whole:>3}/{r.split_trials:<3} ({100 * r.whole / max(r.split_trials, 1):5.1f}%) "
            f"| {r.split:>5} {r.lost:>4} | {r.finished_whole:>3}/{r.finished_trials:<3}"
            f"      {r.finished_held:>4} | {_p(r.quiet_ms, 50)} / {_p(r.quiet_ms, 95)} ms, "
            f"then {_p(r.transcribe_ms, 50)} / {_p(r.transcribe_ms, 95)} ms"
        )
    buckets = sorted({b for r in results for b in r.by_pause}, key=_bucket_order)
    lines.append("  heard whole, by pause: " + " | ".join(buckets))
    for r in results:
        cells = [f"{r.by_pause.get(b, [0, 0])[0]}/{r.by_pause.get(b, [0, 0])[1]}" for b in buckets]
        lines.append(f"  {r.end_silence_ms:>7} ms {r.hold_ms:>5} | " + " | ".join(cells))
    return "\n".join(lines)


def _p(values: list[Any], percent: int) -> str:
    ordered = sorted(values)
    if not ordered:
        return "-"
    return f"{ordered[min(len(ordered) - 1, len(ordered) * percent // 100)]:.0f}"


def _bucket_order(bucket: str) -> int:
    return int("".join(ch for ch in bucket if ch.isdigit()))
