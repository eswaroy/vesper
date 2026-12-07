# Backups off the machine, and the drill that restores them

*Top-tier plan item G1, built 2026-11-28 on branch `tt-g1-backup`. The destination is the owner's
Q7 answer: their Google Drive, snapshots only.*

Everything vesper knows sits on one disk. `vesper backup` copies it elsewhere, and
`vesper backup drill` proves the copy would restore.

## The commands

| Command | What it does |
|---|---|
| `vesper backup` | where backups go, the last run and the last drill (counts only) |
| `vesper backup where DIR` | sets the destination: **typed by the owner** (an absolute folder, never inside vesper's own folder) |
| `vesper backup run [--to DIR]` | snapshots every encrypted store and copies it there |
| `vesper backup drill [--from DIR]` | restores the newest backup into a scratch folder and checks it row for row |

## The rules (`memory/backup.py`)

- **Snapshots, never live databases.** Each store is copied by SQLite's backup API (consistent,
  WAL-safe) into a temporary folder first (ciphertext, removed once copied). Only that
  finished copy goes to the destination: a live database in a synced folder is corrupted mid-write.
- **Encrypted stores only.** A store is copied only when it is SQLCipher's; every store that holds
  the owner's words is encrypted with the trace key once the trace store is. A plaintext store is
  named in the report and the manifest as not copied, and Drive receives nothing readable.
- **The key is never in a backup.** Restoring on another machine needs the owner's recovery file
  (`vesper store key export`, then `import` there), kept apart from the backup.
- **The manifest** (`manifest.json`) is written last, so a folder that has one is whole. It holds
  each store's relative path, size and SHA-256, and each table's row count and a digest of its
  rows: names and numbers, never a row.
- **The drill** works on a scratch copy only, and never restores over the live stores. It:
  - checks every file's hash against the manifest;
  - opens each store with the key and runs `PRAGMA cipher_integrity_check`;
  - recomputes every table's row count and digest;
  - verifies the trace store's ledger (S1).
- **Nothing is deleted.** A backup never overwrites one already there and never prunes an older
  one: pruning the destination is the owner's.
- **Recorded by count.** Each run and drill is one line in `data/backup/history.jsonl` (stores,
  not copied, problems, bytes).

## Left out, and why

- **Under `data/`, by folder:**
  - `backups/`: snapshots, copies of copies;
  - `eval/`: slices rebuilt from git;
  - `runs/` and `tasks/`: a request's working files;
  - `reports/`: private analysis, never copied anywhere.
- **Not SQLite stores, so not in a backup:**
  - the undo journal's file backups;
  - the settings JSON files;
  - the model files under `models/` and `tools/`, which are re-fetched and hash-checked.

## Measured (2026-11-28, AC, the owner's real stores to a scratch destination, since removed)

- **`vesper backup run`:** 16 encrypted stores, 187 MB, in 7 s.
- **Not copied, as plaintext:**
  - `capability_vectors.sqlite`, a cache that is rebuilt anyway;
  - `jobs/jobs.sqlite`, NORMAL-only by design;
  - `triggers/triggers.sqlite`;
  - `undo/journal.sqlite`.
- **The undo journal was plaintext.** Its paths were not encrypted, so a lost disk lost the undo
  history. Since 2026-12-06 `vesper store encrypt` encrypts it with the trace key
  ([journal-encryption.md](journal-encryption.md)). Once it is encrypted, it is backed up, and
  the drill verifies its ledger chain.
- **`vesper backup drill`:** all 16 restored into a scratch folder and checked row for row,
  including the trace ledger, in 5 s. **Passed.**
- **The tests prove the checks work:** 15 of them, and 4 mutations of the module (copying a
  plaintext store, skipping the hash, the tables or the ledger), each turning a test red.

## Owner's steps

1. `vesper store key export --to FILE`: the recovery file, kept apart from Drive.
2. `vesper backup where "<your Drive's synced folder>\vesper-backups"`.
3. `vesper backup run`, then `vesper backup drill`.
