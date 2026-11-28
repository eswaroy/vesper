"""``vesper backup`` — encrypted snapshots off the machine, and the drill that restores them (G1).

    vesper backup                     where backups go, the last run and drill (counts only)
    vesper backup where DIR           where they go: your Drive's synced folder (typed by you)
    vesper backup run [--to DIR]      snapshot every encrypted store and copy it there
    vesper backup drill [--from DIR]  restore the newest backup into a scratch folder and check
                                      it row for row (nothing restored over your stores)

Only encrypted stores are copied; a plaintext one is named, never copied. The key is never in a
backup: restoring on another machine needs your recovery file (`vesper store key import`). A
backup never deletes an older one: pruning the destination is yours. Counts only are printed.
"""

import argparse
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from vesper.cli.console import tolerant_stdout


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "backup",
        help="encrypted snapshots off the machine, and a drill that restores them",
        description="Copy every encrypted store to a folder you name (your Drive's synced "
        "folder), and restore the newest copy into a scratch folder to prove it works.",
    )
    parser.set_defaults(handler=_status)
    sub = parser.add_subparsers(dest="backup_command")
    where = sub.add_parser("where", help="where backups go (an absolute folder, outside vesper)")
    where.add_argument("folder", type=Path)
    where.set_defaults(handler=_where)
    run = sub.add_parser("run", help="snapshot every encrypted store and copy it there")
    run.add_argument("--to", type=Path, help="this folder instead of the one set by `where`")
    run.set_defaults(handler=_run)
    drill = sub.add_parser("drill", help="restore the newest backup into a scratch folder")
    drill.add_argument("--from", dest="source", type=Path,
                       help="a backup folder, or a destination holding them")  # fmt: skip
    drill.set_defaults(handler=_drill)


def _places() -> tuple[Path, Path]:
    from vesper.core import paths

    return paths.data_dir(), paths.home()


def _key(data: Path) -> Any:
    from vesper.cli.store import store_key

    return store_key(data / "traces.sqlite")


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _status(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.memory import backup

    data, _ = _places()
    where = backup.destination(data)
    print(f"destination  {where if where else 'not set: `vesper backup where DIR` (yours)'}")
    for kind in ("run", "drill"):
        done = [line for line in backup.history(data) if line.get("kind") == kind]
        if not done:
            print(f"last {kind:6} never")
            continue
        last = done[-1]
        print(f"last {kind:6} {last['at']}: {last['stores']} stores, {last['skipped']} not "
              f"copied, {last['problems']} problems")  # fmt: skip
    return 0


def _where(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.memory import backup

    data, home = _places()
    try:
        chosen = backup.set_destination(data, args.folder, home=home)
    except backup.BackupError as error:
        print(str(error), file=sys.stderr)
        return 2
    print(f"Backups will go to {chosen}. Run `vesper backup run`, then `vesper backup drill`.")
    return 0


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.memory import backup

    data, home = _places()
    target = args.to or backup.destination(data)
    if target is None:
        print("No destination: `vesper backup where DIR` (your Drive's synced folder), or --to.",
              file=sys.stderr)  # fmt: skip
        return 2
    try:
        report = backup.run(data, target, _key(data), home=home)
    except backup.BackupError as error:
        print(str(error), file=sys.stderr)
        return 2
    backup.record(data, "run", report, _now())
    print(f"Copied {len(report.stores)} encrypted stores ({report.bytes // 1024} KB) to "
          f"{report.folder}.")  # fmt: skip
    for skipped in report.skipped:
        print(f"  not copied: {skipped['path']} ({skipped['why']})")
    for problem in report.problems:
        print(f"  PROBLEM: {problem}")
    print("The key is not in it: keep your recovery file (`vesper store key export`) apart.")
    return 0 if report.ok else 1


def _drill(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.memory import backup

    data, _ = _places()
    source = args.source or backup.destination(data)
    if source is None:
        print("Nothing to drill: no destination set, and no --from.", file=sys.stderr)
        return 2
    folder = source if (Path(source) / backup.MANIFEST).is_file() else backup.newest(source)
    if folder is None:
        print(f"No whole backup in {source}.", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory(prefix="vesper-drill-") as scratch:
        report = backup.drill(folder, _key(data), Path(scratch))
    backup.record(data, "drill", report, _now())
    print(f"Restored {folder.name} into a scratch folder: {len(report.stores)} stores checked "
          f"row for row.")  # fmt: skip
    for problem in report.problems:
        print(f"  PROBLEM: {problem}")
    print("Passed." if report.ok else "FAILED: the backup would not restore as it was made.")
    return 0 if report.ok else 1
