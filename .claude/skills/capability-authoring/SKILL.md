---
name: capability-authoring
description: Author, modify, version, or deprecate a vesper CapabilitySpec YAML and its handler for any class (TOOL, ACTION, MODEL, COMPOSITE). Use when adding a new capability, editing anything under capabilities/specs/**, writing intent examples or anti_examples, defining input_schema/output_schema, preconditions, cost_model, verifier lists, smoke_test fixtures, or handler entrypoints — and when a capability needs a version bump, DEGRADED/DEPRECATED status change, or registry re-embedding.
---

# Authoring a CapabilitySpec

The capability contract is **the single most important decision in the project**. Get it right and the system extends for years; get it wrong and you write special cases forever.

**Adding a capability means adding a file. It never means editing the router.** If a change requires touching `core/resolver.py` to make one capability work, the spec is wrong, not the resolver.

Load `vesper-guardrails` first. For ACTION-class handlers also load `action-safety`. For verifier lists load `verifier-authoring`.

---

## 1. The contract — annotated template

```yaml
# capabilities/specs/tools/pdf_to_docx.yaml
id: pdf.to_docx                  # <domain>.<verb_object>, lowercase, stable forever
version: 1.2.0                   # semver, see section 5
class: TOOL                      # TOOL | ACTION | MODEL | COMPOSITE
status: ACTIVE                   # ACTIVE | DEGRADED | DEPRECATED | QUARANTINED

intent:
  description: Convert a PDF file into an editable Word document
  examples:                      # embedded for semantic matching — write 5-10
    - convert this pdf to word
    - make report.pdf editable
    - turn the pdf into a docx
  triggers:                      # exact rules, checked first, <1ms
    - regex: 'convert .*\.pdf.*(docx|word)'
  anti_examples:                 # embedded and SUBTRACTED from the score
    - extract the text from this pdf
    - summarise this pdf

input_schema:                    # the target for parameter extraction
  type: object
  required: [source_path]
  properties:
    source_path:  {type: string, format: file-path, must_exist: true}
    output_path:  {type: string, default: '<source>.docx'}
    preserve_layout: {type: boolean, default: true}

output_schema:
  type: object
  properties:
    artifact:   {type: file, mime: application/vnd.openxmlformats-officedocument.wordprocessingml.document}
    page_count: {type: integer}

preconditions:                   # fail fast with a useful message, not a stack trace
  - file_exists: '{source_path}'
  - binary_available: soffice
  - disk_free_mb: 100

side_effects: FILESYSTEM_WRITE   # NONE | FILESYSTEM_READ | NETWORK
                                 # | FILESYSTEM_WRITE | APP_STATE | IRREVERSIBLE
reversible: true
confirmation: AUTO               # AUTO | CONFIRM | ALWAYS_CONFIRM
requires_network: false
requires_secrets: []             # names only, resolved from the vault at invocation

cost_model:                      # puts tools, actions and models on ONE scale
  money_usd: 0.0
  latency_ms_p50: 2200
  latency_ms_p95: 6000
  runs_local: true

verifier:                        # names resolved by verify/dispatch.py
  - file_exists
  - docx_opens
  - page_count_matches_source
  - output_non_empty

# goal_checks:                   # optional (W01): whether the REQUEST is met, beyond the output's
#   - formula_total_holds        #   own checks; names registered with verify.goal.goal_check. Each
#                                #   returns findings (holds / not / cannot say) or nothing when it
#                                #   does not apply; a finding is a constraint on the goal verdict
#                                #   (decision_detail.goal), never a retry of the operation

smoke_test:                      # weekly health check — capabilities rot (Phase 6: it runs)
  fixture: tests/fixtures/three_page.pdf
  params: {source_path: "{fixture}"}   # the call: {fixture} {fixture_text} {scratch} {scratch_dir}
  expect: {page_count: 3}        # equality, or name_at_least: n on a number or a list
  # http: tests/fixtures/x.json  # networked: every request answered with it, nothing leaves
  # plan_only: true              # an ACTION: plan, never apply (required for APP_STATE,
  #                              #   IRREVERSIBLE and networked ACTIONs)
  # or, alone: skip: <why it cannot be smoke-tested offline> (MODEL and COMPOSITE: always)

handler:                         # the ONLY field that differs by class
  type: python
  entrypoint: capabilities.tools.documents:pdf_to_docx
  sandbox: true
  timeout_s: 120
```

### Why each field earns its place

| Field | Purpose |
|---|---|
| `intent` | Makes selection a retrieval problem instead of a routing problem |
| `anti_examples` | Cheapest fix for the most damaging failure — dispatching the wrong capability |
| `input_schema` | Natural language in, typed call out |
| `preconditions` | Fail fast, usefully |
| `side_effects` / `reversible` / `confirmation` | The safety boundary. **All three are required for every class** — none has a default, because a forgotten field used to mean "reversible, never ask" |
| `cost_model` | One comparable scale, so the router needs no special cases |
| `verifier` | One verification engine covers all three classes |
| `smoke_test` | Catches rot before you do |
| `handler` | The only class-dependent field |

---

## 2. Writing `intent` well — this is where matching succeeds or fails

- **`examples`: 5-10, in your own phrasing.** Write how *you* would actually ask, including terse forms ("pdf to word", "make this editable"). These get embedded; generic marketing phrasing matches nothing.
- **`anti_examples` are mandatory for any capability with a near neighbour.** Anything in the same domain that does a *different* thing. `pdf.to_docx` must anti-example `pdf.extract_text` and `model.summarise`. This is the cheapest available protection against the worst failure mode.
- **`triggers` are regexes for the unambiguous case only.** High precision, low recall by design. A trigger that fires on an ambiguous request is worse than no trigger, because it skips the threshold logic entirely.
- Before adding a capability, check the existing registry for overlap. Two capabilities with cosine > ~0.85 on their intent text will fight; merge them or sharpen both descriptions and cross-add anti_examples.

**Measured on the starter twelve (2026-09-15, `documents/bootstrap-analysis.md`):** with bge-small alone, a held-out intent example picks its own capability only **54%** of the time (family: 71%); similarity to its own capability (0.748 median) is no higher than to the closest other one (0.755). So:

- `anti_examples` are **mandatory** for every capability in a crowded family (documents, files), not a nicety.
- Close calls must never be guessed. The resolver asks the person to pick from the top three (the right capability is among them 90% of the time) until a disambiguator beats that on the golden set. Keep `STARTER_TWELVE` in `memory/bootstrap/starter_catalogue.py` in sync until specs replace it.

### What `anti_examples` actually buy (measured 2026-09-16, real bge-small)

On `doc.convert` versus `pdf.extract_text`, adding anti_examples **did not change which capability won** — it changed the **gap to the runner-up**:

| Request | Winner | Runner-up, no anti_examples | With anti_examples |
|---|---|---|---|
| "make this pdf editable in word" | `doc.convert` 0.869 | 0.750 (gap 0.119) | **0.664 (gap 0.205)** |
| "get the text of this pdf as a txt file" | `pdf.extract_text` 0.871 | 0.786 (gap 0.085) | **0.709 (gap 0.162)** |

That gap is exactly what the stage-3 table below keys on: under the gap threshold the person is asked to choose, over it the request dispatches directly. **So write anti_examples against your nearest neighbour to buy latency, not only correctness.** They do nothing for a request the capability clearly owns — the penalty only applies when the request looks more like the anti-examples than the examples, by design.

Also measured: **no pair in the starter twelve exceeds cosine 0.85.** The 52% top-1 is not duplicate capabilities fighting; it is the resolution limit of the encoder, which is why close calls go to the person (or, later, a disambiguator that earns its place) and are never guessed.

`vesper capabilities match "<request>"` prints this table for any request — triggers that fire, then the ranked scores with the positive and anti components, no thresholds applied. It is the instrument for both problems.

Resolution thresholds the spec must live with — **measured, not the plan's** (`src/vesper/core/resolver.py`, built in Phase 1 step 4). Scores are after the anti_example penalty:

| Condition | Verdict |
|---|---|
| Exactly one trigger fires | DISPATCH via trigger (two firing: neither is trusted) |
| top ≥ **0.80** and lead over #2 ≥ **0.05** | DISPATCH via embedding |
| top and #2 both ≥ 0.80, **different domains** (id prefix), lead < 0.05 | MULTI_STEP → planner (Phase 7) |
| **0.70** ≤ top, not dispatched | CLARIFY: the person picks from up to three candidates above 0.70 (a disambiguator may decide first) |
| top < **0.70** | NO_CAPABILITY → plain answer |
| The best match overall is excluded by offline, sensitivity ceiling or a missing key | UNAVAILABLE, saying which and why — never silently rerouted to a worse capability |

Why the numbers moved, measured with each catalogue example held out of its own capability (57 requests, 8 generic control questions):

| Plan | Measured | Why |
|---|---|---|
| floor 0.55 | **0.70** | bge-small compresses similarities: all 8 generic questions score 0.58–0.68, so 0.55 would offer capabilities for "explain how b-trees work". At 0.70, 8 of 8 fall through |
| gap 0.15 | **0.05** | A right top-1 leads by a median 0.054; a wrong one never led by more than 0.081. At 0.15 the plan's 0.80 threshold dispatched 1 request in 57 |
| direct 0.80 | 0.80 | With gap 0.05: 13 direct dispatches, 0 wrong |

They are **provisional** — thirteen dispatches is not a precision estimate to lean on — and live in one `Thresholds` dataclass so step 8's golden set can move them without touching logic. Consequences for spec authors: a capability dispatches directly only by leading its nearest neighbour by 0.05, and anti_examples against that neighbour are what buy the lead. Measured latency: `resolve()` p50 0.13 ms over 12 capabilities, 2.1 ms over 200, against a 10 ms budget.

---

## 3. Schemas

- `input_schema` is what the parameter extractor targets and what GBNF grammar constrains. Keep it **flat and typed**. Deep nesting makes extraction and grammar generation much harder.
- Every optional field gets a `default`. If a field has a default, the extractor never asks for it.
- A required field with no default and no literal mention in the request means **ask one clarifying question** — never invent a value.
- Use `format:` hints (`file-path`, `dir-path`, `url`, `date`) — the rules layer extracts these by regex before any model runs.
- `must_exist: true` on input paths turns a class of runtime crashes into a precondition failure with a clear message.
- `output_schema` is the verifier's contract. If the output cannot be described, the capability cannot be verified, which means invariant 2 blocks it.

---

## 4. Class-specific handler rules

| Class | Handler rules |
|---|---|
| **TOOL** | Pure, deterministic, no model. Typed in, typed out. `sandbox: true` unless it needs real filesystem breadth (dispatches through the sandbox interface; a pass-through runner until the Docker backend lands in Phase 7 — acceptable only for hand-written, reviewed code). Cache on input-file hash + params — converting the same PDF twice should be free. |
| **ACTION** | Windows-native, never sandboxed, therefore strictest review. Automation ladder tier 1 by default. Undo record written *before* mutation. Load `action-safety`. |
| **MODEL** | Declares `tier_hint`, honest `cost_model.money_usd`, and a `requires_network` flag. Prompt lives with the handler, versioned. Load `model-tiering`. |
| **COMPOSITE** | No `handler` — a `steps` list instead. Load `orchestration`. |

**`handler.sandbox: true` means** the executor calls `vesper.safety.sandbox.run_in_sandbox` with `trust=CodeTrust.REVIEWED` and the handler's `entrypoint`. Consequences for handler code: it must live under `vesper.capabilities.` (the pass-through allowlist), take JSON-serialisable keyword arguments, return a JSON-serialisable dict, and write files only into its working directory (the request's `output_dir`). Expect ~94 ms of process overhead per call.

### Handler signature convention

```python
def pdf_to_docx(source_path: str, output_path: str | None = None,
                preserve_layout: bool = True) -> dict:
    """Returns a dict matching output_schema. Raises PreconditionError or
    CapabilityError — never a bare exception, never sys.exit."""
```

- Parameters match `input_schema` property names exactly. The executor calls with keyword arguments, after filling literal defaults. **A default written as a template (`'<source>.docx'`) is not filled: the handler derives it.**
- Return a dict matching `output_schema`. File outputs return the path; the executor wraps it into a typed `Artifact`.
- Raise `PreconditionError` for "cannot run", `CapabilityError` for "ran and failed", both from `vesper.capabilities.errors`. The executor recognises them by class name even across the sandbox's process boundary: a `PreconditionError` is surfaced at once and never retried; anything else raised is reported as a handler bug.
- Never print. Never prompt. Never call `input()`. The handler is called from workers and triggers with no TTY.
- Honour `timeout_s` — long work belongs in the job queue, not a blocked handler.

### What the executor guarantees and enforces (`src/vesper/core/executor.py`, Phase 1 step 5)

- **Write outputs as plain file names in the working directory.** A sandboxed handler runs with `data/runs/<run id>/attempt-<n>/` as its working directory; the executor resolves relative output paths there. **An output path outside the attempt directory fails the run.** Nothing outside vesper's run directory is created or overwritten by a tool, which is how Phase 1 keeps invariant 6 without an undo journal. Handing the result to where the person wants it is a separate, no-overwrite step.
- **Path parameters (`format: file-path` / `dir-path`) must be absolute.** A relative path is refused with `INVALID_PARAMS`, never resolved against some working directory.
- **`handler.sandbox: false` may not declare `type: file` outputs** — an in-process handler cannot be confined to a directory, so it is refused. Its timeout stops the *wait*, not the work (a thread cannot be killed), and the attempt records `timeout_enforced: false`. Keep in-process handlers to fast, read-only work such as `env.diagnose_error`.
- **`binary_available: <name>` names a row of `core/binaries.KNOWN_BINARIES`** (`soffice`, `ffmpeg`, `pandoc`), each resolved to its project-local location. A name that is not in the table fails the precondition; programs are never found on `PATH`.
- **A secret precondition fails closed** when the caller does not say which secrets exist.
- **Repair is a retry** for a deterministic tool, taken only when every verifier failure is `repairable`, at most twice, each attempt in a fresh directory. A crash, timeout, raise or precondition failure is never retried.
- **Phase 1 refuses** ACTIONs (undo journal first), MODEL capabilities (cascade, Phase 3) and COMPOSITEs (workspace, step 6).

Measured: a sandboxed tool with a trivial handler and four checks is **p50 142 ms, p95 225 ms** end to end; in process, p50 2.6 ms. Keep handler modules' top-level imports light — every sandboxed call imports them in a fresh process (importing `vesper.capabilities.errors` alone costs ~24 ms over a bare interpreter, after making the package exports lazy cut it from 107 ms).

### The TOOL stack — reach for these before writing new code

PDF `pypdf` `pdfplumber` `PyMuPDF` `pdf2docx` · Office `python-docx` `openpyxl` `python-pptx` · **Universal conversion: LibreOffice headless (`soffice --headless --convert-to`) and `pandoc`** · Data `pandas` `polars` `duckdb` · Media `ffmpeg` `Pillow` · OCR `pytesseract`/`PaddleOCR` · Web `httpx` `trafilatura` `beautifulsoup4` · Archives `py7zr` · Files `pathlib` `shutil` `watchdog` `send2trash` · Text `regex` `difflib` `rapidfuzz` · Code `ast` `libcst` `ruff` `pytest`

**LibreOffice headless is the single highest-value install.** Wrap it once as `doc.convert` and roughly fifteen intended features exist immediately.

Measured in the Week 0 spike (`documents/week0-spike-results.md`) — follow these:
- **Never use LibreOffice for PDF → DOCX.** It loses tables (text boxes, not editable content). Use `pdf2docx`.
- **Never spawn a new LibreOffice process per conversion** (~4.9 s startup). Use one persistent headless process with restart-on-failure.
- LibreOffice lives at `tools/libreoffice/program/soffice.com`, always called with `-env:UserInstallation` pointing at `tools/libreoffice-profile`. FFmpeg and pandoc live in `.venv/` — resolve them via `imageio_ffmpeg.get_ffmpeg_exe()` and `pypandoc.get_pandoc_path()`, never from `PATH`.
- `cost_model` latencies come from measurement, and the spike's numbers are the starting values. Check whether a request is already covered by `doc.convert` before writing a new converter.

---

## 5. Versioning

Semver, and it is enforced by the registry:

- **Major** — any breaking `input_schema` change (removed or renamed required field, narrowed type), or a change to `side_effects` that raises the level.
- **Minor** — new optional field, new verifier check, improved implementation with identical contract.
- **Patch** — bug fix, no contract change.

Every promotion writes a manifest to `manifests/` and a row in `capability_versions`. The previous version is copied to `capabilities/.versions/<id>-<version>/`. **Keep the last three versions.** `vesper rollback capability <id>` restores, re-embeds the registry, and logs the rollback.

`status` transitions:
- `ACTIVE` → `DEGRADED` automatically on smoke-test failure or three consecutive runtime *environment* precondition failures (a program, a service, a fixed path; never a bad input). **Built in Phase 6**: never written into the YAML; it is a per-version mark in `data/health/status.json` the registry applies as a copy, and the resolver answers it as UNAVAILABLE with why. `vesper health` checks again and takes it back. A new version is ACTIVE until checked.
- `DEPRECATED` keeps it loadable for existing plans but excluded from new matches.
- `QUARANTINED` is factory output pending review — never resolvable.

---

## 6. Checklist before registering

- [ ] `id` follows `<domain>.<verb_object>` and does not collide
- [ ] 5-10 realistic `examples` in your own phrasing
- [ ] `anti_examples` cover every near neighbour in the registry
- [ ] Cosine against existing specs checked for conflicts (> 0.85 = fix it)
- [ ] `input_schema` flat, typed, defaults on every optional field
- [ ] `output_schema` describes something the verifier can check
- [ ] `preconditions` cover missing files, missing binaries, disk space
- [ ] `side_effects` set **honestly**, biased toward over-classification
- [ ] `reversible` is true only if an undo record can actually reverse it
- [ ] `confirmation: ALWAYS_CONFIRM` if `side_effects: IRREVERSIBLE`
- [ ] `confirmation` is not `AUTO` if `side_effects: APP_STATE` (the loader refuses it)
- [ ] `cost_model` latencies measured, not guessed
- [ ] `verifier` has at least one deterministic check
- [ ] `smoke_test` states its call (`params`) on a committed fixture under `tests/fixtures/`, or says why it cannot run (`skip`); an applied ACTION smoke test uses scratch paths only; `vesper health --dry-run --only <id>` passes
- [ ] `handler.entrypoint` resolves; registry startup validation passes
- [ ] Unit tests exist under `tests/` — specs are code
- [ ] Registry reloaded and embeddings recomputed

---

### MODEL capabilities and step-only specs (Phase 3)

- A MODEL spec's handler is an **object**, not a function: `messages(params)` (stable instructions first, the request's part last), `parse(text, params)` returning the output schema's dict (`ValueError` = repairable), and `max_tokens`. `sandbox: false`, `requires_network: true`, an `egress:` function (what leaves: the words sent, to the ladder's hosts), `max_sensitivity: NORMAL` while the providers are free tiers. **The `verifier` list is the cascade's check**: design checks to be repairable when a model told the reason could fix them. Prompts are versioned in the handler (`PROMPT_VERSION`); a prompt change is a version bump and needs a measurement.
- `intent.step_only: true` makes a capability reachable only as a COMPOSITE step: never resolvable, never offered, no triggers allowed. Every MODEL step that writes content for a composite should be step-only, or it will take plain writing requests from the router.
- A COMPOSITE declares no `egress`; each networked step does, and the request path shows and checks them all before the first step. Composites may hold TOOL, MODEL and ACTION steps; an ACTION step is planned, shown and confirmed mid-chain with its exact changes (orchestration skill). A MODEL step that writes into the person's files never does so itself: it returns text, and a step-only ACTION (`fs.write_files`: new documents only, never overwriting) writes it.
- `intent.needs: [param]` offers a capability only when the request itself names what that parameter reads (words-only sources: `repo_id_in_request`, `url_in_request`, `paper_in_request`, `format_in_request`; `notes.compose` needs a named paper, `doc.compose` a named Word format). `intent.mood: not_question` is the lighter gate for a file writer whose own requests read as requests for text ("make a docx out of the notes above"): it hides the capability only from questions. Use it for a lookup of one named thing: without it, "clone the flask repository" dispatched to `gh.repo_info` at 0.827.
- `intent.anti_triggers: [{regex: ...}]` (Phase 4) keeps a capability out of reach of any request a rule matches, by trigger or by meaning (`held_back.rule` in the trace). Use it for a difference the embedding cannot see, when general anti-examples have been tried and failed: "rename report.pdf to final.pdf" reached `doc.convert` at 0.829 because the shared file name dominates bge-small. Never copy a golden entry into a rule; state the structure. A spec whose own example its rule refuses does not load.
- A spec that writes a file should consider `intent.mood: instruction` (fs.organise, pptx.create_from_markdown): it keeps questions and requests for text away from it, which anti-examples cannot do once a request is closer to an example than to any anti-example.

## 7. The starter twelve — build exactly these, then stop

Resist building more until the gap detector has evidence.

**All four allowed swaps were taken on 2026-09-16** from the bootstrap evidence — three from the Claude history, the fourth from the combined Claude and ChatGPT corpus of 4,154 questions (record, spec rules and re-measurement: `documents/starter-twelve-swaps.md`). This table is the current twelve; the plan's §33 list is superseded by it.

| # | Capability | Class | Phase | Stack |
|---|---|---|---|---|
| 1 | `doc.convert` universal conversion | TOOL | 1 | LibreOffice headless + pandoc. **Highest value per hour in the project** |
| 2 | `pdf.extract_text` | TOOL | 1 | `pdfplumber` / `PyMuPDF` — text **and form fields with their pages** |
| 3 | **`code.context_bundle`** ⟵ *swapped in* | TOOL | 1 | `pathlib`, `ast`, `pathspec` — gather repo source into one typed bundle |
| 4 | `docx.create_from_markdown` | TOOL | 1 | `pandoc` |
| 5 | **`env.diagnose_error`** ⟵ *swapped in* | TOOL | 1 | error-signature rules + read-only local facts (interpreter, venv, `pip show`, `PATH`, port owner, `git status`) |
| 6 | `text.diff_and_merge` | TOOL | 1 | `difflib` — old vs new version of a file, merge a corrected file back |
| 7 | `fs.search` | TOOL | 2 | `pathlib` + ripgrep |
| 8 | `web.fetch_clean` | TOOL | 2 | `httpx` + `trafilatura` |
| 9 | **`paper.fetch`** ⟵ *swapped in* | TOOL | 2 | `httpx` + `PyMuPDF` — paper to titled sections, deterministic |
| 10 | `fs.organise` | ACTION-1 | 2 | `pathlib`, `shutil`, undo journal |
| 11 | `project.scaffold_docs` | COMPOSITE | 3 | **built**: `code.outline` (`ast`, no code bodies) → model drafts from the outline (paths it names must exist) → `fs.write_files` (new documents only, confirmed mid-chain, undoable) |
| 12 | **`notes.compose`** ⟵ *swapped in* | COMPOSITE | 3 | **built** (teaching mode): `paper.fetch` → model (every claim cites a section) → `docx.create_from_markdown`; drafting from the corpus waits for Phase 5 |

Swapped out, with reasons in the record: `pdf.merge_split_rotate`, `xlsx.read_write_formula`, `media.convert` (zero or one matching request in 615) and `app.open` (zero genuine matches in 4,154). **No swaps remain**: a thirteenth idea is a gap-detector candidate, and the record keeps a ranked watch list (`web.check_links`, `sql.run_scratch`, `math.compute`).

**`env.diagnose_error` has binding spec rules in the record — read them before writing its spec.** In short: triggers on error signatures are its primary route (pasted tracebacks embed poorly — 126 trigger matches against 43 embedding matches); it diagnoses and never fixes (read-only, returns fix commands, never runs `pip install` or `git fetch`); `sandbox: false` with the written reason that the sandbox strips the very environment being diagnosed; `max_sensitivity: CRITICAL`.

**`notes.compose` is a matching magnet** — it is the nearest starter capability for 9 of the top 14 clusters, many of which are not notes work. It does not ship without `anti_examples` for every neighbour and a trigger requiring an artifact word ("notes", "guide", "write it up"). Its examples already push a generic control question to 0.676 against the 0.70 floor; re-measure that margin whenever they change. **As built, `intent.needs: [paper]` hides it from any request that names no paper**, which is what keeps it off generic questions (golden v13: `neg-35`, `neg-38`).

**Bootstrap swaps (plan Revision 2):** up to four replacements, each naming its cluster. Swaps change which twelve, never how many. All four are spent.

New capabilities beyond these need **gap-detector evidence: a cluster of >= 3 real traces**. "I might want this" is not evidence. Point at the cluster id.

**One written exception:** the owner's decision of 2026-09-25 (`documents/capability-expansion.md`) allows tier-1 ACTIONs the owner asked for, one per commit, each with spec, handler, verifier checks, tests, golden-set entries and a measurement. Built so far: `fs.make_folder`, `fs.write_text`, `app.open`, `xlsx.create`, `xlsx.set_cell`, `xlsx.read`, `docx.append_text`, `docx.replace_text` and `pptx.create_from_markdown` (Batch 3, with the plan's Revision 4 and the owner's instruction to do every Phase-2-tagged item). Lessons from building them, in `documents/capability-expansion.md`: verify an edit against the journal's backup, not the plan; never put a content word (a file called `notes.docx`) in an example path, because it crowds unrelated requests; a how-to negative in the golden set is what catches a capability that lacks `intent.mood`. Read that record before adding any others: it lists what is refused, what is proposed next, and that flipping a placeholder golden negative (`neg-14`) needs the owner's approval.

**Phase 4's wish-list capabilities** come from the plan's placement (section 33, Revision 4), not gap evidence: `pdf.index_and_rename` (the exit), `hf.download`, `gh.clone` and `social.post_bluesky` (one platform, the owner's choice). A capability that **publishes** is IRREVERSIBLE + ALWAYS_CONFIRM, takes the words from a rule-only source (never `extract: model`), checks its content against the egress gate at NORMAL in the plan, sends through `web.post_json`, reads back what it published, and is never retried. A spec with `requires_secrets` works because the session passes the executor the stored secret names.
