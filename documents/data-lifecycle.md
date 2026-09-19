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

## The recovery story (confirmed by the owner, 2026-09-19)

**If the key is lost, the history is gone.** It is lost if Credential Manager loses it:
Windows reinstalled or reset, a new machine, the Windows profile rebuilt, or the entry
deleted by another tool. No printed recovery code: the rule that no command prints a
secret stands.

1. `vesper store key new` creates the key in Credential Manager.
2. `vesper store key export --to E:\vesper-key.recovery` writes the **recovery file**,
   sealed under a **passphrase you type twice** (at a terminal, never as an argument, at
   least 12 characters, never stored).
3. `vesper store key verify --from E:\vesper-key.recovery` asks for the passphrase,
   decrypts the file, and confirms the key inside is the one in Credential Manager —
   comparing, never printing.
4. **`vesper store encrypt` refuses until a *verified* export of the current key exists**
   (an untested backup is not a backup). The record (`data/store-key.json`) holds key
   fingerprints and dates only: a 12-character hash that tells keys apart and reveals
   nothing.
5. Restore on any machine: `vesper store key import --from <file>`, the same passphrase;
   it refuses to replace a different key without `--replace`.

**The recovery file's cryptography.** A small JSON document:

| Part | Choice |
|---|---|
| Key derivation | **scrypt** (memory-hard), **N = 2^17, r = 8, p = 1**: 128 MiB of memory and ~0.5 s per guess on this machine |
| Salt | 16 random bytes per export (two exports of one key share nothing) |
| Cipher | **AES-256-GCM** (authenticated), a 12-byte random nonce |
| Bound in | the whole header — format, version, scrypt parameters, salt, nonce — is authenticated data: lowering the cost or changing the salt makes decryption fail |
| Libraries | `hashlib.scrypt` (Python's OpenSSL), `cryptography` 50.0.1 (Apache-2.0/BSD, prebuilt wheel) |

The first version used SQLCipher's passphrase key derivation (PBKDF2-HMAC-SHA512, 256,000
iterations): salted, but **not memory-hard**, so it was replaced before any real use. The
store itself keeps a raw random key; only the passphrase needs stretching.

**What you keep, and where:** the recovery file off this disk (a USB stick, or as an
attachment in your password manager), and the passphrase separately. **Both are needed;
either alone is useless.**

## Retention, purge, forget

| Class | Kept for |
|---|---|
| CRITICAL | 30 days |
| HIGH | 180 days |
| NORMAL | indefinitely |
| run folders (`data/runs/`) | 90 days |
| store snapshots (`data/backups/`) | 14 days |

- **`vesper purge`** deletes requests past their class (or `--before YYYY-MM-DD`, every
  class), with their attempts and vectors; prunes old run folders and snapshots. It first
  shows **counts by class and by source (imported / live), and no content**, then asks;
  `--dry-run` stops there. **Retention applies to imported history as-is** (owner,
  2026-09-19): a period counts from when the data came to exist, the original
  conversation, not from the import; counting from the import date would only delay the
  same deletion.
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

## What a purge does to recorded numbers

Every number recorded before a purge (the side-effect held-out results, the sensitivity
gate's 3/6, the private sample counts) **stays valid as history but cannot be reproduced
afterwards**: the rows it was measured on are gone. The samples keep their shape so this is
visible, never silent:

- `vesper eval --side-effect-samples` reports **"n purged since freeze"** for each private
  sample and scores the rest; it never crashes and never shrinks without saying so.
- Forget replaces an entry in a private *list* (`candidates.json`, `split.json`) with a
  tombstone of the same position, keeping only its split: label files refer to entries by
  position, and removing one would silently move every later label onto the wrong
  question. Keyed entries are removed outright.
- The private sensitivity scripts count purged items the same way.

## Removing the plaintext left behind: `vesper store cleanup-plaintext --from FILE`

It runs only when **(a)** the encrypted store opens with the key in Credential Manager,
**(b)** the recovery file, proven again with your passphrase, restores that key, and
**(c)** at least **7 days** have passed since encryption, a window of real use. It then
sends every plaintext snapshot in `data/backups/` (the pre-encryption snapshot and the old
2-row one) to the Recycle Bin and says: empty the Recycle Bin yourself; and on an SSD,
deleted bytes are not guaranteed gone (the drive may keep old blocks until it reuses them),
so **full-disk encryption (BitLocker) is what covers remnants**.

## What running this on the real store would do (counts only, read-only)

- **Encryption:** 5,348 rows, their vectors and embedding records, copied and verified.
- **`vesper purge` would delete 161 imported history rows: 129 CRITICAL older than 30 days
  and 32 HIGH older than 180 days.** Imported rows carry their original chat timestamps, so
  their retention ran out long ago. Some are sources of the private side-effect samples;
  the private eval numbers would change. **Decided: retention applies to imported history
  as-is**; the samples report what was purged since their freeze.
- **Plaintext left behind after encryption:** the pre-encryption snapshot and the old
  2-row snapshot `traces-before-claude-import-2026-09-15.sqlite` (checked: no credential
  patterns) — removed by `vesper store cleanup-plaintext` after 7 days — and the plaintext
  original in the Recycle Bin until you empty it.
- The undo journal (`data/undo/journal.sqlite`: file paths and names) and its file backups
  stay plaintext: they copy your own files, no more sensitive than the originals on disk
  (owner, 2026-09-19).

## Choices made under the standing rules

- Whole-store encryption, a raw random key, and the export-before-encrypt rule (above).
- Deletions reach snapshots; the pre-operation snapshot guards the rest.
- Forget edits the private labelled sets by exact identifier, and reports (does not edit)
  committed slices and `data/reports/`.
- No automatic retention job: purge runs when you run it until the trigger layer exists
  (Phase 4).
