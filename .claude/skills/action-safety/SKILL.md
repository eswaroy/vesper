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

```sql
CREATE TABLE undo_journal (
  id INTEGER PRIMARY KEY,
  trace_id TEXT, ts REAL,
  operation TEXT,          -- write | overwrite | move | rename | delete | app_state
  target_path TEXT,
  backup_path TEXT,        -- copy taken BEFORE mutation
  prior_state TEXT,        -- JSON, for non-file state
  reversible INTEGER,
  reversed INTEGER DEFAULT 0
);
```

The mandatory pattern for every mutating handler:

```python
from safety.undo import journal

def fs_rename(source_path: str, new_name: str, trace_id: str) -> dict:
    src = Path(source_path)
    dst = src.with_name(new_name)

    if dst.exists():                      # overwrite is a different operation
        raise PreconditionError(f"{dst} already exists")

    # 1. journal BEFORE touching anything; commit before proceeding
    undo_id = journal.record(
        trace_id=trace_id, operation="rename",
        target_path=str(dst), prior_state=json.dumps({"was": str(src)}),
        reversible=True,
    )
    # 2. mutate
    src.rename(dst)
    # 3. return
    return {"path": str(dst), "undo_id": undo_id}
```

Rules:

- **Journal first, commit the journal row, then mutate.** If the process dies between them, you have a spurious undo record — harmless. The reverse ordering loses the ability to undo — not harmless.
- **Overwrite and delete take a real backup copy** to `data/backups/` and set `backup_path`. A journal row with no backup cannot reverse an overwrite.
- Batch operations journal **one row per file**, not one row per batch. `vesper undo` must be able to reverse partially.
- Backups garbage-collect after 30 days.
- `vesper undo` reverses the last operation, `--last 5` reverses five, `--trace <id>` reverses one task.

This is roughly 80 lines of code and it will save you at least once.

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

The gate shows: the plan, the **exact files touched**, estimated cost, and what is reversible.

For multi-step plans offer `--dry-run`: execute everything at `FILESYSTEM_READ` level and report what *would* happen. Any capability whose handler cannot support a read-only mode declares `dry_run: false` and the gate says so.

```python
autonomy_score[capability] = f(
    approvals, rejections, undos, verifier_pass_rate, executions
)
# promote to AUTO when approvals >= 10, rejections = 0, undos = 0
# demote to CONFIRM on ANY undo or rejection
```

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
