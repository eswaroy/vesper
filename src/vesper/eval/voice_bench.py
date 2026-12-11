"""The voice measurement (Phase 4, deliverable 7): does a spoken request route like a typed one?

Windows' SAPI voices read the golden set's short requests aloud; the pinned local model
transcribes them; each transcription is resolved exactly as the typed words are, and the two
decisions are compared. That is the number that matters for voice: not word error rate for its
own sake, but whether hearing a request changes what vesper does with it.

It is **synthetic speech**, clean and evenly paced: an upper bound on accuracy, never a
stand-in for the owner's voice in their room, which only a live session can measure. The audio
is written to a temporary folder only because SAPI writes files; it is deleted when the bench
ends, and no person's audio is involved.

Also measured: the wake word on the same voices (detections of "vesper" and "hey vesper", and
false wakes over every request's audio) and the listener's cost per 80 ms block.
"""

import re
import statistics
import subprocess
import tempfile
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np

from vesper.core import voicenote
from vesper.core.spokenwords import normalise as written_form
from vesper.core.voice import FRAME_SAMPLES, WAKE_THRESHOLD

VOICES = ("Microsoft David Desktop", "Microsoft Zira Desktop", "Microsoft Hazel Desktop")
# E4: the owner speaks Indian English, and System.Speech has no such voice. Windows' own OneCore
# voices Ravi and Heera do (``core/voices.WindowsEngine``); they speak at their own rate.
VOICE_SETS: dict[str, tuple[str, ...]] = {
    "default": VOICES,
    "indian": ("windows:ravi", "windows:heera"),
}
MAX_WORDS = 25  # a spoken request; pasted code and tracebacks are typed, never said

# A voice that cannot be selected stops the run: unchecked, SelectVoice's failure left the default
# voice speaking for every voice asked (2026-12-05).
_SYNTH = (
    "$ErrorActionPreference = 'Stop';"
    "Add-Type -AssemblyName System.Speech;"
    "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
    "$s.SelectVoice($env:VESPER_VOICE); $s.Rate = [int]$env:VESPER_RATE;"
    "$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo("
    "16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, "
    "[System.Speech.AudioFormat.AudioChannel]::Mono);"
    "$i = 0;"
    "while ($null -ne ($line = [Console]::In.ReadLine())) {"
    " $s.SetOutputToWaveFile((Join-Path $env:VESPER_OUT ('{0:d4}.wav' -f $i)), $fmt);"
    " $s.Speak($line); $s.SetOutputToNull(); $i++ }"
)


def label(voice: str) -> str:
    """A voice's own name: "Microsoft David Desktop" -> David, "windows:heera" -> Heera."""
    if voice.startswith("windows:"):
        return voice.split(":", 1)[1].title()
    return voice.split()[1]


def synthesize(texts: list[str], voice: str, rate: int = 0, *, engine: Any = None) -> list[Any]:
    """Each text spoken by ``voice`` as int16 samples at 16 kHz; the files are deleted. A
    ``windows:NAME`` voice is Windows' OneCore voice (``engine``, ``WindowsEngine`` by default),
    made in memory and resampled; ``rate`` is SAPI's and does not reach it."""
    if voice.startswith("windows:"):
        return _onecore(texts, voice.split(":", 1)[1], engine)
    from vesper.core.binaries import resolve_binary
    from vesper.core.voices import _windows_env

    with tempfile.TemporaryDirectory(prefix="vesper-voice-bench-") as folder:
        # WINDIR as well as SYSTEMROOT: Windows' David and Hazel voices are found through it.
        env = {**_windows_env(), "VESPER_VOICE": voice, "VESPER_RATE": str(rate),
               "VESPER_OUT": folder}  # fmt: skip
        subprocess.run(  # noqa: S603 - a fixed program and script; the texts are stdin data
            [str(resolve_binary("powershell")), "-NoProfile", "-NonInteractive", "-Command",
             _SYNTH],
            input="\n".join(" ".join(t.split()) for t in texts) + "\n", text=True,
            encoding="utf-8", env=env, check=True, capture_output=True, timeout=600,
        )  # fmt: skip
        return [_read_wav(Path(folder) / f"{i:04d}.wav") for i in range(len(texts))]


