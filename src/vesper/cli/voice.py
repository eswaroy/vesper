"""``vesper voice`` — talk to vesper: wake it once, then keep talking (Phase 4; 2026-10-03).

    vesper voice              conversation mode: "hey vesper" once, then request after request
    vesper voice --single     the first design: the wake word before every request
    vesper voice tune         measure your wake word and your room, and set the threshold
    vesper voice setup        fetch the pinned speech-to-text model (145 MB, once)
    vesper voice check        are the pinned models in place, and is there a microphone
    vesper voice bench        how spoken golden requests route (synthetic SAPI speech)
    vesper voice bench --pauses   where a request with a pause in it ends (synthetic)
    vesper voice bench --pauses --turn [--inside]   ... with the turn model's settings (E2)
    vesper voice bench --wake     whether "vesper" wakes it and nothing else does (synthetic)
    vesper voice speaker          which voice vesper speaks with, and the ones you can choose
    vesper voice speaker NAME     speak with NAME (e.g. supertonic:M1): fetched once, checked,
                                  and a test line said; `default` goes back to today's voice
    vesper voice enroll           say the wake word a few times: vesper then wakes for your voice
    vesper voice enroll --forget  remove your voiceprint
    vesper voice owner on|off     check wakes against your voiceprint, or stop checking
    vesper voice interrupt on|off say "vesper" while it talks to stop it (needs enrolment)
    vesper voice capture on|off   "note what I just said": the last 90 s in memory, your voice
                                  only (needs enrolment and the owner check)
    vesper voice bench --isolate [--under DB]   another person talking: heard as it came and
                                  with only the speaker's voice kept (E3, synthetic)
    vesper voice setup --stt NAME   fetch a speech-to-text candidate (E4: whisper-small,
                                  moonshine), for measurement only
    vesper voice bench --stt NAME   the routing bench heard through that candidate (E4)
    vesper voice setup --translate  fetch IndicTrans2, Telugu to English and back (E5), for
                                  measurement only
    vesper voice telugu             the Telugu translator (E5): off, and the slice's review
    vesper voice telugu review      mark each Telugu request's English: right, wrong, unnatural
    vesper voice telugu translate on|off   on only when the reviewed slice passes its gate
    vesper voice bench --notes      each request heard as a voice note from the phone (Opus)
    vesper voice bench --voices indian   spoken by Windows' Indian-English Ravi and Heera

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
from collections import Counter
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
                        choices=("setup", "check", "bench", "tune", "speaker", "enroll",
                                 "owner", "interrupt", "capture", "language", "report",
                                 "trial", "telugu"))  # fmt: skip
    parser.add_argument("name", nargs="?", help="speaker: the voice to speak with")
    parser.add_argument("value", nargs="?", help="language on|off: which one (te)")
    parser.add_argument("--languages", action="store_true",
                        help="bench: Telugu and English, by room (synthetic voices)")  # fmt: skip
    parser.add_argument("--language", default="en", choices=("en", "te"),
                        help="trial: which language you will speak")  # fmt: skip
    parser.add_argument(
        "--room",
        default="quiet",
        choices=("quiet", "noisy", "people"),
        help="trial: the room as it is now, recorded beside the numbers",
    )
    parser.add_argument("--days", type=int, default=30, help="report: how far back")
    parser.add_argument("--no-test", action="store_true",
                        help="speaker: choose the voice without saying a test line")  # fmt: skip
    parser.add_argument("--forget", action="store_true",
                        help="enroll: remove your voiceprint")  # fmt: skip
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
    parser.add_argument("--turn", action="store_true",
                        help="bench --pauses: with the turn model (Smart Turn v3.2)")  # fmt: skip
    parser.add_argument("--inside", action="store_true",
                        help="bench --pauses: a pause put inside one sentence")  # fmt: skip
    parser.add_argument("--wake", action="store_true",
                        help="bench: the wake word wakes it, near-misses do not")  # fmt: skip
    parser.add_argument("--interrupt", action="store_true",
                        help="bench: interrupting vesper while it talks (simulated)")  # fmt: skip
    parser.add_argument(
        "--isolate",
        action="store_true",
        help="bench: another voice behind, heard with only the speaker's kept",
    )
    parser.add_argument(
        "--under",
        type=float,
        default=10.0,
        help="bench --isolate: how many dB under the speaker the other voice is",
    )
    parser.add_argument(
        "--stt",
        choices=("whisper-small", "whisper-small-cpu", "moonshine"),
        help="setup: fetch this speech-to-text candidate; bench: hear through it (E4)",
    )
    parser.add_argument("--translate", action="store_true",
                        help="setup: IndicTrans2 both ways, for measurement (E5)")  # fmt: skip
    parser.add_argument("--notes", action="store_true",
                        help="bench: each request heard as a phone's voice note")  # fmt: skip
    parser.add_argument(
        "--voices",
        choices=("default", "indian"),
        default="default",
        help="bench: the voices that speak (indian: Windows' Ravi and Heera)",
    )
    parser.add_argument("--capture", action="store_true",
                        help="bench: \"note what I just said\" keeps only the owner's voice "
                             "(simulated)")  # fmt: skip
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    if args.action == "setup":
        return _setup(stt_name=args.stt, translate=args.translate)
    if args.action == "check":
        return _check()
    if args.action == "language":
        return _language(args.name, args.value)
    if args.action == "telugu":
        return _telugu_command(args.name, args.value)
    if args.action == "report":
        return _report(args.days)
    if args.action == "trial":
        return _trial(args.language, args.room)
    if args.action == "bench":
        if args.languages:
            return _bench_languages()
        if args.wake:
            return _bench_wake(args.threshold)
        if args.interrupt:
            return _bench_interrupt(args.threshold)
        if args.capture:
            return _bench_capture()
        if args.isolate:
            return _bench_isolate(args.under)
        if args.pauses:
            return _bench_pauses(args.limit, turn=args.turn, inside=args.inside)
        return _bench(args.limit, stt=args.stt, voices=args.voices, notes=args.notes)
    if args.action == "tune":
        return _tune()
    if args.action == "speaker":
        return _speaker_command(args.name, test=not args.no_test)
    if args.action == "enroll":
        return _enroll(forget=args.forget)
    if args.action == "owner":
        return _owner_switch(args.name)
    if args.action == "interrupt":
        return _interrupt_switch(args.name)
    if args.action == "capture":
        return _capture_switch(args.name)
    if args.single:
        return _listen(args.threshold)
    return _converse(args)


def _language(state: str | None, code: str | None) -> int:
    """``vesper voice language [on|off] te``: Telugu is off until the owner switches it on; only
    then are its files fetched (pinned, hash-checked, through the egress gate)."""
    from vesper.core import languages, speech, voices

    if state not in ("on", "off"):
        on = languages.selected()
        names = ", ".join(languages.KNOWN[c] for c in on) or "none"
        print(f"English always; also on: {names}. `vesper voice language on te` adds Telugu.")
        return 0
    if code not in languages.KNOWN:
        print("error: say which: `vesper voice language on te`", file=sys.stderr)
        return EXIT_FAILED
    if state == "on":
        pins = speech.MULTILINGUAL + speech.TELUGU_FILES
        try:
            print("Fetching what is missing: the language detector (Systran/faster-whisper-base, "
                  "145 MB), the Telugu model (ukta-app/whisper-telugu-ct2, a conversion of "
                  "vasista22/whisper-telugu-small, 248 MB) and a Telugu voice (Piper, 60 MB); each "
                  "pinned and checked against its hash...")  # fmt: skip
            speech.setup_models(pins=pins)
            voices.fetch(voices.TELUGU_VOICE)
        except Exception as error:  # noqa: BLE001 - nothing is switched on
            print(f"error: {error}", file=sys.stderr)
            return EXIT_FAILED
    languages.set_selected(code, state == "on")
    if state == "on":
        print("Telugu is on, next time vesper listens. The wake word stays \"vesper\". What the "
              "rules read is read back in English before it runs; a yes always goes through the "
              "same gate, and what always asks still needs typing. What the rules cannot read "
              "stays on this machine, for the local model only. Measured on synthetic voices, "
              "never yours: `vesper voice trial --language te` measures yours.")  # fmt: skip
    else:
        print("Telugu is off: vesper listens in English only.")
    return 0


def _terminal() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _telugu_command(step: str | None, state: str | None) -> int:
    """``vesper voice telugu [review | translate on|off]`` (top-tier E5, core/telugutranslate.py):
    the translator reads what the Telugu rules cannot, only once the owner has reviewed the slice
    and the gate passes on it."""
    from vesper.core import indictrans, languages
    from vesper.core import telugutranslate as tt
    from vesper.eval import telugu_reading

    entries = telugu_reading.load()
    if step == "review":
        return _telugu_review(entries)
    if step == "translate" and state == "off":
        tt.switch(False)
        print("The Telugu translator is off: Telugu is read by rules only.")
        return 0
    if step == "translate" and state == "on":
        if languages.TELUGU not in languages.selected():
            print("error: Telugu is off: `vesper voice language on te` first.", file=sys.stderr)
            return EXIT_FAILED
        left = tt.unmarked(entries, tt.load_review())
        if left:
            print(f"error: the slice is reviewed {len(entries) - len(left)} of {len(entries)}: "
                  "`vesper voice telugu review` first.", file=sys.stderr)  # fmt: skip
            return EXIT_FAILED
        found = indictrans.problems()
        if found:
            print("\n".join(found), file=sys.stderr)
            return EXIT_FAILED
        print("Reading the reviewed slice with the translator and vesper's rules...")
        decide, level = telugu_reading.rules_decider()
        rows = telugu_reading.bench(entries, indictrans.Translator(indictrans.READ_TELUGU),
                                    indictrans.Translator(indictrans.WRITE_TELUGU), decide,
                                    level)  # fmt: skip
        verdict = tt.admission(entries, tt.load_review(), rows)
        said = (
            f"Of the {verdict.judged} you marked right: read right {verdict.right}, wrong "
            f"dispatches {verdict.wrong_dispatch}, privacy lost {verdict.privacy_lost}."
        )
        if not verdict.passed:
            print(said + " Not switched on: " + "; ".join(verdict.reasons) + ".", file=sys.stderr)
            return EXIT_FAILED
        tt.switch(True)
        print(said + " The translator is on, next time vesper listens: what the Telugu rules cannot"
              " read is translated on this machine, read back in English before it runs, asked "
              "before anything is done, and kept from every hosted model.")  # fmt: skip
        return 0
    review = tt.load_review()
    left = tt.unmarked(entries, review)
    print(f"The Telugu translator is {'on' if tt.switched_on() else 'off'}; the slice is "
          f"reviewed {len(entries) - len(left)} of {len(entries)}. `vesper voice telugu review` "
          "marks it, `vesper voice telugu translate on` checks it and switches the translator "
          "on.")  # fmt: skip
    return 0


def _telugu_review(entries: list[Any]) -> int:
    """The owner marks each request: is the English what the Telugu means, and is it how a Telugu
    speaker would say it. Ids and marks only are kept; it goes on where it stopped."""
    from vesper.core import telugutranslate as tt

    if not _terminal():
        print("error: the review is yours, at a terminal.", file=sys.stderr)
        return EXIT_FAILED
    digest = tt.digest(entries)
    review = tt.load_review()
    marks = dict(review.marks) if review is not None and review.digest == digest else {}
    keys = {"r": "right", "w": "wrong", "u": "unnatural"}
    print("For each: r the English is what the Telugu means, w it is not, u it means that but no "
          "one would say it so; s skips, q stops (what you marked is kept).")  # fmt: skip
    for entry in entries:
        if entry.id in marks:
            continue
        print(f"\n{entry.id}  {entry.telugu}\n       {entry.english}")
        answer = input("r / w / u / s / q: ").strip().lower()[:1]
        if answer == "q":
            break
        if answer in keys:
            marks[entry.id] = keys[answer]
            tt.save_review(tt.Review(digest, marks))
    print(f"\nReviewed {len(marks)} of {len(entries)}.")
    return 0


def _report(days: int) -> int:
    """``vesper voice report``: the wait from the end of speech, numbers only."""
    import time

    from vesper.core import voiceturns

    print(voiceturns.render(voiceturns.summary(time.time() - days * 86400)))
    print(_stages(days))
    return 0


def _stages(days: int) -> str:
    """What the trace store knows of spoken requests: each provider's first word, and the reading
    stage. Stored columns only; the provider order is compared here, and never changed by this."""
    import json

    from vesper.cli.store import store_key
    from vesper.memory import sqlite as db
    from vesper.memory.traces import default_db_path

    by_model: dict[str, list[float]] = {}
    reading: list[float] = []
    path = default_db_path()
    if not path.is_file():
        return "(no trace store yet)"
    try:
        conn = db.connect(path, store_key(path), read_only=True)
        try:
            rows = conn.execute(
                "SELECT latency_by_stage, executed FROM traces_live WHERE parent_id IS NULL "
                "AND entry_point IN ('voice', 'ui_voice') AND ts >= ?",
                (time.time() - days * 86400,),
            ).fetchall()
        finally:
            conn.close()
    except Exception as error:  # noqa: BLE001 - the report's other half stands alone
        return f"(the trace store could not be read: {type(error).__name__})"
    for stages, model in rows:
        held = json.loads(stages or "{}")
        if "7_understanding" in held:
            reading.append(float(held["7_understanding"]))
        if model and "13_first_word" in held:
            by_model.setdefault(model, []).append(float(held["13_first_word"]))
    lines = [f"Spoken requests in the trace store, last {days} days: {len(rows)}"]
    if reading:
        reading.sort()
        lines.append(f"  a model reading the request: p50 {reading[len(reading) // 2]:.0f} ms "
                     f"({len(reading)})")  # fmt: skip
    for model, values in sorted(by_model.items()):
        values.sort()
        lines.append(
            f"  first word, {model}: p50 {values[len(values) // 2]:.0f} ms ({len(values)})"
        )
    return "\n".join(lines)


def _bench_languages() -> int:
    from vesper.core import speech, voices
    from vesper.eval import language_bench

    problems = speech.verify_models(pins=speech.MULTILINGUAL + speech.TELUGU_FILES)
    if problems:
        print("error: run `vesper voice language on te` first", file=sys.stderr)
        return EXIT_FAILED
    # Indian English when Windows has it: the owner's own accent's nearest stand-in
    indian = tuple(f"windows:{v}" for v in voices.windows_voices() if v in ("ravi", "heera"))
    both = speech.LanguageTranscriber(speech.Transcriber())
    from vesper.eval import voice_bench

    report = language_bench.bench(both, english_voices=(*voice_bench.VOICES[:2], *indian))
    print(language_bench.render(report))
    return 0


def _bench_isolate(under_db: float) -> int:
    """E3 (core/isolate.py) through the real models on Windows' voices: each phrase in a quiet
    room, under the first voice (W12's room) and under another voice, heard as it came and
    through VoxLock with a sample of the speaker saying something else. Synthetic speech."""
    import time

    from vesper.core import isolate, speech
    from vesper.eval import language_bench

    if not _models_ready():
        return EXIT_FAILED
    problems = isolate.problems()
    if problems:
        print("error: the isolation model is missing: `vesper voice setup` fetches it",
              file=sys.stderr)  # fmt: skip
        return EXIT_FAILED
    tool = isolate.Isolator()
    timed: list[float] = []

    class Timed:
        voice = staticmethod(tool.voice)

        @staticmethod
        def apply(audio: Any, voice: Any) -> Any:
            started = time.perf_counter()
            kept = tool.apply(audio, voice)
            timed.append((time.perf_counter() - started) * 1000 / (len(audio) / isolate.RATE))
            return kept

    report = language_bench.isolation_bench(speech.Transcriber(), Timed(), under_db=under_db)
    print(language_bench.render_isolation(report, under_db))
    if timed:
        timed.sort()
        print(f"Isolation: p50 {timed[len(timed) // 2]:.0f} ms, p95 "
              f"{timed[int(len(timed) * 0.95)]:.0f} ms per second of audio")  # fmt: skip
    return 0


def _trial(language: str, room: str) -> int:
    """``vesper voice trial``: the owner's own voice, by their own choice; only numbers are kept."""
    import json

    from vesper.core import speech, voice
    from vesper.core.conversation import LISTEN_WINDOW_MS
    from vesper.eval import language_bench

    if not sys.stdin.isatty():
        print("error: the trial is yours to run, at a terminal", file=sys.stderr)
        return EXIT_FAILED
    if language == "te":
        problems = speech.verify_models(pins=speech.MULTILINGUAL + speech.TELUGU_FILES)
        if problems:
            print("error: run `vesper voice language on te` first", file=sys.stderr)
            return EXIT_FAILED
        hearing: Any = speech.LanguageTranscriber(speech.Transcriber())
    else:
        hearing = speech.open_transcriber(say=print)
    print(
        "Say each phrase when it appears, as you naturally would. Sound stays in memory until it "
        "is heard; only the counts are kept (data/voice/trials.jsonl). Ctrl+C stops."
    )
    silence, floor = voice.tuned_silence(), voice.NoiseFloor()
    with Microphone() as microphone:

        def listen() -> Any:
            return voice.utterance(microphone, no_speech_ms=LISTEN_WINDOW_MS * 2,
                                   silence_rms=silence, floor=floor)  # fmt: skip

        try:
            result = language_bench.trial(listen, hearing, language=language, room=room, show=print)
        except KeyboardInterrupt:
            print("\nStopped; nothing was kept.")
            return 0
    path = voice.settings_path().with_name("trials.jsonl")
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(result) + "\n")
    print(
        f"{result['right']} of {result['n']} read right, {result['missed']} missed, "
        f"{result['wrong']} read as something else, {result['wrong_yes']} wrongly a yes; "
        f"down the {language} path {result['routed']}. p50 {result['p50_ms']} ms. Kept: {path}"
    )
    return 0


