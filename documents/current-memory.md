# W05: current, scoped and correctable memory

Implementation plan, 2026-11-01. Prerequisite: W04 acceptance follow-up, including the live
planning slice and the meaning-dispatch completion fix. The owner authorized completing W04,
opening its PR, then W05. W04 limits remain in [bounded-delegation.md](bounded-delegation.md).
Implementation and validation updated 2026-11-02.

2026-11-03 checkpoint update: W05 [PR #78](https://github.com/eswaroy/vesper/pull/78) is merged
in `main` at `dc73a4b`. W06 is implemented and verified, open as
[PR #79](https://github.com/eswaroy/vesper/pull/79); its handover is
[communication-workflows.md](communication-workflows.md). Older W05 open-PR references below are
the historical W05 acceptance record.

## Contract and implementation order

1. **Extend the existing fact store.** Add an idempotent migration for source request ID,
   explicit owner provenance, optional project ID, an optional owner-selected fact key,
   expiry, local-only policy and replacement lineage. Preserve old facts as global statements;
   never invent their originating request or scope. Keep the existing 500 retained facts and
   500 characters per statement. Corrections create versions in the same store rather than
   another conversation log. Allocate IDs monotonically so deleted fact IDs cannot name new
   unrelated facts in historical traces.
2. **Define current values before retrieval.** Exclude expired and superseded statements.
   Global facts apply generally; a project fact applies only to that exact project ID. For
   the same explicit key, an applicable project value overrides the global value only while
   that project is selected. Conflicting current values at the same scope require an explicit
   correction; do not use cosine, timestamps or a model to silently choose a winner. An expired
   replacement never reactivates its predecessor. History remains available until erased.
3. **Expose explicit maintenance.** Extend `vesper memory` with keep, inspect/history and
   correct operations; preserve forget and conversation settings. Support named projects,
   explicit keys, expiry and local-only facts without changing the safety gate. On the existing
   `remember that` path, recognize narrow explicit project prefixes and corrections by fact ID;
   ambiguous references such as "my earlier preference" ask for the ID/scope. General semantic
   conflict detection is not reliable enough to overwrite a statement. No inferred preference
   is saved; there is no automatic candidate promotion.
4. **Bind provenance and verify writes.** Record request IDs from the runtime, never from
   model parameters. Direct maintenance commands get their own trace. Preserve the explicit
   statement in the existing protected store, record only IDs/counts in decision details, and
   independently read back the written version. A duplicate request must not take ownership of
   the original fact. Corrections retain the restrictive sensitivity/local-only policy unless
   a separately designed owner operation explicitly changes it.
5. **Integrate current context.** Resolve the active project from the existing project store;
   never use it to grant ACTION authority or guess a target path. Filter current scope before
   similarity ranking. Keep the measured relevance threshold and three-fact maximum. Apply
   sensitivity and local-only checks at context assembly; a hosted answer cannot receive a
   local-only statement. Additive facts are information, never permission to send, delete,
   execute code, widen a task or ignore the constitution.
6. **Invalidate derived answers.** Key cache eligibility to current memory scope/version so
   adding, correcting, expiring, deleting or switching project cannot serve stale context.
   Exclude conversation turns that depend on inapplicable versions from ordinary model context,
   including their descendants. Explicit history remains history, never a current-value query.
7. **Erase by lineage.** Forgetting any version removes applicable versions and embeddings;
   forgetting its source request reaches the fact and answers derived from it. Existing trace
   erasure must also reach derived conversation/cache references, snapshots and indexed past
   turns. Preserve unrelated facts and requests. Use secure SQLite deletion and the existing
   retention paths; do not create an untracked independent history store.
8. **Measure and ship.** Tests first for migration, scope precedence/isolation, expiry,
   conflicting writes, correction concurrency, stale cache/conversation context, local-only
   egress, provenance and transitive erasure. Measure useful recall alongside wrong-fact and
   unrelated-fact intrusion on a visible synthetic slice. Run the golden set, full repository
   checks and explicit-path pre-commit checks before committing, pushing and opening the PR.

## Acceptance checklist

- [x] Existing facts migrate without losing text, vectors, IDs or recorded time.
- [x] Global and two distinct project preferences coexist; one project's preference does not
  enter another project's context.
- [x] Current queries exclude expiry and supersession, without reviving old values.
- [x] A conflicting scoped key asks for correction; ambiguous scope/reference changes nothing.
- [x] Explicit corrections have linked history and source request provenance.
- [x] Inspect/history/correct/delete work through the existing memory CLI.
- [x] Cached answers and ordinary conversation context do not revive invalid versions.
- [x] Local-only/personal facts do not reach hosted prompts; memory grants no authority.
- [x] Forget/purge reach versions, vectors and derived context while preserving unrelated data.
- [x] Useful recall, wrong-fact intrusion, latency and full verification evidence are recorded.

This plan does not add a knowledge graph, inferred personal dossier, online learning,
unbounded memory, autonomous preference promotion or a new model/provider.

## Implementation decisions

- Scope uses the existing project's durable numeric identity. Project creation must preserve
  a monotonic ID counter across deletion; a newly created project cannot inherit an old
  project's scoped facts. An unavailable project store is an unknown scope, not permission to
  assume a global preference applies.
- An explicit key identifies a replaceable value, such as `reports.format`; arbitrary
  statements without a key remain statements. Narrow wording rules may recognize report
  preferences, but semantic similarity never decides that two values replace one another.
- Current selection happens in SQL before similarity ranking. A valid project value for a
  key shadows the global value; an expired/superseded predecessor cannot reappear. Keep the
  matrix-based relevance calculation, threshold 0.65 and three-fact limit; do not restore the
  old slow per-vector Python scan at the 500-fact limit.
- Corrections use the existing `BEGIN IMMEDIATE` transaction to check that the version being
  replaced is still the current leaf and insert its replacement atomically. Two corrections
  of the same old version cannot silently win by timestamp. History counts against the cap.
- Source IDs come from runtime metadata, not exposed capability parameters. Legacy statements
  have unknown source IDs until a known explicit operation records one; duplicates never
  reassign the original statement's ownership to a later request.
- Cache context identity is derived from current fact/version IDs and project identity, not
  statement text. Expiry changes that identity at query time, even without a scheduled sweep.
  A cached answer still passes the existing fact/corpus/conversation exclusion rules.
- Ordinary conversation assembly must follow recorded fact and conversation dependencies.
  A turn based on a replaced, expired, deleted or out-of-scope fact cannot reintroduce it by
  becoming a later answer's context. Explicit past-conversation retrieval remains dated
  history rather than a current-fact API. Forgetting reaches those dependent turns and their
  existing indexes; unrelated history is preserved.
- No new general prompt interpreter is needed. Missing/ambiguous project names, missing
  correction IDs and conflicting keyed statements are questions, with no store change.

## Implemented on `roadmap-w05-current-memory`

W04's acceptance follow-up is [PR #77](https://github.com/eswaroy/vesper/pull/77), merged at
`a283686`. This branch starts at its source-identical head `dcc0de2`; W05's PR targets `main`.
The implementation and tests were written before any owner-store migration or field trial.
Development and evaluation use isolated synthetic stores, fake accounts and local embeddings.

The fact store now has source, scope, explicit key, expiry, local-only and replacement/root
fields, plus a monotonic identity counter. Existing rows become `legacy_explicit`, global,
without an invented source request. Corrections insert a linked version in one immediate
transaction; concurrent writers cannot both replace the same old version. Dates, finite
vectors, sensitivity and storage limits are validated. Encrypted legacy-store migration and
correction are covered with a synthetic SQLCipher key; the owner key is never used in tests.

The existing `memory.remember` capability is version **1.1.0**. It accepts explicit scoped
statements and correction IDs through deterministic extraction. Request IDs are supplied by
the executor as hidden runtime metadata, not model parameters. Its verifier independently
checks the stored words, scope and replacement against the request. Duplicate requests keep
the original provenance. Known vaulted values and CRITICAL content are refused before storage.
The CLI's confirmation does not echo an unclassified correction's words.
TOOL steps in composites and queued jobs forward that same originating ID; separate regressions
cover both paths, including a planned memory write.

`memory/maintenance.py` supplies the direct keep/correct/forget operations. A content-free
intent must be durably readable before a mutation, with a final result trace afterward. The
statement remains in the protected fact store; maintenance traces contain IDs/counts, not a
second copy of the statement. A dropped trace enqueue refuses the write. An unconfirmed final
trace is reported as uncertain, with an instruction to inspect before retrying.

Routed model answers and direct `vesper ask` share current scope and relevant facts. Private
facts are supplied only to an exclusively local eligible pool; even a NORMAL local-only
statement raises the derived answer's sensitivity/retention to HIGH. Local conversation
context inherits the highest recorded source sensitivity, so a later ordinary question cannot
wash away the private label. Unknown project identity or unavailable memory is recorded and
suppresses stale conversation context/cache reuse; it never silently selects a global default.
Memory is added after capability resolution and grants no ACTION or network authority.
Private answers cannot schedule a background model shadow; the private-context boundary
applies to counterfactual sampling as well as the foreground answer.

`memory/lineage.py` follows IDs rather than text matching. Ordinary context excludes turns
based on replaced, expired or out-of-scope facts and their dependent turns. Legacy past answers
without source ancestry are withheld from ordinary context. New explicit past retrievals
record both chunk IDs and source trace IDs. Erasure follows versions, source requests, model
context, cache references, children and past retrieval dependencies. The existing retention
path removes vectors, indexed conversation chunks, registered derived stores, snapshots, undo
entries and their backups. A missing result trace is bridged by the fact's recorded source ID.
Project removal erases that project's facts and recorded derived history; a new project cannot
reuse its old ID. Forgetting a derived answer alone does not erase its source fact.
The memory command supplies the same library/index, reminder and draft paths as request
erasure. Both forget and purge clear library copies for every reached request, not only the
original root, and remove recorded dependent run folders and private labelled copies even
when those copies are newer than the purged source. Stored results belonging to an erased
source request are included in the confirmation. Unrelated records and library folders stay.
Unreadable saved stores and committed paraphrases are reported by names/entry IDs; memory and
project removal return a review-required status, and their terminal trace says `needs_input`.
The content-free maintenance receipt preserves source IDs and unresolved store/entry IDs for
that review. It does not claim that inaccessible copies were erased.
Duplicate remembers record a read dependency without taking ownership: a correction also
invalidates the duplicate turn, and forgetting the duplicate alone preserves the original.
Parent task results inherit their steps' dependencies. Bounded context traversal includes
contained step metadata (2,000 nodes, failing closed on unresolved ancestry); erasure reaches
parent results that contain affected child data. Tests preserve an unrelated answer while
removing both newly written and duplicate stale memory from a planned task's context.

## Owner commands

Replace `N` with an ID from the memory listing, and `atlas` with a registered project. These
are usage examples, not commands run against the owner's memory during development.

```powershell
vesper memory
vesper memory keep "Use detailed reports" --key reports.format
vesper memory keep "Use concise reports" --key reports.format --project atlas
vesper memory keep "The project codename is Juniper" --project atlas --local-only
vesper memory keep "The release target is December" --expires 2026-12-31
vesper memory inspect N
vesper memory correct N "Use bullet reports"
vesper memory correct N "The release target is January" --expires 2027-01-31
vesper memory correct N "This is a continuing preference" --no-expiry
vesper memory history N
vesper memory forget N
```

`keep` is global unless `--project NAME` is supplied; it does not silently use the active
project. `correct` preserves the original scope, sensitivity and local-only restriction;
without an expiry option it preserves the old expiry. Correcting an expired value requires a
new future expiry or explicit `--no-expiry`. Dates mean midnight UTC at the start of that day;
timestamps must include a timezone. Inspect/history show the recorded time and expiry.

The natural request path also accepts:

```text
remember that for this project use concise reports
remember that for project atlas: I prefer reports in bullet points
replace fact 12 with I prefer concise reports
correct fact 12: I prefer reports as tables
```

The active project must exist for "this project". The number above is illustrative, never
guessed by the runtime. "That preference replaces my earlier one" asks for the fact ID.
An explicit conflicting key is not overwritten automatically. Statements without a key remain
independent; the system does not claim arbitrary semantic contradiction detection.
Keeping identical words again preserves their original provenance. If that duplicate keep
requests a different expiry or adds local-only policy, it asks for `memory correct N` instead
of reporting success while silently ignoring the requested policy.

## Measurement and verification

New command: `vesper eval --current-memory [--json]`, mutually exclusive with other eval
modes. The visible, predeclared catalog is `eval/golden/current_memory.yaml`. It builds temporary
facts and projects, uses the real current-view/relevance/privacy assembly, then discards them.
It reads no owner store or credential and calls no generative model. The report contains
fixture IDs, selections, errors, counts, source/fixture fingerprints and timings.

- **Current-memory v1:** 12/12 useful fact selections; 0 wrong fact pairs; 0 inapplicable
  (expired/superseded/out-of-scope/private) selections; 0/8 expiry/privacy/unrelated controls
  given a fact; 0 assembly errors; $0 and 0 generative calls. Final committed artifact:
  `src/vesper/eval/results/current-memory-v1.json`, matching and stable source fingerprint.
- **Timing:** p50 5.535 ms / p95 9.659 ms on AC power. This measures warm-vector SQL selection,
  ranking, scope and privacy assembly, including opening the scoped project store. It excludes
  query/fact embedding and model response time. The first sample was 14.118 ms. This is an
  on-demand model-context path, not an always-run routing stage. Earlier battery measurements
  were upper bounds; the changed power state does not establish a code-driven speed improvement.
- **Existing facts v1:** 6/10 own facts, 0 wrong pairs, 0/10 unrelated questions given facts,
  unchanged threshold **0.65** and maximum **3**. The newer small slice does not supersede this
  poorer paraphrase-recall result or establish organic recall quality. No threshold was tuned.
- **Golden v66:** 719/755 routing, 473/493 recall@1, 0 wrong dispatches; non-copied routing
  94.9%, recall@1 95.5% of 443; 17/17 executions independently verified; 0 generative calls.
  All six new visible correction/scope/control entries behaved as labelled. Five W05 runs are
  retained in the append-only history. The final recorded run's resolve p50/p95 was 3.75/11.62 ms
  on AC power;
  the existing 10 ms stage target remains unmet. No timing limit was relaxed.
- **Other existing golden limits:** 1 wrong model route, 7 model jobs unanswered, 31 requests
  asked instead of decided and 12 known recorded outcomes. W05 does not claim to fix them.
- **Focused checks (2026-11-02): 245 passed** across W05, existing facts/conversation memory,
  retention, composites, jobs and policy/shadow execution. Red tests preceded the fixes for
  privacy labels and shadows, correction echo, dropped intent traces, memory-open failure,
  duplicate policy changes, planned/queued provenance, duplicate read dependencies and stale
  parent-task context. Separate encryption and executor coverage also passed during development.
  The persisted-copy audit then passed **321 tests** covering erasure, memory commands,
  projects, corpus-library indexing, reminders and draft history. Its new regressions first
  exposed missing dependent-library paths, young retained copies and unreported partial cleanup.
  Earlier full runs were interrupted for these audits and are not completion evidence.
- **Repository checks:** ruff check/format, all 130 capability specs, skill-stack check, diff
  whitespace and explicit-path pre-commit hooks passed.

## Final acceptance and release (2026-11-02)

**W05 is complete within the contract and limits in this document.** Committed and pushed on
`roadmap-w05-current-memory`, open for owner review in
[PR #78](https://github.com/eswaroy/vesper/pull/78), targeting `main`. Merging remains the owner's.

- Full `.venv/Scripts/python.exe -m pytest -q`: **6,509 passed, 5 skipped, 0 failed**, in
  **801.32 seconds**. The skips are explicitly opt-in live provider, real Docker, Windows
  Credential Manager and real Recycle Bin tests; those integrations were not activated.
- Python/YAML source and test fingerprints stayed unchanged across the full run and match
  the committed implementation after the commit hooks. Source fingerprint:
  `1a85f8ec3432628fc983d847bdf26c5ca1e202aff46b01948f010e181a4b67ba`.
  Test fingerprint: `643da988ce7f381b5474f705bcd85b67a9d500a86fc359ec3fb2f2797cd51f3d`.
  The current-memory report records the same source fingerprint.
- Code/measurement commits: `782ebba` (storage, identity and current values), `7a1ae1b`
  (verified maintenance, runtime provenance and erasure), `8ea5ee6` (shared current/private
  model context), `7fd71fd` (repeatable measurement and routing catalog).
- No owner field-trial result is substituted for the synthetic measurements above. Existing
  broader recall and routing limits remain recorded. No safety or timing threshold was relaxed.

Next package: W06 contacts and communication workflows, starting from its roadmap contract and
existing connector/draft boundaries. W00/W02 owner field acceptance remains separate and open.

## Migration, erasure boundaries and rollback

Opening an existing facts/projects store runs the additive, idempotent migration in the same
protected SQLite database. No model/data download, provider, network permission, trigger,
autonomy setting or owner action allowance is added. No owner data was migrated by these tests.

Do **not** roll back by merely running the old reader on the migrated store: old code does not
understand scope, expiry or replacement and could expose all versions as current. Retain the
W05 reader, or restore a consistent owner-approved pre-W05 backup of the relevant stores with
the old binary. A trace-only snapshot is not a complete facts/projects rollback. Never restore
an erased memory from an unsanitized historical copy. No automatic downgrade migration is
provided.

Forgetting any version intentionally removes the whole replacement family and its recorded
source/derived request history; the confirmation says so. Explicit past retrieval remains
dated historical evidence until forgotten. Secure deletion and WAL truncation cover live fact
pages and the existing erasure path covers trace snapshots. Erasure depends on recorded lineage:
owner documents, external copies, human paraphrases and old artifacts without source IDs are
outside automatic deletion. Never guess their paths or delete them to make an erasure claim.
Legacy facts with unknown request provenance cannot retrospectively identify every old copy.
Run folders require a recoverable canonical reference in the recorded execution data; missing
ownership references do not authorize guessing or deleting another request's files.
The low-level `TraceStore.forget` remains a trace-table primitive; user-facing erasure uses
`safety.retention` and the maintenance path described here.

W00/W02's documented owner field acceptance remains open. W05 adds no inferred-preference
candidate pipeline or auto-promotion. The next package after this PR is W06; it does not begin
until this package's verification and handover are complete.
