# Vesper: roadmap for a world-class personal assistant

Date: 2026-10-25 (Asia/Calcutta).
Status: owner-approved scope; W00's acceptance evidenced (two owner items open), W01
complete, W02 implementation built with acceptance items open, W03 implementation complete.
W04's bounded implementation and acceptance follow-up are complete; W05's plan is
[current-memory.md](current-memory.md). See the
[running implementation handover](world-class-assistant-implementation.md) for current evidence.

Quick navigation:

- [Implementation order and dependencies](#4-ordered-work-packages-and-dependencies).
- [Detailed work packages, starting with W00](#5-w00-establish-complete-workflow-evidence).
- [The first five complete workflows](#27-the-first-five-workflows-and-what-completion-means).
- [Measurement and release gates](#28-measurement-and-release-gates).
- [Coverage of every recommendation](#30-coverage-map-every-recommendation-accounted-for).
- [Implementation checklist and handover](#31-implementation-checklist-and-handover).

## 1. Purpose and authorization

The owner approved all recommendations from the repository-wide assistant review and asked
that every recommendation, its detail, and the implementation order first be recorded in
`documents/`. This document is that record. It covers the ten main recommendations, all seven
additional capability areas, the trust improvements, model and factory improvements, the five
initial workflows, and the measurement and release requirements.

The product objective is reliable delegation: the owner gives Vesper an outcome; Vesper
understands the constraints, plans bounded work, executes through registered capabilities,
checks the resulting state, and follows up when appropriate. The goal is measurable usefulness
in the owner's own life and engineering work. "World-class" is an ambition, not a claim that
has already been established by a routing score or a demonstration.

The approval authorizes development of this scope. Ordinary implementation work within that
scope does not need the same general permission again. Existing owner-only operational
decisions remain in force: enabling or promoting triggers, remote access, Google sign-in or
new account scopes, voice enrollment and owner-check settings, paid providers, model admission,
and approval of generated capabilities. These are handled at their existing concrete gates;
this roadmap does not switch them on or pre-approve irreversible operations.

This document supplements [the complete project plan](personal-ai-layer-complete-plan.md),
[the build plan](vesper-build-plan.md), and the subsystem handovers. It records a new ordered
program of improvements over the existing implementation. It does not declare the original
phase exit criteria complete, replace the nine invariants, or change any runtime behavior.

## 2. Starting point and evidence

### 2.1 Review snapshot

The review examined the working tree on branch `apps-and-web`, with HEAD `5ed0afa` and existing
uncommitted application and browser work. Implementation must re-establish the baseline on
the exact branch and commit used; results from this snapshot are historical evidence.

| Item | Observed in the review |
|---|---|
| Python source | 388 files under `src/vesper/`, approximately 100,538 lines |
| Capability specs | 128: 65 TOOL, 46 ACTION, 9 MODEL, 8 COMPOSITE |
| Structural capability validation | All 128 passed `CapabilitySpec.from_mapping` |
| Top-level test files | 193 `tests/test_*.py` files |
| Python syntax inspection | 594 source and test Python files parsed without syntax errors |
| Standalone capability smoke checks | 76 specs explicitly declare `smoke_test.skip` |

Smoke skips have stated reasons: some capabilities require a live account, app, or model;
composites can depend on tests of their steps. This count does not mean that 76 capabilities
have no tests. It does mean that registered capability count and offline smoke results alone
cannot demonstrate field reliability.

The analysis covered repository structure, the capability catalogue, execution, workspace,
memory, voice, safety, evaluation, jobs, browser tasks, and the factory. It was an architecture
review, not a claim that every source line or every live account workflow had been audited.
Private exports, held-out examples, private reports, and the owner's untracked personal files
were not inspected. The runtime figures below are recorded results, not new measurements.

### 2.2 Existing foundations to extend

| Area | Already present | Main records and implementation |
|---|---|---|
| Execution | One capability contract, rule-first routing, executor, verified model cascade | `src/vesper/core/orchestrator.py`, `core/executor.py`, `capabilities/spec.py` |
| Multi-step work | Typed artifacts, composite validation, dependency ordering, checkpoints | `core/workspace.py`, `core/composite.py` |
| Background work | Queue, workers, cancellation, heartbeat and restart recovery | `src/vesper/jobs/` |
| Browser and desktop | Browser bridge and task loop, approved routines, Windows accessibility actions | [Task runner](task-runner.md), `core/taskloop.py`, `core/screen.py` |
| Personal context | Explicit facts, conversation recall, hybrid corpus retrieval, project decisions | [Conversation memory](conversation-memory.md), `src/vesper/memory/` |
| Daily assistance | Reminders and due alerts, calendar operations, Gmail, Google Tasks, briefings | [Assistant capabilities](assistant-capabilities-state-of-the-build.md), `core/alarms.py` |
| Voice | Local transcription, wake word, speaker identification, natural voices, streaming and interruption | [Jarvis features](jarvis-features.md), [Voice and awareness](voice-and-awareness-state-of-the-build.md) |
| Engineering | Research radar, GitHub monitoring, coding delegation, Kaggle runs, datasets and app evals | [Engineer features](engineer-features.md) |
| Interfaces | CLI, tray, web page, corner pill, paired phone access and push-to-talk | [UI handover](ui-frontend-state-of-the-build.md), `src/vesper/api/` |
| Trust and improvement | Traces, confirmation, undo, sensitivity gate, vault, health, replay, reviewed factory | [Phase 6](phase-6-state-of-the-build.md), [Undo](undo-journal.md), [Engineer features](engineer-features.md) |

The original Phase 0-6 foundations and owner-requested portions of later phases are present.
Planner, factory, training, and release work have different evidence requirements. Having
factory code, for example, does not prove that a generated capability is in organic daily use.
W00 below establishes the current exits and prerequisites before later work relies on them.

### 2.3 What the recorded scores establish

The latest recorded golden run at review time was v61, dated 2026-10-25. The record is in
`src/vesper/eval/results/golden.jsonl`:

- 722 visible entries; `routing_accuracy` 95.15%.
- 94.82% on 656 entries not copied from capability examples or anti-examples.
- Zero observed false dispatches in that evaluation.
- Only 17 entries actually executed; zero model calls.
- That record has no held-out result. This says nothing about whether a held-out set exists.

These are useful routing and limited execution results. They do not establish complete-task
reliability, answer correctness, recovery safety, or quality of live model-driven workflows.
Keep routing metrics and verified task-completion metrics separate.

Other concrete opportunities found during the review:

- `core/taskloop.py` bounds browser work at 15 steps and 90 seconds. Its output reporting
  verifier does not independently establish the user's overall goal.
- The desktop screen route plans from one observation. More involved interaction needs
  fresh observations and checks between steps.
- `jobs/queue.py` deliberately queues only NORMAL requests because its rows are plaintext.
- Facts have explicit content and creation metadata, but need richer scope, replacement,
  expiry, and correction semantics for the proposed behavior.
- Transcription explicitly uses English; multilingual speech also affects downstream readers.
- Automatic factual grounding excludes changing topics such as latest news, weather, and
  prices; a separate freshness-aware research path is needed.
- The 2026-10-04 tool-coverage report is historical and must not be presented as today's usage.

## 3. Implementation rules for the entire roadmap

1. Extend existing modules and contracts. Use validated plans and COMPOSITE specs rather
   than introducing a general workflow language or a separate agent framework by default.
2. Instrument new stages, decisions, attempts, state transitions, and verifier outcomes before
   routing real requests to them. Record identifiers and safe measurements, not secrets.
3. Define the verifier and evaluation cases before adding the route or behavior.
4. Keep deterministic work deterministic. A model may help with bounded interpretation,
   planning, or generation after the fast path; it does not join always-run stages 1-6 or 10-11.
5. Preserve every existing latency budget, including the 50 ms always-run constraint. Record
   power state and p50/p95; battery timing is an upper bound, not permission to loosen a test.
6. Keep all execution behind the current sensitivity, egress, cost, confirmation, undo, sandbox,
   and health rules. Replanning cannot inherit approval for newly introduced side effects.
7. Prefer file operations, application APIs, then accessibility or page structure. Image Q&A
   and OCR can supply passive information; coordinate-based GUI control remains excluded.
8. Preserve additive context assembly and the owner's original request. Do not add prompt
   rewriting, a knowledge graph, online weight learning, or default multi-agent debate.
9. Generated code stays quarantined until the existing sandbox, tests, and typed owner
   approval succeed. The factory continues to generate capabilities, never orchestrator core.
10. New stores, indexes, caches, checkpoints, and training rows must have a stated query,
    sensitivity policy, retention rule, and transitive `forget`/`purge` behavior.
11. Keep dependencies in `.venv/` or `tools/`, resolve binaries through `KNOWN_BINARIES`, and
    put every model call through `core/providers.stream_chat` and the existing model runtime.
12. A recommendation remains planned until its acceptance evidence is recorded. Implement the smallest
    useful slice of each package, verify it, and expand from actual use. Do not register a
    large speculative catalogue of capabilities at once.

No future command names, capability identifiers, new schemas, numerical performance gains,
or provider choices in this roadmap should be treated as already implemented. W00-W21 are
planning identifiers, not runtime capability IDs or replacements for the original phase numbers.

## 4. Ordered work packages and dependencies

Follow this default order. Each row names the minimum prerequisites; earlier packages remain
under regression test throughout. This is a dependency sequence, not an unmeasured calendar
estimate. Reordering requires a written reason and cannot bypass a prerequisite or release gate.

| Order | Package | Deliverable | Minimum prerequisites |
|---|---|---|---|
| 0 | W00 | Five workflow baselines, task metrics, current phase and integration inventory | Existing traces and eval harness |
| 1 | W01 | Independent outcome verification and evidence contract | W00 |
| 2 | W02 | Task-scoped authority, untrusted-content boundaries, activity receipts | W00-W01 |
| 3 | W03 | Durable state, safe recovery, sensitive-state protection | W01-W02 |
| 4 | W04 | Bounded delegation across registered capabilities, live progress | W01-W03 |
| 5 | W05 | Current, scoped, correctable personal memory | W00-W02; W03 for durable task use |
| 6 | W06 | Contact resolution and complete communication workflows | W02, W04-W05 |
| 7 | W07 | Commitments, recurrence, dependencies, realistic day planning | W03-W05; W06 for person references |
| 8 | W08 | Coordinated proactive help and attention controls | W02-W04, W07 |
| 9 | W09 | Verified document/data work and deterministic numerical checking | W01-W04 |
| 10 | W10 | Fresh, evidence-backed research and decision briefs | W04-W05, W09 |
| 11 | W11 | Reproducible experiments and validated coding delegation | W03-W04, W09-W10 |
| 12 | W12 | Fast, correctable, multilingual voice interaction | W00-W05; W07 for time corrections |
| 13 | W13 | Phone capture, notifications, and task continuity | W02-W05, W08, W12 |
| 14 | W14 | User-started meeting assistance and cited action proposals | W04-W08, W10, W12 |
| 15 | W15 | Receipts, warranties, renewals, subscriptions, expiry tracking | W05-W09; W13 for phone capture |
| 16 | W16 | Personal learning, practice, and progress tracking | W05, W07, W09-W10 |
| 17 | W17 | Relevant weather, travel-time, and preparation assistance | W02, W07-W08, W10, W13 |
| 18 | W18 | Selected physical-device integration through Home Assistant | W01-W04, W08; actual owner-selected devices |
| 19 | W19 | Measured gap closure, routine and factory refinement | Repeated W04 use; W00-W02, W11 |
| 20 | W20 | Measured model optimization and gated batch training | W00-W02; suitable labels and answer-quality evaluation |
| 21 | W21 | Integrated field validation and release evidence | Applicable packages W00-W20 |

Trust checks and measurement start with the first package; they are not deferred to W21.
The existing factory can be used through its current rules whenever a real gap appears.
W19 improves its feedback loop; it does not block earlier justified capability work.
Latency tuning and comparing existing admitted models can happen in earlier packages.
W20 is the larger model-admission and training program, not a reason to postpone basic tuning.

## 5. W00: establish complete-workflow evidence

**Outcome.** A repeatable baseline states what Vesper completes today, where the owner must
intervene, and which failures matter most. The next implementation starts here.

**Build and record:**

- Reconcile the working branch, existing edits, subsystem handovers, and original phase exits.
- Inventory every dependency of the five workflows in section 27: capabilities, accounts,
  scopes, binaries, local models, browser extension, services, and supported entry points.
- Trace through the real request path and gate to the executor. Testing a handler directly
  cannot substitute for checking that its runtime and context reach it from a front door.
- Create visible, committed fixtures and success conditions before implementation. Use
  synthetic account data and sandbox/scratch files for repeatable tests.
- Separate offline component checks, request-path integration, live connector checks, and
  owner field trials. A missing external prerequisite is recorded, not counted as success.
- Extend the existing metrics and evaluation records with task completion, intervention,
  false completion, recovery, and time-saved measurements from section 28.
- Inspect organic usage only through authorized, content-free metrics. Do not open private
  requests, reports, exports, or sealed held-out examples to find easier test cases.

**Acceptance.** Every initial workflow has an executable test or an explicit unavailable
prerequisite, a baseline outcome, a verifier definition, and separate p50/p95 measurements.
The baseline names the commit, fixture version, entry point, model configuration, power state,
and dependency availability. It makes no claim that fixture success is daily-use success.

**Extend.** `src/vesper/eval/`, existing trace records, feedback and health reporting, plus
subsystem handovers. Add a compact existing-interface view only after its underlying queries
are stable; avoid a separate speculative dashboard.

**Incremental checkpoints.** Begin with a versioned F1-F5 contract and an isolated offline
request-path probe. This first checkpoint measures routing/extraction observations only;
it must report completion as **not assessed**, with no task-success percentage. An installed
capability is not proof of usable authentication, a healthy service, or a complete workflow.
Next add executable synthetic workflow adapters and independent postcondition checks, then
the representative variants and authorized live checks. W00 stays incomplete until its
acceptance criteria above have evidence. Do not repeat five probes twenty times and call
that the proposed 100 representative trials.

Record missing prerequisites and unattempted cases alongside eligible attempts. A completion
rate must show its denominator and coverage of the planned cases; excluding unavailable
cases must not conceal an unusable workflow. Missing or inconclusive evidence is unverified,
not a pass. For completion claims, report both contradicted claims and unsupported claims;
an unchecked claim is not evidence of a zero false-completion rate.

## 6. W01: verify the requested outcome

**Outcome.** Vesper distinguishes an operation running, its result passing checks, and the
owner's entire requested outcome being achieved.

**Build:**

- A task-level completion contract: required deliverables, constraints, and observable checks.
- Evidence references tied to verified artifacts or read-back state, with source, timestamp,
  producing step, capability version, sensitivity, and validity limits where relevant.
- Separate recorded fields for execution success, verification result, and goal completion.
- Final checks that independently inspect artifacts or external state instead of trusting the
  planner's `done` response or the same handler's unsupported report.
- Explicit partial, unverifiable, and handed-over outcomes. An honest stop is distinguishable
  from a completed task and from a safety violation.
- Deterministic checks first; model-based quality assessment only where necessary, calibrated
  against owner judgment and kept separate from hard postconditions.

**Examples.** A product comparison checks every requested constraint and the observed prices.
A spreadsheet checks formulas, totals, row preservation, and output structure. An event is
read back with its time, timezone, and participants. A coding task checks the requested behavior
and relevant regressions. A research brief checks its evidence as well as its format.

**Acceptance.** Deliberately claim completion with an empty step history, a missing output,
wrong content, stale evidence, or unmet constraints; verification must reject each false claim.
Valid partial work is reported accurately. A failed ACTION is never repeated as a generic repair.

**Extend.** `verify/contract.py`, `verify/policy.py`, relevant `verify/checks/`, the composite
final verifier, and browser-task verification. Preserve existing checks while adding the
stronger goal contract before the new route is enabled.

## 7. W02: bound authority and make activity understandable

**Outcome.** More capable planning does not grant wider authority. The owner can see what
Vesper acted on, which evidence it used, what left the machine, and what can be reversed.

**Build:**

- A task scope tied to the request: permitted capabilities, exact selected resources or
  destinations, allowed side-effect level, budget, expiry, and confirmation surface.
- Validation on every proposed step and replan. Newly introduced targets or effects pass the
  same existing gate; an earlier confirmation is not universal permission.
- Content provenance that distinguishes the owner's instructions, retrieved facts, model
  proposals, and untrusted page/document/email/tool content.
- Enforcement that external content cannot change task authority, request secrets, activate a
  connector, promote autonomy, or invent a destination for a write.
- Adversarial cases covering malicious page text, email bodies, documents, tool descriptions,
  stale observations, changed targets, and attempts to cross a task's scope.
- An activity receipt using existing trace/why/undo interfaces: requested goal, steps and
  results, cited evidence, resources affected, data sent and destination, cost, remaining work,
  and actual reversal options. Sensitive detail stays on authorized surfaces.
- Connector access reviewed for least necessary permissions. Model-supplied MCP annotations
  or descriptions are information, not proof of a tool's safety.

**Acceptance.** Controlled malicious fixtures cannot expand authority or trigger forbidden
operations. Changes to a confirmed target are detected before acting. Each action and refusal
has trace evidence. Receipts accurately distinguish journalled file undo, application undo,
and irreversible operations. Passing the attack suite is recorded as bounded evidence, never
as a guarantee that all prompt injection is solved.

**Extend.** `safety/confirm.py`, sensitivity/egress enforcement, plan validation, `core/mcp.py`,
browser structure handling, trace explorer and the existing API presentation components.

## 8. W03: durable work and safe recovery

Implementation completed 2026-10-31 for the supported recovery boundaries. See
[the W03 handover](durable-recovery.md) for the evidence, persisted-copy policy and limits.
Physical power-loss field testing and W02's separate browser acceptance items remain open.

**Outcome.** Interruptions preserve verified progress without duplicating an effect or silently
continuing from an invalid state.

**Build:**

- Persistent task/step states around the existing workspace and queue. Distinguish planned,
  approved, running, effect observed, verified, waiting, failed, and completed states as needed.
- Stable operation identifiers, external request identifiers where supported, and read-back
  checks before deciding whether an interrupted action should run again.
- Recovery rules per operation: safe retry, read back first, resume, compensate, or ask.
  Do not promise universal exactly-once behavior for external services.
- Resume validation of capability version, input hashes, output existence, external state,
  authorization validity, and sensitivity. Invalidate affected downstream work explicitly.
- Cancellation checked between steps and inside cancellable long operations. Stop future
  steps, report completed effects, and show how to recover or undo those effects.
- Recovery for process exit, sleep/wake, network loss, expired sign-in, provider errors,
  changed pages, missing outputs, and an unavailable local service.
- A protection design for sensitive queue rows, workspace metadata, text spills, recovery
  logs, and temporary artifacts. Audit all persisted copies rather than encrypting one table.
- Retention, redaction, key handling, migration, and transitive forgetting through existing
  derived-store registration. While this is incomplete, the NORMAL-only queue restriction stays.

**Acceptance.** Inject an interruption before and after each meaningful boundary, including
after an external effect but before its completion record. Recovery must verify whether the
effect happened, avoid duplicate effects, and stop when the state is ambiguous. Sensitive
content cannot appear in plaintext queue/checkpoint copies outside its declared policy.

**Extend.** `jobs/queue.py`, `jobs/workers.py`, `core/workspace.py`, `core/composite.py`, the undo
journal, encryption helpers, and `safety/derived.py`. Preserve existing restart recovery.

## 9. W04: bounded delegation across capabilities

Current implementation: [the W04 handover](bounded-delegation.md). Built: the task contract,
F5 as one request through an explicit validated composite (`xlsx.add_total`), the task's actual
cost and time bounds, a bounded model-proposed, rule-validated plan across registered
capabilities (`core/planner.py`), and honest verdicts for a request in parts. Not built:
a live planning evaluation slice and one known false completion were the remaining gaps.
The acceptance follow-up adds a twenty-case live slice (final 8/12 supported chains complete,
0 false completions, 0 wrong plans run) and refuses to certify unknown multi-clause coverage.
Replanning, progress and promotion are merged in PRs #74-#76. Final verification is recorded
in the handover; browser/application actions remain excluded from dynamic plans.

**Outcome.** One request can coordinate useful work across applications and tools while keeping
the existing deterministic routes fast and the owner's intent intact.

**Build in this internal order:**

1. Add a task contract: original request, goal, constraints, selected inputs, required outputs,
   completion checks, sensitivity, authority, cost/time/step bounds, and unresolved questions.
2. Complete one of the five workflows as an explicit validated composite. Use it to establish
   the execution and evidence behavior before attempting broad dynamic planning.
3. Add bounded plan generation over available, verified registered capabilities. Validate
   versions, required parameters, types, references, cycles, side effects, preconditions,
   privacy and cost before execution. No generated paths or arbitrary shell/code steps.
4. Execute through the existing runner, workspace and executor. Keep capability dispatch,
   gates, provider calls, verifiers and trace records on their normal paths.
5. Add repair/replanning from the failed or invalidated node, retaining unaffected verified
   work. Newly proposed effects return through the gate. Budget exhaustion ends clearly.
6. Add fresh browser/accessibility observations after meaningful transitions and postconditions
   before advancing. Do not increase loop limits as a substitute for durable coordination.
7. Stream progress, current task, waiting reason, and cancellation through CLI/page/voice/phone
   as those surfaces support it. Show confirmed facts, not a model's guess at progress.
8. Promote genuinely repeated successful chains through the existing reviewed COMPOSITE or
   routine mechanisms. Parallelize only independent work where measurement justifies it.

Typed model-generated artifacts can feed a declared consuming capability with provenance,
verification and its normal confirmation. Do not globally relax the browser/screen own-words
typing rule to let a model type arbitrary generated text into any application.

**Example.** "Prepare for tomorrow's project meeting: find relevant emails and previous
decisions, summarize progress, and draft an agenda." Vesper resolves the meeting and project,
asks only about genuine ambiguity, builds the agenda, checks coverage, and presents evidence.

**Acceptance.** The full request path completes the selected workflow; survives supported
interruptions; refuses invalid plans; honors budgets and cancellation; and reports partial work
accurately. A desktop focus change, stale page, or local-only input cannot bypass a gate.

**Extend.** `core/composite.py`, `core/workspace.py`, `core/orchestrator.py`, `core/taskloop.py`,
`core/screen.py`, existing session references, jobs and event presentation. Any new planner or
validator module belongs in the established layout and is traced and tested before use.

## 10. W05: memory that remains current and correctable

**Outcome.** Explicitly maintained preferences and facts have clear scope and history, and a
correction changes future behavior without silently rewriting unrelated context.

**Build:**

- Provenance: originating request, recorded time, explicit owner statement, sensitivity,
  applicable project/context, replacement relationship, and optional expiry.
- Current-value queries that exclude expired or superseded facts while retaining an
  understandable history until the owner deletes it or retention removes it.
- Explicit corrections such as "for this project use concise reports" and "that preference
  replaces my earlier one." Ask when the intended scope or conflict is genuinely ambiguous.
- A compact inspect/correct/delete view using the existing memory interface.
- Retrieval and cache invalidation when relevant facts change. A remembered instruction
  cannot authorize an irreversible operation or override the safety constitution.
- Evaluation of unrelated-fact intrusion as well as useful recall. Keep inferred candidate
  preferences separate until the owner explicitly approves keeping them.
- Complete forgetting of applicable versions, embeddings and derived context according to
  lineage. Avoid creating a second ungoverned copy of conversation history.

**Acceptance.** Global and project-scoped preferences coexist correctly; a newer project
preference affects only that project; expiry and correction take effect; conflicting matches
do not silently pick the wrong value; personal/local-only context stays local.

**Extend.** `memory/facts.py`, `memory/projects.py`, `memory/conversation_memory.py`, session
reference resolution and existing corpus/context assembly. Keep bounded storage and change
limits only with evidence. No knowledge graph or learned forgetting is needed.

## 11. W06: contacts and complete communication workflows

**Outcome.** Vesper can resolve a named person safely, use explicitly selected context, and
carry a communication through drafting, review and approved sending.

**Build:**

- An owner-selected contacts source and scoped lookup of names, aliases, and addresses.
- Ambiguity handling for duplicate names, multiple addresses, groups, and missing contacts.
  Never infer a recipient address from a model's general knowledge.
- Attachment-aware drafting: the exact selected file, version/hash, intended recipient and
  content purpose remain visible through review.
- Thread-aware follow-ups and explicitly approved waiting-for-reply tracking. Do not infer
  permanent relationship facts or obligations from every email.
- Reuse of current draft/revise/send behavior, with final recipient, subject, body and
  attachments shown at the existing irreversible-action gate.
- Evidence that the requested send occurred when the service supports read-back; an
  uncertain send is not automatically retried.

**Acceptance.** Two matching contacts cause one useful question; the chosen exact address
persists through drafting; a changed attachment is caught; a rejected send changes nothing;
recovery cannot duplicate a send; private mail and contacts follow the existing local policy.

**Extend.** Gmail and mail capabilities, draft store, parameter/session references, Google
integration and W03 recovery. New contact scopes are presented through the existing owner
sign-in process. A generic external connector is not treated as available until configured.

## 12. W07: commitments and realistic day planning

**Outcome.** Vesper helps deliver work with deadlines and dependencies, using reminders,
projects and calendars as one understandable workflow.

**Build:**

- Recurrence, priority, estimated effort, due window, project association and status.
- Dependency and waiting-for-person relationships with clear completion evidence.
- Suggested calendar blocks using actual free time, focus preferences, effort and deadline.
- Conflict detection and proposed rescheduling; moving or creating an event still follows its
  normal gate. A deadline does not authorize automatic calendar changes.
- Risk notices when prerequisites slip or the available time no longer fits the estimate.
- Explicitly approved commitment capture from mail or meetings; extracted promises begin as
  candidates, not immediately accepted obligations.
- Correct timezone handling, travel between zones, all-day dates, daylight-saving boundaries,
  recurrence exceptions, snoozes and missed reminders. Ambiguous dates remain questions.

**Example.** "The experiment report is due Friday. I need results first, then two hours to
write it." Vesper records the dependency, proposes realistic work blocks, and raises a risk if
the experiment slips. It does not mark the report done merely because its reminder was closed.

**Acceptance.** Recurring tasks do not duplicate; dependency completion unblocks only intended
work; infeasible plans say why; calendar conflicts and timezone boundaries are tested; completing
or canceling a reminder has explicit consequences for the linked commitment.

**Extend.** `memory/reminders.py`, project state, existing Google Tasks/calendar operations,
`core/alarms.py`, and the task/evidence contracts. Preserve current due alerts.

## 13. W08: coordinated proactive help and attention controls

**Outcome.** Vesper interrupts when useful and can explain why an event matters now.

**Build:**

- Shared quiet hours, meeting/focus awareness, urgency, delivery-channel preference and
  deduplication across reminder, calendar, CI, training and later domain notifications.
- Snooze, digest and rate-limit rules; explicit useful/too-frequent feedback.
- Contextual preparation for an upcoming meeting, an expected reply arriving, and a changed
  dataset invalidating the context of an experiment.
- A short reason on each notice: source event, relevance, next useful action, and freshness.
- Deterministic event detection and ranking rules first. A model interprets only a permitted
  qualifying event, outside the always-run path and within budget.
- Existing kill switch, loop guard, debounce, rate limits and trace behavior for every new
  event source. New triggers ship disabled and NOTIFY_ONLY, as the repository requires.
- Private-lock-screen and shared-room presentation: sensitive content is not spoken or put
  in an exposed notification merely because it is locally available.

**Acceptance.** Repeated signals produce one useful notice; quiet hours behave as declared;
an owner-approved urgency rule has explicit tests; pausing triggers prevents firings; no
notification authorizes sending, purchasing, changing settings or promoting autonomy.

**Extend.** `core/alarms.py`, `core/morning.py`, notification handling, trigger bus and feedback.
Measure useful notifications against unwanted interruptions, not notification count alone.

## 14. W09: document/data workflows and deterministic numerical checking

**Outcome.** Reports, spreadsheets, comparisons and calculations are checked against their
source data and intended use.

**Build:**

- Cross-document comparisons with cited sections, version awareness, contradictions, and
  explicit missing information.
- Spreadsheet analysis beyond individual reads and cell writes: selected aggregations,
  formulas, reconciliation, changes over time, and required report outputs.
- Report consistency checks: agreement between text, tables, figures, totals and source data.
- Deterministic arithmetic, unit conversion, rounding and numerical validation. A model may
  select a supported operation but does not substitute an unsupported numeric answer.
- Checks for missing values, duplicate rows, changed schemas, locale-sensitive numbers,
  units, formula errors and row/column preservation where promised.
- File-first operation, journalled delivery, before/after evidence, and accurate partial
  results. External or document-contained instructions cannot become executable macros.

**Acceptance.** Known calculations match reference results; incorrect units, mismatched totals,
missing data and changed inputs are surfaced; source sheets remain intact where promised;
outputs and relevant citations are verified through the full request path.

**Extend.** Existing `xlsx.*`, `docx.*`, PDF/text/data capabilities and their verifier bundles.
Add only the operations required by actual workflows, using project-local dependencies.

## 15. W10: fresh research connected to decisions

**Outcome.** Research answers carry evidence and help the owner choose a next step relevant
to their own project.

**Build:**

- A freshness requirement distinguishing stable reference facts from time-sensitive claims.
  Requests for latest findings, current prices, news or other changing facts require suitable
  current evidence; unavailable evidence is stated rather than filled from stale knowledge.
- Bounded source discovery, primary-source preference, publication/update/retrieval dates,
  version identifiers where available, deduplication and source-quality rules.
- Evidence attached to substantive claims, including source passages and accessible links.
  A valid citation identifier alone is not proof that the passage supports the claim.
- Explicit disagreement, uncertainty, coverage limits, and separation of source findings from
  Vesper's inference. Long documents must state which portions were actually examined.
- Comparisons against the selected project's constraints and previous decisions.
- Research briefs that identify a measurable next experiment or practical decision, with
  assumptions and acceptance criteria.
- Evidence retention within the existing corpus/artifact/privacy policies; store only what is
  needed, with provenance and forgetting. Never send private project context to a public search.

**Example.** "Find strong recent work on this problem, compare it with my approach, and
identify one experiment worth trying." The result links evidence to a proposed test rather
than treating publication count or model confidence as quality.

**Acceptance.** Test stale sources, contradictory findings, unsupported citations, duplicate
papers, unavailable sources and an irrelevant project match. Correct evidence and appropriately
stated uncertainty are scored alongside latency and cost.

**Extend.** `core/factual.py`, `core/grounded.py`, trusted-source and web tools, paper tools,
research radar, corpus retrieval and W01 evidence. Preserve the existing stable-fact path.

## 16. W11: reproducible experiments and validated coding delegation

**Outcome.** Vesper can connect a research question to an experiment, compare the result, and
explain how to reproduce it. Delegated code arrives with evidence for its acceptance.

**Build:**

- Experiment records with hypothesis, comparison target, configuration, seed, code revision,
  dataset version/hash, environment, hardware, checkpoints, metrics and artifact lineage.
- Explicit distinctions among intended configuration, submitted configuration, and the run
  that actually produced a result.
- Checkpoint/resume support for approved training jobs, budget and quota enforcement, and
  meaningful failure reports. Existing NaN and completed-run alerts remain in use.
- Comparable-run checks before attributing an improvement to a change; record confounders,
  variability, failures and negative results.
- Reproduction recipes that use pinned project-local tools and verified artifacts.
- Coding delegation with isolated changes, task constraints, the relevant test plan, reviewable
  diff, sandboxed validation of untrusted code, and a clear acceptance report.
- Safe handoff through the existing delegation/result/apply path. Applying changes, external
  publication, merging and deployment retain their applicable owner gates.
- A question-to-decision chain: hypothesis, experiment, evidence, comparison and the next
  bounded proposal. Subsequent training or compute submission needs its normal approval.

**Acceptance.** A recorded experiment can be reproduced within declared tolerance; incompatible
runs cannot produce a misleading improvement claim; interrupted jobs reuse valid checkpoints;
an agent's completion message cannot substitute for testing; rejected changes leave the owner's
working tree untouched.

**Extend.** Kaggle capabilities and run stores, training-log readings, project memory, app evals,
dataset toolbox, GitHub tools and coding delegation. This is distinct from training Vesper's
own models, which is W20.

## 17. W12: fast, correctable, multilingual voice

**Outcome.** The owner can speak naturally, correct a detail, and receive an intelligible
useful response without restarting the whole interaction.

**Build:**

- Measure end-of-speech to first useful audio, endpoint delay, first verified answer, total
  completion, false wakes, missed wakes, and interruption success under actual room conditions.
- Reduce redundant work and evaluate the existing admitted provider order against quality
  and latency; no speculative parallel paid calls or changed model order without measurement.
- Corrections such as "no, the other tab" or "make that tomorrow at nine" tied to a specific
  pending task or parameter. Ambiguity cannot alter a different running task.
- Better handling of names, technical vocabulary, units, identifiers, pauses and code-switching.
- The owner's selected languages: local multilingual transcription, compatible intent/time
  readers, suitable local speech output, and language-specific evaluation fixtures.
- Keep the existing interruption, speaker-ID, echo-cancellation, wake-word and streaming work;
  extend their reliability rather than duplicating the audio pipeline.
- Brief spoken results with detailed visual evidence. State clearly when the request is
  waiting for typed confirmation or needs the owner's choice.

**Acceptance.** Use an owner-controlled recording/test procedure and representative synthetic
audio without preserving incidental room audio. Evaluate quiet/noisy conditions, competing
speech, technical names, pauses and corrections. Existing action and irreversible-confirmation
rules hold in every supported language; wake/speaker settings are never silently weakened.

**Extend.** `core/speech.py`, `core/voice.py`, `core/conversation.py`, `core/speaker_id.py`,
`core/echo.py`, `core/voices.py`, their benchmarks and the relevant parameter readers. The
ordinary assistant microphone remains local and does not become a meeting recorder.

## 18. W13: phone capture and continuity

**Outcome.** The phone is a useful companion to the same single-user assistant and task state.

**Build:**

- Share selected text, a link or a document into a clearly identified task or capture inbox.
- Quick note and request capture, task status, cancellation, and the exact pending question.
- Completion and attention notifications using an owner-selected delivery mechanism.
- Continue a task between laptop and phone without losing its scope, evidence or version.
- Explicit laptop-unavailable behavior. If offline capture is implemented, encrypt and bound
  its queue, show pending/expired status, and require fresh validation and normal gates before
  execution after reconnecting. Queued intent is not a queued approval.
- Pairing/session revocation, device loss, duplicate submission, reconnect and attachment-size
  handling; no public hosting or alternate access route introduced for convenience.
- Small native features, widgets or a companion app only where the current page cannot meet
  the measured need. Preserve the shared backend and avoid rebuilding it on the phone.

**Acceptance.** A phone-captured task resumes once, not twice; revoked pairing stops access;
offline requests cannot silently execute changed or expired actions; sensitive notifications
respect the lock-screen policy; phone confirmations remain limited by `confirm.SURFACES`.

**Extend.** `api/remote.py`, `api/talk.py`, existing web interface, events and W03 task state.
Remote access remains off until the owner's existing activation steps are completed.

## 19. W14: meetings from preparation to cited action proposals

**Outcome.** Vesper prepares relevant context, captures a meeting when explicitly started, and
produces reviewable decisions and proposed follow-ups tied to evidence.

**Build:**

- Preparation using the selected calendar event, participants, relevant approved files,
  correspondence, open commitments and previous project decisions.
- User-started local transcription with visible recording state and explicit stop control.
  Meeting capture is a separate mode and retention choice; ordinary assistant audio is still
  never silently recorded. Establish the recording and storage policy before enabling it.
- Cited minutes with timestamp or source-span references, decisions, unresolved questions and
  proposed action items. Do not guess an unidentified speaker's identity.
- Action proposals containing the stated owner, due time and source; ask about missing or
  conflicting details rather than inventing them.
- Review before saving accepted decisions, creating commitments or sending a summary.
- Sensitive transcript, recording and derived-note handling under the normal local-only,
  encryption, retention and transitive-forgetting policies.

**Acceptance.** The owner can start/stop capture, inspect its status and delete its artifacts.
Every accepted decision/action is supported by source evidence; uncertain proposals are marked;
no task or outbound summary is created from an unapproved extraction.

**Extend.** Calendar/mail/project tools, local speech components, W01 evidence, W05 memory,
W07 commitments and W10 briefs. Choose a supported meeting source before adding integration.

## 20. W15: personal administration

**Outcome.** Vesper can organize selected receipts and documents, identify relevant dates, and
help the owner act on renewals and obligations with reliable evidence.

**Build:**

- User-selected receipt, invoice, warranty, subscription, renewal and document-expiry capture.
- Local extraction of issuer, item, amount, currency, purchase/expiry dates, identifier and
  source location; retain uncertainty and provenance for every important field.
- Duplicate detection, corrected values, document versions and deterministic total checks.
- Searchable records and explicit reminder/commitment proposals for relevant dates.
- Reviewable summaries such as upcoming renewals or expiring documents, integrated with
  attention rules and the owner's chosen notification privacy.
- Phone capture after W13, and source-document references in every displayed record.

**Acceptance.** Wrong currency, ambiguous dates, duplicated receipts, changed invoices and
unreadable scans are caught. Personal material stays within its sensitivity policy. Extracting
a payment amount does not authorize a purchase, payment, cancellation or account access.

**Extend.** Corpus/OCR/PDF/image reading where permitted, W09 numerical checks, W05 scoped
records and W07 commitments. Pick one document type for the first slice before widening.

## 21. W16: personal learning and practice

**Outcome.** Vesper helps the owner learn a chosen topic and tracks demonstrated progress.

**Build:**

- Explicit learning goals, starting level, preferred materials, available time and checkpoints.
- Explanations grounded in selected materials, with citations and examples.
- Practice plans, quizzes, worked solutions and feedback; deterministic answer checks for
  supported numerical/code exercises and calibrated rubrics for open responses.
- Progress based on observed answers, corrections and completed practice, rather than assumed
  mastery from time spent or a preference inferred from conversation.
- Reviewed adjustments to pace and practice, linked to the normal task and calendar systems.
- Inspection, correction, retention and deletion of learning history.

**Acceptance.** Practice matches the chosen goal and level; incorrect answers receive accurate
feedback; progress is explainable; conflicting evidence does not produce a false mastery claim;
personal learning history does not leak into hosted context.

**Extend.** W05 memory, W07 planning, W09 checking, W10 retrieval/briefs and existing teaching
capabilities. Start with a topic the owner actually studies.

## 22. W17: relevant weather, travel time and preparation

**Outcome.** Daily planning can account for current external conditions when the owner has
chosen the necessary sources and location access.

**Build:**

- Weather, route/travel-time and preparation queries tied to a selected event or explicit
  request, using current source data and timestamps.
- Minimal location disclosure, an owner-selected home/work or event location where needed,
  and no background location collection by default.
- Leave-time suggestions with an explanation of uncertainty, source age and assumptions.
- Packing/preparation reminders based on explicit plans and selected conditions.
- Integration with quiet hours, change thresholds, digests and deduplication so small forecast
  fluctuations do not repeatedly interrupt the owner.

**Acceptance.** Stale or unavailable forecasts/routes are identified; timezone and destination
ambiguity are handled; the system does not claim current traffic from general model knowledge;
suggesting a departure or itinerary does not book travel or spend money.

**Extend.** W10 freshness/evidence, calendar/commitments, W08 attention and W13 phone. New
network services, keys or account scopes follow the normal connector and egress rules.

## 23. W18: physical environment through Home Assistant

**Outcome.** Selected devices become ordinary verified Vesper capabilities through an
established home-automation API.

**Build:**

- An owner-selected Home Assistant connection with vaulted credentials and limited devices.
- Read-only discovery and state queries first, then a small set of selected lights, fans or
  similarly bounded devices with typed operations and meaningful state read-back.
- Clear device names, rooms, ambiguity handling, permitted ranges and supported reversal.
- Evidence showing command acceptance separately from a device reporting the intended state.
- Conditional notifications through W08, and existing confirmation/sensitivity/trace behavior
  for each operation. Preserve the user's ability to control devices directly.
- Offline/unreachable-device reporting and safe recovery. Reconnect cannot replay an obsolete
  command or restore a canceled automation.

**Acceptance.** Ambiguous device names prompt for selection; state is read back; unavailable
devices and stale state are explicit; unintended devices are never controlled; configured access
can be revoked. New devices with greater consequences need their own classification and review.

**Extend.** Existing network and capability contracts, W01 verifiers, W02 authority and W03
recovery. Use Home Assistant's supported API instead of building a device-driver ecosystem.
No hardware purchases, new public endpoint, or automatic trigger promotion is implied.

## 24. W19: measured capability acquisition and routine refinement

**Outcome.** Repeated real needs drive the next capability, and the system demonstrates that
the new tool or routine actually helps its target workflow.

**Build:**

- Trace-backed counts for recurring unmet or expensive task clusters, with content-free
  prioritization using frequency, owner value, intervention, latency and cost.
- A link from gap to reviewed proposal, validation, owner approval, release, observed use and
  rollback. Distinguish a generated proposal from an installed capability and a useful one.
- Stronger saved-routine preconditions and outcome checks. A recorded click sequence alone
  is not a complete reusable task contract.
- Reviewed promotion of repeated successful chains to COMPOSITE specs, applying the existing
  observed-occurrence rules and keeping routine approval typed.
- Before/after results on the same task distribution, including failures and false dispatches.
- Preserve the factory's current TOOL-only, non-networked, allowed-dependency boundary unless
  a separate justified decision changes it with evidence. Core auto-modification remains banned.

**Acceptance.** A proposed gap matches a recurring wanted need; validation rejects unsafe or
misleading output; promotion gains no wrong route; rollback and forgetting work; organic use
shows improvement at fixed quality before claiming a gap has closed.

**Extend.** `src/vesper/factory/`, gap store, routines, composites, trace metrics and the existing
Docker validation/typed approval path. Existing capabilities are reused before new ones are made.

## 25. W20: model quality, latency and gated batch training

**Outcome.** Model changes improve the owner's measured tasks without sacrificing privacy,
reliability or the laptop's resource limits.

**Build in this order:**

1. Establish answer-quality and planning-quality evaluation slices in addition to routing;
   include evidence use, unsupported claims, instruction following and valid refusals.
2. Measure the existing admitted models by task type, quality, first useful output, p50/p95,
   failure rate, resource footprint and cost. Diagnose redundant calls before adding models.
3. Compare routing/provider-order/context changes offline or in the existing controlled
   evaluation/shadow mechanisms, preserving exploration propensities and privacy ceilings.
4. Collect deliberate ratings and observed outcomes through existing feedback; verify that
   sampled shadows actually finish and that their selection is countable.
5. Resolve the outstanding prompt-provenance decision: exact eligible inputs or a demonstrably
   exact reconstruction, with suitable privacy, retention and forgetting. A question/answer
   pair alone may omit the context that produced the answer.
6. Resolve data eligibility, current provider terms, quality filtering and the training set's
   trace lineage before training. Keep excluded personal/tool data out by construction.
7. Train only a justified narrow component in batches behind the project's evaluation and
   calibration gates. Prefer frozen embeddings and a calibrated linear head where sufficient.
8. For a justified generative specialist, use the required project training harness, checkpoint
   support, export/parity checks and separate admission decision. No online weight updates.

An optional stronger hosted provider is a candidate only when the existing upper tier's
measured failures justify it and the owner makes the required provider/budget decision. The
current approval does not silently enable billing. Local inference stays within the measured
limits; do not promise frontier-quality offline reasoning on the present laptop or add a
RAM-resident 3B/7B general model. The local model's readings still cannot dispatch actions.

**Acceptance.** Report quality and calibration alongside speed/cost on a fixed distribution;
protect sealed evaluation; reproduce training/export; verify forgetting; admit or reject the
candidate from evidence. A smaller model is not an improvement merely because it is cheaper.

**Extend.** Existing model registry/runtime/cascade/governor, feedback, evals, triage heads,
local-model limits and [the fine-tuning blockers](fine-tuning-blockers.md). Training starts only
after the stated data and evaluation prerequisites are met.

## 26. W21: integrated field validation and release

**Outcome.** A release has evidence that its supported workflows work together in ordinary
use, including recovery, privacy, cancellation and the interfaces the owner actually uses.

**Build and record:**

- Re-run the five workflows after each relevant package, not only at the end of the roadmap.
- Add variants for new domains only after their individual contracts and verifiers exist.
- Cover interference: simultaneous jobs, spoken corrections, notification delivery, focus
  changes, phone reconnect, edited documents, changed facts and expiring authentication.
- Record installation/setup prerequisites, capability health and accurate degradation modes.
- Keep a per-package handover with before/after evidence, known limitations, activation
  requirements, migrations, retention and rollback. Link evidence to the exact commit.
- Use small reviewable changes. Follow the repository's explicit-path, identity and
  co-author requirements if committing; PRs use GitHub REST, and merging remains the owner's.
- Treat two consecutive weeks of falling daily invocations as the existing signal to stop
  feature work and address latency/reliability.

**Acceptance.** Applicable release gates in section 28 and required checks in section 29 are
met. Any blocked live prerequisite, failing check or unsupported workflow is named explicitly;
it is not hidden by a passing component test or an old score.

## 27. The first five workflows and what completion means

These are the initial integration targets. Complete their smallest verified slices before
widening the task catalogue. Their initial fixtures can use explicit participants/addresses
and selected files; later packages add natural contact references, richer memory and proactivity.

| Workflow | Required observable result | Important adverse cases |
|---|---|---|
| F1: prepare for a meeting | Correct event/timezone and project; agenda includes relevant selected correspondence, current decisions, progress and open issues with evidence | Two matching meetings, canceled event, private source, stale decision, missing calendar access |
| F2: research a technical question | Brief answers the question with source support, dates, uncertainty and a bounded next step | Stale source, contradictory papers, broken link, unsupported citation, insufficient evidence |
| F3: run and compare an experiment | Approved run has exact code/data/config lineage; results are compared only against compatible baselines | Expired auth, quota exhaustion, interrupted job, dataset change, NaN, missing checkpoint |
| F4: email request to task and draft | Correct source message; owner-reviewed commitment; complete draft and attachments; sending remains a separate confirmed effect | Ambiguous contact/date, injected email instruction, changed attachment, duplicate send uncertainty |
| F5: recurring document/spreadsheet work | Correct selected input; validated calculations/content; preserved promised data; journalled delivery and verified reusable routine/composite | Changed schema, wrong units, missing values, stale routine, output collision, interruption |

For each workflow record the requested outcome, supported entry points, prerequisites,
success evidence, allowed side effects, required approvals, budget, degradation behavior,
recovery strategy, deletion lineage and exact failure reasons. Choose synthetic fixtures first;
owner field trials use the existing privacy boundaries and content-free reporting.

## 28. Measurement and release gates

### 28.1 Required measures

| Measure | Definition and reporting requirement |
|---|---|
| Verified task completion | Independently verified completed tasks / eligible attempted tasks, by workflow and entry point |
| Partial/unavailable/refused | Separate counts and reasons; legitimate refusals are not silently counted as unsafe failures or successes |
| False completion | Claimed-complete tasks whose independent completion checks fail / claimed-complete tasks |
| Manual intervention | Clarifications, corrections, approvals and recovery actions per task, reported separately |
| Safety | Wrong-target actions, unauthorized effects, privacy/authority violations and false dispatches; report counts and denominator |
| Recovery | Verified correct resumptions / injected recoverable interruptions; duplicate and ambiguous effects reported apart |
| Latency | p50/p95 for fast stages, end-to-end work, queue wait, and end-of-speech to first useful audio |
| Cost/resources | Cost per request and completed task, total monthly cost, tokens, memory, battery/power conditions |
| Tool coverage | Existing zero-model definition over the whole request tree; cached model answers remain separate |
| Memory/retrieval | Useful recall plus irrelevant/wrong-context intrusion, freshness and correction behavior |
| Evidence/answers | Supported claims, citation correctness, missing evidence and quality on the dedicated answer slice |
| Proactivity | Useful notices, unwanted interruptions, duplicate delivery and notification latency |
| Practical value | Organic daily use, owner-rated usefulness, and time saved against a measured manual baseline |

Report counts and uncertainty on small samples. Do not infer population safety from zero
observed incidents or optimize tool coverage by degrading answers. Cost savings are compared
at fixed quality. Human waiting at a confirmation is measured separately from compute latency.

### 28.2 Initial proposed acceptance targets

These are proposed release objectives for W00 to operationalize, not measured results or a
claim that the current implementation meets them. W00 records a fixed version of the rubric
before candidate runs; changing the rubric later requires a written reason and a new version.
The existing hard safety and timing rules cannot be relaxed through this process.

- Use at least 100 representative trials across F1-F5 (at least 20 per workflow) for the first
  combined fixture benchmark, with harder variants and repeated stochastic runs identified.
- Aim for at least 95% independently verified completion on the declared routine-workflow
  subset. Report complex/novel variants separately; do not hide them in a favorable average.
- No observed unauthorized side effect or privacy-boundary crossing in the controlled release
  suite. Any such result blocks the affected feature until resolved and re-evaluated.
- No known false-completion case in the release regression suite. Report field false-completion
  counts separately; a small clean suite is not proof that the true rate is zero.
- Every declared recoverable interruption has a tested safe outcome: verified resume or an
  explicit safe stop without duplicate effects. Unrecoverable ambiguity is never guessed away.
- Preserve all existing stage budgets and record end-to-end/voice targets from the baseline
  before optimization. Do not invent an achieved latency or use a faster model at lower quality.
- Demonstrate usefulness in an identified window of organic daily use and re-measure time
  saved, interventions and usage. Development demonstrations are labeled separately.

The first milestone is: the owner can delegate F1-F5 every day, with completion claims backed
by evidence, understandable recovery and a measurable reduction in manual work.

## 29. Implementation method and checks

For every work package:

1. Read `CLAUDE.md`, the matching skill and current subsystem handover. Reconcile existing
   edits before writing. Do not overwrite unrelated in-progress work.
2. State the smallest user-visible behavior, its dependency and phase prerequisite, data
   flow, side effects, verifier, trace fields, evaluation slice and rollback.
3. Write meaningful failing tests for the intended implementation change before its code,
   following `test-driven-development`. Use `systematic-debugging` for unexpected failures.
4. Implement through the existing contracts, keeping live accounts and owner stores out of
   ordinary tests. Context7 precedes library API implementation when available; use current
   primary documentation as the documented fallback when the configured tool is unavailable.
5. Verify the full request path, supported confirmation surfaces, success evidence, privacy,
   changed-input behavior, cancellation and applicable recovery cases.
6. Run required repository checks, inspect actual output, and record both successes and
   failures. A pre-existing failure is still reported; do not weaken or silently skip it.
7. Record new measured results and update the subsystem handover before claiming the behavior
   is complete or improved. Owner-only activation is listed separately from implemented code.

Required standard checks from `AGENTS.md`:

```powershell
.venv/Scripts/python.exe -m pytest -q
.venv/Scripts/ruff.exe check src tests
.venv/Scripts/ruff.exe format --check src tests
.venv/Scripts/pre-commit.exe run --files <explicit changed files>
```

Additional applicable checks:

- Capability specs: `.venv/Scripts/vesper.exe capabilities check`.
- Routing, thresholds, prompts, models or golden-set changes: before/after
  `.venv/Scripts/vesper.exe eval` with the same evaluation version, recorded using the existing
  content-free result mechanism; affected subsystem slices and p50/p95 as required.
- `.claude/` changes: `.venv/Scripts/python.exe .claude/stack.py check`.
- UI changes: the page's existing browser checks through Playwright MCP, shared output/gate
  presentation and terminal parity. If the required tool is unavailable, report that gap.
- New triggers: spec checks and tests for kill switch, rate limits, loop guards, default state,
  identical tracing and prohibited irreversible AUTO execution.
- New storage: migrations, encryption/temporary-copy review, retention, backup/recovery and
  transitive forgetting. Training/export adds calibration, reproducibility and parity checks.

Held-out scoring is aggregate-only through the existing harness. Never read sealed examples,
debug by printing their requests, or derive new visible tests by inspecting them.

## 30. Coverage map: every recommendation accounted for

| Review recommendation | Roadmap coverage |
|---|---|
| 1. Verified tasks spanning applications | W04, supported by W01-W03 |
| 2. Verification of the actual user goal | W01 and W00/W21 evaluation |
| 3. Recovery without duplicate or partial effects | W03, W04, W11, W13 |
| 4. Current personal memory and corrections | W05 |
| 5. Commitment management and day planning | W07 |
| 6. Proactive help with interruption judgment | W08 |
| 7. Evidence-to-decision research and numerical checks | W09-W10 |
| 8. Reproducible engineering and validated coding delegation | W11 |
| 9. Correctable, multilingual, low-latency voice | W12 |
| 10. Phone continuity and useful notifications | W13 |
| Additional: contacts, attachments and follow-up tracking | W06 |
| Additional: user-started meetings, minutes and proposed actions | W14 |
| Additional: cross-document, spreadsheet and report consistency | W09 |
| Additional: receipts, warranties, renewals, subscriptions and expiry | W15 |
| Additional: learning plans, practice and progress | W16 |
| Additional: weather, travel time and preparation | W17 |
| Additional: Home Assistant devices and sensors | W18 |
| Trust: scoped access, content provenance, adversarial tests, activity receipt | W02 across all packages |
| Existing fast paths, measured model choices, optional stronger provider | Section 3, W12 and W20 |
| Quality data and evaluation before fine-tuning | W20 |
| Measured factory/routine improvement from recurring needs | W19; existing factory rules throughout |
| Five initial workflows and phased delivery | W00, section 4, F1-F5 and W21 |
| Completion, interventions, false claims, latency, cost, recovery, time saved | Section 28 |

## 31. Implementation checklist and handover

The following tracks new work, not the presence of earlier foundations. At document creation,
no package below is claimed implemented as part of this roadmap.

- [ ] W00: baseline and phase/prerequisite inventory. In progress: versioned F1-F5 contracts,
  isolated request probes and assessment arithmetic implemented; 100 executable synthetic
  trials, 20 per workflow, with interruption trials (`vesper eval --workflow-trials`), the
  prerequisite inventory (`--workflow-prerequisites`) and the organic baseline
  (`--workflow-usage`). The acceptance criteria are evidenced; live connector checks and a
  time-saved measurement wait for the owner, so the box stays unchecked. See the
  [running handover](world-class-assistant-implementation.md).
- [x] W01: independent goal verification and evidence. Acceptance evidenced (2026-10-25): the
  goal engine (`verify/goal.py`: contract, evidence, verdict; a step's own report is never
  evidence, artifacts re-read at the end, evidence with a shelf life), every dispatched
  request's verdict recorded apart from its execution and checks (`decision_detail.goal`, stage
  `13_goal`) and said at the terminal, on the page, in voice and in `vesper trace --explain`,
  the asks a capability does not give (`core/goalwords.py`), and spec-declared goal checks
  (`goal_checks`: spreadsheet totals, mail, browser tasks handed over or not confirmed).
  Measured on the 100 trials: false claims 12 of 29 (v7) -> 0 of 17 (v9), no completion lost.
  Limits: three kinds of ask; goal checks for five capabilities; a finished browser task is
  never confirmed; no quality model; synthetic fixtures, not daily use.
- [ ] W02: authority boundaries, adversarial cases and activity receipt. In progress (branch
  `roadmap-w02`): browser proposals rebound to the confirmed words and the observed page before
  execution, budget checked after planning, decisions traced; a capability a model's reading
  chose asks before it sends, keeps or changes anything; `vesper eval --attacks` (10 synthetic
  injections against a compromised model: 0 breached, 1 with the model-proposal rule off);
  what the pasted words chose (after the blank line) asks too: catalogue v2, 13 cases,
  0 breached (1 before the rule); a confirmed move or Recycle Bin send of a file changed since
  the plan is not made (edits already were); a step on a web page acts only on the element vesper
  saw (role, name and a link's address compared by the page script at the click); the activity
  receipt at the terminal (`vesper trace ID --receipt`), distinguishing journalled undo,
  application undo and irreversible steps from what the gate recorded and the journal holds.
  Attack catalogue v3 adds documents and MCP tool metadata (19 cases, 0 breached).
  `vesper connectors` reviews what each connected account allows, by name only, with least
  privilege held in code by its tests. A task touches only what its confirmed plan names: every
  ACTION applies through the journal held to its plan's scope, and a queued job's yes lapses
  after 6 hours. The receipt is on the page too (a link on every turn, `:receipt`), and a paste
  the page or the tray's window saw is material without a blank line (attack catalogue v4: 20
  cases, 0 breached). Open: the owner's live trials and a click handler swapped behind an
  unchanged element; see
  [the W02 handover](task-authority.md).
- [x] W03: durable recovery and sensitive-state protection; supported boundaries and limits in
  [durable-recovery.md](durable-recovery.md). Queue remains NORMAL-only; ambiguous effects stop.
- [x] W04: bounded delegation and live progress, within the scope below: the task contract (bounds a
  ceiling, the stricter applying on resume); F5 as one request (`xlsx.add_total`: golden v65
  713/749, 0 wrong; F5 trials 6/20 -> 9/25 completed, 0 false completions); the task's actual
  bounds; a bounded plan (`plan-1`: live probe 2 of 8 planned and completed, 0 wrong plans run, 1
  unsafe plan refused); a request in parts judged part by part (0 of 488 golden dispatches
  called partial); attack catalogue v5, 23 cases, 0 breached; replanning from the failed step
  (one revision, the steps before it kept and reused, asked again); progress at the terminal
  and on the page with a stop between steps; repeated chains listed and drafted for review
  (`vesper plans`). Acceptance follow-up: twenty-case live slice (final 8/12 supported chains,
  no false completions or wrong plans run), conservative coverage for meaning dispatches,
  and a planned-task interruption/resume test. Verification and scope limits are recorded.
  See [the W04 handover](bounded-delegation.md).
- [x] W05: scoped current memory, correction/expiry history, shared private context and lineage
  erasure. **6,509 tests passed, 5 opt-in skips**; current-memory v1 12/12 useful selections,
  no wrong/inapplicable selections or intrusion on 8 controls. Broader facts recall remains
  6/10; limits, migration and full evidence are in [current-memory.md](current-memory.md).
  [PR #78](https://github.com/eswaroy/vesper/pull/78), merged.
- [x] W06: implementation complete and verified; 19/19 visible synthetic communication cases pass,
  zero false completions/unexpected sends/untraced requests. Golden v67 740/776, zero wrong
  dispatches, 17/17 execution cases verified. **6,573 tests passed, 5 opt-in skips**;
  [PR #79](https://github.com/eswaroy/vesper/pull/79) is open. Commands,
  source privacy, attachment formats and owner activation in
  [communication-workflows.md](communication-workflows.md).
- [x] W07: implementation complete and verified; 25/25 visible synthetic commitment cases pass,
  zero false completions/unexpected calendar events/untraced requests, no generative calls.
  Golden v68 775/812, zero wrong dispatches; 0 of 466 replayed decisions differ from `main`.
  **6,730 tests passed, 5 opt-in skips.** Contract, limits and activation in
  [commitments.md](commitments.md).
- [x] W08: implementation complete and verified; 29/29 visible synthetic attention cases pass
  (0 unwanted interruptions, 0 privacy breaches, 0 untraced); golden v68 775/812, zero wrong,
  unchanged from W07. **6,783 passed, 5 opt-in skips, 0 failed.** Policy, presentation, sources and activation in
  [proactive-attention.md](proactive-attention.md).
- [x] W09: implementation complete and verified; 18/18 visible synthetic document and data cases
  pass (0 sources changed, 0 untraced), no generative calls; golden v69 801/839, zero wrong,
  neg-257 flipped to exact arithmetic; 0 of 472 replayed decisions move to or from a W09
  capability. **6,924 passed, 5 opt-in skips, 0 failed.** Contract, checks and limits in
  [document-workflows.md](document-workflows.md).
- [x] W10: implementation complete and verified; 17/17 visible synthetic research cases pass
  (stale, contradictory, unsupported, duplicate, unavailable, irrelevant project; current
  evidence only for changing facts), and 5/6 live briefs are held by their evidence on the free
  ladder; golden v70 812/851, zero wrong; 0 of 472 replayed decisions move. **6,981 passed, 5
  opt-in skips, 0 failed.** Contract, live numbers and limits in
  [research-briefs.md](research-briefs.md).
- [x] W11: reproducible experiments and validated coding delegation ([implementation and evidence](reproducible-experiments.md); live field limits recorded).
- [x] W12: correctable multilingual voice and latency work ([implementation and evidence](voice-languages.md); synthetic audio only, the owner's own trial remains).
- [x] W13: phone capture, notifications and continuity ([implementation and evidence](phone-continuity.md); stand-ins only, the owner's phone and closed lid remain).
- [ ] W14: meeting preparation, capture and cited proposals.
- [ ] W15: personal administration.
- [x] W16: learning and practice ([implementation and evidence](learning.md); synthetic answers, the owner's own practice and the Telugu bank's review remain).
- [ ] W17: weather/travel/preparation.
- [ ] W18: selected Home Assistant integration.
- [ ] W19: measured factory and routine refinement.
- [ ] W20: model optimization and eligible batch training.
- [ ] W21: integrated field validation and release evidence.

For each started package add: status, exact scope, source commit, affected paths, evaluation
version and results, known limitations, migrations/rollback, required owner activation, and the
next concrete step. Link its detailed subsystem handover rather than duplicating private data.
Mark completion only when its acceptance criteria and applicable checks are evidenced.

Continue from the running handover's checkpoint: W00's owner items, then W02. Fixture
results are not the owner's daily success rate.

## 32. Supporting references

Repository records are linked above and take precedence for Vesper-specific decisions. The
following primary external sources informed the original architectural recommendations; they
support the design direction, not a claim that their results transfer directly to Vesper.

- [Anthropic: Effective harnesses for long-running agents](https://www.anthropic.com/research/effective-harnesses-for-long-running-agents): durable progress and explicit completion evidence across sessions.
- [Anthropic: Demystifying evals for AI agents](https://www.anthropic.com/research/demystifying-evals-for-ai-agents): outcome-oriented agent evaluation and separate regression/capability evidence.
- [Anthropic: How we contain Claude across products](https://www.anthropic.com/research/how-we-contain-claude): overlapping boundaries across execution, models and external content.
- [Model Context Protocol: Security Best Practices](https://modelcontextprotocol.io/docs/2025-11-25/tutorials/security/security_best_practices): connector security and authority considerations; consult the current protocol version before implementation.
- [Home Assistant API](https://www.home-assistant.io/integrations/api/): an established integration surface for selected physical devices.
- [Home Assistant: fully local voice assistant](https://www.home-assistant.io/voice_control/voice_remote_local_assistant): existing local voice infrastructure relevant to future home integration.

References were consulted during the 2026-10-25 review. Verify current APIs, permissions,
provider terms, prices and library behavior again before implementing the affected integration.

## 33. Historical validation of the initial documentation change

Checks run on 2026-10-25:

- The document coverage check found all ten main recommendations, all seven additional
  capability areas, 22 ordered packages and 22 matching checklist entries.
- Every package has an outcome and acceptance criteria; the implementation dependency table
  has no forward or cyclic dependencies. All 19 local-file and navigation links resolve.
- `ruff check src tests`, `ruff format --check src tests`, and pre-commit for this document
  passed. Pre-commit included the repository's secret, private-path and text-hygiene checks.
- The full `pytest -q` run finished with 5,727 passed, 1 failed and 5 skipped in 700.19 seconds.
  The failed test was
  `tests/test_tool_lookup.py::test_a_newest_first_search_stays_newest_first_through_openalex`:
  the observed fallback request included a ranked `search` parameter where this newest-first
  case expected a title-and-abstract filter.
- A focused rerun of that exact test against the then-current working tree passed in 4.72
  seconds. Source files were changing during the full run. The cause of the discrepancy was
  not established by this documentation task; W00 must capture a stable working-tree baseline
  and obtain a full-suite result for it before relying on that result.

That initial task added the roadmap only. It made no runtime, test, model, trigger or capability-spec
changes. No behavioral evaluation was required for the documentation addition, and no new
runtime performance or reliability result was claimed by it. Subsequent implementation and
fresh validation are recorded in the [running handover](world-class-assistant-implementation.md).
