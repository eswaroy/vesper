# vesper — state of the build after Phases 0 and 1

*Written 2026-09-18, at the end of Phase 1. This is the handover document: everything a
new session needs to know before starting Phase 2, including the decisions whose reasons
are not visible in the code and the mistakes that are worth not repeating.*

**Read this together with `CLAUDE.md`** (the standing rules, which win wherever the two
differ) and `.claude/skills/vesper-guardrails/SKILL.md` (invariants, banned work,
phase-order discipline). The full design is `documents/personal-ai-layer-complete-plan.md`;
the phase tables are in `documents/vesper-build-plan.md`.

---

## 1. What vesper is, in one paragraph

A personal capability router. A typed request is resolved to **one capability** —
a deterministic TOOL, an OS ACTION, or a MODEL call — then executed, verified, and
traced. Models are one of three execution backends, never the default. The system's job
is resource allocation, execution, verification and self-extension. It runs
Windows-native on the owner's machine (eswaroy / `eswaroy/vesper`), because the things it
does that a hosted chat cannot — reading which interpreter is active, which process holds
a port, what is actually in a folder — require being *there*.

**The nine invariants** (short forms; full text in the guardrails skill):

1. Instrument before you build — untraced code does not ship.
2. Verifier before router — quality is bounded by verification, not routing.
3. Least powerful sufficient technology — deterministic > discriminative > small
   generative > frontier.
4. One contract for everything executable — classes differ only in their handler.
5. Nothing on the always-run path exceeds 50 ms or invokes a generative model.
6. Every mutation is reversible or confirmed.
7. Generated code is untrusted until sandboxed, tested and human-approved.
8. Measure or do not ship — no change lands without a golden-set number.
9. The factory generates capabilities, never core logic.

---

## 2. Where the build stands

| Phase | Status | Exit criterion |
|---|---|---|
| **0 — Foundation and evidence** | **Complete** | Every request is logged, and a ranked list of real task clusters exists ✅ |
| **1 — Capability spine and first measurement** | **Complete** | `vesper "convert report.pdf to word"` works end to end, verified, zero model calls ✅ — and `vesper eval` prints a number ✅ |
| 2 — Safety, actions and daily use | **next** | `vesper "organise my downloads by type and date"` works, confirms, is fully undoable — and vesper is the owner's default tool for conversion and file organisation |

At the end of Phase 1: **907 tests passing**, 3 skipped (they need live providers or the
real Credential Manager), ruff clean, 6 capability specs valid, branch `phase-1` merged
to `main`.

---

## 3. Environment and hard rules

These are not preferences. Breaking one has already caused a real problem at least once.

- **Windows 11, Python 3.12**, orchestrator runs Windows-native. Docker/WSL2 exists
  *only* as the future sandbox for untrusted code (Phase 7) — never invert this.
- **All dependencies are project-local.** Python packages in `.venv/` (always invoke
  `.venv/Scripts/python.exe`), standalone programs in `tools/` (LibreOffice at
  `tools/libreoffice/`, models at `tools/models/`). **Never install system-wide.**
  FFmpeg and pandoc come from `.venv/` packages, not `PATH`.
- **Programs are resolved through `core/binaries.py::KNOWN_BINARIES`, never `PATH`.**
  Ruff enforces this (`S607`), along with bans on `os.remove`/`shutil.rmtree` (use
  send2trash), `os.system`, `shell=True`, `eval`, `print` outside `cli/`, and Windows-only
  modules outside `capabilities/actions/`. Never silence one without a written reason on
  the same line.
- **Secrets** live in Windows Credential Manager via `keyring`. Names: `gemini_api_key`,
  `groq_api_key`. Code obtains them only through `SecretsVault.require([...])` as
  `SecretValue`, and `.reveal()` is called only at the HTTP-client boundary. **Never read
  a key from an env var, a file or an argument, and never ask the owner to paste one into
  a chat.**
- **`exported_data/` is private**: gitignored, never read into a prompt, never sent to any
  API, contents never printed. Inspect structure with counts, keys and types only. Tests
  use `tests/bootstrap_fixtures.py`, never real exports.
