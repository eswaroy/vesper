# The undo journal, encrypted (top-tier, 2026-12-06)

**Why.** G1's backups found the undo journal the one store left in plaintext beside the encrypted
trace store ([backups.md](backups.md)). It holds the paths of the owner's files, every change
vesper made to them, and the state needed to take back a Google change (an event's title and
attendees before the change). Backups copy encrypted stores only, so the journal was never
backed up, and a lost disk lost the undo history.

## What changed

- **The key is the trace store's.** The journal is SQLCipher's when it is made with a key, and the
  key is `trace_store_key`, the one every store holding the owner's words uses. No new key, nothing
  new to export.
- **A new journal follows the trace store.** A default journal made while the trace store is
  encrypted is made encrypted (`undo.store_key`).
- **An existing journal changes only when asked.** Opening a plaintext journal never encrypts it.
  `vesper store encrypt` does it, asking first:
  - when the trace store is plaintext, it encrypts the trace store, then the journal;
  - when the trace store is already encrypted (the owner's case), it encrypts the journal alone.

  `vesper store status` says which the journal is.
- **How it is encrypted** (`memory/encryption.encrypt_journal`):
  1. SQLCipher's own export copies every table, index and trigger. The triggers are made after
     the rows, as VACUUM does, so the ledger's queue gains nothing.
  2. The copy is proven against the journal: every table's rows (the journal's own tables, W03's
     operations and the S1 ledger), the schema, and `user_version`.
  3. The journal is read again, to prove nothing wrote to it during the copy.
  4. The files are swapped. The original is proven unchanged once more, so a vesper that
     wrote in the moment before the swap never has its row binned, and the encrypted
     journal is proven in place.
  5. Only then does the plaintext original go to the Recycle Bin.

  Any failure leaves the plaintext journal as it was. The swap is the trace store's own code,
  now one function (`_swap_in`) for both. The trace store is not copied by SQLCipher's export,
  because sqlite-vec's shadow tables would become plain tables; the journal has none.
- **One way to read it.** Every reader opens the journal through `undo.open_read_only`: the
  trigger loop guard, the activity receipt, the trace explorer, `vesper ledger`, the night shift's
  ledger check and the page's Proofs view.

  This matters most for the loop guard. A reader left on Python's `sqlite3` cannot open an
  encrypted journal, and it caught that error silently. It would then stop seeing vesper's own
  writes, so a folder trigger could fire on a file vesper had just made. A test fails if any code
  opens the journal with `sqlite3`.
- **The ledger's connection** (`ledger.LedgeredConnection`) now runs on SQLCipher's driver. The
  ledger's own writes skip its wrapper through one helper (`_raw`), which works with either driver.
- **Backups.** Once encrypted, the journal is copied by `vesper backup run`, and `vesper backup
  drill` verifies its ledger chain as it does the trace store's.

## Measured

AC power, with the full test suite running at the same time, so these are upper bounds. Scratch
journals of 300 rows; 60 runs each.

| | p50 | p95 |
|---|---|---|
| Opening the journal to write, before (`sqlite3`) | 1.62 ms | 2.35 ms |
| Opening it to write, now, plaintext | 2.19 ms | 2.59 ms |
| Opening it to write, now, encrypted | 2.44 ms | 3.30 ms |
| One read, before (`sqlite3`) | 0.81 ms | 1.36 ms |
| One read through `open_read_only`, plaintext | 1.39 ms | 1.68 ms |
| One read through `open_read_only`, encrypted | 1.72 ms | 2.71 ms |

**Tests.** 24 new: 23 in `tests/test_journal_encryption.py` and one in `tests/test_backup.py`. They
cover:

- the journal encrypted on disk, reopened, undone, and refusing a wrong key;
- the default journal following the trace store;
- every reader on an encrypted journal;
- the migration: rows, schema and ledger kept, nothing queued, undo afterwards;
- refusals: a differing copy, a write during the copy, a write just before the swap, a blocked
  swap, encrypting twice;
- the command, and the drill.

## Limits

- **The journal's `backups/` folder stays as files.** It holds copies of files vesper replaced or
  deleted, as plain as the owner's own files.
- **The Recycle Bin holds the plaintext original** after the migration. Empty it once you trust
  the encrypted journal.
- **Close every other vesper first** (`vesper ui`, `vesper core`, the tray, `vesper voice`). A
  journal another program holds open cannot be swapped. The command then stops and nothing
  changes.
- **Not run on the owner's machine.** Encrypting the real journal is the owner's step:

  ```text
  vesper store encrypt
  vesper store status
  vesper ledger verify
  ```

  After it, `vesper store status` says `journal    encrypted`, and `vesper ledger verify` checks
  both chains.
