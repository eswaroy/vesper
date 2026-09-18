# vesper — Personal AI Layer

> A personalised capability router over deterministic tools, OS actions, and a tiered model pool, with learned verification and two self-extension loops.

Not a chatbot, not an LLM wrapper, not a model router. Models are one of three execution backends. The system's job is resource allocation, execution, verification, and self-extension.

**Full plan:** `documents/personal-ai-layer-complete-plan.md`
**Skills:** `.claude/skills/` — see `.claude/skills/README.md` for the routing table.

---

## Load `vesper-guardrails` before any substantive work here

It carries the nine invariants, the banned-work list, phase-order discipline, latency budgets, and the stop-and-ask triggers. Then load the task-specific skill from the routing table.

## The short version — nine invariants

1. **Instrument before you build** — untraced code does not ship
2. **Verifier before router** — quality is bounded by verification, not routing
3. **Least powerful sufficient technology** — deterministic > discriminative > small generative > frontier
4. **One contract for everything executable** — classes differ only in their handler
5. **Nothing on the always-run path exceeds 50ms or invokes a generative model**
6. **Every mutation is reversible or confirmed** — no exceptions, no remembered choices for irreversible ops
7. **Generated code is untrusted** until sandboxed, tested, and human-approved
8. **Measure or do not ship** — no change lands without a golden-set number
9. **The factory generates capabilities, never core logic** — permanent boundary

## Environment

