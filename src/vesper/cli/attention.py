"""Explicit owner controls for W08. Imports stay light until a command runs."""

import json
import re
import sys
import time
from pathlib import Path


def register(subparsers):
    parser = subparsers.add_parser("attention", help="notification policy, digest and receipts")
    parser.set_defaults(handler=_run, attention_command="status")
    sub = parser.add_subparsers(dest="attention_command")
    for name in ("status", "digest", "watches", "pause", "resume", "deliver"):
        sub.add_parser(name).set_defaults(handler=_run)
    quiet = sub.add_parser("quiet", help="quiet HH:MM HH:MM [--zone IANA], or quiet off")
    quiet.add_argument("start")
    quiet.add_argument("end", nargs="?", default="")
    quiet.add_argument("--zone", default="local")
    quiet.set_defaults(handler=_run)
    focus = sub.add_parser("focus", help="defer routine notices for MINUTES; 0 clears focus")
    focus.add_argument("minutes", type=int)
    focus.set_defaults(handler=_run)
    channels = sub.add_parser("channels", help="choose toast, page, voice, phone, telegram")
    channels.add_argument(
        "channels", nargs="*", choices=("toast", "page", "voice", "phone", "telegram")
    )
    channels.set_defaults(handler=_run)
    private = sub.add_parser(
        "private",
        help="channels that show only the generic notice (lock screen, shared room); none clears",
    )
    private.add_argument(
        "channels", nargs="+", choices=("toast", "page", "voice", "telegram", "none")
    )
    private.set_defaults(handler=_run)
    mode = sub.add_parser("mode")
    mode.add_argument("mode", choices=("immediate", "digest"))
    mode.add_argument("--minutes", type=int, default=30)
    mode.set_defaults(handler=_run)
    limits = sub.add_parser("limits")
    limits.add_argument("--hour", type=int, required=True)
    limits.add_argument("--day", type=int, required=True)
    limits.set_defaults(handler=_run)
    urgent = sub.add_parser("urgent", help="explicit quiet/focus bypass; pause and caps still hold")
    urgent.add_argument("kind", choices=("training.nan", "calendar.starting", "reminder.due"))
    urgent.add_argument("switch", choices=("on", "off"))
    urgent.set_defaults(handler=_run)
    show = sub.add_parser("show")
    show.add_argument("number")
    show.set_defaults(handler=_run)
    snooze = sub.add_parser("snooze")
    snooze.add_argument("number")
    snooze.add_argument("minutes", type=int)
    snooze.set_defaults(handler=_run)
    feedback = sub.add_parser("feedback")
    feedback.add_argument("number")
    feedback.add_argument("value", choices=("useful", "too-frequent"))
    feedback.set_defaults(handler=_run)
    watch = sub.add_parser(
        "watch-dataset", help="select an absolute file and a recorded experiment"
    )
    watch.add_argument("path", type=Path)
    watch.add_argument("--experiment", type=int, required=True)
    watch.set_defaults(handler=_run)
    unwatch = sub.add_parser("unwatch")
    unwatch.add_argument("number", type=int)
    unwatch.set_defaults(handler=_run)
    learn = sub.add_parser(
        "learn", help="the learned hold-for-digest decision: status, train, on (gate), off"
    )
    learn.add_argument("action", nargs="?", default="status",
                       choices=("status", "train", "on", "off"))  # fmt: skip
    learn.set_defaults(handler=_run)
    check = sub.add_parser("check", help="explicit bounded source check; enables no trigger")
    check.add_argument("source", choices=("meetings", "replies", "datasets"))
    check.set_defaults(handler=_run)


def open_writer():
    from vesper.memory.attention import store_key
    from vesper.memory.traces import TraceWriter, default_db_path

    return TraceWriter(default_db_path(), key=store_key())


def _learn(store, action, now):
    """F1: what the learned decision has seen, training it, and switching it on or off."""
    from vesper.core import notifylearn
    from vesper.eval.metrics import PERSON

    model = notifylearn.load()
    if action == "on":
        notifylearn.switch_on(model)
        store.configure(learned="on")
        print("The learned decision is on: it may hold a notice for the digest window.")
        return
    if action == "off":
        store.configure(learned="shadow")
        print("The learned decision is in shadow: logged, never applied.")
        return
    columns = "kind,state,attempted,created,feedback,learned_json"
    rows = [dict(r) for r in store.conn.execute(f"SELECT {columns} FROM attention_notices")]  # noqa: S608 - a fixed column list
    if action == "train":
        from vesper.cli.trace import open_read_only
        from vesper.memory.traces import default_db_path

        conn = open_read_only(default_db_path())
        try:
            fitted, verdict = notifylearn.train(
                rows, notifylearn.followed_in(conn, PERSON), now=now
            )
        finally:
            conn.close()
        if fitted is not None:
            notifylearn.save(fitted)
        print(json.dumps({"saved": fitted is not None, **verdict}, indent=2))
        return
    logged = sum(1 for r in rows if r["learned_json"])
    print(json.dumps({"mode": store.policy()["learned"], "notices": len(rows),
                      "decisions_logged": logged, "model": model is not None,
                      "gate": model.gate if model else None}, indent=2))  # fmt: skip


