# The first ten minutes: one-command setup, a keyless first run, and a guided demo

*Plan, 2026-12-12. The owner asked for the idea "a one-command installer that downloads the
local model, and a demo mode with no API keys" to be taken as far as it should go, and then
built. Every design choice below is delegated and recorded here. The steps that publish
something stay the owner's.*

## 1. The goal, and how it is measured

A developer who finds vesper on GitHub should see what makes it different within ten minutes,
on their own Windows 11 machine, with no account and no key:

1. clone it and run **one command**,
2. answer one question on the machine's hardware, and wait while it downloads,
3. run **`vesper demo`** and watch vesper check a result, ask before a change, undo it, keep a
   private sentence local, and refuse to pretend.

Four numbers decide whether this is done. Each is measured, never assumed:

| Measure | Target | How |
|---|---|---|
| **Time to first checked answer** (clean machine, from `git clone` to the demo's first verified result) | 10 minutes or less at 50 Mbit/s, the standard profile | the first-run CI job's own clock, and one run on this laptop from a fresh clone |
| **A clean install works** | every run of the first-run job | CI on a fresh Windows runner, every PR touching setup, and weekly |
| **The demo passes** | 7 of 7 stops verified, offline, with no keys | `vesper demo --check` in that job |
| **Nothing outside the folder without a question** | 0 | a test of the plan, and the inventory (section 7) |

Why this matters more than another capability: today a newcomer must create a virtual
environment, fetch the embedding model, place up to five programs and a model by hand, and add
two keys before vesper answers a question. Until 2026-12-11 the quick start did not even work on
a new machine. The README's measurements are vesper's strongest argument, and almost nobody
reaches them.

## 2. What was asked, and what changes

| Asked | Kept | Changed, and why |
|---|---|---|
| A one-command installer | yes | **`.\setup.ps1`** in the repository: a script a person can read before running it. Not `irm ... \| iex`, which runs code from the internet unread: wrong for a project whose claim is that nothing unchecked runs. |
| `uvx`, `pipx`, a single binary | no | vesper keeps its data, programs and models in its own folder (`VESPER_HOME`) and needs CUDA, SQLCipher, LibreOffice and a GGUF model: not a global CLI, not one file. |
| A Docker quickstart | no | the orchestrator must run on Windows itself (COM, UI Automation, app launching); Docker is only the sandbox for untrusted code (guardrails, section 7). |
| Download the GGUF model on first launch | yes, changed | never silently: the setup **reads the hardware, shows what it would fetch and how big, and asks once**. Fetching is pinned and hash-checked, like every model vesper uses. |
| "Under 3 minutes" | no | the standard profile is about 3 GB (packages ~1.1 GB installed, Qwen 1.4 GB, llama.cpp 48 MB on the CPU or 1.2 GB with CUDA). The honest target is ten minutes, mostly downloading. |
| A demo mode without keys | yes, extended | vesper already answers its tools with no key, and with no key skips the hosted models and asks the local one (checked: `cascade._try_provider`). What is missing is a **guided tour** of what is unique, and a clear sentence when no model can answer. Chat with a 2B model on a CPU (about 11 s a prompt here) is a weak first impression; vesper's checks, gate and undo are a strong one. |

## 3. The pieces

```text
git clone ... && cd vesper
.\setup.ps1                      PowerShell: Python 3.12, .venv, pip; then hands over to
  vesper setup                   Python: hardware, the plan, pinned downloads, a summary
vesper demo                      the guided tour (vesper demo --check: unattended, for CI)
vesper setup --status            what is installed, what works, what is missing
vesper setup --outside           everything vesper placed outside its folder, and how to remove it
.\setup.ps1 -Update              git pull --ff-only, packages, the pins checked again
```

### 3.1 One manifest of pinned components

`src/vesper/core/components.py` holds every file vesper can fetch at setup: name, purpose, URL,
SHA-256, size, licence, where it goes, how it is unpacked (copy, zip, MSI administrative
extract), which profile wants it, and the hardware it needs. One list, read by `vesper setup`,
by CI and by the tests:

| Component | Source (pinned) | Size | Profile |
|---|---|---|---|
| bge-small-en-v1.5 (the embedding model) | Hugging Face, `BAAI/bge-small-en-v1.5` at its pinned commit (`triage/embed.py`) | 130 MB | all |
| MinGit 2.55.0.5 | GitHub release, SHA-256 in `tools/git/SOURCE.txt` and CI | 91 MB | minimal and up |
| ripgrep 15.1.0 | GitHub release, SHA-256 in `tools/ripgrep/SOURCE.txt` and CI | 4 MB | minimal and up |
| llama.cpp b11371, CPU build | GitHub release, `tools/llama.cpp-cpu/SOURCE.txt` | 48 MB | standard, when there is no usable NVIDIA card |
| llama.cpp b11371, CUDA 12.4 build and its runtime | GitHub release, `tools/llama.cpp/SOURCE.txt` | 1.2 GB | standard, an NVIDIA card whose driver supports CUDA 12.4 |
| Qwen3.5-2B Q4_K_M GGUF | `bartowski/Qwen_Qwen3.5-2B-GGUF` at commit `7d26695454df`, Apache-2.0, not gated (checked 2026-12-12: size and SHA-256 equal `local_llm.VARIANTS`) | 1.4 GB | standard |
| Qwen3.5-2B IQ3_M GGUF | the same commit | 1.2 GB | only when the Q4 file would not fit the machine |
| LibreOffice 26.2.6 | the official MSI, SHA-256 checked, administrative extract (`documents/week0-spike-results.md`) | 1.6 GB | full |
| Voice: the speech-to-text files | `core/speech.PINNED`, through `vesper voice setup` | ~150 MB | full |

A test holds the manifest to every other place a pin lives: `local_llm.VARIANTS`,
`triage/embed.py`, the CI workflow's URLs and hashes, and the `SOURCE.txt` record of each
program, so a pin can never change in one place only.

### 3.2 `vesper setup` (Python, `cli/setup.py`)

1. **Reads the machine** (`core/machine.py`, Windows calls only, nothing sent): Windows build,
   RAM, free disk on the repository's drive, the NVIDIA card and its memory (through
   `nvidia-smi` from System32, as `local_llm` does), and **whether the folder is synced by
   OneDrive, Dropbox or Google Drive** (a live SQLite file in a synced folder is corrupted
   mid-write: the rule in CLAUDE.md). A synced folder is said first, with how to move it.
