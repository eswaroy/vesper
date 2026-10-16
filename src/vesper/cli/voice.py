"""``vesper voice`` — talk to vesper: wake it once, then keep talking (Phase 4; 2026-10-03).

    vesper voice              conversation mode: "hey vesper" once, then request after request
    vesper voice --single     the first design: the wake word before every request
    vesper voice tune         measure your wake word and your room, and set the threshold
    vesper voice setup        fetch the pinned speech-to-text model (145 MB, once)
    vesper voice check        are the pinned models in place, and is there a microphone
    vesper voice bench        how spoken golden requests route (synthetic SAPI speech)
    vesper voice bench --pauses   where a request with a pause in it ends (synthetic)
    vesper voice bench --wake     whether "vesper" wakes it and nothing else does (synthetic)
    vesper voice speaker          which voice vesper speaks with, and the ones you can choose
    vesper voice speaker NAME     speak with NAME (e.g. supertonic:M1): fetched once, checked,
                                  and a test line said; `default` goes back to today's voice

**Conversation mode** (``core/conversation.py``): say "hey vesper" (or "vesper") once; vesper
says "Yes?" and keeps listening. Say what you want, one thing after another, while earlier
things are still running: tasks run in parallel (two at a time), a sentence with several tasks
("open excel and select a blank workbook") is split and done in order, and vesper says what it
did. "wait" holds the newest task, "continue" releases it, "cancel" drops it, "what are you
doing" reports, "go to sleep" ends the conversation (so do two quiet minutes). A small pill in
the corner shows whether vesper is listening, what it is working on, and the app in front.

Everything vesper does still goes through the ordinary request path: the same gates, the same
trace. When a step would act (open an app, click, type, change files) vesper reads it back and
asks "Go ahead?"; say yes or no. A spoken yes never confirms what always asks (deleting,
publishing): type those at the prompt. The words are transcribed on this machine and **the
audio is never stored or sent**. Nothing listens unless this command is running.
"""

import argparse
import contextlib
import queue
import signal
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
        help="talk to vesper: wake once, then keep talking (local speech, spoken answers)",
        description="Conversation mode: wake vesper once, then give request after request; "
        "tasks run in parallel. Everything runs on this machine; audio is never stored or sent.",
    )
    parser.add_argument("action", nargs="?",
                        choices=("setup", "check", "bench", "tune", "speaker"))  # fmt: skip
    parser.add_argument("name", nargs="?", help="speaker: the voice to speak with")
    parser.add_argument("--no-test", action="store_true",
                        help="speaker: choose the voice without saying a test line")  # fmt: skip
    parser.add_argument("--single", action="store_true",
                        help="the wake word before every request (the first design)")  # fmt: skip
    parser.add_argument("--no-indicator", action="store_true", help="no on-screen pill")
    parser.add_argument("--no-spotting", action="store_true",
                        help="wake only on the wake-word model")  # fmt: skip
    parser.add_argument("--workers", type=int, default=2, help="tasks run at once (1-4)")
    parser.add_argument("--threshold", type=float,
                        help="wake threshold for this run (default: your tuned one)")  # fmt: skip
    parser.add_argument("--limit", type=int, help="bench: only the first N spoken requests")
    parser.add_argument("--pauses", action="store_true",
                        help="bench: where a request with a pause in it ends")  # fmt: skip
    parser.add_argument("--wake", action="store_true",
                        help="bench: the wake word wakes it, near-misses do not")  # fmt: skip
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    if args.action == "setup":
        return _setup()
    if args.action == "check":
        return _check()
    if args.action == "bench":
        if args.wake:
            return _bench_wake(args.threshold)
        return _bench_pauses(args.limit) if args.pauses else _bench(args.limit)
    if args.action == "tune":
        return _tune()
    if args.action == "speaker":
        return _speaker_command(args.name, test=not args.no_test)
    if args.single:
        return _listen(args.threshold)
    return _converse(args)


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
    from vesper.core import speech, voice

    problems = speech.verify_models()
    for problem in problems:
        print(f"  - {problem}")
    if not problems:
        print(f"All {len(speech.PINNED)} pinned voice files are in place and match their hashes.")
    microphones = _input_devices()
    print(f"Microphones: {microphones}" if microphones is not None
          else "Microphones: sounddevice is not installed")  # fmt: skip
    _check_speaker()
    settings = voice.load_settings()
    print(f"Wake threshold: {voice.tuned_threshold():.2f}"
          + (f" (tuned {settings.get('tuned')})" if settings.get("tuned")
             else " (default; `vesper voice tune` measures yours)"))  # fmt: skip
    return EXIT_FAILED if problems or not microphones else 0