- **`data/reports/` is private** (task-analysis output with keywords and examples). Do not
  read it or run `--show-keywords` unless the owner asks. Content-free findings belong in
  `documents/bootstrap-analysis.md`.
- **`data/` is gitignored and stays on local disk** — live SQLite files must never sit in
  a Drive- or OneDrive-synced folder (sync corrupts databases mid-write).
- **Nothing private is committed.** Names, emails, employers, project names, absolute user
  paths and domain specifics never enter a committed file. Committed documents carry
  content-free numbers; the golden set carries *paraphrases*.
- **Pre-commit blocks** provider keys, private keys, files over 500 KB, and anything under
  `exported_data/ data/ tools/ .venv/`.
- `run.txt` at the repo root is the owner's own scratch file: **intentionally uncommitted,
  leave it alone.**

**Commands**

```powershell
.venv\Scripts\vesper.exe "convert report.pdf to word"   # the thing itself
.venv\Scripts\vesper.exe eval                           # the golden-set number
.venv\Scripts\vesper.exe capabilities check             # what the registry does at startup
.venv\Scripts\python.exe -m pytest                      # 907 tests
.venv\Scripts\ruff.exe check .
.venv\Scripts\pre-commit.exe run --all-files
```

---

## 4. Phase 0 — what exists and why

### 4.1 Trace store (`memory/traces.py`, `memory/schema.py`, `memory/sqlite.py`)

SQLite + sqlite-vec + FTS5, the full section-14 schema including `propensity` and
`is_shadow` (both needed later and impossible to reconstruct afterwards). Writes go
through an **async writer thread**; the request path never blocks on tracing and tracing
must never break a request.

- **Layout per request:** one parent row (the request and its outcome) plus one child row
  per attempt. Child rows carry no tokens or cost, so summing cost never double counts.
  **Request-level metrics must filter `parent_id IS NULL`.**
- **Redaction runs on every write** (`safety/redaction.py`), before truncation and hashing.
- **Embeddings:** `TraceWriter.submit(record, vector=..., vector_model=...)` stores a
  vector the caller already has — the resolver embeds every request to route it, so the
  typed path hands that vector over and live traces are searchable immediately.
  `TraceStore.embed_pending(embedder)` is the resumable backfill for everything else
  (notably `vesper ask`, which computes no vector of its own).
- **`flush()` means everything queued is durable**, including vectors. It did not, once:
  rows were written and the flush returned while vectors were still pending, so a reader
  could see a row as unembedded and race the writer. Inserts and their vectors are now
  written together, before anything later in the batch is handled.
- A vector whose width does not match the store is **dropped and counted**, never raised:
  the row still lands and the backfill can fix it later.

### 4.2 Instrumentation — `vesper ask` (`core/orchestrator.py`, `core/cascade.py`, `core/providers.py`)

The wrapper that made logging real from day two. Providers: **Google AI Studio
(`gemini-3.5-flash-lite`) primary, Groq (`openai/gpt-oss-120b`) fallback**, both chosen by
measurement (`documents/provider-benchmarks.md`); change them only in
`core/provider_config.py`, with a new measurement, and never to an alias like `*-latest`.

- **Every model call goes through `core/providers.stream_chat`**, which runs the egress
  gate before any network I/O. There is no other legitimate path to a provider API.
- Free tiers mean **NORMAL-sensitivity content only**. The gate refuses credentials, card
  / Aadhaar / PAN / SSN numbers, email addresses and phone numbers (exit code 3, nothing
  sent). It cannot yet recognise private matters written in plain words.
- `vesper rate good|bad` records explicit feedback on a trace.

### 4.3 Cold-start bootstrap (`memory/bootstrap/`)

`vesper import claude` and `vesper import chatgpt` turn the owner's exports into traces
with `is_bootstrap = 1`. **4,367 questions** (615 Claude, 3,752 ChatGPT), January 2024 –
September 2026; **4,030 distinct** (the rest are exact repeats), and 4,154 carry words and
are what the task analysis clusters. *(Corrected 2026-09-18: this line first said 4,154
questions, which is the analysed subset, not the import.)* Bootstrap traces are label sources and gap evidence; they are **never**
part of live metrics.