def _setup(stt_name: str | None = None, translate: bool = False) -> int:
    from vesper.core import speech

    if stt_name is not None:
        return _setup_candidate(stt_name)
    if translate:
        return _setup_translation()

    print("Fetching the pinned speech-to-text model (Systran/faster-whisper-base.en, "
          f"commit {speech.STT_COMMIT[:12]}, 145 MB) through the egress gate...")  # fmt: skip
    try:
        fetched = speech.setup_models()
        print("Fetching the pinned turn-detection model (Smart Turn v3.2, CPU, 8.7 MB, "
              f"commit {speech.TURN_COMMIT[:12]}) through the egress gate...")  # fmt: skip
        fetched += speech.setup_models(pins=speech.TURN_FILES)
        from vesper.core import isolate

        print("Fetching the pinned voice-isolation model (VoxLock, 78 MB, commit "
              f"{isolate.COMMIT[:12]}) through the egress gate...")  # fmt: skip
        fetched += isolate.setup()
    except Exception as error:  # noqa: BLE001 - reported, nothing half-installed is kept
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    print(f"Fetched {len(fetched)} file(s); every pinned file checks." if fetched
          else "Everything was already in place; every pinned file checks.")  # fmt: skip
    return 0


def _setup_candidate(name: str) -> int:
    """``vesper voice setup --stt NAME``: one speech-to-text candidate, for measurement (E4)."""
    from vesper.eval import stt_candidates

    candidate = stt_candidates.CANDIDATES[name]
    print(f"Fetching the pinned speech-to-text candidate ({candidate.repo}, commit "
          f"{candidate.commit[:12]}, {candidate.size_mb} MB) through the egress "
          "gate...")  # fmt: skip
    try:
        fetched = stt_candidates.setup(name)
    except Exception as error:  # noqa: BLE001 - reported, nothing half-installed is kept
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    print(f"Fetched {len(fetched)} file(s); every pinned file checks." if fetched
          else "Everything was already in place; every pinned file checks.")  # fmt: skip
    return 0


