# W05: current, scoped and correctable memory

Implementation plan, 2026-11-01. Prerequisite: W04 acceptance follow-up, including the live
planning slice and the meaning-dispatch completion fix. The owner authorized completing W04,
opening its PR, then W05. W04 limits remain in [bounded-delegation.md](bounded-delegation.md).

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

- [ ] Existing facts migrate without losing text, vectors, IDs or recorded time.
- [ ] Global and two distinct project preferences coexist; one project's preference does not
  enter another project's context.
- [ ] Current queries exclude expiry and supersession, without reviving old values.
- [ ] A conflicting scoped key asks for correction; ambiguous scope/reference changes nothing.
- [ ] Explicit corrections have linked history and source request provenance.
- [ ] Inspect/history/correct/delete work through the existing memory CLI.
- [ ] Cached answers and ordinary conversation context do not revive invalid versions.
- [ ] Local-only/personal facts do not reach hosted prompts; memory grants no authority.
- [ ] Forget/purge reach versions, vectors and derived context while preserving unrelated data.
- [ ] Useful recall, wrong-fact intrusion, latency and full verification evidence are recorded.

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