2. **Chooses a profile** and shows the plan: `minimal` (tools only, no local model, ~500 MB),
   `standard` (the default: the local model sized to this machine), `full` (adds LibreOffice and
   voice). Each component on one line with its size and why; the total; the disk left after.
3. **Asks once** (`--yes` for unattended use; no terminal and no `--yes` means it shows the plan
   and fetches nothing).
4. **Fetches** each file to a `.part` beside its target, over HTTPS only, following redirects
   (GitHub's and Hugging Face's release downloads redirect to their storage hosts), with a cap
   at the pinned size, then **checks size and SHA-256** and only then moves it into place. A
   mismatch removes the partial file and stops. Resumable: a file already in place and
   verified is skipped. Archives are unpacked member by member, refusing absolute paths and
   `..`, into a staging folder first, then moved whole (the way `androidapp` already unpacks).
5. **Says what works now**: a short table (tools, the local model, hosted models, Google,
   voice), each "ready", "add a free key: one minute", or "optional", with the command. Then:
   "Try `vesper demo`."

**Why not through `web.download`**: those fetches are vesper's request path, and the egress gate
there refuses GitHub's signed redirect (CLAUDE.md: "GitHub's signed redirect stays refused").
Setup is not a request: it sends nothing about the person, only fetches fixed public addresses
whose content is pinned by hash, exactly as `embed.download` already does with `httpx` and as CI
does with `curl` and `sha256sum`. The gate is not loosened.

### 3.3 `.\setup.ps1` (the bootstrap, PowerShell 5.1)

Readable, short, no administrator rights, nothing outside the folder except what it says:

1. Checks Windows 11 and finds Python 3.12 through the `py` launcher. If it is missing it says
   so and offers `winget install --id Python.Python.3.12 -e` (asked first; `-Yes` accepts), or
   the python.org link. Never another Python version: `requires-python` is 3.12 only.
2. Creates `.venv` if absent, upgrades pip inside it, installs `-e ".[tools,desktop]"` (and
   `dev` with `-Dev`), printing what it does.