def _check_speaker() -> None:
    from vesper.core import voices

    chosen = voices.chosen()
    found = [] if chosen == voices.DEFAULT else voices.problems(chosen)
    print(f"Voice: {voices.describe(chosen)}" + ("" if not found else " - cannot load: "
                                                 + "; ".join(found)))  # fmt: skip


def _speaker_command(name: str | None, *, test: bool) -> int:
    """``vesper voice speaker [NAME]`` (2026-10-16, feature 1): the owner chooses vesper's voice.
    Nothing changes until a voice has been fetched, checked against its pins, loaded and (unless
    ``--no-test``) heard saying a test line; only then is the choice saved."""
    from vesper.core import voices

    current = voices.chosen()
    if not name or name == "list":
        print(f"vesper speaks with {voices.describe(current)}.")
        print("Voices to choose from (listen to them on the audition page first):")
        for family in (voices.SUPERTONIC, voices.KOKORO, voices.PIPER):
            print(f"  {family.label}: " + ", ".join(f"{family.name}:{n}" for n in family.voices))
        installed = voices.windows_voices()
        print("  Windows voices: " + (", ".join(f"windows:{n}" for n in installed)
                                      if installed else "none found"))  # fmt: skip
        print("  default: the voice vesper has always used")
        print("Choose one with `vesper voice speaker NAME`.")
        return 0
    if name == voices.DEFAULT:
        voices.choose(voices.DEFAULT)
        print("vesper speaks with today's voice again (Windows' default SAPI voice).")
        return 0
    try:
        family, short = voices.parse(name)
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    voice = f"{family.name}:{short}"
    packages = [p for p in voices.problems(voice, deep=False) if "package" in p]
    if packages:
        for problem in packages:
            print(f"error: {problem}", file=sys.stderr)
        return EXIT_FAILED
    size = voices.download_size(voice)
    if size:
        print(
            f"Fetching {voice}'s pinned files ({size / 1e6:.0f} MB) from huggingface.co/"
            f"{family.repo} at commit {family.commit[:12]}, through the egress gate..."
        )
    try:
        voices.fetch(voice, on_file=lambda path, bytes_: print(
            f"  {path.rsplit('/', 1)[-1]} ({bytes_ / 1e6:.1f} MB)", flush=True))  # fmt: skip
    except Exception as error:  # noqa: BLE001 - reported; nothing is chosen
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    found = voices.problems(voice)
    if found:
        for problem in found:
            print(f"error: {problem}", file=sys.stderr)
        return EXIT_FAILED
    started = time.perf_counter()
    try:
        speaker = voices.VoiceSpeaker(voice, load=lambda v: voices.load_engine(v, verify=False))
    except Exception as error:  # noqa: BLE001 - reported; nothing is chosen
        print(f"error: {voice} did not load: {type(error).__name__}: {error}", file=sys.stderr)
        return EXIT_FAILED
    print(f"Loaded {voice} in {time.perf_counter() - started:.1f} s.")
    if test:
        try:
            speaker.say(voices.TEST_LINE)
        except Exception as error:  # noqa: BLE001 - reported; nothing is chosen
            print(f"error: {voice} could not speak: {type(error).__name__}: {error}",
                  file=sys.stderr)  # fmt: skip
            return EXIT_FAILED
        timing = speaker.last
        print(f"Said the test line: first sound after {timing.get('first_audio_ms', 0):.0f} ms, "
              f"{timing.get('audio_s', 0):.1f} s of speech made in "
              f"{timing.get('synth_ms', 0) / 1000:.1f} s.")  # fmt: skip
    voices.choose(voice)
    print(
        f"vesper now speaks with {voice}: in `vesper voice`, the page's spoken replies, the "
        "tray and reminders. `vesper voice speaker default` goes back to today's voice."
    )
    return 0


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


def _bench_pauses(limit: int | None) -> int:
    from vesper.core.speech import Transcriber
    from vesper.eval import endpoint_bench
    from vesper.eval.golden import load_golden

    golden, transcriber = load_golden(), Transcriber()
    for placement in endpoint_bench.PLACEMENTS:
        print(endpoint_bench.render(endpoint_bench.bench(golden, transcriber, limit=limit or 60,
                                                         placement=placement)))  # fmt: skip
    return 0