Parser lessons worth keeping:

- ChatGPT conversations are a **graph, not a list**. Walking direct children marked 329
  questions unanswered; the fix is to walk reply chains through `thoughts` and
  `reasoning_recap` nodes.
- Node ids repeat across branched chats, so message ids are `f"{conversation_id}/{node_id}"`.
- A reply can begin with a `tool` node, so `REPLY_ROLES = {"assistant", "tool"}`.

### 4.4 Bootstrap analysis (`memory/bootstrap/analysis.py`, `cli/analyze.py`)

`vesper analyze tasks` clusters the imported traces (bge-small embeddings, HDBSCAN,
c-TF-IDF keywords) into a ranked list of real task clusters. **It prints content-free
numbers only**; keywords and example questions go to `data/reports/` (private). This is
the evidence base for the starter-twelve swaps.

### 4.5 Secrets and redaction (`safety/secrets.py`, `safety/redaction.py`)

Redaction covers key formats, connection strings **and secret-named assignments**
(`ADMIN_PASSWORD=…`, `"client_secret": "…"` — keep the name, drop the value).

Two incidents shaped it:

- A pasted `.env` file reached the trace store unmasked. 125 affected rows were forgotten,
  the database vacuumed, both exports re-imported (2026-09-16), and the owner was advised
  to rotate the leaked password.
- **When verifying a store, scan rows, not raw file bytes** — overflow-page pointers glue
  text together and produce false matches.
- **`find()` and `redact()` must stay idempotent.** A pattern that matches its own
  `[REDACTED:…]` marker makes every audit of redacted text fail on clean input. This was
  fixed once for assigned secrets and again for connection strings; there is now a test
  per pattern.

### 4.6 Sandbox interface (`safety/sandbox/`)

Contract plus a **pass-through** runner that executes reviewed `vesper.capabilities.` code
in a separate process with a timeout. It is **not a security boundary**; untrusted or
`generated` code is refused until the Phase 7 Docker backend exists. Never bypass it with
a direct `subprocess` call for capability code.

### 4.7 Embeddings (`triage/embed.py`)

`BgeSmallEmbedder` — bge-small-en-v1.5, ONNX, CPU, pinned revision, hash-verified,
downloaded once into `tools/models/`. English-only. `embed(texts)` takes a **sequence** and
returns a list of vectors; the store's width is 384.

---

## 5. Phase 1 — the capability spine

Built in the order invariant 2 demands: **verifier → registry → resolver → executor**.

### 5.1 CapabilitySpec and loader (`capabilities/spec.py`, `capabilities/loader.py`)

One YAML spec per capability under `capabilities/specs/{tools,actions,composites}/`.
`spec.py` is structural and pure and **reports every problem together**; `loader.py` does
the filesystem and imports. The loader rejects duplicate YAML keys, and a smoke-test
fixture may be a file *or* a directory.

Schema keys worth knowing (all validated — a typo in one is a startup error, because a
silent typo disables the behaviour it names):

- `format:` — `file-path`, `dir-path`, `glob`, `url`, `date`, `duration`
- `must_exist:` — only with a path format
- **`source:`** — where a parameter's value comes from when a person types a request:
  `request_text`, `working_directory`, `path_in_request`, `format_in_request`
- **`display:`** — how an output field reads when shown to a person: `paragraph`,
  `statements`, `commands`
- An optional input property **must** have a default, or the extractor would have to
  invent one.

**`vesper capabilities check` is exactly what the registry does at startup.** Run it
before committing a spec. **A spec and its handler land in the same commit**; so does a
check and the capability that needs it.

### 5.2 Registry and intent index (`capabilities/registry.py`, `capabilities/index.py`)