def _setup_translation() -> int:
    """``vesper voice setup --translate``: IndicTrans2 both ways, for measurement only (E5)."""
    from vesper.core import indictrans

    for bundle in indictrans.BUNDLES.values():
        size = sum(pin.size for pin in bundle.files) // 1_000_000
        print(f"Fetching the pinned translator {bundle.repo} (commit {bundle.commit[:12]}, "
              f"{size} MB), for measurement only, through the egress gate...")  # fmt: skip
    try:
        fetched = indictrans.setup()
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
    from vesper.core.languages import TELUGU, selected

    if TELUGU in selected():
        telugu = speech.verify_models(pins=speech.MULTILINGUAL + speech.TELUGU_FILES)
        for problem in telugu:
            print(f"  - Telugu: {problem}")
        if not telugu:
            print("Telugu is on, and its files are in place and match their hashes.")
    microphones = _input_devices()
    print(f"Microphones: {microphones}" if microphones is not None
          else "Microphones: sounddevice is not installed")  # fmt: skip
    _check_speaker()
    _check_owner()
    print("Interrupting: " + ("on" if voice.load_settings().get("interrupt") is True
                              else "off (`vesper voice interrupt on`)"))  # fmt: skip
    from vesper.core import capture

    print("Noting what you just said: " + ("on, your voice only, the last 90 s in memory"
                                           if capture.is_on()
                                           else "off (`vesper voice capture on`)"))  # fmt: skip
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


