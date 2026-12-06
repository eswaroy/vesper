"""G1 of the top-tier plan: encrypted snapshots off the machine, and a drill that restores them.

Everything vesper knows sits on one disk. ``vesper backup run`` copies it to a folder the owner
names (their Google Drive's synced folder, the owner's Q7 answer, 2026-11-27), and ``vesper
backup drill`` restores the newest copy into a scratch folder and checks it row for row.

- **Snapshots, never live databases**: each store is copied by SQLite's backup API (consistent,
  WAL-safe) into a temporary folder first (ciphertext, removed once copied); only that finished
  copy goes to the destination. A live file in a synced folder is corrupted mid-write; a
  snapshot is not.
- **Encrypted stores only.** A store is copied only when it is SQLCipher's (every store that
  holds the owner's words is encrypted with the trace key when the trace store is). A plaintext
  store is listed as not backed up, with why, and never copied: Drive gets nothing readable.
- **The key is never in a backup.** Restoring on another machine needs the owner's recovery
  file (``vesper store key export`` / ``import``); the drill says so.
- **The manifest** (``manifest.json``, written last) holds each store's relative path, size and
  SHA-256, and each table's row count and a digest of its rows: names and numbers, never a row.
- **The drill** copies the newest backup into a scratch folder, checks every file's hash against
  the manifest, opens each store with the key, runs ``PRAGMA cipher_integrity_check``, recomputes
  every table's rows and digest, and verifies the trace store's ledger (S1). Nothing is restored
  over the live stores: the drill proves a restore would work.
- **The destination is the owner's**: set only by ``vesper backup where DIR`` (typed), never inside
  vesper's own folder; a backup never deletes an older one (the owner prunes).
"""

import hashlib
import json
import shutil
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

FORMAT = 1
MANIFEST = "manifest.json"
# Under data/: what is never a store to back up. backups/ holds snapshots (copies of copies),
# eval/ slices rebuilt from git, runs/ and tasks/ a request's working files, reports/ private.
SKIPPED_FOLDERS = frozenset({"backups", "eval", "runs", "tasks", "reports"})


class BackupError(RuntimeError):
    """The backup or the drill stopped; the message says why (never a row of data)."""


@dataclass(slots=True)
class Report:
    folder: Path | None = None
    stores: list[str] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    bytes: int = 0

    @property
    def ok(self) -> bool:
        return not self.problems


def find_stores(data: Path) -> list[Path]:
    """Every SQLite store under ``data``, but for the folders that are not stores."""
    found = []
    for path in sorted(data.rglob("*.sqlite")):
        relative = path.relative_to(data)
        if relative.parts and relative.parts[0] in SKIPPED_FOLDERS:
            continue
        found.append(path)
    return found


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _snapshot(store: Path, target: Path, key: Any) -> None:
    """``store`` copied page for page into ``target``, encrypted with the same key."""
    from vesper.memory import sqlite as db

    target.parent.mkdir(parents=True, exist_ok=True)
    source = db.connect(store, key, read_only=True)
    destination = db._driver.connect(str(target))
    try:
        hex_key = key.reveal() if hasattr(key, "reveal") else str(key)
        destination.execute(f"PRAGMA key = \"x'{db._checked(hex_key)}'\"")
        source.backup(destination)
    finally:
        destination.close()
        source.close()


def table_digests(path: Path, key: Any) -> dict[str, dict[str, Any]]:
    """Each real table's row count and a digest of its rows (virtual tables are covered by their
    own shadow tables, which are real)."""
    from vesper.memory import sqlite as db

    conn = db.connect(path, key, read_only=True)
    try:
        names = [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
                "AND sql NOT LIKE 'CREATE VIRTUAL TABLE%' ORDER BY name"
            )
        ]
        found: dict[str, dict[str, Any]] = {}
        for name in names:
            digest, rows = hashlib.sha256(), 0
            quoted = '"' + name.replace('"', '""') + '"'
            try:
                cursor = conn.execute(f"SELECT * FROM {quoted} ORDER BY rowid")  # noqa: S608
            except db.OperationalError:  # WITHOUT ROWID: its primary key orders it
                cursor = conn.execute(f"SELECT * FROM {quoted}")  # noqa: S608
            for row in cursor:
                digest.update(repr(tuple(row)).encode("utf-8"))
                rows += 1
            found[name] = {"rows": rows, "sha256": digest.hexdigest()[:16]}
        return found
    finally:
        conn.close()


def _checked_destination(destination: Path, data: Path, home: Path) -> Path:
    destination = Path(destination)
    if not destination.is_absolute():
        raise BackupError("the destination must be an absolute folder")
    if not destination.is_dir():
        raise BackupError("the destination folder does not exist")
    resolved = destination.resolve()
    for inside in (data.resolve(), home.resolve()):
        if resolved == inside or inside in resolved.parents:
            raise BackupError("the destination may not be inside vesper's own folder")
    return resolved


def run(data: Path, destination: Path, key: Any, *, home: Path, now: datetime | None = None
        ) -> Report:  # fmt: skip
    """Snapshot every encrypted store into a temporary folder (ciphertext; removed once copied),
    write the manifest, and copy both to ``destination``."""
    import tempfile

    target_root = _checked_destination(destination, data, home)
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")
    with tempfile.TemporaryDirectory(prefix="vesper-backup-") as scratch:  # gone when copied
        return _run_into(data, Path(scratch), target_root, stamp, key)