- Windows 11, Python 3.12, **orchestrator runs Windows-native** (ACTIONs need COM, app launching, Task Scheduler)
- Docker/WSL2 exists **only** as the sandbox for untrusted code — do not invert this
- SQLite + sqlite-vec + FTS5 for traces, cache, corpus, jobs
- `ruff`, `pytest`, `pre-commit`
- **All dependencies are project-local**: Python packages in `.venv/` (always run `.venv/Scripts/python.exe`), standalone programs in `tools/` (LibreOffice at `tools/libreoffice/`). Never install system-wide. FFmpeg and pandoc come from `.venv/` packages, not `PATH`
- **AI providers:** Google AI Studio (Gemini API) primary, Groq fallback — free tiers, therefore NORMAL-sensitivity content only (see `privacy-egress`). Models `gemini-3.5-flash-lite` and `openai/gpt-oss-120b` were chosen by measurement (`documents/provider-benchmarks.md`); change them only in `src/vesper/core/provider_config.py`, with a new measurement, and never to an alias like `*-latest`
- **Every model call goes through `core/providers.stream_chat`**, which runs the egress gate before any network I/O. Never call a provider API any other way
- **`vesper ask` traces:** one parent row per request (tokens, cost, full `output_text`) plus one child row per provider attempt (no tokens/cost). Request-level metrics filter `parent_id IS NULL`
- **Secret names:** `gemini_api_key` (Google AI Studio) and `groq_api_key`. Stored with `vesper secrets set <name>` in Windows Credential Manager. Code gets them only via `SecretsVault.require([...])` as `SecretValue` objects — call `.reveal()` only at the HTTP-client boundary. Never read keys from env vars, files or arguments, and never ask the user to paste a key into chat
- `exported_data/` holds private chat-history exports: gitignored, never read into prompts, never sent to any API. **Never print their content** — inspect structure with counts, keys and types only. Tests use `tests/bootstrap_fixtures.py`, never real exports
- **History is imported** with `vesper import claude` and `vesper import chatgpt` (4,154 questions: 615 from Claude, 3,752 from ChatGPT, Jan 2024 – Sep 2026). Imported traces are `is_bootstrap = 1`: label sources and gap evidence, never part of live metrics
- **Embeddings are local**: `vesper.triage.embed.BgeSmallEmbedder` (bge-small-en-v1.5, pinned revision, hash-verified, `tools/models/`). English-only
- **Task analysis:** `vesper analyze tasks` prints content-free numbers; keywords and example questions go only to `data/reports/` (private, gitignored). **Do not read those reports or run `--show-keywords` unless the user asks** — content-free findings live in `documents/bootstrap-analysis.md`
- **Sandbox:** capability code runs out of process only through `vesper.safety.sandbox.run_in_sandbox`. Untrusted or `generated` code is refused until the Phase 7 Docker backend exists; the pass-through backend runs reviewed `vesper.capabilities.` code with a timeout and is **not** a security boundary. Never bypass it with a direct `subprocess` call for capability code
- **Capabilities:** one YAML spec per capability under `src/vesper/capabilities/specs/{tools,actions,composites}/`, validated by `vesper.capabilities.spec` (structural, pure) and loaded by `vesper.capabilities.loader` (filesystem and imports). Run **`vesper capabilities check`** before committing a spec — it is exactly what the registry does at startup. **A spec and its handler land in the same commit**; a spec whose entrypoint does not import fails startup. Write specs with the `capability-authoring` skill
- **Registry:** `vesper.capabilities.Registry.load()` validates everything at startup and refuses to serve a set with any problem — a half-loaded registry shows up as a bad route, not an error. `available(offline=, sensitivity=, secrets_present=)` is the filtered view; `registry.match(vector)` ranks intent (it takes the **triage vector**, never re-embedding). Intent vectors are cached in `data/capability_vectors.sqlite` by content hash: index build is 319 ms cold, 1 ms warm. Inspect matching with `vesper capabilities match "<request>"`
- **Resolver:** `vesper.core.resolver.Resolver(registry).resolve(text, vector, offline=, sensitivity=, secrets_present=)` returns a `Resolution` verdict — DISPATCH, CLARIFY, MULTI_STEP, NO_CAPABILITY or UNAVAILABLE — plus the trace columns. Thresholds are **measured, not the plan's**: floor **0.76**, direct 0.80, gap 0.05 (the plan's 0.55 / 0.15 fail with bge-small). The floor moved from 0.70 on 2026-09-18 after measuring 400 random questions from the imported history: at 0.70, **18.5% of ordinary questions produced a clarification**, against 4.2% at 0.76, with no loss of dispatches or recall. 0.78 and 0.80 were rejected for collapsing the clarify band. **Close calls are never guessed**: the person picks from the top three. Change thresholds only in the `Thresholds` dataclass, with a golden-set number
- **Executor:** `vesper.core.executor.Executor(...).execute(spec, params)` validates parameters (path parameters must be absolute), checks preconditions, runs the handler through the sandbox or in process, verifies, retries only repairable verifier failures (at most twice), and returns an `Execution` with trace fields and one child record per attempt. **Tools write only inside `data/runs/<run id>/attempt-<n>/`**; an output path outside it fails the run. Phase 1 refuses ACTION, MODEL and COMPOSITE capabilities. Programs are resolved through `core/binaries.KNOWN_BINARIES`, never `PATH`. `vesper.capabilities` exports load lazily because every sandboxed call imports that package in a fresh process
- **Workspace and composites:** a COMPOSITE runs through `vesper.core.composite.CompositeRunner`, never the executor. `plan_composite` validates the whole chain before anything runs (refs, types, cycles, and a composite may not understate its side effects). Artifacts are typed and bound once; a checkpoint is written after every step under `data/tasks/<task id>/`; rerunning a task id resumes and refuses if its inputs or input files changed. **Files reach a folder the person chose only through `workspace.deliver`, which never overwrites.** Rules: `orchestration` skill
- **Local services:** a capability that needs a long-running program declares `service_available: <name>`; `core/services.py` starts it **in vesper's own process**, never inside a sandboxed handler (a handler-started service would hold the sandbox's pipes open, and a timeout kills the handler's whole process tree). `doc.convert` uses the LibreOffice listener (`office`): ~0.5 s per conversion against ~4 s cold. **One-off `soffice --convert-to` runs must use the separate cold profile** — on the listener's profile it shuts the listener down. `vesper office status|stop`
- **Phase 1's six tools are built** (step 7), each with a spec, a handler, its own checks and a measured `cost_model`: `doc.convert` (509/789 ms), `pdf.extract_text` (264/298), `docx.create_from_markdown` (486/701), `text.diff_and_merge` (107/131), `code.context_bundle` (723/812), `env.diagnose_error` (86/95 with a package probe, 2 ms for file-only signatures). `env.diagnose_error` is the **only** capability with `sandbox: false` — the sandbox strips the environment and the environment is what it diagnoses — and it diagnoses, never fixes: fix commands are returned as text and never run. Its rules are pinned by a test
- **A typed request is the whole path**: `vesper "convert report.pdf to word"` (no subcommand) resolves, fills parameters **by rule** (`core/parameters.py`; a property's `source:` in the spec, or inferred from `format`/`enum`), executes, verifies and writes one trace row — with **zero model calls**. It asks rather than guesses: a path not on disk, two possible target formats, or two capabilities within the gap all come back as questions. Close calls go to the disambiguator, which in Phase 1 is **the person** (top three, `resolution_path=clarify`); with no terminal it declines rather than choosing. The resolver's vector is handed to the trace writer, so live traces are searchable without a second embedding
- **`vesper eval` is the number invariant 8 means.** 55 hand-verified requests in `src/vesper/eval/golden/phase-1.yaml`, **paraphrased from the imported history**: routing shape kept, every private detail dropped, provenance a content-free cluster tag. Baseline 2026-09-18 — routing 92.7%, recall@1 95.1%, **false dispatch 0.0%**, refusal 85.7%, 14/14 executed and verified, parameters filled from the request alone 100%, 0 model calls (`documents/golden-set-phase-1.md`). It exits 1 only on a *wrong* decision; asking to clarify is designed behaviour, and an entry listed under `known_misses` is counted and printed but does not gate. **Do not tune thresholds or intent examples against it** — it is the instrument, and there is no held-out slice until Phase 6
- **Verification:** one engine for every class — `vesper.verify.verify(spec, result, params)` runs the spec's `verifier` list and returns a `Verification`; `verify.next_action(...)` decides repair / escalate / surface. **`BROKEN` (a check that raised) is never a pass and never escalates** — it means our code is wrong. Write checks with the `verifier-authoring` skill; a check lands in the same commit as the capability that needs it
- **The starter twelve changed on 2026-09-16**: all four allowed bootstrap swaps are spent, recorded in `documents/starter-twelve-swaps.md` with binding spec rules for `env.diagnose_error`. The current twelve is the table in `capability-authoring` §7, not the plan's §33 list. Anything beyond the twelve needs gap-detector evidence; the record keeps a ranked watch list
- **Redaction covers secret-named assignments** (`ADMIN_PASSWORD=…`, `"client_secret": "…"`) as well as key formats and connection strings: keep the name, drop the value. Found because a pasted env file reached the trace store unmasked; the 125 affected rows were forgotten, the database vacuumed and both exports re-imported on 2026-09-16. When verifying a store, scan rows, not raw file bytes: overflow-page pointers glue text together and produce false matches. **`find()` and `redact()` must stay idempotent** — a pattern that matches its own `[REDACTED:...]` marker makes every audit of redacted text fail on clean input; there is a test per pattern
- Week 0 measurements and tool findings: `documents/week0-spike-results.md`
- Training on free Kaggle T4 (30 GPU-hr/week); Colab for interactive only
- `data/` is gitignored and stays on local disk: live SQLite files never sit in a Drive- or OneDrive-synced folder (sync corrupts databases mid-write); Drive receives snapshots only. Secrets live in Windows Credential Manager via `keyring`, never in specs, traces, or git

## Repo layout

Fixed in section 37 of the plan: `core/` `capabilities/` `triggers/` `triage/` `safety/` `verify/` `memory/` `jobs/` `factory/` `training/` `eval/` `cli/` `api/`. New subsystems go inside this tree, not beside it.

- **Python code lives under `src/vesper/`** (src layout): the section 37 folders are subpackages, e.g. `src/vesper/memory/traces.py`. `tests/`, `documents/`, `data/`, `manifests/` stay at the repo root.
- **Create a folder only when the current phase needs it.** Phase 0 added `core/ memory/ safety/ cli/ triage/`; Phase 1 adds `capabilities/`, then `verify/`.
- **Run:** `.venv/Scripts/python.exe -m pytest` · `.venv/Scripts/ruff.exe check .` · `.venv/Scripts/pre-commit.exe run --all-files`
- **Ruff encodes guardrails** (`pyproject.toml`): banned `os.remove`/`shutil.rmtree` (use send2trash), `os.system`, `shell=True`, `eval`, programs resolved from `PATH`, `print` outside `cli/`, Windows-only modules outside `capabilities/actions/`. Never silence one with `noqa` without a written reason on the same line.
- **Pre-commit blocks** Google AI Studio and Groq API keys, private keys, files over 500 KB, and anything under `exported_data/ data/ tools/ .venv/`.

## Three reflexes

- **Never guess a file path.** Wrong path plus write equals destroyed file. Ask instead.
- **When classifying sensitivity or side effects, over-classify.** The asymmetry is total.
- **Before adding a model call, name the row of the technology decision table that justifies it.** If none does, it is a tool, a rule, or a linear head.