def _check_owner() -> None:
    from vesper.core import speaker_id

    try:
        voiceprint = speaker_id.load(key=speaker_id.store_key())
    except Exception as error:  # noqa: BLE001 - reported, the check goes on
        print(f"Owner check: the voiceprint could not be read ({type(error).__name__})")
        return
    if voiceprint is None:
        print("Owner check: not enrolled (`vesper voice enroll` makes vesper wake for your voice)")
        return
    state = "on" if voiceprint.wake_check else "off (`vesper voice owner on`)"
    print(
        f"Owner check: {state}; {voiceprint.takes} takes, enrolled {voiceprint.created}, "
        f"threshold {voiceprint.threshold:.2f}"
        + ("" if not speaker_id.model_problems() else "; the speaker model is missing")
    )


def _enroll(*, forget: bool) -> int:
    """``vesper voice enroll`` (2026-10-16, feature 3): the owner says the wake word a few times;
    vesper keeps a voiceprint (no audio) and from then on wakes for their voice. Each take is
    heard by Whisper first: only a take that opens with the wake word counts."""
    from vesper.core import speaker_id, speech, voice

    if forget:
        removed = speaker_id.forget()
        print("Your voiceprint is removed: vesper wakes for whoever says its name again."
              if removed else "There was no voiceprint to remove.")  # fmt: skip
        _capture_off_without_voiceprint()
        return 0
    if not _models_ready():
        return EXIT_FAILED
    if speaker_id.model_problems():
        size = speaker_id.MODEL.size / 1e6
        print(f"Fetching the speaker model ({size:.1f} MB) from huggingface.co/{speaker_id.REPO} "
              f"at commit {speaker_id.COMMIT[:12]}, through the egress gate...")  # fmt: skip
        try:
            speaker_id.fetch_model()
        except Exception as error:  # noqa: BLE001 - reported; nothing is enrolled
            print(f"error: {error}", file=sys.stderr)
            return EXIT_FAILED
    problems = speaker_id.model_problems()
    if problems:
        print(f"error: {'; '.join(problems)}", file=sys.stderr)
        return EXIT_FAILED
    model, transcriber = speaker_id.SpeakerModel(threads=4), speech.Transcriber()
    try:
        microphone = Microphone()
    except Exception as error:  # noqa: BLE001 - no microphone, or Windows blocks it
        print(f"error: the microphone did not open: {error}", file=sys.stderr)
        return EXIT_FAILED
    print(f"Say the wake word {speaker_id.TAKES} times, as you would to wake vesper: \"hey "
          "vesper\" or \"vesper\", one at a time when asked. Nothing is recorded: each take is "
          "heard, turned into numbers, and dropped.")  # fmt: skip
    takes: list[Any] = []
    learnt: list[str] = []  # how Whisper heard the wake word when it was not "vesper"-like
    frames = iter(microphone)
    floor = voice.NoiseFloor()  # the room's own level: a take ends at a pause even with a fan on
    try:
        for _ in range(speaker_id.TAKES * 2):
            if len(takes) >= speaker_id.TAKES:
                break
            microphone.drain()
            print(f"  {len(takes) + 1}/{speaker_id.TAKES}: say it now...", flush=True)
            audio = voice.utterance(frames, silence_rms=voice.tuned_silence(), no_speech_ms=6000,
                                    floor=floor)  # fmt: skip
            why = _take_problem(audio, transcriber, learnt)
            if why:
                print(f"    {why}; once more.")
                continue
            takes.append(audio)
            print("    got it.")
    finally:
        microphone.close()
    if len(takes) < 3:
        print("error: fewer than three takes were heard; nothing is enrolled.", file=sys.stderr)
        return EXIT_FAILED
    print("Making the voiceprint, and learning Windows' voices and vesper's own voice to tell "
          "them from yours...")  # fmt: skip
    voiceprint = speaker_id.make_voiceprint(takes, model, cohort=_cohort_clips(),
                                            vesper_voice=_own_voice_clips())  # fmt: skip
    del takes  # the takes were held only until they were turned into numbers
    voiceprint.spellings = [s for s, _ in Counter(learnt).most_common(voice.MAX_SPELLINGS)]
    speaker_id.save(voiceprint, key=speaker_id.store_key())
    own = voiceprint.own_scores
    print(f"Enrolled: your takes agree at {min(own):.2f}-{max(own):.2f}; Windows' voices reach "
          f"at most {voiceprint.cohort_max:.2f} against yours. vesper now wakes when your voice "
          f"says its name (at or above {voiceprint.threshold:.2f}). `vesper voice owner off` "
          "stops checking; `vesper voice enroll --forget` removes the voiceprint.")  # fmt: skip
    if voiceprint.spellings:
        heard_as = ", ".join(f'"{s}"' for s in voiceprint.spellings)
        print(f"Speech-to-text heard your wake word as {heard_as} too: in your voice, that now "
              "wakes vesper as well.")  # fmt: skip
    if min(own) - voiceprint.threshold < 0.05:
        print("Note: your takes varied a lot, so the check is loose; enrolling again in a quiet "
              "moment, at your usual distance from the microphone, tightens it.")  # fmt: skip
    return 0


