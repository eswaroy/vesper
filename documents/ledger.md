# The tamper-evident record and receipts (signature capability S1)

Built 2026-11-16 on branch `sig-s1-ledger`. The plan is section S1 of
[signature-capabilities-plan.md](signature-capabilities-plan.md).

## What it gives the owner

- **`vesper ledger verify`** proves that no trace row and no undo-journal row (file changes,
  changes on other services, operation rows) was altered, removed or added outside vesper since
  it was written. What left the machine is part of the trace rows: the hosts in
  `sensitivity_detail`, and each model call's own row.
- **`vesper trace ID --receipt --export FILE`** writes a signed receipt. Anyone can check it
  with only the file: `python -m vesper.safety.receipts FILE --fingerprint "..."`.

## How it works

**Commitments.** Every time vesper writes a row of a ledgered table, the row as stored is
committed. A row is ledgered in `traces` in the trace store, and in `undo_journal`,
`remote_changes` and `operations` in the journal.

- The commitment is `SHA-256(salt || table || the row's canonical JSON)`, with a fresh 16-byte
  salt kept beside it.
- The canonical form leaves out NULL columns, so a column a later migration adds changes
  nothing for older rows.
- Each entry's `link` hashes the previous link with this entry's sequence number, kind, table,
  commitment and time, so removing, inserting or reordering an entry breaks every link after it.
- The ledger holds no content, and a commitment says nothing without its salt.

**Vesper's writes told from anyone else's.** Triggers on each ledgered table queue the ids
written in `ledger_dirty`. Vesper's own writers commit what their statement queued, in the same
transaction, under the database's write lock, and only the ids queued after their own mark:

- the trace writer and retention, through `ledger.recorded`;
- the journal, through `ledger.LedgeredConnection`, whose every write is vesper's.

A row written from outside (another program, a hand edit) is therefore never committed. A row
planted that way stays a finding however many writes follow; a test checks this.

**Forgetting.** When vesper deletes a row (`vesper forget`, `vesper purge`, the journal's own
forget, snapshots included), its entries become tombstones in the same transaction:

- the salt and the row id are destroyed, and the commitment stays, now saying nothing;
- a `forget` entry naming the tombstones' places is appended, so the chain stays whole.

A salt erased by anyone else is a tombstone that no `forget` entry names, and `verify` says so.

**Rows from before the ledger** are committed once as `seal` entries: at migration 11 for the
trace store, and when the journal first gets its ledger (`PRAGMA user_version` 0 to 1). An
emptied or dropped ledger is never sealed again; its rows are then findings, never blessed.

**The signed head.** `vesper ledger key new` makes an Ed25519 key, kept in the vault as
`ledger_signing_key` and never shown, and signs both heads at once. From then on every write
signs the chain's newest (sequence, link). Rewriting the chain, even with every commitment and
link recomputed, then needs the key. Once a key exists, an unsigned head is itself a finding.

**Receipts.** A receipt holds:

- exactly the lines `vesper trace ID --receipt` printed (with `--no-text`, without your words);
- the commitments of the request's trace rows and its journal rows;
- both chains' heads;
- the public key and its fingerprint;
- the Ed25519 signature over all of it.

It is written through the undo journal as a new file (`vesper undo` takes it back), never over
one. `vesper ledger check-receipt FILE` checks the signature, against this machine's own key
whenever one exists, so a receipt signed by any other key is refused. On the owner's machine it also
checks that the records still hold the entries the receipt names. That check is the one defence
against a rollback (below).

## The limits, stated

- **Same-user access.** A program running as the owner can read the vault too, and so can sign.
  The ledger detects tampering by anything without the key: a bug, a sync tool, a hand edit, a
  program that edits files but cannot read Credential Manager. It is not a defence against
  malware running as the owner.
- **Rollback.** Keeping an old signed head, then deleting everything after it and putting that
  head back, looks whole from inside the store. A test shows this. It is caught only against a
  head held elsewhere: a receipt someone has (checked by `check-receipt` on this machine), or a
  head written down from `vesper ledger head`.
- **What is not ledgered:** vectors (`trace_vec`, derived from the text) and every other store
  (facts, reminders, corpus, and so on).
- **What a receipt proves:** that the key's holder made it and that it has not changed. That the
  key is the owner's is learnt only by comparing the fingerprint with one the owner gave another
  way.

## Evidence

All numbers are **measured**, 2026-11-16, on AC power, synthetic data in a scratch folder.

- **Detection, tested per table:** `tests/test_ledger.py`, 30 tests.
  - Detected: altered, deleted and added rows in `traces`, `undo_journal`, `operations` and
    `remote_changes`; reordered ledger entries; a removed entry; a salt erased outside forget; a
    chain rewritten without the key (caught by the signature); a rolled-back chain (caught
    against a receipt).
  - Forget and purge leave tombstones that verify, with neither the row id nor a salt left; the
    same holds for snapshots and for journal rows.
  - A receipt verifies in a fresh interpreter with no vesper home, store or vault, and fails
    once a single line is changed.
- **Mutation check:** nine mechanisms were broken one at a time (the writer's recording, forget's
  tombstones, the forget entry, the writer's own mark, the journal's connection, the signature
  check, the row comparison, the link check, the receipt check), and each made tests fail.
- **Encryption:** the encrypted copy now carries the ledger, checks it row for row, and verifies.
- **Costs (all off the request path; the trace writer is asynchronous):**
  - trace rows: +0.16 ms per single-row write unsigned, +0.46 ms signed; under 0.1 ms per row
    in batches of 50;
  - journal `create_file`: +0.5 ms p50 unsigned (2.7 to 3.2 ms). The signed run was within this
    disk's noise and is not reported as a number;
  - a 20,000-row store from before the ledger seals once in 2.7 s and verifies in 1.3 s.

**Not done on the owner's machine:** the first open of the real store seals it (once, a few
seconds), and `vesper ledger key new` is the owner's command. Neither was run by this session.

## On the page

The **Proofs** view (`vesper ui`, menu > Insight, or `:proof`) runs the same check as
`vesper ledger verify` when it is opened and shows the key's fingerprint. The receipt drawer
offers the command that exports a signed copy. Making the key and exporting stay typed commands.
