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
- **winget installing Python**, and **`-Update` on a clone**: not run (this laptop has Python 3.12
  and a working tree with the owner's own files). `-Update` in a folder that is not a clone is
  tested (section 7).
- **Windows 10**: said, not tested.
- Three tests that failed on this laptop (on `main` too) are fixed in section 7.
- PR 3 (the CI job, the README, the release kit) follows.

## 5. PR 2, `first-run-demo`: built

`vesper demo` (`cli/demo.py`): the guided tour of section 3.5 of the plan, seven stops (eight
with the local model) on the real request path. A person presses Enter between stops and answers
vesper's own questions; `vesper demo --check` runs every stop unattended, prints the gate's
questions as a person sees them and answers yes, verifies each stop and exits 1 when one fails.

| Stop | Typed | Verified by |
|---|---|---|
| 1 | `what is 17.5% of 2480` | `calc.evaluate` executed, its checks passed, 434 in the result |
| 2 | `:why` | the explanation read from the stored row names `calc.evaluate` |
| 3 | `make a folder called Reports in <the tour's files>`, then undo | the folder made, then gone |
| 4 | `set B3 to 45 in budget.xlsx` (the tour's own workbook), then undo | B3 reads 45, then the file's SHA-256 is the one before |
| 5 | a question holding a made-up card number | the row is CRITICAL, the receipt's "sent" line says nothing left, the stored words are masked |
| 6 | `book me a flight to Goa` | `no_capability` on the wish route |
| 7 | the receipt of stop 3 | it renders from the stored record |
| 8 | a short question, when the local model is installed | answered, and nothing left |

Also: the keyless sentence and setup's last line now point at `vesper demo`; `vesper setup
--outside` names the tours; the entry point `demo` (a terminal; `core/enums.TOURS`); anticipation
never runs ahead from a tour's request.

### Decisions taken while building (delegated)

| # | Decision | Why |
|---|---|---|
| D14 | **The tour runs in a world of its own**: a session over its own trace store, undo journal, run folders and a bin, all in `%LOCALAPPDATA%\vesper\demo\<time>` (the plan said `data/demo/` and the owner's stores) | vesper's file actions refuse to change vesper's own folder, so stops 3 and 4 cannot work under `data/`. And kept apart, the tour cannot reach the owner's numbers, wish list (stop 6 is a wish), gap detector, ledger or undo list by construction, instead of by excluding `demo` from every reader of `traces_live` (there are more than a dozen). The tour's folder is outside the repository like the coding agent's copies; deleting it removes everything. |
| D15 | **No key is read**: the tour's credential store is a stand-in with nothing in it, and it is forced offline | "no key" is then true on any machine, the owner's Credential Manager is never opened (the test holds it), and nothing can leave. The local model is still reached (it needs no key) through the shared lease, so a running `vesper ui`'s server is borrowed. |
| D16 | What undo takes away goes to the tour's bin, not the Recycle Bin | the tour should leave nothing in the person's Recycle Bin. |
| D17 | Long lists of capability ids (`:why`'s "held back", a "not offered" reason) are shown on a tour as their first four and a count | about 200 names buried each stop's point. Display only, line by line as it is written, so a question still shows before its answer; every check reads the full text. |
| D18 | A local model that vesper's limits refuse (`local_llm.UNSAFE_NOW`) makes stop 8 *skipped*, with the reason | the limits doing their job is not a failure of the tour. |

### Found and fixed

**The keyless sentence lied when the local model was installed but could not run.** The first real
`vesper demo --check` on this laptop met vesper's RAM floor (about 0.6-1.2 GB free with the owner's
programs open, under the 1,536 MB floor) and printed "No model is set up yet". `nomodel.said` now
says it only when the local model is not installed (`installer.local_model_present`, by its files;
an unknown answer keeps the real error), so the real reason is shown.

### Measured

On this laptop, plugged in, the real registry, embedder and health marks: **`vesper demo --check`
9.6 s** from the command to its last line (session load included), stops 1-7 ok, stop 8 skipped
by the RAM floor (its own reason printed). The three tour folders made were removed.

### Not tried

- **Stop 8 answering**: this laptop's free memory stayed under the floor during the session. The
  weekly CI job (PR 3, a 16 GB runner, the CPU build) is where it is checked.
- A person's run at a terminal (Enter, a typed yes, a typed no): the tests drive it with scripted
  answers; `--check` prints the same questions.

## 6. PR 3, `first-run-ci`: built

- **`.github/workflows/first-run.yml`**: a fresh `windows-2022` runner does what the README says
  and nothing else: `powershell -ExecutionPolicy Bypass -File .\setup.ps1 -Profile minimal -Yes`,
  `vesper setup --verify`, `vesper demo --check`, with the seconds of each in the job's summary.
  No cache (a cache would hide what a new user meets). On pull requests that touch setup, the
  demo, the no-model sentence or `pyproject.toml`; weekly (Sunday) with the `standard` profile,
  where stop 8 must answer (`[ok] stop 8`), since the profile installs the local model; by hand
  with either profile.
- **The `gates` and `tests` jobs fetch through `vesper setup --profile minimal --yes`**, cached
  by `core/components.py`'s hash: the workflow holds no address or hash of its own any more, and
  `tests/test_installer.py` holds every workflow to that (no release addresses, no Hugging Face,
  no `curl`).
- **`setup.ps1` finds a Python 3.12 on PATH** when the launcher has none (a CI runner's, or one
  installed without the launcher), never Windows' Store stub in `WindowsApps`.
  `tests/test_setup_script.py` (Windows PowerShell 5.1 itself): the script parses; the order;
  a stub is never run; a warning on stderr is not a failure when the output is captured, and a
  failing program still stops setup.
- **The README's quick start is three lines** (clone, `.\setup.ps1`, `vesper demo`), the manual
  steps in a "by hand" section, the parts table through `vesper setup`; "there is no installer"
  is gone from the limitations.
- **The picture of the tour** (`documents/assets/vesper-demo.gif`, 204 KB, 50 frames, 47 s a
  loop): `vesper demo --check --picture FILE.gif` (`cli/demopicture.py`) draws what the tour
  printed, one window a stop, the person's home folder written `C:\Users\you`; a fixed palette and
  no clock, so the same words draw the same bytes (tested). Drawn on this laptop with
  `VESPER_HOME` at a scratch home holding `tools/` and `tests/` but no `models/`: the minimal
  profile, so stop 8 is skipped as on a new machine. The scratch home's links and the five tour
  folders were removed after.
- **The release kit**: version 0.1.0 (`src/vesper/__init__.py`), `CHANGELOG.md`, and
  `documents/release-0.1.0.md` (the release's text). **Tagging and publishing are the owner's.**

### Found and fixed

**A private question with no model set up was told to add a Gemini key.** Drawing the picture on
a minimal home, stop 5's card number got the keyless sentence, whose first way to get answers is a
hosted model that would never be sent it. `nomodel.said(cascade, sensitivity=)` now says, above
NORMAL, that only the model on this machine may answer and how to install it (`nomodel.PRIVATE`;
no key named); NORMAL questions keep the sentence as it was.

### Not tried

- **The workflow itself before this PR's own run**: GitHub runs it on the pull request; the
  weekly `standard` run (stop 8 on a runner's CPU) first runs on the Sunday after the merge, or by
  hand from Actions.
- **A machine with no Python at all**: `setup-python` puts 3.12 on PATH, so CI never takes the
  winget path of `setup.ps1`.

## 7. `first-run-fixes`: three things the audit of PRs 1-3 found

Each one has a test that failed before its fix.

- **A tour's receipt showed its own folder masked as a card number.** Tour folders were named
  `20261213-064524`, and 14 digits in a row can pass the card rule's Luhn check (that one did),
  so the receipt read `...\[REDACTED:payment_card]\files`. The gate is right to over-classify and
  was not loosened. Folders are now named `2026-12-13_06.45.24` (`demo._stamp`), and no run of
  digits and dashes in that name is longer than a date. The test checks two such names against the
  gate itself. The README's picture was drawn again the same way as before, and stop 7 now shows the
  folder. The scratch home's links and the tour folder were removed after.
- **`.\setup.ps1 -Update` in a ZIP download** said "git pull failed (exit 128)". It now says
  updating needs a clone and how to make one, and it changes nothing (tested in Windows PowerShell
  5.1 on a copy of the script).
- **Three tests failed on this laptop, on `main` too.** The owner's recent steps had met two gaps
  in test isolation. CI had neither, so it passed.
  - `cli/reminders.open_reminders` worked out its key again from the trace store's path, which
    conftest does not redirect, so the owner's encrypted store gave a plaintext test store a key.
    It now uses `memory.reminders.store_key`, the one key the reminders' writers use (two
    `test_telegram_notices.py` tests).
  - The night shift's `ledger.verify` child has no conftest. It read the owner's real Credential
    Manager, found their `ledger_signing_key`, and expected a signed head that was never written.
    `tests/fakes.children_get_an_empty_vault` gives a test's children a `sitecustomize` in which
    `secrets.default_backend` is one empty in-memory store. Use it in any test that starts vesper
    in a child process.