`Registry.load()` validates everything and **refuses to serve a set with any problem** — a
half-loaded registry shows up as a bad route, not an error. `available(offline=,
sensitivity=, secrets_present=)` is the filtered view. `registry.match(vector)` ranks
intent and takes the **triage vector**; it never re-embeds.

- Intent vectors are cached in `data/capability_vectors.sqlite` **by content hash**. An
  mtime+size fingerprint missed a same-size edit once; there is a regression test.
- Index build: **319 ms cold, 1 ms warm.** Ranking: 0.06 ms at 12 capabilities, 2.4 ms at 200.
- Startup refuses **colliding triggers**: a trigger that fires on another capability's
  examples is rejected, because a trigger skips every threshold. This caught a real
  collision (`docx.create_from_markdown`'s first trigger fired on doc.convert's "turn the
  docx into a pdf").
- `vesper capabilities match "<request>"` prints the raw index — scores only, no
  thresholds, nothing executed. It is the instrument for threshold work.

### 5.3 Resolver (`core/resolver.py`)

`Resolver(registry).resolve(text, vector, offline=, sensitivity=, secrets_present=)` →
`Resolution` with a verdict: **DISPATCH, CLARIFY, MULTI_STEP, NO_CAPABILITY, UNAVAILABLE**,
plus the trace columns (`matched_capability`, `match_score`, `match_runner_up`,
`match_gap`, `resolution_path`, `propensity`).

**Thresholds are measured, never the plan's** (the plan's 0.55 / 0.15 fail with bge-small):

| Threshold | Value | Why |
|---|---|---|
| floor | **0.76** | Below it, no capability. Raised from 0.70 on 2026-09-18 — see below |
| direct | 0.80 | At or above, with a clear gap, dispatch without asking |
| gap | 0.05 | The lead over the runner-up that counts as clear |

**The floor decision (2026-09-18).** Measured on 400 random questions from the imported
history — the real distribution, not the golden set. At 0.70, **18.5% of ordinary
questions produced a clarification**; at 0.76, 4.2%, with the dispatch rate unchanged and
golden-set recall@1 unchanged (the true positives below 0.80 arrive by *trigger*). 0.78
and 0.80 score better again on the golden set and were **rejected**: they collapse the
clarification band into nothing, and asking is what makes an unusually phrased request
recoverable. Full table in `documents/golden-set-phase-1.md`.

**Close calls are never guessed.** The resolver hands them to a `Disambiguator`; in
Phase 1 that is **the person** (`cli/request.py::AskThePerson`) — the top three, recorded
as `resolution_path=clarify`. With no terminal to ask in (a pipe, a script, a hook) it
declines and the request comes back as a question. Step 4 measured the right capability
inside the top three 90% of the time.

### 5.4 Verifier (`verify/`)

One engine for every class: `verify(spec, result, params)` runs the spec's `verifier` list
and returns a `Verification`; `verify.next_action(...)` chooses ACCEPT, REPAIR, ESCALATE
or SURFACE, with `MAX_REPAIRS = 2`.

- Outcomes: PASSED, FAILED, **BROKEN** (the check itself raised — never a pass, never an
  escalation: it means our code is wrong), SKIPPED.
- A check **returns a result; it does not raise**, and always carries a reason string,
  used verbatim in repair and printed by the trace explorer.
- `verifier_detail` is a structure, not a JSON string (it was double-encoded once).
- 14 checks are registered: `output_matches_schema`, `file_exists`, `output_non_empty`,
  `output_format_matches_extension`, `document_opens`, `output_newer_than_source`,
  `output_differs_from_source`, `extraction_matches_its_summary`,
  `docx_matches_its_markdown`, `diff_or_merge_matches_its_summary`,
  `bundle_contains_no_secrets`, `bundle_lists_every_file_it_contains`,
  `diagnosis_facts_hold`, `diagnosis_is_actionable`.

The pattern that matters: **a check recomputes the claim from the artefact**. "3 pages,
277 characters" is re-derived from the file; a bundle is re-scanned for secrets as a
finished artefact; a diagnosis's facts are re-probed against the machine.

### 5.5 Executor (`core/executor.py`)