def _take_problem(audio: Any, transcriber: Any, learnt: list[str] | None = None) -> str:
    """Why a take does not count, or "" when it does. A take Whisper hears as the wake word only
    with vesper's vocabulary ("Whisper." without it, "Vesper." with it: an Indian-English
    "vesper", 2026-10-18) counts too, and the word heard without it goes into ``learnt``: from
    then on it is the wake word in the owner's voice."""
    from vesper.core import speaker_id, voice

    if audio is None:
        return "nothing was heard"
    seconds = len(audio) / speaker_id.RATE
    if seconds < speaker_id.MIN_TAKE_S or seconds > speaker_id.MAX_TAKE_S:
        return f"that was {seconds:.1f} s: just the wake word"
    heard = transcriber.transcribe(audio, prompt=False)
    if voice.after_wake_word(heard.text) is not None:
        return ""
    spelling = voice.wake_spelling(heard.text)
    with_vocabulary = transcriber.transcribe(audio).text if spelling is not None else ""
    if spelling is not None and voice.after_wake_word(with_vocabulary) is not None:
        if learnt is not None:
            learnt.append(spelling)
        return ""
    return f'that sounded like "{heard.text.strip()}", not the wake word'


def _cohort_clips() -> list[Any]:
    """Windows' own voices saying the wake word: the impostors every machine can make."""
    from vesper.core import speaker_id, voices

    clips = []
    for name in (n for n in speaker_id.COHORT if n in voices.windows_voices()):
        try:
            engine = voices.WindowsEngine(name)
        except Exception as error:  # noqa: BLE001 - a voice that will not start is left out
            print(f"({name} left out: {type(error).__name__})", file=sys.stderr)
            continue
        try:
            for phrase in speaker_id.COHORT_PHRASES:
                clips.append(speaker_id.to_16k(engine.synthesize(phrase), engine.rate))
        finally:
            engine.close()
    return clips


def _own_voice_clips() -> tuple[str, list[Any]] | None:
    """vesper's own voice (the one it speaks with now) saying what it says most: so that, from
    feature 4 on, vesper never takes its own voice for the owner's."""
    from vesper.core import speaker_id, voices

    chosen = voices.chosen()
    try:
        engine = voices.SapiEngine() if chosen == voices.DEFAULT else voices.engine(chosen)
        clips = [speaker_id.to_16k(engine.synthesize(p), engine.rate)
                 for p in speaker_id.VESPER_PHRASES]  # fmt: skip
        if chosen == voices.DEFAULT:
            engine.close()
    except Exception as error:  # noqa: BLE001 - enrolled without it; said
        print(f"(vesper's own voice could not be learnt: {type(error).__name__})", file=sys.stderr)
        return None
    return chosen, clips


def _owner_switch(state: str | None) -> int:
    from vesper.core import speaker_id

    key = speaker_id.store_key()
    voiceprint = speaker_id.load(key=key)
    if voiceprint is None:
        print("Not enrolled: `vesper voice enroll` first.", file=sys.stderr)
        return EXIT_FAILED
    if state not in ("on", "off"):
        print(f"The owner check is {'on' if voiceprint.wake_check else 'off'}. "
              "`vesper voice owner on|off` changes it.")  # fmt: skip
        return 0
    voiceprint.wake_check = state == "on"
    speaker_id.save(voiceprint, key=key)
    print("vesper wakes only for your voice." if voiceprint.wake_check
          else "vesper wakes for whoever says its name (your voiceprint is kept).")  # fmt: skip
    if not voiceprint.wake_check:
        _capture_off_without_voiceprint()
    return 0


