# Undo journal and `vesper undo` — Phase 2, step 2

*2026-09-18. Code: `src/vesper/safety/undo.py` (journal), `src/vesper/core/orchestrator.py::run_undo`
(the traced command), `src/vesper/cli/undo.py`. Rules for handlers: `.claude/skills/action-safety` §3.*

Invariant 6 says every mutation is reversible or confirmed. This step builds the
reversible half, and it lands **before the first ACTION handler**, as the plan requires.
The executor still refuses ACTION capabilities; step 3 adds the confirmation gate, and
only then does step 4 add `fs.*`.

## What exists

**The journal** — `data/undo/journal.sqlite` plus `data/undo/backups/<row id>/`. One row
per changed path: operation, target, source (for moves), backup (for trash and
overwrite), the SHA-256 of what vesper wrote (for creates and overwrites), and a status:
`pending → done` (or `failed`), later `reversed` or `expired`. The database syncs fully
before every change. Since 2026-12-06 it is encrypted with the trace store's key once the owner
runs `vesper store encrypt`, and every reader opens it through `undo.open_read_only`
([journal-encryption.md](journal-encryption.md)).

**The primitives** — the only way anything touches a person's files:

| Primitive | Refuses | Undo | Undo refuses when |
|---|---|---|---|
| `create_file` | an existing name; a missing parent folder | Recycle Bin | the file changed since |
| `make_dir` | an existing folder; a missing parent | remove it | it is no longer empty |
| `move` | an existing destination; a missing parent | move back | the old path is taken, or the file is gone |
| `trash` | a missing path | restore the backup | the path is taken again |
| `overwrite` | a missing file | restore the backup (vesper's version to the Recycle Bin) | the file changed since |

Each commits its row, takes a backup when content is destroyed, acts, then marks the
row done. A crash in between leaves a `pending` row, which is never undone.

**`vesper undo`** — reverses the last operation, newest change first; `--last N`,
`--trace ID` (prefix accepted), `--list`, `--dry-run`, `--prune`, `--yes`. It prints
every change it will make and asks. Undo is itself a change to the person's files, so it
is **confirmed** rather than journalled: with no terminal to ask in (a pipe, a script)
it declines unless `--yes`. A partial undo lists what it left and why, and exits 1.

**Traces** — every undo writes a trace row (`executed = vesper.undo`, the operations,
counts and outcome in `params_json`, an `error` when something was left), and marks each
undone request's own row `undone = 1`. The autonomy dial (step 3) and the side-effect
classifier's live measure both read that column.

**`--out` delivery** (finding from Phase 1) — moved into `run_request`, so it is traced (a
`workspace.deliver` child row with the files and their journal ids) and journalled:
`workspace.deliver` now *requires* the journal. A destination folder that does not exist
is a question asked **before the tool runs**, and is never created: the old
`mkdir(parents=True)` would have built a whole tree from a typo.

## Measured

| | |
|---|---|
| Journalled move (row, full sync, rename, row update) | p50 1.2 ms, p95 1.9 ms |
| 300 moves plus one folder | 0.39 s |
| Plan an undo of 301 changes | 29 ms |
| Undo 301 changes | 0.28 s (0.9 ms each), 301 of 301 reversed |

`vesper eval` is unchanged: this step alters no routing.

## Choices made under the standing rules

- **An operation is one request (one trace id), not one file.** Organising a folder is
  hundreds of moves, and "undo" means all of them. Rows stay per file, so undo can be
  partial and precise.
- **A separate database in `data/undo/`, not a table in the trace store.** Traces are
  append-only and redacted; the journal needs status updates and holds exact paths. Its
  lifecycle (30-day backups) is also its own.
- **A `status` column instead of the skill's `reversed` flag**, to tell `pending` (never
  confirmed done) and `failed` apart from real, undoable changes.
- **Undo never overwrites, and checks content before trashing.** A created or
  overwritten file is compared with the hash vesper recorded; if the person edited it, it
  is left alone. Moves are not hashed: moving a file back carries its content with it.
- **Deletion takes a backup copy as well as using the Recycle Bin.** Restoring from the
  Recycle Bin is not portable to script, and the bin can be emptied; the backup makes
  `trash` undoable by the journal alone. It costs disk for 30 days.
- **A move across volumes is copy, then Recycle Bin** — never an unlink of the source.
- **Pruning is explicit** (`vesper undo --prune`), not a side effect of opening the
  journal. Step 7 (data lifecycle) can schedule it.
- **Undo is confirmed, and declines without a terminal** unless `--yes`, consistent with
  the resolver's disambiguator.
- **`send2trash` was not installed**, although the lint rules already required it for
  every deletion. It is now a declared dependency, installed into `.venv` only.
- **Tests never touch the real Recycle Bin**: the trash function is injected. One opt-in
  test (`VESPER_TEST_RECYCLE_BIN=1`) uses the real one; it was run once and passed,
  leaving one small `vesper-undo-test.txt` in the owner's Recycle Bin.