def _number(store, prefix):
    if not re.fullmatch(r"[0-9a-f]{8,32}", prefix):
        raise ValueError("use at least the first eight characters of a notice id")
    rows = store.conn.execute(
        "SELECT id FROM attention_notices WHERE id LIKE ?", (prefix + "%",)
    ).fetchall()
    if len(rows) != 1:
        raise ValueError("notice id is missing or ambiguous; use the full id from the digest")
    return rows[0][0]


def _run(args):
    from vesper.core.attention import REASONS, for_writer
    from vesper.core.attention_sources import scan, watch_dataset

    command = args.attention_command or "status"
    now = time.time()
    try:
        with open_writer() as writer:
            hub = for_writer(writer, entry_point="cli")
            origin = hub.record("owner_command", {"command": command})
            if not origin:
                raise ValueError("the command could not be durably traced; nothing changed")
            with hub.open_store() as store:
                if command == "status":
                    print(json.dumps(store.policy(), indent=2))
                    print("New sources stay off until: vesper triggers enable attention.SOURCE")
                elif command == "digest":
                    for row in store.listing():
                        title, reason, action = REASONS[row["kind"]]
                        age = max(0, int((now - row["observed"]) / 60))
                        print(
                            f"{row['id']} {row['state']} {title}. Why: {reason}. "
                            f"Evidence {age} min old; next: {action}"
                        )
                elif command == "learn":
                    _learn(store, args.action, now)
                elif command == "show":
                    row = store.get(_number(store, args.number))
                    print(json.dumps(row, indent=2))
                elif command == "quiet":
                    store.configure(
                        quiet_start="" if args.start == "off" else args.start,
                        quiet_end="" if args.start == "off" else args.end,
                        zone=args.zone,
                    )
                elif command == "focus":
                    if not 0 <= args.minutes <= 1440:
                        raise ValueError("focus must be between 0 and 1440 minutes")
                    store.configure(focus_until=now + args.minutes * 60 if args.minutes else 0)
                elif command in {"pause", "resume"}:
                    store.configure(paused=command == "pause")
                elif command == "channels":
                    store.configure(channels=list(dict.fromkeys(args.channels)))
                elif command == "private":
                    chosen = [] if "none" in args.channels else list(dict.fromkeys(args.channels))
                    store.configure(private=chosen)
                elif command == "mode":
                    store.configure(mode=args.mode, digest_minutes=args.minutes)
                elif command == "limits":
                    store.configure(max_hour=args.hour, max_day=args.day)
                elif command == "urgent":
                    selected = set(store.policy()["urgent"])
                    if args.switch == "on":
                        selected.add(args.kind)
                    else:
                        selected.discard(args.kind)
                    store.configure(urgent=sorted(selected))
                elif command == "snooze":
                    store.snooze(
                        _number(store, args.number), until=now + args.minutes * 60, now=now
                    )
                elif command == "feedback":
                    store.feedback(_number(store, args.number), args.value.replace("-", "_"), now)
                elif command == "watch-dataset":
                    print(
                        "Dataset watch",
                        watch_dataset(store, args.path, args.experiment, source_trace_id=origin),
                    )
                elif command == "unwatch":
                    store.conn.execute("DELETE FROM attention_watches WHERE id=?", (args.number,))
                elif command == "watches":
                    print(json.dumps(store.watches(), indent=2))
            if command == "check":
                print(json.dumps(scan(args.source, hub)))
            if command == "deliver":
                print(json.dumps({"accepted_by_channel": len(hub.flush())}))
            if not hub.record("owner_receipt", {"command": command}):
                raise ValueError("state may have changed; the final receipt is missing")
            if command not in {"status", "digest", "show", "watches", "check", "deliver"}:
                print("Attention preference recorded. No trigger was enabled or promoted.")
        return 0
    except Exception as error:  # noqa: BLE001 - source paths/service prose never appear in errors
        print(
            "vesper attention: "
            + (str(error) if isinstance(error, ValueError) else type(error).__name__),
            file=sys.stderr,
        )
        return 1
