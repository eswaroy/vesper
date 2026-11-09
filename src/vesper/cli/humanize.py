"""``vesper humanize``: a voice and clarity editor with the facts locked (P8).

vesper humanize check FILE         the possible tells, with line numbers; changes nothing
vesper humanize review FILE        the rules' edits, one at a time: you accept each
vesper humanize voice add FILE...  learn your writing from samples you choose
vesper humanize voice show|clear   what is kept (numbers and common words, never a sentence)

Asking in words ("humanize essay.md") also uses the local model and asks once for the whole file.
"""

import argparse
import sys
from pathlib import Path


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser("humanize", help="edit your writing for voice, facts locked")
    sub = parser.add_subparsers(dest="action", required=True)
    check = sub.add_parser("check", help="list possible tells; changes nothing")
    check.add_argument("path")
    check.set_defaults(handler=_check)
    review = sub.add_parser("review", help="accept the rules' edits one at a time")
    review.add_argument("path")
    review.set_defaults(handler=_review)
    voice = sub.add_parser("voice", help="your writing, from samples you choose")
    voice.add_argument("what", choices=["add", "show", "clear"])
    voice.add_argument("paths", nargs="*")
    voice.set_defaults(handler=_voice)


def _absolute(raw: str) -> str | None:
    if Path(raw).is_absolute():
        return raw
    print("error: give the full path; vesper never guesses where a file is", file=sys.stderr)
    return None


def _check(args: argparse.Namespace) -> int:
    from vesper.capabilities.actions.filesystem import PlanError
    from vesper.capabilities.tools import humanize

    path = _absolute(args.path)
    if path is None:
        return 2
    try:
        found = humanize.lint(path)
    except PlanError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(found["said"])
    for row in found["tells"]:
        print(f"  line {row['line']:>4}  {row['path']:<18} {row['text'][:70]}")
    return 0


def _accepted(edit: object) -> bool:
    print(f"\nline {edit.line} ({', '.join(edit.tells)})\n  - {edit.before}\n  + {edit.after}")
    return input("keep this edit? [y/N] ").strip().lower() in ("y", "yes")


def _review(args: argparse.Namespace) -> int:
    from vesper.capabilities.actions.filesystem import PlanError
    from vesper.capabilities.actions.humanize import read_document
    from vesper.core.humanize import checks, pipeline, voice
    from vesper.memory.traces import TraceRecord, TraceWriter
    from vesper.safety.undo import UndoJournal

    raw = _absolute(args.path)
    if raw is None:
        return 2
    if not sys.stdin.isatty():
        print("error: review needs a terminal to ask you", file=sys.stderr)
        return 2
    try:
        path, source, kind = read_document(raw)
    except PlanError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    made = pipeline.humanize(source, kind, voice=voice.load())
    text, kept = source, 0
    for edit in made.edits:
        if _accepted(edit) and edit.before in text:
            text = text.replace(edit.before, edit.after, 1)
            kept += 1
    problems = checks.document_problems(source, text, kind)
    if problems:
        print(f"Nothing was written: the final check failed ({', '.join(problems)}).")
        return 1
    with TraceWriter() as writer:
        detail = {"offered": len(made.edits), "kept": kept}
        record = TraceRecord(entry_point="cli", raw_text="vesper humanize review",
                             executed="humanize.review", outcome="executed",
                             decision_detail=detail)  # fmt: skip
        if kept:
            with UndoJournal() as journal:
                journal.overwrite(record.id, path, lambda out: out.write(text.encode("utf-8")))
        writer.submit(record)
    undo = " `vesper undo` puts it back." if kept else ""
    print(f"{kept} of {len(made.edits)} edits kept.{undo}")
    return 0


def _voice(args: argparse.Namespace) -> int:
    from vesper.core.humanize import voice

    if args.what == "clear":
        print("Your voice profile is gone." if voice.clear() else "There was nothing to clear.")
        return 0
    if args.what == "show":
        found = voice.load()
        if not found:
            print("No voice profile yet: `vesper humanize voice add FILE ...`.")
            return 0
        shown = {key: value for key, value in found.items() if key != "uses"}
        print(f"{shown}; {len(found.get('uses', ()))} words you use often.")
        return 0
    if not args.paths or not all(Path(p).is_absolute() and Path(p).is_file() for p in args.paths):
        print("error: give the full path of each sample file", file=sys.stderr)
        return 2
    found = voice.profile(Path(p).read_text(encoding="utf-8", errors="replace") for p in args.paths)
    voice.save(found)
    print(f"Learnt from {found.get('samples_words', 0)} words. No sentence of yours is kept.")
    return 0