def _onecore(texts: list[str], name: str, engine: Any = None) -> list[Any]:
    from vesper.core.speaker_id import to_16k

    if engine is None:
        from vesper.core.voices import WindowsEngine as engine
    speaking = engine(name)
    try:
        clips = []
        for text in texts:
            audio = np.asarray(speaking.synthesize(" ".join(text.split())), dtype=np.float32)
            pcm = np.clip(to_16k(audio, speaking.rate) * 32768.0, -32768, 32767)
            clips.append(pcm.astype(np.int16))
        return clips
    finally:
        speaking.close()


def _read_wav(path: Path) -> Any:
    with wave.open(str(path), "rb") as handle:
        return np.frombuffer(handle.readframes(handle.getnframes()), dtype=np.int16).copy()


def normalise(text: str) -> list[str]:
    return re.sub(r"[^a-z0-9 ]", " ", text.lower().replace("'", "")).split()


def word_errors(reference: str, heard: str) -> tuple[int, int]:
    """(edits, reference words): word-level Levenshtein distance."""
    ref, hyp = normalise(reference), normalise(heard)
    row = list(range(len(hyp) + 1))
    for i, word in enumerate(ref, start=1):
        previous, row[0] = row[0], i
        for j, other in enumerate(hyp, start=1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (word != other))
    return row[-1], len(ref)


@dataclass(slots=True)
class BenchReport:
    requests: int = 0
    voices: int = 0
    agree: int = 0
    exact: int = 0
    edits: int = 0
    words: int = 0
    transcribe_ms: list[float] = field(default_factory=list)
    real_time: list[float] = field(default_factory=list)  # transcription time / speech length
    disagreements: list[tuple[str, str]] = field(default_factory=list)  # (entry id, voice)
    # How a changed route changed. ``wrong_dispatch``: the spoken words dispatched to a
    # capability the typed words did not (the dangerous kind); ``lost``: the typed words
    # dispatched and the spoken ones did not (a question or the wish list instead);
    # ``other``: between non-dispatch verdicts (clarify, no capability).
    wrong_dispatch: list[tuple[str, str, str, str]] = field(default_factory=list)
    lost: int = 0
    other: int = 0
    confidence_agree: list[float] = field(default_factory=list)
    confidence_disagree: list[float] = field(default_factory=list)
    wake_trials: int = 0
    wake_detected: int = 0
    false_wakes: int = 0
    false_wake_audio_s: float = 0.0
    frame_ms: list[float] = field(default_factory=list)


def spoken_entries(golden: Any) -> list[Any]:
    return [
        entry
        for entry in golden.entries
        if "\n" not in entry.request.strip() and len(entry.request.split()) <= MAX_WORDS
    ]


def bench(golden: Any, registry: Any, embedder: Any, transcriber: Any, wake: Any = None,
          voices: tuple[str, ...] = VOICES, limit: int | None = None,
          notes: bool = False) -> BenchReport:  # fmt: skip
    """``notes``: each request arrives as a voice note does, through Opus (core/voicenote.py)."""
    from vesper.core.resolver import Resolver

    resolver = Resolver(registry)
    entries = spoken_entries(golden)[:limit]
    typed_vectors = embedder.embed([entry.request for entry in entries])
    typed = [
        _decision(resolver.resolve(e.request, v))
        for e, v in zip(entries, typed_vectors, strict=True)
    ]
    report = BenchReport(requests=len(entries), voices=len(voices))
    for voice in voices:
        audio = synthesize([entry.request for entry in entries], voice)
        heard = []
        for samples in audio:
            sound = samples.astype(np.float32) / 32768.0
            if notes:
                sound = voicenote.decode(voicenote.encode(samples))
            result = transcriber.transcribe(sound)
            heard.append(result)
            report.transcribe_ms.append(result.elapsed_ms)
            report.real_time.append(result.elapsed_ms / 1000 / max(len(samples) / 16000, 0.1))
        # W12: the conversation writes spoken forms before a request runs, so the bench does too
        written = [SimpleNamespace(text=written_form(h.text), confidence=h.confidence)
                   for h in heard]  # fmt: skip
        vectors = embedder.embed([h.text or "-" for h in written])
        for entry, said, vector, expected in zip(entries, written, vectors, typed, strict=True):
            edits, words = word_errors(entry.request, said.text)
            report.edits += edits
            report.words += words
            report.exact += edits == 0
            same = _decision(resolver.resolve(said.text, vector)) == expected
            report.agree += same
            (report.confidence_agree if same else report.confidence_disagree).append(
                said.confidence
            )
            if not same:
                report.disagreements.append((entry.id, label(voice)))
                spoken = _decision(resolver.resolve(said.text, vector))
                if spoken[0] == "dispatch":
                    report.wrong_dispatch.append(
                        (entry.id, label(voice), str(expected[1]), str(spoken[1]))
                    )
                elif expected[0] == "dispatch":
                    report.lost += 1
                else:
                    report.other += 1
        if wake is not None:
            _wake_trials(report, wake, voice, audio)
    return report


