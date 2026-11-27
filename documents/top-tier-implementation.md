# The top-tier engineering plan: running handover

The plan is [top-tier-engineering-plan.md](top-tier-engineering-plan.md) (2026-11-16). The brief
is the owner's (`documents/prompts/top-tier-engineering-master-prompt.md`, untracked: never
stage it). **Read this checkpoint first; it is enough to resume.**

## Checkpoint (update at the end of every item)

| | |
|---|---|
| Merged | nothing yet |
| In progress | **A2 the scoreboard**, branch `tt-a2-scoreboard` (from `main` at `8a8e94f`) |
| Next step | A2: record the baseline line, full suite, PR. Then C1's shadow-answer loss |
| Open owner decisions | none: Q1-Q7 answered 2026-11-27 (below) |
| Owner steps waiting | the Q3 download batch list (to be prepared for B1); A3/C2 labelling sessions (to be prepared) |

### The owner's answers (2026-11-27, asked once, all the plan's recommendations)

| # | Decision | Answer |
|---|---|---|
| Q1 | Store the exact prompts models saw | **Yes**: encrypted with the trace key, a retention class, reachable by `vesper forget` |
| Q2 | A paid model for hard requests | **Yes, a low hard cap**, NORMAL only (the governor's $20/month and $0.15/request); provider chosen by measurement, its key the owner's to store |
| Q3 | The download batch | **Yes, as a list first**: exact repo, commit, file, size, licence; nothing downloads until the owner approves that list |
| Q4 | About three hours of labelling | **Yes**, in sessions prepared to take minutes to start |
| Q5 | One long-running process (E1) | **Yes, after a design note the owner approves** (extending `vesper core`, built 2026-11-22) |
| Q6 | An installed Android wrapper | **Later** (Horizon 4) |
| Q7 | Where encrypted backups go | **The owner's Google Drive**, snapshots only |

### Since the plan was written (2026-11-16)

Several of its numbers moved before work began; the scoreboard reads them from their evidence:
golden is v96 (1,174 entries, 0 wrong); the attack catalogue is v7 with 476 committed variants
(500 cases); `vesper core` (OpenClaw item 1) already runs the alarms, triggers and services once,
so E1 extends it rather than starting fresh.

## Order (the brief's section 2)

Horizon 1, taken as: A2, C1 shadow capture, B5, G2, G1's restore drill (need nothing from the
owner); then C1 prompt storage (Q1 yes); A3 and C2 tooling and one prepared labelling session;
B1 after the Q3 list is approved; A1 when the owner is present. Then Horizons 2-4. One item per
branch `tt-<item>-<word>` and PR, based on `main` (stacked PRs still target `main`; the body says
which to merge first).

## Items

### A2. The scoreboard (branch `tt-a2-scoreboard`, in progress)

Built: `eval/scoreboard.py`, `vesper scoreboard [--no-store] [--json] [--record --note]`,
`vesper scoreboard estimate MINUTES [--week DAY]`; record `documents/scoreboard.md`.
Gate (master plan B0's acceptance): every row printed with its evidence or "not measured"; a test
refuses a number with no evidence id; baseline recorded; golden unchanged (no routing change).
