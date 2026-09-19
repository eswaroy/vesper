# Guided session: encrypting and purging the real trace store

*For the owner to run at the terminal. Nothing here has been run on the real store by
anyone else. Every command below was tested end to end on temporary stores (1,384 tests).
Background: `documents/data-lifecycle.md`.*

**Time:** about 10 minutes, plus one command a week later.

## Before you start

- **Terminal:** PowerShell (the VS Code terminal is fine; Git Bash is not: passphrases
  are read with `getpass`, which needs a real console). From the repository root:
  ```
  cd <the repository folder>
  $vesper = ".\.venv\Scripts\vesper.exe"
  ```
- **Nothing else holds the store open:** no other `vesper` command running, no database
  viewer on `data\traces.sqlite`. (If something does, `encrypt` stops, undoes its swap and
  says so; nothing is lost, but you run it again.)
- **The recovery file's home:** plug in the USB stick (these steps assume `E:\`; use your
  drive letter). Do not put the recovery file anywhere in this repository or on `C:`.
- **The passphrase:** decide it now and save it in your password manager *before* step 4.
  At least 12 characters. It is typed at the prompt, never on the command line.

## The session

| # | Command | What you should see | If not |
|---|---|---|---|
| 1 | `& $vesper store status` | `encrypted  no`, `key  none` | Stop and tell me what it shows. |
| 2 | `& $vesper store snapshot` | `Snapshot written: ...\data\backups\traces-<time>-manual.sqlite` | Stop: nothing has changed yet. |
| 3 | `& $vesper store key new` | `Store key created in Credential Manager (<fingerprint>).` | If a key already exists it says so and changes nothing; carry on. |
| 4 | `& $vesper store key export --to E:\vesper-trace-store.recovery` | Two passphrase prompts, then `Key <fingerprint> written to E:\...` | Mismatched passphrases write nothing: run it again. |
| 5 | `& $vesper store key verify --from E:\vesper-trace-store.recovery` | One passphrase prompt, then `Verified: ... restores key <fingerprint>` | A wrong passphrase says so: run it again. Do not continue until it says **Verified**. |
| 6 | `& $vesper store status` | `exported` and `verified` both show today's date | If `verified` says NEVER, go back to step 5. |
| 7 | `& $vesper store encrypt` | The plan (snapshot, copy, verify, swap, bin), then `Encrypt the trace store now? [y/N]`: answer `y`. Then three lines `traces / trace_embeddings / trace_vec  <n> rows, identical` and `Encrypted.` | Any stop message means the plaintext store is untouched. Tell me the message. |
| 8 | `& $vesper store status` | `encrypted  yes`, `encrypted  at <now>`; two or three snapshots marked PLAINTEXT (expected until step 13) | — |
| 9 | `& $vesper eval` | The usual numbers, exit without error | If it cannot open the store, tell me: do **not** delete anything. |
| 10 | `& $vesper purge --dry-run` | A table by class and source, counts only: about **129 CRITICAL imported** and **32 HIGH imported** (a few more as dates pass), live **0** | Different by a lot, or live rows listed: stop and tell me the table. |
| 11 | `& $vesper purge` | The same table, then `Purge now? [y/N]`: answer `y`. Then `Purged <n> request(s), <m> row(s)` and one line per snapshot it also cleaned | — |
| 12 | `& $vesper eval --side-effect-samples` | Each private sample line ends with `<n> purged since freeze` (some n > 0 is expected) | A crash here is my bug: tell me. |

**Leave the Recycle Bin alone for now.** It holds the plaintext original of the store,
and until the encrypted store has proven itself it is your last way back.

## A week later

| # | Command | What you should see |
|---|---|---|
| 13 | `& $vesper store cleanup-plaintext --from E:\vesper-trace-store.recovery` | One passphrase prompt; the plaintext snapshots listed; answer `y`; `Removed <n> plaintext snapshot(s)` and the note about the Recycle Bin and SSDs |
| 14 | Empty the Recycle Bin yourself | — |
| 15 | `& $vesper usage --since <the day after this session>` | Your daily use from then on; the stop rule is judged after three complete weeks |

Before day 7, step 13 refuses and says how many days remain; nothing is removed.

## What each step protects against

- **Steps 4–6** exist because a lost key means lost history. `encrypt` will not run until a
  recovery file has been proven to restore the key (step 5).
- **Step 7** never destroys anything before the encrypted copy is proven row for row, vectors
  included, twice (before and after the swap). The plaintext original goes to the Recycle
  Bin, not away.
- **Step 10** shows counts only. Retention counts from when a conversation happened, so most
  of what goes is imported history from long ago.
- **Step 11** snapshots first (encrypted now) and removes the purged rows from every snapshot,
  so nothing purged survives in a copy.
- **Step 13** waits for 7 days of real use and re-proves the recovery file before it removes
  the last plaintext copies. On an SSD deleted bytes are not guaranteed gone; BitLocker is
  what covers those remnants.

## If you ever lose Credential Manager (new machine, Windows reset)

```
& $vesper store key import --from E:\vesper-trace-store.recovery
& $vesper store status
```

Then the store opens as before. Without the recovery file *and* the passphrase, it cannot.
