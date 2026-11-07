"""How long a spoken turn took, from the end of the person's speech (W12).

Numbers only, never words or audio: ``data/voice/turns.jsonl``, beside the voice settings, capped.
A trace row knows what a request did from the moment ``run_request`` began; nothing before that
reaches it, and the question at the heart of voice is the whole wait: the quiet that ended the
speech, hearing it, the acknowledgement, the first thing said after that, the answer, the end.
The wake word's own events are here too, because a wake that did not happen has no request.

``vesper voice report`` reads this, with each provider's first word from the trace store.
"""

import json
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MAX_LINES = 5000
_WRITE = threading.Lock()
EVENTS = ("wake", "wake_miss", "voice_refused", "interrupted", "empty_wake")


def log_path() -> Path:
    from vesper.core.voice import settings_path

    return Path(settings_path()).with_name("turns.jsonl")


def _append(entry: dict[str, Any]) -> None:
    """Never in the way of the conversation: a log that cannot be written is left unwritten."""
    try:
        path = log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with _WRITE:
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, separators=(",", ":")) + "\n")
            if path.stat().st_size > MAX_LINES * 200:
                lines = path.read_text(encoding="utf-8").splitlines()[-MAX_LINES // 2 :]
                path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        pass


def event(name: str) -> None:
    _append({"at": round(time.time()), "event": name})


@dataclass(slots=True)
class Turn:
    """One spoken request's times, in ms from the end of its speech."""

    language: str = "en"
    endpoint_ms: float = 0.0  # the quiet that ended it, and any wait for the rest
    stt_ms: float = 0.0  # hearing it
    began: float = field(default_factory=time.monotonic)  # when it was heard
    ack_ms: float | None = None  # "On it." began
    first_audio_ms: float | None = None  # the first thing said after that began to sound
    answer_ms: float | None = None  # the first step returned, verified
    total_ms: float | None = None  # the task ended
    status: str = ""
    corrected: int = 0
    _written: bool = False
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def _since_speech(self, at: float | None = None) -> float:
        return round(
            self.endpoint_ms + self.stt_ms + ((at or time.monotonic()) - self.began) * 1000
        )

    def acknowledged(self, at: float) -> None:
        if self.ack_ms is None:
            self.ack_ms = self._since_speech(at)

    def sounded(self, at: float, extra_ms: float = 0.0) -> None:
        if self.first_audio_ms is None:
            self.first_audio_ms = self._since_speech(at) + round(extra_ms)
        self._write_if_done()

    def answered(self) -> None:
        if self.answer_ms is None:
            self.answer_ms = self._since_speech()

    def finish(self, status: str) -> None:
        self.status = status
        self.total_ms = self._since_speech()
        self._write_if_done()

    def _write_if_done(self, *, whatever: bool = False) -> None:
        with self._lock:
            if self._written or self.total_ms is None:
                return
            if self.first_audio_ms is None and not whatever:
                return  # still being said: written when it sounds, or by flush()
            self._written = True
        _append({
            "at": round(time.time()), "lang": self.language, "endpoint_ms": round(self.endpoint_ms),
            "stt_ms": round(self.stt_ms), "ack_ms": self.ack_ms,
            "first_audio_ms": self.first_audio_ms, "answer_ms": self.answer_ms,
            "total_ms": self.total_ms, "status": self.status, "corrected": self.corrected,
        })  # fmt: skip

    def flush(self) -> None:
        self._write_if_done(whatever=True)


def _percentile(values: list[float], share: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * share))]


def summary(since: float = 0.0) -> dict[str, Any]:
    """What the log says since ``since`` (epoch seconds): events by name, and for each language
    each mark's count, p50 and p95, and how the turns ended."""
    events: Counter[str] = Counter()
    languages: dict[str, dict[str, list[float]]] = {}
    statuses: dict[str, Counter[str]] = {}
    corrected = 0
    try:
        lines = log_path().read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict) or row.get("at", 0) < since:
            continue
        if "event" in row:
            events[str(row["event"])] += 1
            continue
        language = str(row.get("lang", "en"))
        marks = languages.setdefault(language, {})
        statuses.setdefault(language, Counter())[str(row.get("status", ""))] += 1
        corrected += 1 if row.get("corrected") else 0
        for name in ("endpoint_ms", "stt_ms", "ack_ms", "first_audio_ms", "answer_ms", "total_ms"):
            value = row.get(name)
            if isinstance(value, int | float):
                marks.setdefault(name, []).append(float(value))
    return {
        "events": dict(events), "corrected": corrected,
        "languages": {
            language: {
                "turns": sum(statuses[language].values()), "statuses": dict(statuses[language]),
                "marks": {name: {"n": len(values), "p50": _percentile(values, 0.5),
                                 "p95": _percentile(values, 0.95)}
                          for name, values in marks.items()},
            } for language, marks in languages.items()
        },
    }  # fmt: skip


def render(found: dict[str, Any]) -> str:
    names = {
        "endpoint_ms": "speech end, to the words handed on",
        "stt_ms": "hearing them",
        "ack_ms": "speech end, to the acknowledgement",
        "first_audio_ms": "speech end, to the first useful audio",
        "answer_ms": "speech end, to the first verified answer",
        "total_ms": "speech end, to the task's end",
    }
    lines: list[str] = []
    for language, held in sorted(found["languages"].items()):
        lines.append(
            f"{language}: {held['turns']} turns "
            + ", ".join(f"{v} {k}" for k, v in sorted(held["statuses"].items()))
        )
        for name, label in names.items():
            mark = held["marks"].get(name)
            if mark:
                lines.append(f"  {label:42s} p50 {mark['p50']:7.0f} ms   p95 {mark['p95']:7.0f} ms"
                             f"   ({mark['n']})")  # fmt: skip
    if found["corrected"]:
        lines.append(f"corrected by voice: {found['corrected']}")
    events = found["events"]
    lines.append(
        "wakes {wake}, wake word fired but no wake word in the words {miss}, "
        "another voice refused {refused}, wakes with nothing said {empty}, "
        "interruptions {barge}".format(
            wake=events.get("wake", 0),
            miss=events.get("wake_miss", 0),
            refused=events.get("voice_refused", 0),
            empty=events.get("empty_wake", 0),
            barge=events.get("interrupted", 0),
        )  # fmt: skip
    )
    if not found["languages"] and not events:
        return "No spoken turns recorded yet."
    return "\n".join(lines)