def _capture_off_without_voiceprint() -> None:
    """S12 notes only the owner's voice: without the check, it is switched off, and said."""
    from vesper.core import capture

    if capture.is_on():
        capture.set_on(False)
        print("Noting what you just said is off too: it needs your voiceprint check "
              "(`vesper voice capture on` once it is back).")  # fmt: skip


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
    if voice.startswith("piper:te_IN-"):  # a Telugu voice reads Telugu only (W12)
        voices.choose_telugu(voice)
        print(f"{voice} reads Telugu only, so Telugu words are said in it now; vesper still "
              f"answers in {voices.describe(current)}.")  # fmt: skip
        _teach_voiceprint(voice)
        return 0
    voices.choose(voice)
    print(
        f"vesper now speaks with {voice}: in `vesper voice`, the page's spoken replies, the "
        "tray and reminders. `vesper voice speaker default` goes back to today's voice."
    )
    _teach_voiceprint(voice)
    return 0


def _teach_voiceprint(voice: str) -> None:
    """With a voiceprint, learn the new voice too (feature 4: vesper must never take its own
    voice for the owner's). Said, never fatal."""
    from vesper.core import speaker_id

    try:
        if speaker_id.load(key=speaker_id.store_key()) is None or speaker_id.model_problems():
            return
        if speaker_id.learn_voice(voice):
            print("Your voiceprint now knows this voice too, so it never takes it for yours.")
    except Exception as error:  # noqa: BLE001 - said; interrupting learns it when it next starts
        print(f"(the voiceprint did not learn the new voice: {type(error).__name__})",
              file=sys.stderr)  # fmt: skip


def _input_devices() -> int | None:
    try:
        import sounddevice
    except ImportError:
        return None
    return sum(1 for device in sounddevice.query_devices() if device["max_input_channels"] > 0)


def _bench(limit: int | None, stt: str | None = None, voices: str = "default",
           notes: bool = False) -> int:  # fmt: skip
    from vesper.capabilities.registry import Registry, default_cache
    from vesper.core.speech import Transcriber
    from vesper.core.voice import WakeWord
    from vesper.eval import voice_bench
    from vesper.eval.golden import load_golden
    from vesper.triage.embed import BgeSmallEmbedder

    embedder = BgeSmallEmbedder()
    registry = Registry.load(embedder=embedder, cache=default_cache())
    if stt is None:
        transcriber = Transcriber()
    else:  # E4: a candidate heard through instead (the wake word is base.en's business)
        from vesper.eval import stt_candidates

        transcriber = stt_candidates.load(stt)
    report = voice_bench.bench(load_golden(), registry, embedder, transcriber,
                               WakeWord() if stt is None and not notes else None, limit=limit,
                               notes=notes,
                               voices=voice_bench.VOICE_SETS[voices])  # fmt: skip
    print(voice_bench.render(report))
    return 0


def _bench_pauses(limit: int | None, *, turn: bool = False, inside: bool = False) -> int:
    from vesper.core import speech, turnend
    from vesper.eval import endpoint_bench, golden

    settings, finished = endpoint_bench.SETTINGS, None
    if turn:
        detector = turnend.load(threads=2)
        if detector is None:
            print("The turn model is not here or is not the pinned file: run `vesper voice "
                  "setup`.")  # fmt: skip
            return EXIT_FAILED
        settings, finished = endpoint_bench.TURN_SETTINGS, detector.finished
    golden_set, transcriber = golden.load_golden(), speech.Transcriber()
    for placement in endpoint_bench.PLACEMENTS:
        print(endpoint_bench.render(endpoint_bench.bench(
            golden_set, transcriber, limit=limit or 60, placement=placement, settings=settings,
            turn=finished, inside=inside)))  # fmt: skip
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
    """80 ms blocks of 16 kHz mono int16 from the default input, held in memory only. With
    ``echo`` (feature 4), vesper's own voice is taken out of each block while it speaks, here on
    the sound card's thread, so it stays in step with what was played (core/echo.py)."""

    def __init__(self, echo: Any = None) -> None:
        import sounddevice

        from vesper.core.voice import FRAME_SAMPLES, SAMPLE_RATE

        self.echo = echo
        # The orb in vesper voice's pill (2026-10-19, decision 15): how loud each block is, one
        # number handed on (cli/indicator.Indicator.set_level); set once the pill exists.
        self.on_level: Any = None
        self.level_of: Any = None
        self._blocks: queue.Queue[Any] = queue.Queue(maxsize=200)  # 16 s; older blocks drop
        self._stopped = threading.Event()
        self._stream = sounddevice.InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="int16", blocksize=FRAME_SAMPLES,
            callback=self._arrived,
        )  # fmt: skip

    def _arrived(self, data: Any, frames: int, when: Any, status: Any) -> None:
        block = data[:, 0].copy()
        if self.echo is not None:
            try:
                block = self.echo.process(block)
            except Exception:  # noqa: BLE001 - the canceller failing must never lose the sound
                self.echo = None
        if self.on_level is not None and self.level_of is not None:
            with contextlib.suppress(Exception):  # the orb never costs a block of sound
                self.on_level(self.level_of(block))
        with contextlib.suppress(queue.Full):  # fell behind: a dropped block, never a stored one
            self._blocks.put_nowait(block)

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


def _speaker(tap: Any = None) -> Any:
    """The owner's chosen voice (``vesper voice speaker``), loaded before vesper says it is
    ready, or today's voice; a chosen voice that cannot load says why here and is replaced by
    today's (``core/voices.open_speaker``). ``tap``: interrupting is on (feature 4)."""
    from vesper.core import voices

    speaker = voices.following(tap=tap)
    why = getattr(speaker, "why", "")
    if why:
        print(f"(voice: {why})", file=sys.stderr)
    return speaker


