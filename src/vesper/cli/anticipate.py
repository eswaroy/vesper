"""``vesper anticipate``: reads run ahead of the request (S11).

vesper anticipate           on or off, the model, hits and wasted work
vesper anticipate on|off    the owner's switch (off until typed)
vesper anticipate train     learn again from your own requests (the night shift also does)
vesper anticipate replay    the model played over your last 30 days: runs, hits, waste
"""

import argparse


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "anticipate", help="run likely reads before you ask (S11), off until switched on"
    )
    parser.add_argument("action", nargs="?", choices=["on", "off", "train", "replay"])
    parser.set_defaults(handler=_run)


def _conn() -> object:
    from vesper.memory import sqlite as db
    from vesper.memory.traces import default_db_path

    path = default_db_path()
    return db.connect(path, db.stored_key() if db.is_encrypted(path) else None, read_only=True)


def _run(args: argparse.Namespace) -> int:
    from vesper.core import anticipate

    if args.action in ("on", "off"):
        anticipate.set_on(args.action == "on")
        print(f"Anticipation is {args.action}." + (" It never runs on battery." if args.action
                                                     == "on" else ""))  # fmt: skip
        return 0
    if args.action == "train":
        conn = _conn()
        try:
            model = anticipate.train(conn)
        finally:
            conn.close()
        if model is None:
            print("Too little history to learn from yet; nothing changed.")
            return 0
        anticipate.save(model)
        reads = [c for c in model.classes if c != anticipate.OTHER]
        print(f"Learned from {model.examples} requests; it may run ahead: {', '.join(reads)}.")
        return 0
    if args.action == "replay":
        from vesper.capabilities.registry import Registry
        from vesper.cli.capabilities import embedder_factory

        registry = Registry.load(embedder=embedder_factory())
        conn = _conn()
        try:
            found = anticipate.replay(conn, registry)
        finally:
            conn.close()
        print(f"Over your last 30 days ({found['requests']} requests; trained on "
              f"{found['trained_on']} before them): {found['runs']} runs ahead, {found['hits']} "
              f"used, {found['wasted']} wasted.")  # fmt: skip
        return 0
    found = anticipate.overview()
    print(f"Anticipation is {'on' if found['on'] else 'off'}.")
    model = found["model"]
    if model:
        reads = ", ".join(model["capabilities"]) or "nothing"
        print(f"Learned from {model['examples']} requests; may run ahead: {reads}.")
    else:
        print("Not trained yet.")
    runs = found["report"]
    print(f"{runs['runs']} runs ahead: {runs['hits']} used, {runs['wasted']} wasted "
          f"({runs['wasted_ms']} ms of work).")  # fmt: skip
    return 0