`Executor(...).execute(spec, params)`: validate parameters → check preconditions → run the
handler (sandboxed or in process) → verify → retry only *repairable* verifier failures (at
most twice) → return an `Execution` with trace fields and one child record per attempt.

- **Path parameters must be absolute.**
- Preconditions: `file_exists`, `dir_exists`, `binary_available`, `disk_free_mb`,
  `network_available`, `secret_available` (fails closed), `service_available` (starts the
  service).
- **Tools write only inside `data/runs/<run id>/attempt-<n>/`**; an output path outside it
  fails the run, and a reused run id is refused.
- Statuses: SUCCEEDED, VERIFICATION_FAILED, UNVERIFIED, PRECONDITION_FAILED,
  INVALID_PARAMS, FAILED, TIMED_OUT, CRASHED, REFUSED.
- Phase 1 refuses ACTION, MODEL and COMPOSITE (composites go to the CompositeRunner).
- `vesper.capabilities` exports load lazily (PEP 562) because **every sandboxed call
  imports that package in a fresh process** — eager imports cost ~107 ms per call.
- Measured: sandboxed p50 **142 ms**, in-process **2.6 ms**.

### 5.6 Workspace and composites (`core/workspace.py`, `core/composite.py`)

Typed artifacts, each name bound once; whole-value `$ref` resolution with type checks;
atomic checkpoints with SHA-256 per file artifact; large values spill to files; sensitivity
only rises. `plan_composite` validates the entire chain before anything runs (refs, types,
cycles, and a composite may not understate its side effects). `CompositeRunner` runs in
dependency order, checkpoints after every step under `data/tasks/<task id>/`, resumes on a
repeated task id and **refuses if inputs or input files changed**.

**Files reach a folder the person chose only through `workspace.deliver`, which never
overwrites**: a taken name becomes `report (1).docx`, created exclusively.

Measured: plan validation 0.014 ms, checkpoint 0.85 ms, runner overhead 11 ms.

### 5.7 Local services (`core/services.py`, `core/office_client.py`)

A capability needing a long-running program declares `service_available: <name>`;
`core/services.py` starts it **in vesper's own process, never inside a sandboxed handler**
— a handler-started service would hold the sandbox's pipes open, and a timeout kills the
handler's whole process tree.

`doc.convert` uses the LibreOffice listener on pipe `vesper_office`: **~340 ms warm against
~3,900 ms per-call cold**. The UNO client runs under LibreOffice's bundled Python
(`tools/libreoffice/program/python.exe`). **A one-off `soffice --convert-to` must use the
separate cold profile** (`libreoffice-profile-cold`) — on the listener's profile it shuts
the listener down. `vesper office status|stop`.

### 5.8 The six tools

All Phase 1 capabilities are TOOLs. Latencies are end to end through the executor,
including verification.

| Capability | What it does | p50 / p95 | Engine and notes |
|---|---|---|---|
| `doc.convert` | 9 conversion routes between pdf/office/markdown | 509 / 789 ms | pdf→docx **pdf2docx** (LibreOffice loses tables); md→docx/html/odt **pandoc** (`--standalone`, or HTML comes out as a fragment); office formats via the **listener**, with a cold fallback |
| `pdf.extract_text` | text + **form fields with the page each sits on** | 264 / 298 ms | pymupdf (import as `pymupdf`, never the deprecated `fitz`). A PDF with no text layer anywhere is **refused**, naming OCR in Phase 4; a partly scanned one succeeds and names the scanned pages |
| `docx.create_from_markdown` | Word file from markdown **text**, not a file | 486 / 701 ms | pandoc. The common case: the markdown was written in the conversation and never became a file |
| `text.diff_and_merge` | unified diff, or **diff3 three-way merge** | 107 / 131 ms | stdlib `difflib`. Conflicts are **marked, never guessed** |
| `code.context_bundle` | a project as one pasteable markdown file | 723 / 812 ms | `.gitignore` via **pathspec**, deny list, credential files skipped **before being read**, everything else through the Redactor, bundle re-scanned afterwards |
| `env.diagnose_error` | diagnoses a pasted environment error from **this machine** | 86 / 95 ms (2 ms for file-only signatures) | Nine signatures. **Not sandboxed** — see below |