# ------------------------------------------------------------------ conversation mode
def _reference_push() -> Any:
    from vesper.core import echo

    return echo.REFERENCE.push


def _interruption(owner: Any, wake: Any, transcriber: Any) -> tuple[Any, Any]:
    """(the barge-in listener, the microphone's echo canceller) when the owner switched
    interrupting on (``vesper voice interrupt on``) and it can run; else (None, None), saying why.
    It needs the voiceprint (vesper must never take its own voice for the owner's), a voiceprint
    that knows the voice vesper speaks with now (learnt here if not), and the echo canceller."""
    from vesper.core import conversation as talk
    from vesper.core import echo, speaker_id, voice, voices

    if voice.load_settings().get("interrupt") is not True:
        return None, None
    why = echo.available()
    if why is None and owner is None:
        why = "it needs your voiceprint (`vesper voice enroll`) with the owner check on"
    if why is None:
        chosen = voices.chosen()
        if chosen not in owner.voiceprint.voices:
            print("(learning vesper's own voice for interruptions...)", file=sys.stderr)
            try:
                speaker_id.learn_voice(chosen, model=owner.model)
                owner.voiceprint = speaker_id.load(key=speaker_id.store_key()) or owner.voiceprint
            except Exception as error:  # noqa: BLE001 - said; vesper runs without interrupting
                why = f"vesper's own voice could not be learnt ({type(error).__name__})"
        owner.voice = chosen
    if why is not None:
        print(f"(interrupting is off: {why})", file=sys.stderr)
        return None, None
    reference = echo.REFERENCE
    reference.clear()
    # English alone hears an interruption: it is the wake word or the owner's voice, never words
    return (talk.BargeIn(wake, getattr(transcriber, "english", transcriber), owner,
                         threshold=wake.threshold),
            echo.EchoCanceller(reference))  # fmt: skip


def _interrupt_switch(state: str | None) -> int:
    """``vesper voice interrupt on|off`` (feature 4). Off unless the owner turns it on."""
    from vesper.core import echo, speaker_id, voice

    settings = voice.load_settings()
    if state not in ("on", "off"):
        print("Interrupting is " + ("on" if settings.get("interrupt") is True else "off")
              + ". `vesper voice interrupt on|off` changes it.")  # fmt: skip
        return 0
    if state == "on":
        why = echo.available()
        if why is None and speaker_id.load(key=speaker_id.store_key()) is None:
            why = "it needs your voiceprint first: `vesper voice enroll`"
        if why is not None:
            print(f"error: {why}", file=sys.stderr)
            return EXIT_FAILED
    settings["interrupt"] = state == "on"
    voice.save_settings(settings)
    if state == "on":
        print("While vesper talks, say \"vesper\" (or \"hey vesper\") to stop it; then say "
              "what you want. Only your voice does it, never vesper's own. Measured on "
              "simulated speech: `vesper voice bench --interrupt`. In your room, with your "
              "speakers, try it a few times before relying on it.")  # fmt: skip
    else:
        print("Interrupting is off: vesper finishes what it is saying.")
    return 0


def _capture_switch(state: str | None) -> int:
    """``vesper voice capture on|off`` (S12). Off unless the owner turns it on; on needs the
    voiceprint with the owner check on, because only the owner's own voice is ever noted."""
    from vesper.core import capture

    if state not in ("on", "off"):
        print("Noting what you just said is " + ("on" if capture.is_on() else "off")
              + ". `vesper voice capture on|off` changes it.")  # fmt: skip
        return 0
    try:
        capture.set_on(state == "on")
    except capture.CaptureRefused as refused:
        print(f"error: {refused}", file=sys.stderr)
        return EXIT_FAILED
    if state == "on":
        print("While vesper listens (vesper voice, the tray, or the page's microphone), the last "
              "90 seconds it heard are held in memory only, never on disk. Say \"vesper, note "
              "what I just said\" to keep your own words in the inbox: other voices are never "
              "transcribed or kept. \"Forget what I just said\" clears it; so does going to "
              "sleep. It takes effect the next time vesper starts listening.")  # fmt: skip
    else:
        print("Noting what you just said is off: nothing is held (a running listener lets go "
              f"within {capture.SWITCH_EVERY_S:.0f} seconds).")  # fmt: skip
    return 0


def _bench_capture() -> int:
    """S12 through the real models on Windows' voices (eval/capture_bench.py): each stands in
    for the owner in turn; the same-voice bar was set on four of them, the rest held out."""
    from vesper.core import speaker_id, speech, voices
    from vesper.eval import capture_bench

    if not _models_ready():
        return EXIT_FAILED
    if speaker_id.model_problems():
        print("error: the speaker model is missing: `vesper voice enroll` fetches it",
              file=sys.stderr)  # fmt: skip
        return EXIT_FAILED
    names = [n for n in speaker_id.COHORT if n in voices.windows_voices()]
    if len(names) < 4:
        print("error: the bench needs at least four Windows voices", file=sys.stderr)
        return EXIT_FAILED
    engines = {name: voices.WindowsEngine(name) for name in names}
    model, transcriber = speaker_id.SpeakerModel(threads=4), speech.Transcriber()
    results = []
    try:
        for index, owner in enumerate(names):
            results.append(capture_bench.bench(owner, engines=engines, model=model,
                                               transcriber=transcriber, seed=index))  # fmt: skip
    finally:
        for engine in engines.values():
            engine.close()
    print(capture_bench.render(results))
    return 0


