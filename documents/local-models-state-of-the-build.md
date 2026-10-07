# Local models by specialty, the `models/` audit, and the selectable-model contract — state of the build

*The running handover for branch `local-models`, started 2026-10-07 (checked against the system
clock) from `origin/main` at `838f57b` (the merge of `ui-frontend` deliverables 0-2, PR #29).
Why this work exists, what it pulls forward and what it does not:
`documents/local-models-decision.md`.*

## 1. State

| Deliverable | State | Commit |
|---|---|---|
| 1. Decision record and the audit of `models/` (list, never delete) | done | (this commit) |
| 2. Specialist local models: measured, shown to the owner, then wired by a rule | next (the owner answered which model is for which specialty) | |
| 3. The selectable-model contract for the web page's model picker | | |

## 2. Baseline, before any code (2026-10-07, on battery, 86%)

| Check | Result |
|---|---|
| `pytest -q` | **3121 passed, 2 failed, 4 skipped** (all opt-in), 475 s. Both failures are this machine, not the code: `test_sensitivity.py::test_classification_fits_the_stage_4_budget` is the known battery-only timing test; `test_tool_env_diagnose_error.py::...[! [rejected] main -> main (fetch first)]` fails **only in a git worktree** (below), and passes in the main tree (40/40) |
| `ruff check .` | all passed |
| `vesper capabilities check` | 50 specs valid |
| `vesper eval` | golden set v28, 252 entries: routing 86.9%, recall@1 88.4%, **false dispatch 0.0%**, refusal 84.1%, route accuracy 84.9%, 0 model calls; executed 15, **14 verified: `env-08` fails in this worktree only** (the main tree, same golden set and routing numbers: 15/15 verified, 0 wrong) |
| `vesper models` | gemini -> groq -> local, both keys stored; "local model now: qwen3.5-2b-q4_k_m on the GPU (~1605 of 1638 MiB allowed; RAM left ~4478 MB)" |
| `vesper compare --with gemini --with local "In two sentences, what is a write-ahead log?"` | both answered (local first word 0.7 s, total 2.0 s; gemini 1.2 s / 1.6 s); driven through `compare_in_session` with the pick skipped, in a scratch home, so **no verdict was recorded and nothing reached the owner's trace store** (`compare` itself refuses without a terminal) |

## 3. How this branch is worked on (a shared machine)

Another session may hold the main working tree (the repository folder, on `ui-frontend` at the
start). This branch lives in its own **git worktree**, the sibling folder
`../vesper-local-models`, so no session switches branches under another.
Its `.venv` is a three-line virtual environment whose only content is a `.pth` file: the
worktree's `src` first, then `site.addsitedir` of the main `.venv`'s packages. That matters
because the sandbox's child process runs `python -I` and finds vesper through the venv's `.pth`,
not `PYTHONPATH`: a plain worktree would have run the main tree's handlers in every sandboxed
test. `tools/` and `models/` are junctions to the main tree's (never write into them from here).
Live measurements run against a scratch `VESPER_HOME` with the same two junctions, never the
owner's `data/`.

## 4. Deliverables as built

### 4.1 The audit (deliverable 1)

In `documents/local-models-decision.md`, section 4.1: twenty folders, 59.7 GiB. Parameter
counts from the weight files' own headers (no weights loaded, no pickle opened). **Nothing above
2B parameters is wired into vesper**: the local rung is Qwen3.5-2B as GGUF, 1.943B parameters by
its own tensor table. Four folders above 2B are unused, 33.8 GiB together, each with a
recommendation and a confidence: both RLM-Qwen3-8B copies (delete, high), Gemma 4 E2B (5.123B
stored; delete unless wanted as a candidate, and then a GGUF is the form to get), the
safetensors Qwen3.5-2B (delete, low priority). Two new small candidates found and verified
against the Hub: Gemma 3 1B-it (1.000B, `ggml-org`) and OLMo-2-0425-1B-Instruct (1.485B,
`allenai`). Nothing was deleted.

## 5. Questions for the owner

Asked after the audit, 2026-10-07; answered the same day (verbatim in the decision record,
decision 2): **Gemma 3 1B-it for coding, summarizing and teaching; OLMo 2 1B for math; a
specialist takes the local rung's place only; these two are all.**

## 6. Found, not fixed (out of scope)

- **`env.diagnose_error` does not know a git worktree.** `probe_git` reads `.git` as a folder;
  in a worktree it is a file (`gitdir: ...`), so a project checked out as a worktree is "not a
  repository" and the git-rejection diagnosis offers nothing. It is why one test and golden
  entry `env-08` fail in this worktree and pass in the main tree. A fix is a capability change
  (follow `gitdir:`, read refs from the common folder), with its own version bump and tests.

## 7. Commands for the next session

From the worktree's own folder (`../vesper-local-models`, beside the main tree):

```powershell
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\ruff.exe check .
.venv\Scripts\python.exe -m vesper.cli.main capabilities check
```

The worktree's `.venv\Scripts` holds copies of the main `.venv`'s pre-commit hook launchers
(`ruff.exe`, `detect-private-key.exe`, ...): the hooks name them relative to the checkout.