**`env.diagnose_error` carries binding rules** from `documents/starter-twelve-swaps.md`,
pinned by a test so a later edit cannot quietly drop one:

- **Triggers first** — pasted tracebacks embed far from short phrasings (43 embedding
  matches against 126 trigger matches in the corpus), so the error-signature regexes are
  the primary route, not a shortcut.
- **Diagnose, never fix.** Facts come from read-only probes: an interpreter path, a
  `find_spec` probe, a PATH lookup, a socket bind released immediately, and `.git` parsed
  directly (running `git` could reach the network). Fix commands are **returned as text
  and never executed** — running one is ACTION work behind a confirmation gate.
- **`sandbox: false`, and the reason is in the spec**: the pass-through sandbox runs
  handlers in a fresh process with a stripped environment, and the environment is the
  thing being diagnosed. It is the only capability with `sandbox: false`.
- `side_effects: FILESYSTEM_READ`, `requires_network: false`, `max_sensitivity: CRITICAL`
  — a traceback carries usernames, paths and project names, so it stays local.
- Nine signatures: `module_not_found`, `not_recognized`, `port_in_use`, `git_rejected`,
  `path_escape`, `file_not_found`, `permission`, `java_env`, `venv_activation`. Anything
  else returns `unrecognised` and **says so** rather than inventing a cause.
- The commonest corpus case has its own answer: when the package *is* installed, the
  diagnosis points at the **interpreter mismatch** instead of suggesting `pip install` again.

### 5.9 The typed request path (`cli/request.py`, `cli/main.py`, `core/orchestrator.py::run_request`, `core/parameters.py`)

`vesper "convert report.pdf to word"` — no subcommand, because the request is the point.
Stages: 1 intake → 4 sensitivity → 5 session → 6 resolution → 9 parameters → 13 execution
(the executor verifies inside it) → 17 trace. **No model call anywhere on this path.**

`core/parameters.py` fills parameters **by rule**. Where a value comes from is declared in
the spec (`source:`) or inferred from `format`/`enum`; **the extractor contains no
capability id**. Three rules:

- **Ask rather than guess** — every value not found is reported, never invented.
- **A named path must exist** — "convert missing.pdf to word" is a missing parameter, not
  a guess at what was meant.
- **Ambiguity is a miss** — "to word or pdf" comes back as a question; a conjunction after
  a destination keeps counting as one. A source file's own extension is *not* mistaken for
  the destination, so "convert report.pdf to word" stays unambiguous.

Other behaviour: `--dry-run` decides and stops (and the trace records that nothing ran);
`--out DIR` copies results through `workspace.deliver`; exit codes are 0 success,
1 failed, 2 needs input, 4 nothing matched. Output fields render per the spec's `display:`
hint, so a diagnosis reads as prose, facts and suggested commands rather than a dict dump.
`cli/console.py` keeps output printable: content survives a pipe as UTF-8, and vesper's own
wording is ASCII so a legacy code page never mangles it.

### 5.10 Golden set and `vesper eval` (`eval/`, `documents/golden-set-phase-1.md`)

**55 hand-verified requests**, drawn from the imported history and **paraphrased**: the
routing-relevant shape kept, every private detail removed, provenance a content-free
cluster tag. 41 should dispatch, 14 should not, 16 execute for real, 4 are typed exactly
as a person types them (`from_request`, so routing, extraction, execution and verification
are all on the hook).

**Baseline at the end of Phase 1:**

| Metric | Value |
|---|---|
| Routing accuracy | **92.7%** (51/55) |
| Recall@1 | 95.1% (39/41) |
| **False dispatch** | **0.0%** |
| Refusal accuracy | 85.7% (12/14) |
| Asked to clarify | 5.5% |
| Executed and verified | 14/14, end to end 100% |
| Parameters from the request alone | 100% |
| Resolve latency | p50 0.10 ms · p95 0.19 ms |
| Model calls | **0** |

