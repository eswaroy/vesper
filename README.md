# vesper

A personal capability router over deterministic tools, OS actions and a tiered model pool, with learned verification and two self-extension loops.

- **Design:** [`documents/personal-ai-layer-complete-plan.md`](documents/personal-ai-layer-complete-plan.md)
- **Execution plan:** [`documents/vesper-build-plan.md`](documents/vesper-build-plan.md)
- **Environment findings:** [`documents/week0-spike-results.md`](documents/week0-spike-results.md)

**Status:** Phase 0 — foundation.

## Setup (Windows)

All dependencies are project-local: Python packages in `.venv/`, standalone programs in `tools/`. Nothing is installed system-wide.

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev,tools]"
.venv\Scripts\pre-commit.exe install
```

LibreOffice is unpacked into `tools/libreoffice/` — see the spike results for the verified install steps.

## API keys

Keys live in Windows Credential Manager — never in files, environment variables, or chat. Run these in **PowerShell or the VS Code terminal** (hidden input needs a real console):

```powershell
.venv\Scripts\vesper.exe secrets set gemini_api_key   # paste the key; input is hidden
.venv\Scripts\vesper.exe secrets set groq_api_key
.venv\Scripts\vesper.exe secrets list                 # names only, never values
.venv\Scripts\vesper.exe secrets rm groq_api_key      # asks before deleting
```

## Everyday commands

```powershell
.venv\Scripts\vesper.exe --version     # the CLI
.venv\Scripts\python.exe -m pytest     # tests
.venv\Scripts\ruff.exe check .         # lint (includes the guardrail bans)
.venv\Scripts\pre-commit.exe run --all-files
```

## Layout

Python code lives in `src/vesper/`, following section 37 of the plan. Only the folders the current phase needs exist.

| Path | Holds | In git |
|---|---|---|
| `src/vesper/` | Application code | yes |
| `tests/` | Tests | yes |
| `documents/` | Plans and findings | yes |
| `.claude/skills/` | Guardrails and build skills | yes |
| `data/` | Live data — local disk only, never cloud-synced | **no** |
| `exported_data/` | Private chat-history exports | **no** |
| `tools/` | Local programs (LibreOffice) | **no** |
| `.venv/` | Python environment | **no** |