def _bench_wake(threshold: float | None) -> int:
    """The wake word through the real asleep loop, on synthetic speech (eval/wake_bench.py), at
    the tuned threshold and speech level (or ``--threshold``)."""
    from vesper.core import speech, voice
    from vesper.eval import wake_bench

    if not _models_ready():
        return EXIT_FAILED
    level = voice.tuned_threshold() if threshold is None else threshold
    result = wake_bench.bench(speech.Transcriber(), voice.WakeWord(threshold=level),
                              threshold=level, silence=voice.tuned_silence())  # fmt: skip
    print(wake_bench.render(result))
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

    def backlog(self) -> list[Any]:
        """The blocks recorded but not yet read, taken now (2026-10-16): what the person said
        before vesper starts to speak is theirs, never vesper's own voice (``Conversation``)."""
        taken: list[Any] = []
        while True:
            try:
                taken.append(self._blocks.get_nowait())
            except queue.Empty:
                return taken

    def close(self) -> None:
        self._stopped.set()
        with contextlib.suppress(Exception):
            self._stream.stop()
            self._stream.close()


def _models_ready() -> bool:
    from vesper.core import speech

    problems = speech.verify_models()
    for problem in problems:
        print(f"  - {problem}", file=sys.stderr)
    if problems:
        print("Run `vesper voice setup` (and see tools/models/wakeword/SOURCE.txt).",
              file=sys.stderr)  # fmt: skip
    return not problems


def _speaker() -> Any:
    """The owner's chosen voice (``vesper voice speaker``), loaded before vesper says it is
    ready, or today's voice; a chosen voice that cannot load says why here and is replaced by
    today's (``core/voices.open_speaker``)."""
    from vesper.core import voices

    speaker = voices.open_speaker()
    why = getattr(speaker, "why", "")
    if why:
        print(f"(voice: {why})", file=sys.stderr)
    return speaker


# ------------------------------------------------------------------ conversation mode
def _reminder_alarm(session: Any, say: Any) -> Any:
    """Reminders said when due, in the conversation's own voice (the microphone is dropped
    while it speaks) and as a Windows notification (core/alarms.py). Voice runs without it when
    it cannot start, as ``vesper ui`` and ``vesper tray`` do: found 2026-10-16, a locked trace
    store key stopped the whole voice command here (the worker's ``on_ready`` raised)."""
    from vesper.core.alarms import start_reminder_alarm

    try:
        return start_reminder_alarm(session.writer, say=say)
    except Exception as error:  # noqa: BLE001 - voice runs without it, and says so
        print(f"(reminders will not be said when due: {type(error).__name__})", file=sys.stderr)
        return None


