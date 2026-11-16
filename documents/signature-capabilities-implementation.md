# Signature capabilities: the running handover

The plan is [signature-capabilities-plan.md](signature-capabilities-plan.md). This file is the
memory of whoever builds it: read the checkpoint first, update it after every item.

## Checkpoint

- **Date:** 2026-11-16.
- **Merged:** nothing yet.
- **In progress:** `docs-plans` (this file and the two plans).
- **Next step:** S2, canaries, on `sig-s2-canaries`.
- **Open decisions:** none (Z1-Z5 answered below).
- **Prerequisites from the engineering plan** ([top-tier-engineering-plan.md](top-tier-engineering-plan.md)):
  none of it is built (no `top-tier-implementation.md` on 2026-11-16). S7's quality comparison
  waits for A3 (the answer-quality set); S5 is built without D1 (information-flow labels); S10's
  scheduling is built without B3 (the GPU arbiter).

## The owner's answers (2026-11-16, asked once)

| # | Question | Answer |
|---|---|---|
| Z1 | May a reversible local action earn the right to run without asking (S4)? | **Yes, with the limits**: vesper proposes, the owner promotes by typing, a blast-radius cap travels with each promotion, one undo or decline demotes |
| Z2 | Route other agents' tools through vesper (S5)? | **Yes**: the owner chooses which agent when setting it up |
| Z3 | May text leave once its identifiers are replaced and the gate rates what remains NORMAL (S7)? | **Yes, after the leak test passes** and the owner has read its results |
| Z4 | A 90-second audio buffer in memory while voice is on (S12)? | **Not chosen: S12 is not built** |
| Z5 | Which folders the exposure map may scan (S6) | **Downloads and Documents** as defaults; any other only when named |

## Order and state

| Step | Item | Branch | State |
|---|---|---|---|
| 1 | S2 canaries | `sig-s2-canaries` | next |
| 1 | S1 ledger and receipts | `sig-s1-ledger` | |
| 1 | S10 night shift | `sig-s10-nightshift` | |
| 2 | S4 earned autonomy | `sig-s4-autonomy` | |
| 2 | S6 exposure map | `sig-s6-exposure` | |
| 2 | S9 library self-knowledge | `sig-s9-selftest` | |
| 3 | S8 truth maintenance | `sig-s8-truth` | |
| 3 | S3 night adversary | `sig-s3-adversary` | |
| 3 | S7 sealed envelopes | `sig-s7-envelopes` | |
| 4 | S5 guard | `sig-s5-guard` | |
| 4 | S11 anticipation | `sig-s11-anticipate` | |
| 4 | S12 retroactive capture | none | **not built** (Z4 not chosen) |

## Items

Each item's section records what was built, its gate (met or missed, with the number), its
adversarial cases, how forget reaches what it records, and what was not checked.