3. Runs `.venv\Scripts\vesper.exe setup` with the same flags (`-Profile`, `-Yes`, `-Plan`).
4. Prints the next two lines to type.

How to run it when PowerShell refuses scripts: `powershell -ExecutionPolicy Bypass -File
.\setup.ps1`, which the README states; the script never changes the machine's policy.

`-Update`: refuses when the working tree has changes, else `git pull --ff-only`, reinstalls the
package, runs `vesper setup --verify` (every installed component hashed again) and says when a
running `vesper core` or `vesper ui` needs a restart.

### 3.4 The first run with no key

- **A clear sentence when no model can answer.** Today, with no keys and no local model, the
  person sees the cascade's last error. When every attempt was `missing_secret` or
  `local_unavailable`, the answer says: what vesper can still do (tools, by rule), and the two
  ways to get answers: a free Gemini key (one minute, the link and `vesper secrets set
  gemini_api_key`) or the local model (`vesper setup --local-model`). Rule only; the trace keeps
  the attempts as now.
- **`vesper setup --status`** is the same table as setup's summary, at any time.
- The keyless path is tested end to end: a fake vault with nothing in it, the local model
  refused, a question asked, the sentence shown, nothing sent.

### 3.5 `vesper demo` (`cli/demo.py`)

A guided tour on the real request path, in a scratch folder of vesper's own
(`data/demo/<time>/`, never the person's files), offline, no key, about three minutes. Each stop
prints one line of why it matters, runs one real request, and shows vesper's own output. The
person presses Enter between stops and answers the gate's questions themselves:

| Stop | Request | What it shows |
|---|---|---|
| 1 Exact, checked | `what is 17.5% of 2480` | a tool, no model, "verified", 434 |
| 2 Why | `:why` on stop 1 | the decision explained from its stored row |
| 3 Asked first, then undone | `make a folder called Reports in <scratch>`, then `vesper undo` | the gate shows the exact change; undo puts it back |
| 4 An exact edit | a fixture `budget.xlsx`: `set B3 to 45 in <scratch>\budget.xlsx`, then undo | the cell changed, checked against the backup, restored byte for byte |
| 5 Private stays here | a sentence with a made-up card number, asked as a question | the gate rates it CRITICAL: nothing is sent; answered locally or refused, said why |
| 6 No pretending | `book me a flight to Goa` | the wish list, never a model's claim it was done |
| 7 The receipt | `vesper trace <stop 3> --receipt` | what ran, what changed, what left the machine (nothing), the way back |
| 8 (when the local model is installed) | a short question | answered on this machine, marked local |

`vesper demo --check` runs the same stops unattended (`--yes` covers stops 3 and 4, which ask
first; nothing in the demo always asks), verifies each stop's outcome by its trace row and its
files, prints a pass/fail line each, and exits non-zero on any failure: the CI job's check.

**Its requests stay out of the owner's measurements**: entry point `demo` (a fixed entry point,
`SURFACES` row: a terminal, so the person may confirm), counted with vesper's own commands in
`vesper usage`, `metrics`, the held-out sampler and conversation memory, never as daily use; its
scratch folder joins `data/` retention; forget and purge reach its rows as any other.

### 3.6 Seeing everything outside the folder (`vesper setup --outside`)

Vesper keeps almost everything in its folder. What it may place elsewhere, each only after the
person typed a command: secrets in Windows Credential Manager, the browser host's registry
values, the sign-in start entry, the coding agent's copies in `%LOCALAPPDATA%\vesper\agents`,
the VS Code extension, a Tailscale serve rule. `--outside` lists what exists now (names only,
never a value) with the command that removes each. Nothing is removed by it. Uninstalling is
then: those commands, and deleting the folder.

## 4. Where it is tested

- **Unit tests** (no network): the manifest's pins agree everywhere (3.1); the plan for every
  profile and hardware shape (no NVIDIA card, a 2 GB card with an old driver, 8 GB RAM, a full
  disk, a OneDrive folder); a download whose hash or size is wrong leaves nothing behind;
  resume; an archive with `..` or an absolute path is refused; no terminal and no `--yes`
  fetches nothing; `--outside` finds each kind in a scratch home and prints no value.