Rules the eval lives by:

- A dispatch to the **wrong** capability and a dispatch when **nothing** should run are
  counted apart from a miss. Wrong execution is worse than no match.
- `vesper eval` exits 1 only on a **wrong** decision. Asking to clarify is designed
  behaviour, and entries listed under `known_misses` are counted and printed but do not
  gate — a gate that is permanently red is a gate people switch off.
- **Do not tune thresholds or intent examples against it.** It is the instrument, and
  there is no held-out slice until Phase 6. The floor change above was justified on a
  *separate* 400-question sample for exactly this reason.
- One recorded known miss: `path-03`, "diff \<path A\> against \<path B\>" scores 0.684 —
  two file paths in one request dilute the embedding, on `text.diff_and_merge`'s canonical
  invocation. The fix is a trigger, which needs corpus evidence rather than golden-set
  evidence.

---

## 6. The starter twelve

The bootstrap analysis spent **all four** allowed swaps on 2026-09-16
(`documents/starter-twelve-swaps.md`, which is binding):

| Out | In | Evidence |
|---|---|---|
| `pdf.merge_split_rotate` | **`code.context_bundle`** | Coding questions overwhelmingly begin by pasting files one at a time |
| `xlsx.read_write_formula` | **`notes.compose`** | — |
| `media.convert` | **`paper.fetch`** | — |
| `app.open` | **`env.diagnose_error`** | **Zero** genuine matches for app.open in 4,154 questions; 126 questions across 42 conversations carry an environment-error signature |

