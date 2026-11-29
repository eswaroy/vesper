"""``vesper triage`` — the labelling pool, the heads, and what they say (Phase 3).

    vesper triage pool                 build the pool: NORMAL imported questions, split by hash
    vesper triage label                at your terminal: label the pool, five keys a question
                                       (top-tier C2; builds the pool once; never the held-out)
    vesper triage batch train 1        write one batch's questions for labelling (private)
    vesper triage train                fit and calibrate the heads on the labels; report
    vesper triage train --install      ... and make them the bundle every request uses
    vesper triage status               what exists, in totals

The order is fixed by the owner's decisions (Phase 2 handover, section 12; 2026-09-26): the
pool and its hash split exist **before** any text is read; labelling happens in batches of 200
and stops when the dev learning curve flattens; labels live only in ``data/triage/``; history
is **never** labelled through Gemini or Groq. Everything printed is a total. ``batch`` is the
one command that writes question text, into a private file under ``data/triage/`` for the
labelling session; it prints only where the file is.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from vesper.cli.console import tolerant_stdout


def triage_dir() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "triage"


def bundle_path() -> Path:
    return triage_dir() / "heads.json"


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "triage", help="the triage heads: labelling pool, training, status (counts only)"
    )
    commands = parser.add_subparsers(dest="triage_command", metavar="<command>", required=True)
    pool = commands.add_parser("pool", help="build the labelling pool (NORMAL only, hash split)")
    pool.set_defaults(handler=cmd_pool)
    label = commands.add_parser(
        "label", help="label the pool's questions at your terminal, five keys a question"
    )
    label.set_defaults(handler=cmd_label)
    batch = commands.add_parser("batch", help="write one batch's questions for labelling")
    batch.add_argument("split", choices=["train", "dev", "calibration"])
    batch.add_argument("number", type=int)
    batch.set_defaults(handler=cmd_batch)
    train = commands.add_parser("train", help="fit, calibrate and score the heads")
    train.add_argument("--install", action="store_true", help="use the new heads on requests")
    train.set_defaults(handler=cmd_train)
    status = commands.add_parser("status", help="pool, labels and bundle, in totals")
    status.set_defaults(handler=cmd_status)


def _open_store() -> Any:
    from vesper.cli.store import store_key
    from vesper.memory.traces import TraceStore, default_db_path

    return TraceStore(key=store_key(default_db_path()))


def _gate() -> Any:
    from vesper.cli import secrets as secrets_cli
    from vesper.safety.redaction import Redactor
    from vesper.safety.secrets import VaultError
    from vesper.safety.sensitivity import EgressGate

    try:
        return EgressGate(secrets_cli.vault_factory().redactor())
    except VaultError:
        return EgressGate(Redactor())


def cmd_pool(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.triage.pool import build_pool, imported_questions

    with _open_store() as store:
        pool = build_pool(imported_questions(store), _gate())
    pool.write(triage_dir() / "pool.json")
    print(json.dumps(pool.totals(), indent=2))
    return 0


def _pool() -> dict[str, Any]:
    path = triage_dir() / "pool.json"
    if not path.is_file():
        print("There is no pool yet: run `vesper triage pool` first.", file=sys.stderr)
        raise SystemExit(2)
    return json.loads(path.read_text(encoding="utf-8"))


def _items() -> list[dict[str, Any]]:
    """The pool's items, tombstones left out (`vesper forget` leaves one in an item's place)."""
    return [i for i in _pool()["items"] if isinstance(i, dict) and "trace_id" in i]


def _at_a_terminal() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


LABEL_INTRO = """\
Triage labels: for each of your imported questions, say what kind of request it is, five keys
in a row, one per line of the list below (? shows it again). Every answer is saved at once;
q stops, and `vesper triage label` carries on later. `vesper triage train` reads what there is
at any point, and its dev learning curve says when more labels stop helping.
"""


def cmd_label(args: argparse.Namespace) -> int:
    tolerant_stdout()
    if not _at_a_terminal():
        print(
            "Triage labels are yours, at a terminal: the session shows your own questions. "
            "Nothing was shown.",
            file=sys.stderr,
        )
        return 2
    import time

    from vesper.triage import session
    from vesper.triage.pool import build_pool, imported_questions

    pool_path = triage_dir() / "pool.json"
    with _open_store() as store:
        if not pool_path.is_file():
            pool = build_pool(imported_questions(store), _gate())
            pool.write(pool_path)
            print(f"Built the pool: {pool.totals()['in_pool']} questions.")
        rows, skipped = session.latest(_label_rows())
        todo = session.queue(_items(), labelled={r["text_hash"] for r in rows}, skipped=skipped)
        conn = store._conn()  # noqa: SLF001 - a read of the store's own rows

        def text_of(trace: str) -> str | None:
            row = conn.execute("SELECT raw_text FROM traces WHERE id = ?", (trace,)).fetchone()
            return row[0] if row and row[0] else None

        log = triage_dir() / "labels-session.jsonl"
        today = time.strftime("%Y-%m-%d")

        def write(row: dict[str, Any]) -> None:
            with log.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(row, sort_keys=True) + "\n")

        print(LABEL_INTRO)
        print(session.HELP)
        try:
            counts = session.label_session(
                todo, text_of=text_of, ask=input, say=print, write_label=write,
                write_skip=lambda h: write({"text_hash": h, "skip": True, "labelled": today}),
                today=today,
            )  # fmt: skip
        except (EOFError, KeyboardInterrupt):
            print("\nStopped; every answer so far is saved.")
            return 0
    print(f"\nLabelled {counts['labelled']} this time, skipped {counts['skipped']}; "
          f"{counts['left']} left in this session's order.")  # fmt: skip
    return 0


def cmd_batch(args: argparse.Namespace) -> int:
    tolerant_stdout()
    items = [i for i in _items() if i["split"] == args.split and i["batch"] == args.number]
    if not items:
        print(f"No batch {args.number} in the {args.split} split.", file=sys.stderr)
        return 2
    wanted = {item["trace_id"] for item in items}
    out = triage_dir() / f"batch-{args.split}-{args.number}.jsonl"
    marks = ",".join("?" * len(wanted))
    query = f"SELECT id, text_hash, raw_text FROM traces WHERE id IN ({marks})"  # noqa: S608
    with _open_store() as store:
        rows = {
            row["id"]: row
            for row in store._conn().execute(query, sorted(wanted))  # noqa: SLF001
        }
    with out.open("w", encoding="utf-8") as handle:
        for item in items:
            row = rows.get(item["trace_id"])
            if row is not None:  # forgotten or purged since the pool was built: skipped
                record = {"text_hash": row["text_hash"], "text": row["raw_text"], "labels": {}}
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(f"{len(items)} question(s) written to {out} (private; never commit it)")
    return 0


def _label_rows() -> list[dict[str, Any]]:
    """Every label and skip written, in the order written (files by name, then by line)."""
    from vesper.triage.labels import validate_label

    rows: list[dict[str, Any]] = []
    if not triage_dir().is_dir():
        return rows
    for path in sorted(triage_dir().glob("labels*.jsonl")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("skip") is True:  # the session's skip: no labels, a hash only
                problems = [] if isinstance(row.get("text_hash"), str) else ["no text_hash"]
            else:
                problems = validate_label(row)
            if problems:
                raise SystemExit(f"{path.name} line {number}: {'; '.join(problems)}")
            rows.append(row)
    return rows


def _labels() -> list[dict[str, Any]]:
    """The latest label of each question; a question last skipped has none."""
    from vesper.triage.session import latest

    return latest(_label_rows())[0]


def cmd_train(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.triage.heads import Example, learning_curve, train

    labels = _labels()
    items = {item["text_hash"]: item for item in _items()}
    examples: list[Example] = []
    heldout = 0
    with _open_store() as store:
        conn = store._conn()  # noqa: SLF001
        for row in labels:
            item = items.get(row["text_hash"])
            if item is None:
                continue  # not in the pool (not NORMAL, or a repeat): never trained on
            if item["split"] == "heldout":
                heldout += 1
                continue
            found = conn.execute(
                "SELECT vec_to_json(embedding) FROM trace_vec WHERE trace_id = ?",
                (item["trace_id"],),
            ).fetchone()
            if found is not None:
                examples.append(
                    Example(row["text_hash"], item["split"], json.loads(found[0]), row["labels"])
                )
    if not examples:
        print("No labelled examples from the pool yet.")
        return 2
    bundle, reports = train(examples, commit=_commit())
    curve = learning_curve(examples, {k: v["batch"] for k, v in items.items()})
    print(f"{len(examples)} labelled example(s) used; {heldout} held-out label(s) set aside")
    print(f"{'head':16} {'train':>6} {'dev':>5} {'acc':>6} {'macroF1':>8} {'ECE raw':>8} "
          f"{'ECE':>6} {'rarest':>7}")  # fmt: skip
    for r in reports:
        flag = "" if r.enough else "  (under 50: label more of it)"
        print(f"{r.name:16} {r.train:>6} {r.dev:>5} {r.accuracy:>6.3f} {r.macro_f1:>8.3f} "
              f"{r.ece_raw:>8.3f} {r.ece:>6.3f} {r.rarest_class_count:>7}{flag}")  # fmt: skip
    print("learning curve (dev macro-F1 by training batches):")
    for point in curve:
        print("  " + json.dumps(point))
    if args.install:
        bundle.save(bundle_path())
        print(f"installed: {bundle_path()} (every request now records the heads' verdicts)")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    tolerant_stdout()
    pool_path = triage_dir() / "pool.json"
    print("pool:   " + (json.dumps(json.loads(pool_path.read_text(encoding="utf-8"))["totals"])
                        if pool_path.is_file() else "not built"))  # fmt: skip
    labels = _labels() if triage_dir().is_dir() else []
    print(f"labels: {len(labels)}")
    if bundle_path().is_file():
        manifest = json.loads(bundle_path().read_text(encoding="utf-8"))["manifest"]
        print(f"heads:  installed, schema {manifest['schema']}, labels {manifest['labels_hash']}, "
              f"{manifest['examples']} examples")  # fmt: skip
    else:
        print("heads:  none installed (stage 3 records nothing learned yet)")
    return 0


def _commit() -> str:
    """The commit the heads were trained at, read from .git (no program is run)."""
    from vesper.core.paths import home

    git = home() / ".git"
    try:
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref: "):
            return head[:12]
        ref = head[5:]
        loose = git / ref
        if loose.is_file():
            return loose.read_text(encoding="utf-8").strip()[:12]
        for line in (git / "packed-refs").read_text(encoding="utf-8").splitlines():
            if line.endswith(" " + ref):
                return line.split(" ", 1)[0][:12]
    except OSError:
        pass
    return ""
