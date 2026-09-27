"""``vesper voice`` — say "vesper" (or "hey vesper"), then what you want (Phase 4, deliverable 7).

    vesper voice              listen for the wake word until Ctrl+C
    vesper voice setup        fetch the pinned speech-to-text model (145 MB, once)
    vesper voice check        are the pinned models in place, and is there a microphone
    vesper voice bench        how spoken golden requests route (synthetic SAPI speech)

A spoken request is an ordinary request with ``entry_point = voice``: the same gates, the same
trace, the same wish list. The words are transcribed on this machine and **the audio is never
stored or sent**. A transcription vesper is unsure of is read back first; a question the gate
asks is spoken and answered by voice, with the full plan on screen; and **an IRREVERSIBLE or
ALWAYS_CONFIRM request is never confirmed by a spoken yes** (the gate declines it: type it at
the prompt). Nothing listens unless this command is running.
"""

import argparse
import contextlib
import queue
import sys
import threading
import time
from collections.abc import Iterator
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_FAILED = 1


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "voice",
        help="speak to vesper: wake word, local speech-to-text, spoken answers",
        description="Listen for the wake word, then take one spoken request at a time. "
        "Everything runs on this machine; audio is never stored or sent.",
    )
    parser.add_argument("action", nargs="?", choices=("setup", "check", "bench"))
    parser.add_argument("--limit", type=int, help="bench: only the first N spoken requests")
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    if args.action == "setup":
        return _setup()
    if args.action == "check":
        return _check()
    if args.action == "bench":
        return _bench(args.limit)
    return _listen()


def _setup() -> int:
    from vesper.core import speech

    print("Fetching the pinned speech-to-text model (Systran/faster-whisper-base.en, "
          f"commit {speech.STT_COMMIT[:12]}, 145 MB) through the egress gate...")  # fmt: skip
    try:
        fetched = speech.setup_models()
    except Exception as error:  # noqa: BLE001 - reported, nothing half-installed is kept
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    print(f"Fetched {len(fetched)} file(s); every pinned file checks." if fetched
          else "Everything was already in place; every pinned file checks.")  # fmt: skip
    return 0


def _check() -> int:
    from vesper.core import speech

    problems = speech.verify_models()
    for problem in problems:
        print(f"  - {problem}")
    if not problems:
        print(f"All {len(speech.PINNED)} pinned voice files are in place and match their hashes.")
    microphones = _input_devices()
    print(f"Microphones: {microphones}" if microphones is not None
          else "Microphones: sounddevice is not installed")  # fmt: skip
    return EXIT_FAILED if problems or not microphones else 0


def _input_devices() -> int | None:
    try:
        import sounddevice
    except ImportError:
        return None
    return sum(1 for device in sounddevice.query_devices() if device["max_input_channels"] > 0)


def _bench(limit: int | None) -> int:
    from vesper.capabilities.registry import Registry, default_cache
    from vesper.core.speech import Transcriber
    from vesper.core.voice import WakeWord
    from vesper.eval import voice_bench
    from vesper.eval.golden import load_golden
    from vesper.triage.embed import BgeSmallEmbedder

    embedder = BgeSmallEmbedder()
    registry = Registry.load(embedder=embedder, cache=default_cache())
    report = voice_bench.bench(load_golden(), registry, embedder, Transcriber(), WakeWord(),
                               limit=limit)  # fmt: skip
    print(voice_bench.render(report))
    return 0


# ------------------------------------------------------------------ the microphone
class Microphone:
    """80 ms blocks of 16 kHz mono int16 from the default input, held in memory only."""

    def __init__(self) -> None:
        import sounddevice

        from vesper.core.voice import FRAME_SAMPLES, SAMPLE_RATE

        self._blocks: queue.Queue[Any] = queue.Queue(maxsize=200)  # 16 s; older blocks drop
        self._stopped = threading.Event()
        self._stream = sounddevice.InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="int16", blocksize=FRAME_SAMPLES,
            callback=self._arrived,
        )  # fmt: skip

    def _arrived(self, data: Any, frames: int, when: Any, status: Any) -> None:
        with contextlib.suppress(queue.Full):  # fell behind: a dropped block, never a stored one
            self._blocks.put_nowait(data[:, 0].copy())

    def __iter__(self) -> Iterator[Any]:
        self._stream.start()
        while not self._stopped.is_set():
            try:
                yield self._blocks.get(timeout=0.5)
            except queue.Empty:
                continue

    def drain(self) -> None:
        """Forget what was heard while vesper was speaking or working."""
        while True:
            try:
                self._blocks.get_nowait()
            except queue.Empty:
                return

    def close(self) -> None:
        self._stopped.set()
        self._stream.stop()
        self._stream.close()


def _listen() -> int:
    from vesper.cli.request import print_gate, run_in_session
    from vesper.cli.session import SessionError, open_session
    from vesper.core import speech, voice

    problems = speech.verify_models()
    if problems:
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        print("Run `vesper voice setup` (and see tools/models/wakeword/SOURCE.txt).",
              file=sys.stderr)  # fmt: skip
        return EXIT_FAILED
    started = time.perf_counter()
    try:
        with open_session("voice") as session:
            wake, transcriber, speaker = voice.WakeWord(), speech.Transcriber(), speech.Speaker()
            microphone = Microphone()
            from vesper.cli.jobs import start_pool

            pool = start_pool(session, announce=True)

            def handle(text: str) -> str:
                print(f"\nyou said: {text}")
                outcome = run_in_session(
                    session, text, confirm=confirm, disambiguator=chooser,
                )  # fmt: skip
                _show(outcome)
                microphone.drain()  # nothing heard while it worked is taken as a request
                return voice.spoken_reply(outcome)

            def show_turn(turn: voice.Turn) -> None:
                print(f"(heard with confidence {turn.heard.confidence:.2f}, "
                      f"{turn.heard.elapsed_ms:.0f} ms)")  # fmt: skip

            loop = voice.VoiceLoop(
                microphone, wake=wake, transcriber=transcriber, speaker=speaker, handle=handle,
                on_turn=show_turn, on_wake=lambda: print("listening...", flush=True),
                drain=microphone.drain,
            )  # fmt: skip
            confirm = voice.VoiceConfirm(loop, show=lambda gate: print_gate(gate))
            chooser = voice.VoiceChooser(loop)
            print(f"vesper is listening (loaded in {time.perf_counter() - started:.1f} s). "
                  'Say "vesper" or "hey vesper", then your request. Ctrl+C stops. '
                  "Audio is never stored or sent.")  # fmt: skip
            try:
                loop.run()
            except KeyboardInterrupt:
                print("\nStopped listening.")
            finally:
                microphone.close()
                speaker.close()
                pool.stop(timeout=1.0)
        return 0
    except (SessionError, speech.SpeechModelError) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED


def _show(outcome: Any) -> None:
    from types import SimpleNamespace

    from vesper.cli.request import _report

    _report(outcome, SimpleNamespace(dry_run=False, out=None, yes=False, text=[]))