**The current twelve** (the table in `.claude/skills/capability-authoring/SKILL.md` §7 is
authoritative, not the plan's §33 list):

- **Phase 1 (built):** `doc.convert`, `pdf.extract_text`, `code.context_bundle`,
  `docx.create_from_markdown`, `env.diagnose_error`, `text.diff_and_merge`
- **Phase 2:** `fs.search`, `web.fetch_clean`, `paper.fetch`, `fs.organise`
- **Phase 3:** `project.scaffold_docs`, `notes.compose`

Anything beyond the twelve needs gap-detector evidence. The swap record keeps a ranked
watch list (`web.check_links`, `sql.run_scratch`, `math.compute`). Re-measurement after
the swaps: held-out example → own capability top-1 **52% → 61%**.

---

## 7. Mistakes already made — do not repeat these

Each of these cost real time and is now guarded by a test or a rule.

1. **Starting a service inside a sandboxed handler.** The sandbox's pipes stay held open
   and a timeout kills the process tree. Services start in vesper's own process.
2. **Running a cold `soffice --convert-to` on the listener's profile** — it shuts the
   listener down. Use the separate cold profile.
3. **Treating ChatGPT conversations as a list** — they are a graph; 329 questions looked
   unanswered.
4. **A redactor that matches its own mask.** `find()` must be idempotent or every audit of
   redacted text fails on clean input.
5. **Verifying a store by scanning raw file bytes** — overflow pages glue text together
   and fabricate matches. Scan rows.
6. **An mtime+size cache fingerprint** missed a same-size edit. Hash content.
7. **Eager package imports on the sandboxed path** cost ~107 ms per call. Exports are lazy.
8. **`flush()` that did not cover everything queued** let a reader race the writer.
9. **Tuning a threshold against the golden set.** Measure on a separate sample.
10. **Tests whose fixtures depend on files git cannot store** (the fixture's own
    `.gitignore` ate them) pass only on the machine that wrote them. Generate them in the
    test.
11. **Piping pytest through `tail` hides the exit code** — a commit went out with four
    erroring tests. Check the status, not the last line.
12. **Deprecated `fitz` import** — PyMuPDF is imported as `pymupdf`.
13. **pandoc HTML without `--standalone`** produces a fragment, which the format check
    rightly rejected.
14. **`display:`/`source:`/`format:` typos** would silently disable behaviour, so all three
    are validated at startup.

---

## 8. Deliberately deferred

Not gaps — scheduled, and building them now would be building ahead:

| Thing | Phase | Note |
|---|---|---|
| `vesper trace --explain` (trace explorer) | 5 | Referenced in four skills; the schema is ready, the reader is not |
| Docker sandbox backend | 7 | The pass-through runner is not a security boundary |
| OCR (tesseract / RapidOCR) | 4 | `pdf.extract_text` refuses a scan today and says so |
| ripgrep | 2 | Arrives with `fs.search` |
| Parameter extraction by model | 3 | Rules cover Phase 1's tools |
| Held-out golden slice, 200–400 entries | 6 | The 55-entry set has none, hence the discipline about tuning |
| Propensity as a real probability | 3 | Logged as 1.0 now because the policy is deterministic |

---

## 9. Phase 2 — what comes next

From `documents/vesper-build-plan.md`:

| # | Deliverable | Detail |
|---|---|---|
| 1 | Side-effect classifier | Rules + LR head. Bias hard toward over-classification |
| 2 | **Undo journal** | Backup-before-mutation, `vesper undo`. **Lands before the first ACTION handler ships** |
| 3 | Confirmation gate + dry-run | Plan display, exact file list, cost, reversibility |
| 4 | ACTION handlers tier 1 | `fs.*`, `app.open`, `xlsx.*`, `clipboard.*`, `notify.*` |
| 5 | Remaining starter capabilities | To twelve total: `fs.search`, `web.fetch_clean`, `paper.fetch`, `fs.organise` |
| 6 | Sensitivity / PII gate | NER + regex + topical head, enforced in the egress path |
| 7 | Data lifecycle | Retention classes, SQLCipher for CRITICAL/HIGH, `vesper purge`, `vesper forget` |
| 8 | Daily-use metric | Daily invocation count, tracked from here on |

**Exit:** `vesper "organise my downloads by type and date"` works, confirms, and is fully
undoable — and vesper is the owner's default tool for file conversion and organisation.

**What Phase 1 leaves ready for it:** the executor already refuses ACTION capabilities, so
enabling them is a deliberate change; `side_effects`, `reversible` and `confirmation` are
already spec fields carried into every trace row; `workspace.deliver` already never
overwrites; the confirmation gate has a natural home in `run_request` between stage 9
(parameters) and stage 13 (execution); and `vesper eval` will score every change from the
first commit.

**Order that respects invariant 6:** undo journal → confirmation gate → the first ACTION
handler. Never the other way round.

---

## 10. Repo map

```
src/vesper/
  capabilities/   spec.py loader.py registry.py index.py errors.py
                  specs/tools/*.yaml          (6 specs)
                  tools/                      (6 handlers: documents, pdf, authoring,
                                               text, code, environment)
  core/           resolver.py executor.py parameters.py orchestrator.py workspace.py
                  composite.py services.py office_client.py binaries.py cascade.py
                  providers.py provider_config.py enums.py paths.py
  verify/         contract.py dispatch.py policy.py checks/*.py   (14 checks)
  eval/           golden.py runner.py report.py golden/phase-1.yaml
  memory/         traces.py schema.py sqlite.py bootstrap/*
  safety/         redaction.py secrets.py sensitivity.py sandbox/*
  triage/         embed.py
  cli/            main.py request.py eval.py capabilities.py ask.py analyze.py
                  importer.py office.py secrets.py console.py
tests/            54 files, 907 tests
documents/        the plan, the build plan, week-0 results, provider benchmarks,
                  bootstrap analysis, starter-twelve swaps, golden-set baseline, this file
.claude/skills/   13 skills; vesper-guardrails first, then the routing table in README.md
```

**Skills to load** (`.claude/skills/README.md` has the routing table): `vesper-guardrails`
before any substantive work, then `capability-authoring` for specs, `verifier-authoring`
for checks, `orchestration` for workspace and composite rules, `action-safety` for
anything that mutates (**Phase 2's first stop**), `privacy-egress` for anything that
leaves the machine, `trace-instrumentation` for anything that writes a trace row,
`evaluation` for the golden set.
