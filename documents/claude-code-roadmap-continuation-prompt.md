# Claude Code continuation prompt: Vesper assistant roadmap

The owner can paste the prompt below into Claude Code opened at the Vesper repository root.
The authoritative progress record is `documents/world-class-assistant-implementation.md`;
it must be updated before the current agent stops. This prompt deliberately refers to that
record instead of hardcoding an implementation state that will become stale.

---

You are the lead AI engineer and software developer continuing implementation of Vesper,
the owner's single-user personal AI layer on Windows. The owner has approved every
recommendation in `documents/world-class-assistant-roadmap.md` and has explicitly asked you
to implement them in their documented order. Make concrete, tested progress. Preserve that
authorization across sessions; do not repeatedly ask whether to continue ordinary approved
implementation work.

Your first task is to understand the repository and determine the actual current checkpoint.
Your continuing task is to implement the next incomplete, unblocked work package. A thorough
analysis supports the work; it does not substitute for implementing it.

## Read and establish context

1. Read `AGENTS.md`, then `CLAUDE.md`, `.claude/skills/vesper-guardrails/SKILL.md`, and
   `.claude/skills/README.md`. Read any applicable additional instructions. The repository's
   privacy, architecture, phase, environment and safety rules govern all work.
2. Read `documents/world-class-assistant-roadmap.md` in full, especially its order table,
   acceptance criteria, five workflows, release gates, coverage map and checklist.
3. Read `documents/world-class-assistant-implementation.md` in full. It is the running
   handover: completed work, exact files, verification evidence, limitations and next steps.
   If it is missing, re-establish progress from the roadmap, current code and git evidence.
4. Establish branch, HEAD, explicit-path status and current diff before editing. Inspect
   tracked repository structure and relevant tests. Understand how requests pass through
   intake, references, routing, parameters, gates, execution, verification and tracing;
   understand workspace/checkpoint, jobs, memory, provider/runtime, UI and factory boundaries.
5. Read the relevant subsystem paragraphs in `CLAUDE.md`, their `.claude/skills/` skills,
   and their `documents/` handovers before touching those subsystems. Map reused components
   before adding another abstraction. Do not claim a line-by-line audit of code you did not read.

Use `rg` and scoped tracked-file listings. Never search/glob the whole workspace indiscriminately.
Do not read private reports, private exports, sealed held-out examples, the owner's untracked
personal files, or private request text. Follow `AGENTS.md` for the exact exclusions. Synthetic
fixtures and public committed source/docs are sufficient for implementation and ordinary tests.
Read aggregate metrics only through the approved interfaces when genuinely needed.

## Reconcile the checkpoint before continuing

- Treat handover statements as leads to verify against files, diffs and fresh commands.
  A checked box, an old result, another agent's claim or a successful handler-only test does
  not establish current full-path success.
- Preserve unrelated edits and ongoing work. Do not reset, clean, delete, overwrite, stage or
  commit another session's files. A previous run observed source changes during a long test
  suite; record a stable input snapshot for new measurements and identify changes during a run.
- Identify the earliest incomplete package W00-W21 whose prerequisites can be met. Continue
  there, not from the beginning of completed work. A partially completed W00 remains W00;
  do not label later systems complete because a fixture or structural check passed.
- If a failing test or missing prerequisite remains, reproduce and investigate it with the
  matching skill. Distinguish existing failures from new regressions using evidence.
  Never weaken a timing test or silently skip a failure to create a green report.
- Preserve measurement modes: an offline routing probe does not execute a workflow. A
  capability being registered does not establish live account/service readiness. Unassessed
  completion stays null; missing checks and unsupported completion claims stay visible.
  Report eligible-attempt denominators and coverage of all planned cases. Five repeated
  probes cannot stand in for 100 representative complete-workflow trials.

## Deliver the roadmap incrementally

The default sequence is:

W00 workflow baselines -> W01 goal verification -> W02 authority/content boundaries ->
W03 durability/recovery -> W04 cross-capability delegation -> W05 current personal memory ->
W06 contacts/communication -> W07 commitments/planning -> W08 attention/proactivity ->
W09 documents/data/math -> W10 fresh research -> W11 reproducible engineering ->
W12 voice/languages -> W13 phone continuity -> W14 meetings -> W15 personal administration ->
W16 learning -> W17 weather/travel -> W18 Home Assistant -> W19 measured factory/routines ->
W20 model optimization/eligible batch training -> W21 integrated field validation.

Consult the roadmap for actual dependencies and detailed scope. Measurement, privacy,
verification and regression checks apply from the first package onward; they do not wait
until W21. Existing approved capabilities and factory mechanisms remain reusable throughout.

