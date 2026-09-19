# Data lifecycle: encryption at rest, retention, purge, forget — Phase 2 step 7

*2026-09-19. Code: `memory/sqlite.py` (driver), `memory/encryption.py` (migration,
snapshots, key recovery), `safety/retention.py` (retention, purge, forget),
`cli/store.py`, `cli/lifecycle.py`. **Built and tested on temporary databases only. The
real trace store is untouched and still plaintext**; nothing below has run on it.*

## Encryption at rest

**Driver.** `sqlcipher3` 0.6.2 (SQLCipher 4.12.0 community, SQLite 3.51.1, MIT), a
prebuilt `win_amd64` wheel — no source build. Verified before anything was built on it:
FTS5 compiled in, extension loading allowed, sqlite-vec v0.1.9 loads and answers a KNN
query, FTS5 matches, the file has no SQLite header, and a missing or wrong key is refused.
Unkeyed it is ordinary SQLite, so the plaintext store works unchanged today.

**The whole store is encrypted**, not only its CRITICAL and HIGH rows. One file means no
reader can forget a second store and no routing bug can put a personal row into
plaintext. NORMAL rows are over-protected, the safe direction. The cost is that a lost
key loses them too, which is why the recovery story below is mandatory.

**Key.** 256 random bits, used raw: 0.4 ms to open, against 142 ms per open for a
passphrase (SQLCipher's key stretching). It lives in Windows Credential Manager as
`trace_store_key`, is revealed only inside `memory/sqlite.connect`, and is in the vault's
redactor like every other secret. `vesper secrets rm trace_store_key` is refused while an
encrypted store exists, `--yes` included.

**Migration** (`vesper store encrypt`): snapshot the plaintext store into
`data/backups/`; build an encrypted copy with vesper's own schema and copy every row
explicitly (`sqlcipher_export` would copy sqlite-vec's hidden tables as plain tables);
verify row for row — counts and a digest of every row of `traces`, `trace_embeddings` and
`trace_vec` (the vectors' bytes) — plus SQLCipher's integrity check; swap; verify again in
place; only then send the plaintext original to the Recycle Bin. Tested: a copy that
loses one row is never swapped in and the plaintext stays byte-identical; a table vesper
does not know is refused; the key is stored before any encrypted file exists.

## The recovery story — please confirm before encryption is enabled

**If the key is lost, the history is gone.** It is lost if Credential Manager loses it:
Windows reinstalled or reset, a new machine, the Windows profile rebuilt, or the entry
deleted by another tool.

1. `vesper store key new` creates the key in Credential Manager.
2. `vesper store key export --to E:\vesper-key.recovery` writes it to a **recovery file**:
   a SQLCipher database opened only by a **passphrase you type twice** (at a terminal,
   never as an argument, at least 12 characters, never stored). The key is never printed.
3. **`vesper store encrypt` refuses to run until the current key has been exported**; it
   checks a fingerprint (`data/store-key.json`, a short hash that identifies the key and
   reveals nothing), never the key.
4. Restore on any machine: `vesper store key import --from E:\vesper-key.recovery`, then
   the same passphrase. It refuses to replace a different key without `--replace`.

**What you keep, and where:** the recovery file off this disk (a USB stick, or as an
attachment in your password manager), and the passphrase separately (in your password
manager, or on paper). **Both are needed; either alone is useless.** Test the pair once:
`vesper store key import --from <file>` on the same machine answers "already there" when
it matches.

**Not built, because it would break a binding rule:** printing the key as a recovery code
to write down (as BitLocker does). The secrets rules say no command prints a secret; say so
if you want that exception.

## Retention, purge, forget

| Class | Kept for |
|---|---|
| CRITICAL | 30 days |
| HIGH | 180 days |
| NORMAL | indefinitely |
| run folders (`data/runs/`) | 90 days |
| store snapshots (`data/backups/`) | 14 days |

- **`vesper purge`** deletes requests past their class (or `--before YYYY-MM-DD`, every
  class), with their attempts and vectors; prunes old run folders and snapshots; shows the
  counts and asks; `--dry-run` stops there.
- **`vesper forget --trace ID`** deletes one request everywhere: its rows (asked by an
  attempt's id, it forgets the whole request), vectors, run folders, undo journal entries
  and their file backups, its rows in every snapshot, and every mention of its id or text
  hash in the private labelled sets (`data/side_effects/`, `data/sensitivity/`; exact
  identifiers, never text matching). What it cannot reach it names: a paraphrase in a
  committed derived slice (by entry id), and `data/reports/`, which quotes example
  questions and is regenerated rather than edited.
- **Both snapshot the store first** (your requirement), and **both apply the deletion to
  that snapshot and every other one.** The snapshot protects every *other* row if a
  deletion goes wrong; a forgotten request surviving in a snapshot would not be forgotten.
- Deleted pages are overwritten (`secure_delete`) and the write-ahead log is truncated:
  a test checks that the deleted text is gone from the file's bytes.
- `--topic` (delete by meaning) is not built: it deletes on a similarity score and needs a
  review step designed with you.

## What running this on the real store would do (counts only, read-only)

- **Encryption:** 5,348 rows, their vectors and embedding records, copied and verified.
- **`vesper purge` would delete 161 imported history rows: 129 CRITICAL older than 30 days
  and 32 HIGH older than 180 days.** Imported rows carry their original chat timestamps, so
  their retention ran out long ago. Some are sources of the private side-effect samples;
  the private eval numbers would change. **Decide whether retention applies to imported
  history** (as-is, from the import date, or not at all) before it runs.
- **Plaintext left behind after encryption, which you would need to remove yourself:**
  the pre-encryption snapshot in `data/backups/`, the old 2-row snapshot
  `traces-before-claude-import-2026-09-15.sqlite` (checked: no credential patterns), and
  the plaintext original in the Recycle Bin until you empty it.
- The undo journal (`data/undo/journal.sqlite`: file paths and names) and its file backups
  stay plaintext: they copy your own files, which are plaintext on disk anyway. Recorded as
  a known limit.

## Choices made under the standing rules

- Whole-store encryption, a raw random key, and the export-before-encrypt rule (above).
- Deletions reach snapshots; the pre-operation snapshot guards the rest.
- Forget edits the private labelled sets by exact identifier, and reports (does not edit)
  committed slices and `data/reports/`.
- No automatic retention job: purge runs when you run it until the trigger layer exists
  (Phase 4).