- **The demo** runs in the test suite against a scratch home and the stand-in vault (`--check`,
  offline), every stop verified.
- **A new CI job, `first-run`** (windows-2022, on PRs that touch setup, the demo or
  `pyproject.toml`, and weekly): a fresh checkout, `.\setup.ps1 -Profile minimal -Yes`, then
  `vesper demo --check`, timing each step. Weekly it runs `standard` with the CPU model too, and
  stop 8. The existing `gates` job switches its own downloads to `vesper setup`, so the script
  CI depends on is the script users run.
- **One real run on this laptop** from a fresh clone in a git-ignored folder inside the
  repository, timed, and removed after.
- `vesper eval` (the golden set) is unaffected: nothing here changes routing. It is run anyway
  before each PR, with the attack suite.

## 5. The README and the release

- The quick start becomes three lines: clone, `.\setup.ps1`, `vesper demo`. The manual steps move
  into a collapsed "by hand" section.
- **An animated picture of the demo** at the top: drawn from the demo's own output (terminal
  frames rendered with Pillow, deterministic), under 500 KB for the repository's hook.
- **A release kit** (`CHANGELOG.md`, version 0.1.0 in `src/vesper/__init__.py`, release notes):
  prepared in a PR. **Tagging and publishing the release, and any post about it, are the
  owner's.**

## 6. Decisions (delegated, recorded)

| # | Decision | Chosen | Why |
|---|---|---|---|
| D1 | How GitHub-hosted programs are fetched | `vesper setup` with `httpx`, pinned SHA-256 and size, outside the request path | the gate's refusal of GitHub's signed redirect stays; setup sends nothing about the person (precedent: `embed.download`, CI) |
| D2 | A remote one-liner | none | a reviewed local script is the safer habit, and git is needed to update anyway |
| D3 | Installing Python | `winget`, only when asked or with `-Yes` | no administrator rights; the official package |
| D4 | The default profile | `standard`: the local model sized to the machine, CPU build without a usable NVIDIA card | keyless questions need a model; the CPU build is 48 MB |
| D5 | Q4 or IQ3 | Q4_K_M unless the machine has less than 12 GB RAM and no usable card, then IQ3_M | `local_llm.Limits` refuses to start with under 1.5 GB RAM left; the smaller file leaves more |
| D6 | LibreOffice | `full` only | 1.6 GB, and only `doc.convert` needs it |
| D7 | The demo's entry point | `demo`, a terminal surface, never daily use | the owner's numbers must not count a tour |
| D8 | Wake word for others | not shipped: the owner's wake-word models are private files. The page's microphone button works without one | a public wake word is a later decision |

## 7. Order of work: three pull requests, stacked

1. **`first-run`**: this plan; `core/components.py`, `core/machine.py`, `cli/setup.py`
   (`setup`, `--plan`, `--status`, `--verify`, `--outside`, `--local-model`), `setup.ps1`, the
   no-model sentence, their tests; one real run from a fresh clone, measured.
2. **`first-run-demo`**: `cli/demo.py`, the `demo` entry point in every list, the fixtures, the
   tests; `--check`.
3. **`first-run-ci`**: the `first-run` CI job, the `gates` job on `vesper setup`, the README's new
   quick start and its animated picture, the release kit.

Each passes the full test suite, `vesper eval`, the attack suite and `vesper capabilities check`
before it opens, and records its measurements in `documents/first-run.md` (the handover).

## 8. Risks

| Risk | Handling |
|---|---|
| PowerShell's execution policy refuses the script | the README's `-ExecutionPolicy Bypass -File` line; the policy is never changed |
| A CUDA driver too old for the CUDA 12.4 build | `nvidia-smi`'s CUDA version read first; else the CPU build |
| Antivirus or SmartScreen holds a downloaded program | the hash check fails or the file is missing: said with what happened, never retried silently |
| Hugging Face or GitHub slow or refusing | resumable, one retry per file, then a clear stop; nothing half-installed is used |
| A user without git (a ZIP download) | setup works; `-Update` says it needs a clone |
| The demo depends on a capability that is set aside | `--check` fails and names it; the demo skips that stop when run by a person, saying why |
| Disk too small | the plan shows the space before asking; refused below the total plus 1 GB |
