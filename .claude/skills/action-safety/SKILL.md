---
name: action-safety
description: Rules for the ACTION class in vesper — anything that mutates the filesystem, application state, or OS state. Covers the four-tier automation ladder (tier 4 banned), the undo journal written before every mutation, side-effect classification, the confirmation gate and autonomy dial, shell.run allowlisting, and Windows COM/xlwings handling. Load before writing or reviewing any handler under capabilities/actions/**, anything that moves/renames/deletes/overwrites files, opens or drives an application, runs a shell command, or schedules an OS task.
---

# ACTION safety

The ACTION class is **the most dangerous and least reliable part of vesper**. ACTIONs never run in the sandbox — they need real system access — so they get the strictest review in the project.

Load `vesper-guardrails` first. Spec fields are in `capability-authoring`.

---

## 1. The automation ladder — always prefer the lowest tier

| Tier | Method | Reliability | Use when |
|---|---|---|---|
| **1 — File level** | `openpyxl`, `python-docx`, `pandas`. The app never opens | Very high | **Default. Covers ~80% of "do this in Excel"** |
| **2 — Application API** | COM via `pywin32` / `xlwings`. App runs, fully scripted | High | Live recalculation, macros, charts, or the app must stay open |
| **3 — Accessibility tree** | `pywinauto` UIA backend, real UI elements | Medium | No API exists and the task is genuinely interactive |
| **4 — Vision / coordinates** | Screenshot, click (x, y) | Low | **BANNED. Never implement, never propose** |

### Worked example — "Open Excel and calculate month-over-month growth for column B"

| Tier | Implementation | Result |
|---|---|---|
| **1 correct** | `openpyxl` writes formulas to column C, saves, `os.startfile()` opens it | 300ms, verifiable, no app dependency |
| 2 | `xlwings` attaches to running Excel, writes via COM, forces recalc | 2-4s. Only if live values are needed |
| 3 | `pywinauto` locates the grid and types | 15s, breaks on the next Excel update |
| 4 | Screenshot the ribbon, click | No |

**Before writing a tier-2 handler, state in a comment why tier 1 cannot do it.** Before writing tier 3, say why tiers 1 and 2 cannot. If you cannot justify it, you are at the wrong tier.

**Built (2026-10-03, the owner's request; reasons in `capabilities/actions/desktop.py` and `documents/capability-expansion.md`):** tier 2 for exactly one operation, a new blank Office document (`office.new_document`); tier 3 for pressing a named control and typing where the cursor is (`ui.click`, `ui.type_text`), with `uiautomation` rather than `pywinauto`. Everything Windows-specific sits behind `desktop.Desktop`; tests inject `desktop.backend` and never touch a real window. These change nothing on disk and cannot be taken back: their planned changes use an operation in `safety/confirm.IN_APP_OPERATIONS`, so the gate lists them as `acts`, never as writes, and never promises `vesper undo`. A new in-app ACTION uses one of those operations, or adds its own there.

---

## 2. The model plans, it does not click

A model choosing *which* operation to run is correct. A model emitting free-form GUI instructions, raw VBA, or shell strings is not.

The model outputs a **typed call against a fixed operation vocabulary**:

```json
{
  "capability": "excel.apply_formula_column",
  "params": {
    "workbook": "$source_xlsx",
    "sheet": "Sheet1",
    "target_column": "C",
    "formula_template": "=(B{row}-B{row_prev})/B{row_prev}",
    "start_row": 3,
    "header": "MoM Growth",
    "number_format": "0.00%"
  }
}
```

Roughly 30 tested Excel operations, each an individually verified tool, with the model selecting and parameterising. That is reliable. A model writing arbitrary automation code at runtime is not.

---

## 3. The undo journal — write BEFORE you mutate

**Built in Phase 2 step 2: `vesper.safety.undo.UndoJournal`** (`documents/undo-journal.md`). It lives in **`data/undo/`** — its own `journal.sqlite` and `backups/` folder. **Never `data/backups/`**: that folder holds trace-store snapshots, and pruning undo backups must never be able to reach them.

**A handler never touches a person's files directly.** It calls the journal's primitives, each of which records and commits its row, takes a backup where content is destroyed, performs the change, then marks the row done. The ordering is enforced by the API, not by convention:

| Primitive | Does | Undo does |
|---|---|---|
| `create_file(trace_id, path, write)` | a NEW file, exclusive create, never overwrites | Recycle Bin, only if unchanged since (sha256) |
| `make_dir(trace_id, path)` | one folder; its parent must exist | removes it, only if empty |
| `move(trace_id, source, destination)` | move or rename; never onto something that exists | moves back, only if the old path is free |
| `trash(trace_id, path)` | backup copy, then `send2trash` | restores the backup, only if the path is free |
| `overwrite(trace_id, path, write)` | backup copy, then atomic replace | restores the backup, only if unchanged since |

```python
def fs_rename(source_path: str, new_name: str, *, journal, trace_id: str) -> dict:
    src = Path(source_path)
    entry = journal.move(trace_id, src, src.with_name(new_name))  # refuses if taken
    return {"path": str(entry.target_path), "undo_id": entry.id}
```

Rules:

- **Journal first, commit the journal row, then mutate.** If the process dies between them, the row stays `pending` — a spurious record, harmless, and never undone. The reverse ordering loses the ability to undo — not harmless.
- **Trash and overwrite take a real backup copy** to `data/undo/backups/<row id>/` before the change.
- Batch operations journal **one row per file**. Undo is per *operation* — one request, one `trace_id` — newest change first, and it succeeds partially and says what it left.
- **Undo never overwrites.** A file changed since vesper wrote it, or a path taken since vesper vacated it, is reported and left alone.
- **A missing folder is a question**, never created silently (`make_dir` needs its parent; `deliver` needs its destination).
- Backups are pruned after 30 days with `vesper undo --prune`; those rows expire.
- `vesper undo` reverses the last operation, `--last 5` five, `--trace <id>` one; `--list`, `--dry-run`. It shows the exact changes and confirms first; with no terminal it declines unless `--yes`. Every undo writes a trace row and marks the undone request's row `undone`.
- `workspace.deliver` **requires** the journal: every file vesper copies to a person's folder is undoable.

### Deletion

**`send2trash` over `os.remove`, always.** Recoverable by default. A true unlink is `IRREVERSIBLE` and always confirms — no autonomy dial, no exceptions.

---

## 4. Side-effect classification

| Level | Examples | Default gate |
|---|---|---|
| `NONE` | classify, summarise, compute | none |
| `FILESYSTEM_READ` | read pdf, list dir, search | none |
| `NETWORK` | fetch URL, API call | PII gate only |
| `FILESYSTEM_WRITE` | create docx, save xlsx | confirm if overwriting |
| `APP_STATE` | open Excel, modify open workbook | confirm |
| `IRREVERSIBLE` | delete outside trash, overwrite without backup, send email, git push, shell command | **always confirm, never remembered** |

**Bias hard toward over-classification.** A false CONFIRM costs one keystroke. A false AUTO costs a file.

The predicted level comes from a calibrated classifier during triage so the gate can fire *before* resolution completes, with rules covering the clear cases. Recall on `IRREVERSIBLE` must approach 1.0; precision is secondary.

---

## 5. Confirmation gate, dry-run, autonomy dial

**Built in Phase 2 step 3: `vesper.safety.confirm`** (`documents/confirmation-gate.md`), stage 12 of `run_request`, between parameters and execution. `decide(spec, assessment, params, deliver_to=)` is pure; `settle(decision, pre_approved=, ask=)` asks. When it asks:

- **Effective level IRREVERSIBLE, or spec `ALWAYS_CONFIRM`: always, and `--yes` cannot skip it** (`decision.always`, enforced in `settle`).
- Spec `CONFIRM`, and `APP_STATE`: every time.
- `FILESYSTEM_WRITE` **only when the write reaches the person's files** — an ACTION, or an `--out` delivery. A TOOL writing inside `data/runs/<run id>/` does not ask; its level stays `FILESYSTEM_WRITE`, which is accurate.
- When the words raise the level to `FILESYSTEM_WRITE` or above past the spec, naming what the capability will not do.

Every answer is recorded (`side_effect_detail.gate.answer`: approved, rejected, pre_approved, no_terminal, not_asked, not_by_voice). With no terminal, nothing runs.

**A spoken yes never confirms an `always` decision** (Phase 4, voice): `settle(..., entry_point=)` declines IRREVERSIBLE and ALWAYS_CONFIRM for an entry point in `SPOKEN_ENTRY_POINTS` (`voice`) without asking at all — answer `not_by_voice`; the person types it at the prompt. Enforced in `settle`, for the upfront gate and every mid-chain step gate alike, never by the voice front end's good behaviour.

**Surfaces by entry point** (deliverable 10): `confirm.SURFACES` declares, per entry point, whether anyone can be asked and what an answer there may confirm (terminal, window, spoken, nobody). Unknown entry points get nobody (fail closed); where nobody can be asked, `ask` is never called. A new front door takes a row of the table before it ships.

The gate shows: the plan, the **exact files touched**, estimated cost, and what is reversible.

For multi-step plans offer `--dry-run`: execute everything at `FILESYSTEM_READ` level and report what *would* happen. Any capability whose handler cannot support a read-only mode declares `dry_run: false` and the gate says so.

```python
autonomy_score[capability] = f(
    approvals, rejections, undos, verifier_pass_rate, executions
)
# promote to AUTO when approvals >= 10, rejections = 0, undos = 0
# demote to CONFIRM on ANY undo or rejection
```

**The dial is not built** (Phase 2 step 3): promoting a capability to AUTO is the owner's decision (guardrails §6), so the gate only records the answers a dial would need. Build it when the owner asks, from those recorded answers plus `undone`.

**The dial never applies to `IRREVERSIBLE`.** That level always confirms, permanently, regardless of history. Enforce this in the gate itself, not by convention — a config value that *could* disable it will eventually be disabled.

A rising undo rate means the gate is mis-tuned, not that undo is working well. Treat it as a metric, see `evaluation`.

---

## 6. `shell.run` — the sharpest edge in the system

- **Allowlist of permitted commands.** Not a denylist. Denylists lose.
- **Never pass model-generated shell strings unfiltered.** The model selects a command name from the allowlist and supplies typed arguments; the handler assembles the command line.
- Arguments are passed as a `list` to `subprocess`, never a joined string, never `shell=True`.
- `IRREVERSIBLE` + `ALWAYS_CONFIRM`, permanently.
- Log the exact argv into the trace.

Banned calls inside any ACTION handler: `eval`, `exec`, `compile`, `os.system`, `subprocess(..., shell=True)`, `pickle.loads` on untrusted input, `__import__` with a computed name.

---

## 7. Windows specifics

- **COM needs `pythoncom.CoInitialize()` per thread** and `CoUninitialize()` in a `finally`. The job queue runs two worker threads — a COM handler that skips this fails intermittently, which is the worst way to fail.
- Always wrap COM in try/finally that releases the application object. An orphaned `EXCEL.EXE` with no window is a real and confusing outcome.
- Prefer `xlwings` over raw `pywin32` for Excel: it handles lifecycle and cleanup.
- Never assume Excel is running. Never leave it running if you started it — unless the capability's whole purpose is `APP_STATE`, in which case say so in `output_schema`.
- Use `pathlib`, never string concatenation. Long paths, spaces, UNC paths and OneDrive-redirected folders all appear in real usage.
- `os.startfile` for "open with default app"; `subprocess` with an explicit executable for `open_with`.
- Scheduling goes through `schtasks` (`schedule.create`, `schedule.list`), not a hand-rolled daemon.

---

## 8. Verification for ACTIONs

**Built for file ACTIONs in Phase 2 step 4** (`verify/checks/actions.py`): `changes_are_journalled` (every applied change has its own `done` journal row), `changes_took_effect` (each path judged by the last change that touched it), `every_planned_change_applied` (a partial run fails, and says what it left). None is repairable: running a file action again is not a repair, so the executor never retries an ACTION. A file ACTION's handler is a `FileAction` (`capabilities/actions/filesystem.py`): calling it plans, `apply` makes exactly that plan; its output schema marks `applied` as `display: changes`, `skipped` as `display: skipped`, `journal` as `display: hidden`.

**An ACTION as a composite's step** (Phase 3, `fs.write_files` in `project.scaffold_docs`): the same two phases, mid-chain. Its plan exists only once the earlier steps have run, so the runner plans it read-only, the gate shows the exact changes and asks (a second yes after the upfront one; `--yes` covers CONFIRM, never ALWAYS_CONFIRM), and exactly that plan is applied through the journal **under the request's trace id**, so `vesper undo` of the request reverses it. No journal: refused. A no: nothing changes, the request ends `declined`. `fs.write_files` writes **new** documents only (`.md .txt .rst`, plain names, at most 10); a file already there is left alone and listed, never overwritten; `written_files_match_request` checks each file's bytes and that every requested file was written or deliberately kept.

ACTIONs verify by **precondition to postcondition assertion**:

- Target `mtime` changed as expected
- Expected file exists at the expected path; unexpected files do not
- Process running / not running, if the capability claims that
- **Undo record written** — verify the journal row exists; a missing row is a verification failure, not a warning
- Row/sheet/page counts preserved where the operation claims to preserve them

---

## 9. Hard rules

- Every ACTION declares `side_effects` and `reversible` **honestly**
- Irreversible actions always confirm; the autonomy dial never applies
- `shell.run` uses a command allowlist, never raw model output
- Every destructive file operation writes an undo record **before** acting
- ACTIONs are never sandboxed, therefore strictest review
- Tier 4 is banned
- No ACTION handler prompts, prints, or blocks on a TTY
- No trigger may fire an `IRREVERSIBLE` capability in AUTO mode — enforced in the registry, see `trigger-authoring`

---

## 10. Review checklist

- [ ] Lowest viable ladder tier, with a comment justifying anything above tier 1
- [ ] Undo record written before mutation, backup taken for overwrite/delete
- [ ] `send2trash` used for deletion
- [ ] `side_effects` and `reversible` honest; `IRREVERSIBLE` implies `ALWAYS_CONFIRM`
- [ ] No `shell=True`, no `eval`/`exec`, no unfiltered model strings
- [ ] COM initialised per thread and released in `finally`
- [ ] `pathlib` throughout; no path string concatenation
- [ ] Postcondition assertions in the verifier list
- [ ] Batch operations journal per-item
- [ ] Dry-run supported, or `dry_run: false` declared
- [ ] Tested against a path with spaces and a non-ASCII filename

---

## 11. As built in Phase 4

- **A queued ACTION** (`gh.clone`, the first): an ACTION may run as a job only when its plan can be written to the job row and rebuilt exactly (`plan.as_job()`, the handler's `from_job()`); `jobs/queue.queueable` refuses any other. The person confirms the plan at request time; the worker applies **exactly that plan** through its own `UndoJournal`, under the request's trace id. A handler that takes long declares `cancellable = True` and receives the job's `should_stop`; raising an exception named `Cancelled` ends the request `cancelled`.
- **Build aside, place with one journalled move**: a long ACTION that makes something big (a clone) builds it in vesper's own `data/runs/<trace id>/` and then makes one `journal.move` into the person's folder. Nothing half-made ever appears there, and `vesper undo` takes the whole thing back in one step (1 journal row, not one per file).
- **A program with its own network stack** (MinGit's `git`) is a written exception to `web.get`, never a way around the gate: the one address it will use passes `web.check_outgoing` first, and the program is started so it cannot go elsewhere (https only, redirects off, no credential helper, no system or global config, no prompt). Programs come from `KNOWN_BINARIES` (`tools/git`, checksum-verified), never `PATH`.
- **`pdf.index_and_rename`**: an ACTION whose read-only plan also reads (catalogues) the file; every ACTION's row now carries its exact planned changes in `plan_json` (`FilePlan.as_trace_detail`), so a dry run is explained by what it would have done.
