"""``vesper holdout`` — the golden set's held-out slice, labelled by you (eval/holdout.py).

    vesper holdout label         at your terminal: label your drawn requests (draws them once)
    vesper holdout label --redo  label every drawn request again (the draw is kept)
    vesper holdout status        counts only: drawn, labelled, skipped, the slice's hash
    vesper holdout reset         the slice to the Recycle Bin (asks first), to draw afresh

``label`` shows your own requests, one at a time, and never what vesper did with them: the
point is a slice no session tuning vesper has ever seen, so only you run it. It refuses
without a terminal. Nothing is written but ``data/eval/held-out/held-out.json`` (trace ids and
your labels, no words); no trace row, because labelling is measurement, not a request.
"""

import argparse
import sys
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_REFUSED = 2

INTRO = """\
The held-out slice: about 100 of your own requests, drawn at random from what you typed or said
to vesper and from your imported chat history. For each, say what vesper SHOULD do. What it
actually did is not shown, on purpose. Your answers are saved after each one; q stops, and
`vesper holdout label` carries on later. No session working on vesper will ever see these.
"""


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "holdout",
        help="the golden set's held-out slice: your requests, labelled by you, never shown",
        description="Label a random sample of your own requests with what vesper should do. "
        "`vesper eval` then scores the slice in aggregate only, so no one tuning vesper sees it.",
    )
    commands = parser.add_subparsers(dest="holdout_command", metavar="<command>")
    label = commands.add_parser("label", help="label your drawn requests, at your terminal")
    label.add_argument("--redo", action="store_true", help="label every drawn request again")
    commands.add_parser("status", help="counts only: drawn, labelled, skipped, hash")
    reset = commands.add_parser("reset", help="send the slice to the Recycle Bin, to draw afresh")
    reset.add_argument("--yes", action="store_true", help="do not ask first")
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    command = getattr(args, "holdout_command", None)
    if command == "label":
        return _label(args)
    if command == "reset":
        return _reset(args)
    return _status()


def _status() -> int:
    from vesper.eval import holdout

    try:
        found = holdout.status(holdout.load())
    except holdout.HeldOutError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_REFUSED
    if not found["drawn"]:
        print("No held-out slice yet. You draw and label it with `vesper holdout label`.")
        return 0
    kinds = ", ".join(f"{name} {n}" for name, n in found["by_kind"].items()) or "none yet"
    print(f"held-out slice drawn {found['drawn_on']}: {found['drawn']} requests")
    print(f"  labelled {found['labelled']} ({kinds}), skipped {found['skipped']}, "
          f"left {found['unlabelled']}, forgotten since {found['forgotten']}")  # fmt: skip
    print("  drawn from: " + ", ".join(f"{k} {n}" for k, n in found["by_stratum"].items()))
    if found["hash"]:
        print(f"  slice {found['hash']} (vesper eval scores it in aggregate only)")
    return 0


def _label(args: argparse.Namespace) -> int:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print(
            "The held-out slice is labelled by you, at a terminal: it shows your own requests. "
            "Nothing was shown.",
            file=sys.stderr,
        )
        return EXIT_REFUSED
    from vesper.capabilities.registry import Registry, RegistryError
    from vesper.cli.store import store_key
    from vesper.eval import DEFAULT_GOLDEN, holdout, load_golden
    from vesper.memory import sqlite as db
    from vesper.memory.traces import default_db_path, request_hash
    from vesper.safety.redaction import Redactor

    store = default_db_path()
    if not store.is_file():
        print("There is no trace store yet: nothing to draw from.")
        return 0
    try:
        registry = Registry.load()
        data = holdout.load()
    except (RegistryError, holdout.HeldOutError) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_REFUSED
    capabilities = {spec.id: spec.intent.description for spec in registry.specs if spec.resolvable}
    conn = db.connect(store, store_key(store), read_only=True)
    try:
        if data is None:
            redactor = Redactor()
            golden = load_golden(DEFAULT_GOLDEN).entries
            visible = {request_hash(e.request, redactor) for e in golden}
            chosen = holdout.draw(holdout.candidates(conn, exclude_hashes=visible))
            data = holdout.new_slice(chosen)
            holdout.save(data)
            print(f"Drew {len(chosen)} of your requests.")
        print(INTRO)
        print(holdout.HELP)
        result = holdout.label_session(
            data, text_of=holdout.store_texts(conn), capabilities=capabilities,
            ask=input, say=print, save_to=holdout.save, redo=args.redo,
        )  # fmt: skip
    except (EOFError, KeyboardInterrupt):
        print("\nStopped; every answer so far is saved.")
        return 0
    finally:
        conn.close()
    print(f"\nLabelled {result['answered']} this time; {result['left']} left.")
    return 0


def _reset(args: argparse.Namespace) -> int:
    from vesper.eval import holdout

    path = holdout.default_path()
    if not path.is_file():
        print("No held-out slice to reset.")
        return 0
    if not args.yes:
        if not sys.stdin.isatty():
            print("Nothing was done: there is no terminal to ask in (--yes to go ahead).")
            return EXIT_REFUSED
        answer = input("Send the held-out slice and your labels to the Recycle Bin? [y/N] ")
        if answer.strip().lower() not in {"y", "yes"}:
            return 0
    from send2trash import send2trash

    send2trash(str(path))
    print("The held-out slice is in the Recycle Bin; `vesper holdout label` draws a new one.")
    return 0