def _run_into(data: Path, staging: Path, target_root: Path, stamp: str, key: Any) -> Report:
    from vesper.memory import sqlite as db

    report = Report()
    entries = []
    for store in find_stores(data):
        relative = store.relative_to(data).as_posix()
        if not db.is_encrypted(store):
            report.skipped.append({"path": relative, "why": "plaintext: never copied off the "
                                                            "machine"})  # fmt: skip
            continue
        copy = staging / relative
        try:
            _snapshot(store, copy, key)
            tables = table_digests(copy, key)
        except db.StoreLockedError:
            report.skipped.append({"path": relative, "why": "the key does not open it"})
            continue
        entries.append({"path": relative, "bytes": copy.stat().st_size,
                        "sha256": _sha256(copy), "tables": tables})  # fmt: skip
        report.stores.append(relative)
    manifest = {"format": FORMAT, "made": stamp, "stores": entries, "skipped": report.skipped,
                "key": "not included: restore it with `vesper store key import` from your "
                       "recovery file"}  # fmt: skip
    folder = target_root / f"vesper-{stamp}"
    if folder.exists():
        raise BackupError(f"{folder.name} already exists at the destination: never overwritten")
    for entry in entries:  # the stores first, the manifest last: a manifest means it is whole
        source, copied = staging / entry["path"], folder / entry["path"]
        copied.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, copied)
        if _sha256(copied) != entry["sha256"]:
            report.problems.append(f"{entry['path']}: the copy at the destination differs")
        report.bytes += entry["bytes"]
    (folder / MANIFEST).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                                   encoding="utf-8")  # fmt: skip
    report.folder = folder
    return report


def newest(destination: Path) -> Path | None:
    """The newest whole backup at ``destination`` (one with a manifest), or None."""
    found = sorted(p for p in Path(destination).glob("vesper-*") if (p / MANIFEST).is_file())
    return found[-1] if found else None


def drill(backup: Path, key: Any, scratch: Path) -> Report:
    """Restore ``backup`` into ``scratch`` and check it row for row against its manifest."""
    from vesper.memory import sqlite as db

    report = Report(folder=backup)
    try:
        manifest = json.loads((backup / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        report.problems.append("no readable manifest: not a whole backup")
        return report
    if manifest.get("format") != FORMAT:
        report.problems.append("a manifest this vesper does not read")
        return report
    for entry in manifest.get("stores", []):
        relative = entry["path"]
        restored = scratch / relative
        restored.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copyfile(backup / relative, restored)
        except OSError:
            report.problems.append(f"{relative}: missing from the backup")
            continue
        if _sha256(restored) != entry["sha256"]:
            report.problems.append(f"{relative}: its bytes differ from the manifest")
            continue
        try:
            conn = db.connect(restored, key, read_only=True)
            try:
                integrity = [row[0] for row in conn.execute("PRAGMA cipher_integrity_check")]
            finally:
                conn.close()
            if integrity:
                report.problems.append(f"{relative}: fails SQLCipher's integrity check")
                continue
            tables = table_digests(restored, key)
        except db.StoreLockedError:
            report.problems.append(f"{relative}: the key does not open it")
            continue
        if tables != entry["tables"]:
            differ = sorted(n for n in set(tables) | set(entry["tables"])
                            if tables.get(n) != entry["tables"].get(n))  # fmt: skip
            report.problems.append(f"{relative}: tables differ from the manifest: "
                                   f"{', '.join(differ[:5])}")  # fmt: skip
            continue
        from vesper.safety import ledger

        # S1's two chains: the trace store's, and the undo journal's (backed up once encrypted).
        chain = {"traces.sqlite": ledger.TRACES, "undo/journal.sqlite": ledger.JOURNAL}.get(
            Path(relative).as_posix())  # fmt: skip
        if chain is not None:
            conn = db.connect(restored, key, read_only=True)
            try:
                if ledger.present(conn):
                    found = ledger.verify(conn, chain)
                    report.problems += [f"{relative}: ledger: {p}" for p in found.problems[:3]]
            finally:
                conn.close()
        report.stores.append(relative)
        report.bytes += entry["bytes"]
    report.skipped = list(manifest.get("skipped", []))
    return report


def settings_path(data: Path) -> Path:
    return data / "backup" / "settings.json"


def destination(data: Path) -> Path | None:
    try:
        found = json.loads(settings_path(data).read_text(encoding="utf-8")).get("destination")
    except (OSError, ValueError):
        return None
    return Path(found) if found else None


def set_destination(data: Path, folder: Path, *, home: Path) -> Path:
    """The owner's typed choice of where backups go (``vesper backup where DIR``)."""
    checked = _checked_destination(folder, data, home)
    path = settings_path(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"destination": str(checked)}) + "\n", encoding="utf-8")
    return checked


def record(data: Path, kind: str, report: Report, at: str) -> None:
    """One content-free line per run or drill in ``data/backup/history.jsonl``."""
    path = data / "backup" / "history.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    line = {"format": FORMAT, "at": at, "kind": kind, "stores": len(report.stores),
            "skipped": len(report.skipped), "problems": len(report.problems),
            "bytes": report.bytes}  # fmt: skip
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(line, sort_keys=True) + "\n")


def history(data: Path) -> Sequence[Mapping[str, Any]]:
    path = data / "backup" / "history.jsonl"
    if not path.is_file():
        return []
    lines = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        try:
            lines.append(json.loads(raw))
        except ValueError:
            continue
    return lines