def _bench_interrupt(threshold: float | None) -> int:
    """Interrupting, through the real models on a simulated room (eval/barge_bench.py): vesper's
    own voice (the one it speaks with) and a Windows voice standing in for the owner."""
    from vesper.core import speaker_id, speech, voice, voices
    from vesper.eval import barge_bench

    if not _models_ready():
        return EXIT_FAILED
    if speaker_id.model_problems():
        print("error: the speaker model is missing: `vesper voice enroll` fetches it",
              file=sys.stderr)  # fmt: skip
        return EXIT_FAILED
    level = voice.tuned_threshold() if threshold is None else threshold
    chosen = voices.chosen()
    engine = voices.load_engine(chosen)
    stand_in = next((n for n in ("george", "susan", "mark", "zira")
                     if n in voices.windows_voices()), None)  # fmt: skip
    if stand_in is None:
        print("error: no Windows voice to stand in for you", file=sys.stderr)
        return EXIT_FAILED
    owner = voices.WindowsEngine(stand_in)
    cohort = []
    for name in (n for n in speaker_id.COHORT if n != stand_in):
        with contextlib.suppress(Exception):  # a Windows voice that will not start is left out
            other = voices.WindowsEngine(name)
            cohort += [speaker_id.to_16k(other.synthesize(p), other.rate)
                       for p in speaker_id.COHORT_PHRASES]  # fmt: skip
            other.close()
    result = barge_bench.bench(engine, owner, voice.WakeWord(threshold=level),
                               speech.Transcriber(), speaker_id.SpeakerModel(threads=4),
                               threshold=level, cohort=cohort, voice=chosen)  # fmt: skip
    owner.close()
    print(barge_bench.render([result]))
    return 0


def _owner_check() -> Any:
    """The owner's voiceprint check (``core/speaker_id``), or None: not enrolled, switched off,
    or not loadable (then why is printed; vesper listens without it)."""
    from vesper.core import speaker_id, voices

    check, why = speaker_id.load_check(voice=voices.chosen())
    if check is None and "not enrolled" not in why:
        print(f"(owner check: {why})", file=sys.stderr)
    return check


def _alarms(session: Any, say: Any) -> list[Any]:
    """Reminders when due, the morning briefing and calendar alerts (core/alarms.py), in the
    conversation's own voice (the microphone is dropped while it speaks) and as Windows
    notifications. Voice runs without one that cannot start, as ``vesper ui`` and ``vesper
    tray`` do: found 2026-10-16, a locked trace store key stopped the whole voice command here
    (the worker's ``on_ready`` raised)."""
    from vesper.core.alarms import start_alarms

    running, problems = start_alarms(session.writer, say=say, name="voice")
    for problem in problems:
        print(f"({problem})", file=sys.stderr)
    return running


def _brief(writers: list[Any]) -> str:
    """The day for "brief me" in the conversation, traced by the first worker's writer."""
    from vesper.core.alarms import give_briefing

    return give_briefing(writers[0] if writers else None, entry_point="voice")


def _note(writers: list[Any], noted: Any) -> str:
    """S12's note, kept in the inbox and traced by the first worker's writer."""
    from vesper.core import capture

    return capture.keep(noted, writer=writers[0] if writers else None, entry_point="voice")


def _rate(sessions: list[Any], verdict: int) -> str:
    """ "good answer", "thumbs down" in the conversation (core/feedback.py): the newest spoken
    request within ten minutes, after every worker's writer has written what it holds."""
    from vesper.core import feedback

    store = sessions[0].store if sessions else None
    return feedback.rate_latest(verdict, writers=[s.writer for s in sessions], store=store,
                                entry_points=("voice",), via="voice")  # fmt: skip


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

    owner = _owner_check()
    try:
        wake = voice.WakeWord(threshold=args.threshold)
        transcriber = speech.open_transcriber(say=print)
        barge, canceller = _interruption(owner, wake, transcriber)
        speaker = _speaker(tap=_reference_push() if barge is not None else None)
    except speech.SpeechModelError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    speaking = talk.SpeechQueue(speaker)
    box = talk.QuestionBox(speaking.say_and_wait)
    indicator: Any = None  # shown only once vesper is ready, so it never claims to listen early
    pools: list[Any] = []
    writers: list[Any] = []
    sessions: list[Any] = []  # every worker's, for a spoken rating (each has its own writer)
    runtimes: dict[int, Any] = {}
    # The splitter's model call, per worker thread, until the task's first step has a trace
    # row to hang it under (split and steps run on the same worker, one after the other).
    unrecorded = threading.local()

    def on_ready(session: Any, number: int) -> None:
        sessions.append(session)
        if number == 0:  # one job pool: downloads and clones a step queues still run
            from vesper.cli.jobs import start_pool

            pools.append(start_pool(session))
            writers.append(session.writer)  # "brief me" writes its row through it
            pools.extend(_alarms(session, speaking.say_and_wait))  # stopped with the pool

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
            microphone = Microphone(echo=canceller)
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
        if getattr(indicator, "orb", None) is not None:  # the orb's dots move with the voice
            from vesper.api.voice import level_of

            microphone.level_of, microphone.on_level = level_of, indicator.set_level

    from vesper.capabilities.actions import desktop

    watcher = None
    if indicator is not None:
        watcher = desktop.ForegroundWatcher(lambda w: indicator.set_app(w.describe())).start()
    from vesper.core import capture as capturing

    held = capturing.for_front_door(owner)  # S12: off, or no voiceprint check: nothing held
    chat = talk.Conversation(
        microphone, wake=wake, transcriber=transcriber, speech=speaking, runner=runner, box=box,
        show=(lambda state, detail: indicator.set_state(state)) if indicator else None,
        on_heard=lambda text, confidence: show(f"\nyou said: {text}  ({confidence:.2f})"),
        spotting=not getattr(args, "no_spotting", False), owner=owner,
        on_not_owner=lambda verdict: show(
            f"\n(a wake was ignored: not your voice, {verdict.score:.2f} under "
            f"{verdict.threshold:.2f})"),
        on_wake_miss=lambda peak: show(
            f"\n(a wake-like sound ({peak:.2f}), but what was said did not start with vesper)"),
        barge=barge, briefing=lambda: _brief(writers),
        rate=lambda verdict: _rate(sessions, verdict),
        capture=held, note=lambda noted: _note(writers, noted),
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
         "conversation; Ctrl+C quits. Audio is never stored or sent."
         + (" Say \"vesper\" while it talks to stop it." if barge is not None else "")
         + (" The last 90 seconds are held in memory only, for \"note what I just said\"."
            if held is not None else ""))  # fmt: skip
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