def _decision(resolution: Any) -> tuple[str, str | None]:
    capability = resolution.capability.id if resolution.capability is not None else None
    return resolution.verdict.value, capability


def _wake_trials(report: BenchReport, wake: Any, voice: str, requests: list[Any]) -> None:
    rng = np.random.default_rng(7)
    for phrase in ("vesper", "hey vesper"):
        for rate in (-2, 0, 2):
            (spoken,) = synthesize([phrase], voice, rate)
            quiet = rng.normal(0, 60, 16000).astype(np.int16)  # one second of a quiet room
            clip = np.concatenate([quiet, spoken, quiet[:8000]])
            report.wake_trials += 1
            report.wake_detected += _peak(wake, clip, report) >= WAKE_THRESHOLD
    for samples in requests:  # none of them says the wake word
        report.false_wake_audio_s += len(samples) / 16000
        report.false_wakes += _peak(wake, samples, report) >= WAKE_THRESHOLD


def _peak(wake: Any, samples: Any, report: BenchReport) -> float:
    wake.reset()
    for _ in range(12):  # openWakeWord needs about a second of features before it scores
        wake.score(np.zeros(FRAME_SAMPLES, dtype=np.int16))
    peak = 0.0
    for start in range(0, len(samples) - FRAME_SAMPLES + 1, FRAME_SAMPLES):
        began = time.perf_counter()
        peak = max(peak, wake.score(samples[start : start + FRAME_SAMPLES]))
        report.frame_ms.append((time.perf_counter() - began) * 1000)
    return peak


def render(report: BenchReport) -> str:
    total = report.requests * report.voices
    lines = [
        f"Spoken golden requests: {report.requests} x {report.voices} SAPI voices = {total} "
        "(synthetic speech: an upper bound, not the owner's voice)",
        f"  routes like the typed request: {report.agree}/{total} "
        f"({100 * report.agree / max(total, 1):.1f}%)",
        f"  transcribed word for word: {report.exact}/{total}; word error rate "
        f"{100 * report.edits / max(report.words, 1):.1f}%",
    ]
    if report.transcribe_ms:
        ms = sorted(report.transcribe_ms)
        lines.append(
            f"  transcription: p50 {ms[len(ms) // 2]:.0f} ms, p95 {ms[int(len(ms) * 0.95)]:.0f} "
            f"ms, {statistics.median(report.real_time):.2f} x real time (median)"
        )
    if report.confidence_disagree:
        lines.append(
            f"  confidence when the route changed: max {max(report.confidence_disagree):.2f}, "
            f"median {statistics.median(report.confidence_disagree):.2f}; when it did not: "
            f"median {statistics.median(report.confidence_agree):.2f}"
        )
    if report.disagreements:
        lines.append(
            f"  of {len(report.disagreements)} changed: {len(report.wrong_dispatch)} dispatched "
            f"to another capability, {report.lost} lost a dispatch (asked or noted instead), "
            f"{report.other} between non-dispatch verdicts"
        )
        for cut in (0.5, 0.6, 0.7, 0.75, 0.8):
            caught = sum(c < cut for c in report.confidence_disagree)
            needless = sum(c < cut for c in report.confidence_agree)
            lines.append(
                f"    read back below {cut:.2f}: catches {caught}/"
                f"{len(report.confidence_disagree)} changed, asks about {needless}/"
                f"{len(report.confidence_agree)} unchanged"
            )
        for entry, voice, typed, spoken in report.wrong_dispatch:
            lines.append(f"    {entry} ({voice}): typed {typed}, spoken {spoken}")
    if report.wake_trials:
        lines.append(
            f"Wake word: {report.wake_detected}/{report.wake_trials} detected; "
            f"{report.false_wakes} false wake(s) over {report.false_wake_audio_s / 60:.1f} min "
            "of request audio"
        )
    if report.frame_ms:
        ms = sorted(report.frame_ms)
        lines.append(
            f"Listener: p50 {ms[len(ms) // 2]:.1f} ms, p95 {ms[int(len(ms) * 0.95)]:.1f} ms per "
            f"80 ms block ({100 * statistics.mean(ms) / 80:.0f}% of one core)"
        )
    return "\n".join(lines)