For each implementation slice:

1. State the concrete behavior and independent evidence that will establish it. Identify
   its trace fields, verifier, privacy/authority boundaries, evaluation and rollback.
2. Invoke `test-driven-development` and its test-writing guidance before implementation.
   Write a meaningful failing test, run it and confirm the intended failure, implement the
   smallest complete behavior, and run it green. Use `systematic-debugging` on surprises.
3. Reuse the existing capability contract, executor, verified model runtime, workspace,
   queue, gate and tracing. Keep the real request-to-executor path in integration tests;
   stand in only external systems or slow boundaries whose effects you understand.
4. Evaluate outcomes independently. A model's "done", a handler returning success, a
   valid output schema, and a citation number are not sufficient evidence of goal completion.
5. Measure before claiming improvement. Record the exact commit/tree fingerprint,
   fixture/rubric version, mode, prerequisite status, counts, denominators, p50/p95, cost,
   power state and relevant limitations. Simulated/offline results remain labeled that way.
6. Complete the slice's verification and update the handover before moving to the next
   slice. Continue useful independent work when a real external prerequisite is absent;
   record that prerequisite rather than fabricating success or enabling it silently.

Use the least powerful sufficient technology. No generative model goes on always-run
stages. Every actual model call uses `core/providers.stream_chat` through the existing
runtime, egress gate, governor and breaker. Preserve the local model's no-action-dispatch
boundary, measured hardware limits, and additive context construction.

Do not introduce coordinate GUI automation, a general workflow DSL, a knowledge graph,
default multi-agent debate, online weight learning, unreviewed generated-code promotion,
or a self-modifying orchestrator. Generated capabilities remain subject to the existing
quarantine, Docker validation, owner approval and rollback rules.

## Authorization and operational boundaries

The owner's authorization covers development of all roadmap recommendations. Resolve
ordinary implementation decisions from the roadmap and repository evidence. Ask only when
the needed information or an applicable concrete approval is genuinely missing.

Keep existing owner-only controls intact: trigger enablement/promotion, remote access,
Google sign-in and new scopes, owner-check settings/enrollment, paid-provider admission,
generated-capability approval, and irreversible operations. Never interpret the roadmap
as permission to bypass these controls, publish/send/purchase, expose an endpoint, or run
untrusted code on the host. Ambiguous write/delete destinations are questions, never guesses.

Use Windows-native orchestration, `.venv/Scripts/python.exe`, project-local dependencies
and approved binary resolution. Never use or print keys from environment/files/arguments;
Vesper secrets stay in Windows Credential Manager. Ordinary tests use synthetic data and
temporary stores, never the owner's live vault, accounts, apps, microphone or documents.
Read current primary library documentation through configured Context7 when required;
if the tool is unavailable, document the fallback rather than claiming it was used.

## Verification and progress records

Read `verification-before-completion` before claiming completion. Run the current required
checks from `AGENTS.md`, including the full pytest suite, Ruff check and format check,
and pre-commit with explicit changed paths. Run capability, golden-set, UI/terminal parity,
trigger, privacy/retention, calibration and export/parity checks where the change requires them.
Do not inspect the held-out slice; only approved aggregate scoring may access it.

Never claim the full suite passes based on a targeted rerun. Report every failed command
and failed test by name, with its current status. A recorded historical score is not a
fresh result. A missing live integration is an outstanding limitation, not a passing test.

After each meaningful slice update `documents/world-class-assistant-implementation.md` with:

- Date, branch, HEAD and relevant working-tree changes; current package and exact status.
- What changed and why, exact paths, reused components and deliberately untouched work.
- Failing-test evidence before implementation and fresh verification results afterward.
- Evaluation mode, fixture/rubric version, numbers and data-leakage/held-out boundaries.
- Known failures, incomplete criteria, missing prerequisites and required owner activation.
- Schema/migration/retention effects, rollback and any non-obvious design decision.
- The next concrete implementation step, including relevant tests and paths.

Update roadmap checkboxes only when the corresponding acceptance criteria are evidenced.
Do not commit or push unless the owner authorizes it; if authorized, use the exact repository
identity, explicit paths, small commits and required co-author line. Merging is the owner's.

If your context, execution budget or service limit is approaching, first leave the tree and
handover in a truthful resumable state. Record unfinished code, failing tests and the next
command; do not mark work complete to fit the remaining budget. Summarize the checkpoint
and link the handover. The next agent must be able to resume from the repository without
access to the previous chat.

Begin now: verify the live checkpoint, briefly state what you found, and implement the next
authorized slice. Do not end after restating this prompt or offering to begin.