def _converse(args: argparse.Namespace) -> int:
    from vesper.cli.overlay import install_thread_output
    from vesper.cli.request import print_gate, run_in_session
    from vesper.cli.session import open_session
    from vesper.core import conversation as talk
    from vesper.core import speech, voice

    if not _models_ready():
        return EXIT_FAILED
    started = time.perf_counter()
    output = install_thread_output()  # each task's report is printed whole, not interleaved
    console = output.fallback
    printing = threading.Lock()

    def show(text: str) -> None:
        with printing:
            console.write(text + "\n")
            console.flush()

    try:
        wake = voice.WakeWord(threshold=args.threshold)
        transcriber, speaker = speech.Transcriber(), _speaker()
    except speech.SpeechModelError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    speaking = talk.SpeechQueue(speaker)
    box = talk.QuestionBox(speaking.say_and_wait)
    indicator: Any = None  # shown only once vesper is ready, so it never claims to listen early
    pools: list[Any] = []
    runtimes: dict[int, Any] = {}
    # The splitter's model call, per worker thread, until the task's first step has a trace
    # row to hang it under (split and steps run on the same worker, one after the other).
    unrecorded = threading.local()

    def on_ready(session: Any, number: int) -> None:
        if number == 0:  # one job pool: downloads and clones a step queues still run
            from vesper.cli.jobs import start_pool

            pools.append(start_pool(session))
            alarm = _reminder_alarm(session, speaking.say_and_wait)
            if alarm is not None:
                pools.append(alarm)  # stopped with the pool

    def split_steps(session: Any, words: str) -> list[str]:
        from vesper.core.enums import Sensitivity
        from vesper.core.multitask import model_splitter, split

        unrecorded.call = None
        sensitivity = session.gate.classify(words).level
        model = None
        if sensitivity == Sensitivity.NORMAL:  # only NORMAL words may reach a free model
            if id(session) not in runtimes:
                runtimes[id(session)] = _model_runtime(session)
            runtime = runtimes[id(session)]
            if runtime is not None:
                model = model_splitter(
                    runtime, on_call=lambda call, ms: setattr(
                        unrecorded, "call", (call, ms, sensitivity)),
                )  # fmt: skip
        result = split(words, model)
        if len(result.steps) > 1:
            show(f"\n[{words}] -> {len(result.steps)} steps ({result.method}): "
                 + " | ".join(result.steps))  # fmt: skip
        return list(result.steps)

    def confirm_show(gate: Any) -> None:
        if indicator is not None:
            indicator.set_state("confirming", talk.spoken_plan(gate))
        _print_gate(print_gate, gate, console, printing)

    def run_step(session: Any, step: str, task: Any) -> Any:
        from vesper.cli.ask import _print_piece
        from vesper.cli.session import model_answerer

        pieces: list[str] = []
        confirm = talk.ConversationConfirm(
            box, step, show=confirm_show, heard_checked=task.unsure,
        )  # fmt: skip
        stream = talk.SpokenStream(speaking.say)  # a model's answer, said as it is written

        def on_text(piece: str) -> None:
            _print_piece(piece)
            stream.feed(piece)

        with output.to(pieces.append):
            try:
                outcome = run_in_session(session, step, confirm=confirm,
                                         disambiguator=talk.ConversationChooser(box),
                                         answerer=model_answerer(session, on_text),
                                         entry_point="voice", heard=task.heard)  # fmt: skip
            finally:
                stream.finish()
                task.streamed = stream.said
            _show(outcome)
        if indicator is not None:
            indicator.set_tasks(runner.active())  # clears a "confirming" plan this step left
        _record_split(session, unrecorded, outcome)
        show(f"\n[task {task.id}] {step}\n" + "".join(pieces).rstrip())
        return outcome

    runner = talk.TaskRunner(
        lambda: open_session("voice"), run_step, say=speaking.say, split=split_steps,
        ask_yes_no=box.ask_yes_no, workers=max(1, min(4, args.workers)),
        on_change=lambda tasks: indicator.set_tasks(tasks) if indicator is not None else None,
        on_ready=on_ready,
    ).start()  # fmt: skip
    problems: list[str] = []
    if not runner.ready.wait(180) or runner.errors:
        problems = runner.errors or ["vesper's sessions did not open within 3 minutes"]
    else:
        try:
            microphone = Microphone()
        except Exception as error:  # noqa: BLE001 - no microphone, or Windows blocks it
            problems = [f"the microphone did not open: {error}"]
    if problems:
        for problem in problems:
            print(f"error: {problem}", file=sys.stderr)
        runner.stop(timeout=2.0)
        for pool in pools:
            pool.stop(timeout=1.0)
        speaking.close()
        speaker.close()
        return EXIT_FAILED
    if not args.no_indicator:
        from vesper.cli.indicator import Indicator

        indicator = Indicator()  # on the main thread, which runs its window below

    from vesper.capabilities.actions import desktop

    watcher = None
    if indicator is not None:
        watcher = desktop.ForegroundWatcher(lambda w: indicator.set_app(w.describe())).start()
    chat = talk.Conversation(
        microphone, wake=wake, transcriber=transcriber, speech=speaking, runner=runner, box=box,
        show=(lambda state, detail: indicator.set_state(state)) if indicator else None,
        on_heard=lambda text, confidence: show(f"\nyou said: {text}  ({confidence:.2f})"),
        spotting=not getattr(args, "no_spotting", False),
    )  # fmt: skip
    stop = threading.Event()

    def listen() -> None:
        try:
            chat.run(should_stop=stop.is_set)
        finally:
            stop.set()
            if indicator is not None:
                indicator.close()

    listener = threading.Thread(target=listen, name="vesper-listener", daemon=True)
    show(f"vesper is ready (loaded in {time.perf_counter() - started:.1f} s, wake threshold "
         f"{chat.threshold:.2f}). Say \"hey vesper\" once, then talk. \"go to sleep\" ends the "
         "conversation; Ctrl+C quits. Audio is never stored or sent.")  # fmt: skip
    listener.start()
    try:
        if indicator is not None:
            signal.signal(signal.SIGINT, lambda *_: (stop.set(), indicator.close()))
            indicator.run()
        else:
            while not stop.wait(0.5):
                pass
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        microphone.close()
        if watcher is not None:
            watcher.stop()
        runner.stop(timeout=2.0)
        for pool in pools:
            pool.stop(timeout=1.0)
        speaking.close()
        speaker.close()
        show("\nStopped listening.")
    return 0


def _print_gate(print_gate: Any, gate: Any, console: Any, printing: Any) -> None:
    with printing:
        console.write("\n")
        print_gate(gate, file=console)
        console.flush()


