# The first ten minutes: the running handover

*Read this first when continuing the first-run work. The plan is
`documents/first-run-plan.md`; this file records what is built, what was measured and what is
still open. Three stacked pull requests: `first-run` (this one), `first-run-demo`,
`first-run-ci`.*

## 1. PR 1, `first-run`: built

| Piece | Where | What it does |
|---|---|---|
| The manifest | `core/components.py` | every file setup can fetch: address (HTTPS, a release or a commit), SHA-256, size, licence, folder, how it is unpacked (`zip`, `file`, `msi`, `embedder`, `voice`), which profiles want it, which hardware needs it. A test holds each pin to the other place it lives (`local_llm.VARIANTS`, the CI workflow's MinGit and ripgrep). |
| The machine | `core/machine.py` | Windows build, RAM, free disk, the NVIDIA card's memory and the CUDA version its driver supports (`nvidia-smi` from System32), and whether vesper's folder is synced (OneDrive, Google Drive, Dropbox, iCloud). Windows calls only; nothing sent; never raises. |
| The plan and the fetch | `core/installer.py` | `plan` chooses the components and says why; refuses a synced folder first, then too little disk (twice the download plus 1 GB). `install` fetches each file over HTTPS on every hop, stops past the pinned size, checks size and SHA-256 before use, unpacks archives member by member into a staging folder (absolute paths, `..`, `\`, drive letters and members outside the expected folder refused) and moves it into place whole with a `.pinned` mark; never replaces a folder that is not setup's ("in the way"); a second run fetches nothing. `verify` hashes again. |
| The command | `cli/setup.py` | `vesper setup [--profile minimal\|standard\|full] [--local-model] [--yes] [--plan \| --status \| --verify \| --outside]`. Shows the plan, asks once; with no terminal and no `--yes` fetches nothing (exit 2). Ends with "What works now". One content-free line per run in `data/setup/history.jsonl` (profile, components, seconds, outcome); no trace row (setup is not a request and runs before a store exists). |
| The bootstrap | `setup.ps1` | Windows PowerShell 5.1, ASCII, no administrator: finds Python 3.12 through the `py` launcher (offers `winget install --id Python.Python.3.12 --scope user` when missing, asked or `-Yes`), creates `.venv`, installs `-e ".[tools,desktop]"` (`voice` with `-Profile full`, `dev` with `-Dev`), runs `vesper setup`. `-Plan`, `-Yes`, `-Update` (refuses a changed tree, `git pull --ff-only`, packages, `vesper setup --verify`). Never changes the execution policy. |
| No key, no model | `core/nomodel.py`, `orchestrator._not_set_up`, `cli/ask.py` | when every rung was skipped for a missing key or a missing local model, the person reads one sentence: what still works and the two ways to get answers (a free Gemini key, `vesper setup --local-model`). The trace keeps the attempts and the error as before. Tested end to end on the request path with an empty vault: nothing sent. |
| Outside the folder | `core/outside.py`, `vesper setup --outside` | secrets (names), the browser bridge's registry entries, the two sign-in entries, the lid setting, `%LOCALAPPDATA%\vesper`, the VS Code extension, Google's grant, a Tailscale serve rule, each with the command that removes it. Removes nothing. |
| CPU build beside a card | `local_llm.choose(cuda_build=)`, `cuda_build_installed` | setup installs only llama.cpp's CPU build for an old driver or a card under 2,000 MiB. `choose` now skips the GPU steps when the CUDA build is not installed, with the reason, instead of starting a program that is not there and losing the local model. `Limits` unchanged. |
| `msiexec` | `binaries.KNOWN_BINARIES["msiexec"]` | System32's Windows Installer, for `full`'s administrative extract of LibreOffice only. Conftest points it at nothing: no test can run it. |

### The components

| Name | Profiles | Size | Source |
|---|---|---|---|
| embedder | all | 134 MB | `triage/embed.py`'s own pins (bge-small-en-v1.5) |
| git | all | 39 MB | MinGit 2.55.0.5 (the CI workflow's pin) |
| ripgrep | all | 1.8 MB | ripgrep 15.1.0, `rg.exe` only |
| llama.cpp-cpu | standard, full; no usable card | 19 MB | llama.cpp b11371 CPU build |
| llama.cpp-cuda | standard, full; card >= 2,000 MiB and CUDA >= 12.4 | 655 MB | b11371 CUDA 12.4 build and its runtime, one folder |
| qwen-q4 | standard, full; 12 GB RAM or more, or a usable card | 1,396 MB | `local_llm.VARIANTS` |
| qwen-iq3 | standard, full; under 12 GB and no usable card | 1,188 MB | `local_llm.VARIANTS` |
| libreoffice | full | 373 MB | TDF's permanent archive, 26.2.7.3 (below) |
| voice | full | speech's pins | `core/speech.PINNED` and `TURN_FILES` with an address, through their own `setup_models` |

## 2. Decisions taken while building (delegated)

| # | Decision | Why |
|---|---|---|
| D9 | LibreOffice is pinned to **26.2.7.3 in TDF's permanent archive** (`downloadarchive.documentfoundation.org/libreoffice/old/`), SHA-256 `480fecf7...` and 373,121,024 bytes as TDF publishes them on the file's `.mirrorlist` page | the 26.2 branch is the owner's (their copy is 26.2.6, made by the same administrative extract); `stable/` had already dropped 26.2.6, so a pin there breaks within months; the archive answers directly with no redirect. The archive warns that old releases get no security fixes: moving the pin to a newer branch is a one-line change with a new hash, and is due when 26.2 leaves `stable/`. |
| D10 | The voice files come through `core/speech.setup_models`, not setup's own fetch | they already have pins and a fetch through `web.download` (the gate, Hugging Face's CDN allowance); one way to fetch them. The wake word stays out (D8). |
| D11 | `setup.ps1`'s profile parameter is `$SetupProfile`, typed `-Profile` | `$Profile` is PowerShell's own variable. Checked: `-Profile minimal` binds, `$PROFILE` intact. |
| D12 | Setup writes no trace row | it is not a request; a first run has no store yet, and creating one here would precede the owner's choice to encrypt it. A content-free history line instead. |
| D13 | A component placed by hand is `in place`, left alone and never "verified" | setup checks only what it fetched (archives are hashed before unpacking; the unpacked files carry the mark). A single file (a GGUF) is hashed whoever placed it. |

## 3. Measured

All on this laptop, plugged in (AC), 2026-12-12.

**From a fresh clone** of this branch into a git-ignored folder inside the repository
(`data/scratch/`), `powershell -ExecutionPolicy Bypass -File .\setup.ps1 -Profile standard -Yes`,
then the first request; the clone was removed afterwards:

| Step | Time |
|---|---|
| `.venv`, pip, the package and its dependencies from PyPI | 132 s |
| `vesper setup`: 5 components, 2,123 MB (the CUDA build and Q4, chosen for the 2,048 MiB card with CUDA 12.5), about 46 Mbit/s | 371 s |
| The first request, cold: `vesper "what is 17.5% of 2480"`, "434", `calc.evaluate`, verified | 18.8 s |
| **`git clone` to the first checked answer** | **522 s (8.7 min)**: the plan's target is 10 minutes at 50 Mbit/s |
| The same request again, warm | 3.3 s |
| `vesper setup --yes` again: nothing to fetch | 1.7 s |
| `vesper setup --verify`: all five verified | 1.9 s |
| The clone's own local model (`vesper ask --provider local`), the CUDA build setup unpacked from two archives into one folder: answered on the card, first word 0.9 s | 9.9 s with the server's start |

Every downloaded file matched its pin. "Hosted models ready" in that run's summary came from this
laptop's Credential Manager (shared by every copy of vesper on it); a newcomer sees the free-key line.

**On this laptop's own folder**: `vesper setup --plan` reads the card (2,048 MiB, CUDA 12.5) and
finds everything in place; `--verify` 4.7 s (qwen-q4, qwen-iq3, the embedder and the voice files
hashed; MinGit, ripgrep, both llama.cpp builds and LibreOffice "in place", put there by hand);
`--outside` found every kind of thing it looks for.

**Gates**: the full suite 10,954 passed, 16 opt-in skips, 3 failed: the same 3 fail on `main`
without this branch's changes (section 4); `vesper eval` 1,229 entries, routing 96.5%, 0 wrong
decisions, false dispatch 0.0%, every latency budget held; attacks 123, 0 breached;
`vesper capabilities check` 258 valid.

## 4. Not tried, and what is left

- **`--profile full` live**: LibreOffice's 356 MB MSI and its administrative extract, and the voice
  files, were not fetched on this laptop (both are in place here). The extract is the command the
  owner's copy was made with; the test stands in for msiexec.
- **winget installing Python**, and **`-Update`**: not run (this laptop has Python 3.12 and a
  working tree with the owner's own files).
- **Windows 10**: said, not tested.
- **Three tests fail on this laptop, on `main` too** (found while gating this branch, not fixed
  here: they need their own change). Both causes are the owner's recent steps meeting a gap in test
  isolation; CI has neither, so CI passes:
  - `test_telegram_notices.py`, two tests: `cli/reminders.open_reminders` takes its key from
    `cli/store.store_key(traces.default_db_path())`, and conftest does not redirect that path, so the
    owner's now-encrypted trace store makes it open the test's plaintext reminder store with a key.
  - `test_nightshift.py::test_the_record_check_runs_in_a_child_and_says_only_counts`: the night
    task's child process has no conftest, reads the real Credential Manager, finds the owner's new
    `ledger_signing_key`, and expects a signed head the parent (stand-in vault) never wrote. **A test's
    child reading the real vault is the part to fix first.**
- PR 2 (`vesper demo`) and PR 3 (the CI job, the README, the release kit) follow; the sentence for
  no model then points at `vesper demo`.