def _record_split(session: Any, unrecorded: Any, outcome: Any) -> None:
    """The splitter's model call, written beneath the task's first step's request row, the way
    the extractor's is (one row with its cost, one per provider call), so it counts in the trace
    and the month's spend. Known gap: a task cancelled during its split, before any step ran,
    has no row to hang the call under, and the call is not recorded."""
    pending = getattr(unrecorded, "call", None)
    trace_id = getattr(outcome, "trace_id", None)
    if pending is None or not trace_id:
        return
    unrecorded.call = None
    from types import SimpleNamespace

    from vesper.core.enums import RetentionClass
    from vesper.core.multitask import PROMPT_VERSION
    from vesper.core.orchestrator import model_call_records

    call, duration_ms, sensitivity = pending
    parent = SimpleNamespace(entry_point="voice", id=trace_id, session_id=None,
                             sensitivity=sensitivity,
                             retention_class=RetentionClass(sensitivity.value))  # fmt: skip
    steps = call.result.value if call.result is not None and call.result.succeeded else None
    for row in model_call_records(parent, executed=f"splitter@{PROMPT_VERSION}", call=call,
                                  duration_ms=duration_ms,
                                  params={"steps": len(steps) if steps else None}):  # fmt: skip
        session.writer.submit(row)


def _model_runtime(session: Any) -> Any:
    """The hosted model the splitter may ask (only for ordering it cannot settle by rules)."""
    from vesper.cli.session import model_answerer
    from vesper.core.orchestrator import _model_runtime as runtime_for

    answerer = model_answerer(session, lambda piece: None)
    return runtime_for(answerer, session.gate, session.store) if answerer is not None else None


# ------------------------------------------------------------------ measuring the wake word
def _tune() -> int:
    from vesper.core import voice

    if not _models_ready():
        return EXIT_FAILED
    wake = voice.WakeWord(threshold=1.0)  # scores only; nothing wakes
    microphone = Microphone()
    frames = iter(microphone)

    def measure(seconds: float, live: bool) -> tuple[list[float], list[float]]:
        """Each block's wake score and loudness; the blocks themselves are dropped."""
        scores: list[float] = []
        loudness: list[float] = []
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            frame = next(frames)
            loudness.append(voice.rms(frame))
            score = wake.score(frame)
            scores.append(score)
            if live and len(scores) % 3 == 0:
                bar = "#" * int(min(score, 1.0) * 40)
                print(f"\r  {score:4.2f} {bar:<40}", end="", flush=True)
        if live:
            print()
        return scores, loudness

    try:
        print("Step 1 of 2: stay quiet for 6 seconds (normal room sound is fine)...")
        measure(1.0, False)  # the model's first second is warm-up
        quiet_scores, quiet_rms = measure(6.0, False)
        print('Step 2 of 2: say "hey vesper" (or "vesper") 5 times, about 2 seconds apart...')
        spoken_scores, spoken_rms = measure(18.0, True)
    except KeyboardInterrupt:
        print("\nStopped; nothing was saved.")
        return EXIT_FAILED
    finally:
        microphone.close()
    settings, lines = voice.tune_settings(quiet_scores, quiet_rms, spoken_scores, spoken_rms)
    for line in lines:
        print(f"  {line}")
    voice.save_settings({**voice.load_settings(), **settings,
                         "tuned": time.strftime("%Y-%m-%d")})  # fmt: skip
    print(f"Saved: wake threshold {voice.tuned_threshold():.2f}, speech counts from "
          f"{voice.tuned_silence():.0f}. Run `vesper voice tune` again any time "
          "(a new microphone, a noisier room).")  # fmt: skip
    return 0 if settings.get("wake_threshold") is not None else EXIT_FAILED


# ------------------------------------------------------------------ single mode (the first design)
def _listen(threshold: float | None = None) -> int:
    from vesper.cli.request import print_gate, run_in_session
    from vesper.cli.session import SessionError, open_session
    from vesper.core import speech, voice

    if not _models_ready():
        return EXIT_FAILED
    started = time.perf_counter()
    try:
        with open_session("voice") as session:
            wake = voice.WakeWord(threshold=threshold)
            transcriber, speaker = speech.Transcriber(), _speaker()
            microphone = Microphone()
            from vesper.cli.jobs import start_pool

            pool = start_pool(session, announce=True)

            def handle(text: str) -> str:
                print(f"\nyou said: {text}")
                cut = loop.endpoint
                outcome = run_in_session(
                    session, text, confirm=confirm, disambiguator=chooser,
                    heard=cut.as_trace_detail() if cut is not None else None,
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
